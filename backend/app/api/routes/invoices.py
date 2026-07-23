import uuid
from pathlib import Path as FSPath

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_current_user
from app.db.session import get_db
from app.models.customer import Customer
from app.models.invoice import Invoice, SourceSystem
from app.schemas.invoice import InvoiceOut
from app.services import storage, xero_auth
from app.services.connectors.csv_connector import CSVConnector
from app.services.connectors.xero_connector import XeroConnector

router = APIRouter(prefix="/invoices", tags=["invoices"])


def _persist_normalized_invoices(
    db: Session,
    org_id: uuid.UUID,
    customer_id: uuid.UUID,
    source_system: SourceSystem,
    normalized: list[dict],
    external_id_field: str | None = None,
    source_file: str | None = None,
    default_currency: str | None = None,
) -> list[Invoice]:
    """external_id_field, when given, dedupes against raw_payload[field] so
    re-running a sync (e.g. clicking "Sync from Xero" twice) doesn't create
    duplicate invoice rows for the same upstream record — found live: two
    clicks produced two identical invoices with no dedup at all.

    source_file, when given, is attached to every invoice created from this
    call — a CSV upload can produce several invoices (grouped by
    invoice_date), and each one came from the same uploaded file.

    Currency: an entry's own "currency" key (set by connectors whose source
    states it, e.g. Xero's CurrencyCode) wins; default_currency (the
    customer's configured currency — what a CSV upload implicitly is) is
    the fallback. Both absent -> None, and the reconciliation currency
    guard treats unknown as "cannot claim a mismatch"."""
    invoices = []
    for entry in normalized:
        if external_id_field:
            external_id = entry["raw_payload"].get(external_id_field)
            if external_id is not None:
                existing = (
                    db.query(Invoice)
                    .filter(
                        Invoice.customer_id == customer_id,
                        Invoice.source_system == source_system,
                        Invoice.raw_payload[external_id_field].astext == str(external_id),
                    )
                    .first()
                )
                if existing is not None:
                    continue

        invoice = Invoice(
            org_id=org_id,
            customer_id=customer_id,
            source_system=source_system,
            invoice_date=entry["invoice_date"],
            line_items=entry["line_items"],
            raw_payload=entry["raw_payload"],
            source_file=source_file,
            currency=entry.get("currency") or default_currency,
        )
        db.add(invoice)
        invoices.append(invoice)

    db.commit()
    for invoice in invoices:
        db.refresh(invoice)
    return invoices


@router.post("/upload", response_model=list[InvoiceOut])
async def upload_invoices_csv(
    customer_id: uuid.UUID,
    file: UploadFile,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Phase 1: CSV upload is the fastest path to a working demo — see Section 7.

    Saves the raw CSV via storage.save_upload() (previously parsed in
    memory and discarded) so a reviewer can later see the exact original
    data a leak case was built from, the same way contracts already work —
    see GET /invoices/{invoice_id}/file."""
    customer = db.query(Customer).filter(
        Customer.id == customer_id, Customer.org_id == current_user.org_id
    ).first()
    if customer is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Customer not found")

    file_bytes = await file.read()
    stored_path = storage.save_upload(file_bytes, file.filename)
    normalized = CSVConnector().fetch_invoices(file_bytes)
    return _persist_normalized_invoices(
        db,
        current_user.org_id,
        customer_id,
        SourceSystem.csv,
        normalized,
        source_file=stored_path,
        default_currency=customer.currency,
    )


def _call_xero(db: Session, fn):
    """Run a XeroConnector call with an auto-managed access token.

    Resolves a valid token via xero_auth (refreshing proactively when the
    cached one is near expiry), then makes the call. If Xero still returns 401
    — clock skew, or a token invalidated early upstream — it force-refreshes
    once and retries. All auth/upstream failures map to 502, never 401: a 401
    from this API means "your LedgerDrift session is invalid" and the frontend
    auto-logs the user out on it (app/api/deps.py), which must not happen just
    because a third-party token lapsed. `fn` takes the connector and returns
    its result.
    """
    def run(access_token: str):
        try:
            return fn(XeroConnector(access_token=access_token))
        except RuntimeError as exc:  # connector not configured (e.g. no tenant id)
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    # First attempt with a proactively-valid token.
    try:
        return run(xero_auth.get_valid_access_token(db))
    except HTTPException:
        raise
    except xero_auth.XeroAuthError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 401:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                f"Xero API error: {exc.response.status_code} {exc.response.text}",
            ) from exc
        # 401 -> fall through to a single reactive refresh + retry.
    except httpx.RequestError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Could not reach Xero: {exc}") from exc

    try:
        return run(xero_auth.force_refresh(db))
    except HTTPException:
        raise
    except xero_auth.XeroAuthError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"Xero rejected a freshly refreshed token ({exc.response.status_code}) — "
            "re-authorization may be required (see XERO_TOKEN_REFRESH.md).",
        ) from exc
    except httpx.RequestError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Could not reach Xero: {exc}") from exc


@router.post("/sync/xero", response_model=list[InvoiceOut])
def sync_xero_invoices(
    customer_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Phase 5: pull invoices from Xero for a customer. Structured data —
    normalized the same way CSV/HubSpot are, never routed through the LLM
    (see app/services/connectors/base.py).

    Xero API failures (expired token, network error) must never propagate
    as an unhandled exception here — found live: an unhandled
    httpx.HTTPStatusError produced a bare 500 with no CORS header, which
    the browser then reported as "blocked by CORS policy" / "Failed to
    fetch", masking the real, fixable cause (an expired access token, which
    only lasts 30 minutes) behind a misleading network-level error.

    Deliberately NOT returning 401 for an expired Xero token: 401 from this
    API means "your LedgerDrift session is invalid" (app/api/deps.py) and
    the frontend auto-logs the user out on any non-/auth/ 401 — reusing it
    here would log the user out of the whole app just because a third-party
    integration's token expired, which is a different, unrelated problem.
    502 correctly signals "an upstream service failed", not "you need to
    log back in". The token itself is now auto-refreshed (see _call_xero /
    xero_auth) so a 30-minute lapse no longer surfaces to the user at all —
    only a fully dead refresh token (needs manual re-auth) reaches this 502.

    Filters by the customer's name against Xero's Contact.Name — without
    this, fetch_invoices() returns every ACCREC invoice in the whole Xero
    org, and they'd all land under whichever customer_id was selected here.
    Found live: syncing "for Acme Technologies" also imported an invoice
    actually billed to a different Xero contact ("Google").
    """
    customer = db.query(Customer).filter(
        Customer.id == customer_id, Customer.org_id == current_user.org_id
    ).first()
    if customer is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Customer not found")

    normalized = _call_xero(db, lambda conn: conn.fetch_invoices(contact_name=customer.name))
    return _persist_normalized_invoices(
        db,
        current_user.org_id,
        customer_id,
        SourceSystem.xero,
        normalized,
        external_id_field="InvoiceID",
        default_currency=customer.currency,
    )


@router.get("", response_model=list[InvoiceOut])
def list_invoices(current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.query(Invoice).filter(Invoice.org_id == current_user.org_id).all()


@router.get("/xero/contacts")
def list_xero_contacts(current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    """Discovery view: every Xero contact with at least one ACCREC invoice,
    and whether a LedgerDrift customer already exists to receive it —
    requested directly: the customer list only ever showed "Globex Corp" /
    "Acme Technologies" because those happen to be the customers someone
    already created, with no way to see that Xero also has a "Google"
    contact with real invoice data sitting unreachable behind the
    connector's name-matching filter.

    Xero token is auto-refreshed (see _call_xero / xero_auth); a 30-minute
    lapse no longer surfaces the 502 that used to appear on this button."""
    contacts = _call_xero(db, lambda conn: conn.list_invoiced_contacts())

    existing_by_name = {
        c.name: c.id for c in db.query(Customer).filter(Customer.org_id == current_user.org_id)
    }
    for contact in contacts:
        contact["matched_customer_id"] = existing_by_name.get(contact["name"])
    return contacts


@router.get("/{invoice_id}", response_model=InvoiceOut)
def get_invoice(invoice_id: uuid.UUID, current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    invoice = _get_org_invoice(db, invoice_id, current_user.org_id)
    return invoice


@router.get("/{invoice_id}/file")
def get_invoice_file(
    invoice_id: uuid.UUID, current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Only CSV-uploaded invoices have a file to serve — Xero-synced ones
    have no upload, their original data is raw_payload (already exposed on
    InvoiceOut, rendered client-side, no route needed for that case)."""
    invoice = _get_org_invoice(db, invoice_id, current_user.org_id)
    if not invoice.source_file:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No original file for this invoice (likely Xero-synced — see its raw_payload instead).",
        )
    file_bytes = storage.read_upload(invoice.source_file)
    original_name = FSPath(invoice.source_file).name
    if "_" in original_name:
        original_name = original_name.split("_", 1)[1]

    return Response(
        content=file_bytes,
        media_type="text/csv",
        headers={"Content-Disposition": f'inline; filename="{original_name}"'},
    )


def _get_org_invoice(db: Session, invoice_id: uuid.UUID, org_id: uuid.UUID) -> Invoice:
    invoice = db.get(Invoice, invoice_id)
    if invoice is None or invoice.org_id != org_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invoice not found")
    return invoice
