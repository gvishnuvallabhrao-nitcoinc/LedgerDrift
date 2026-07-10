import { FormEvent, useEffect, useState } from "react";
import {
  createCustomer,
  listContracts,
  listCustomers,
  listInvoices,
  listReconciliationRuns,
  listXeroContacts,
  syncXeroInvoices,
  triggerReconciliation,
  uploadContract,
  uploadInvoicesCsv,
} from "../api/client";
import { formatCurrency } from "../api/types";
import type { Contract, Customer, Invoice, ReconciliationRun, XeroContact } from "../api/types";

const POLL_INTERVAL_MS = 3000;

export default function UploadPage() {
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [contracts, setContracts] = useState<Contract[]>([]);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [runs, setRuns] = useState<ReconciliationRun[]>([]);
  const [selectedCustomerId, setSelectedCustomerId] = useState<string>("");
  const [newCustomerName, setNewCustomerName] = useState("");
  const [newCustomerCurrency, setNewCustomerCurrency] = useState("USD");
  const [status, setStatus] = useState<string | null>(null);
  const [xeroContacts, setXeroContacts] = useState<XeroContact[] | null>(null);
  const [loadingXeroContacts, setLoadingXeroContacts] = useState(false);
  const [xeroContactsError, setXeroContactsError] = useState<string | null>(null);
  const [creatingContactName, setCreatingContactName] = useState<string | null>(null);

  async function refresh() {
    const [c, k, i] = await Promise.all([listCustomers(), listContracts(), listInvoices()]);
    setCustomers(c);
    setContracts(k);
    setInvoices(i);
    // Deliberately no auto-select-first-customer here: it used to default
    // to whichever customer was created first (Globex Corp), silently
    // overriding the "Select a customer" placeholder on every page
    // load/refresh — confusing when you actually meant to work with a
    // different customer and didn't notice the dropdown had picked one
    // for you.
  }

  useEffect(() => {
    refresh().catch((err) => setStatus(String(err)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Live view: while this page is open, keep contract/invoice status and
  // reconciliation run history fresh without requiring a manual reload —
  // this is the only way to actually see extraction/reconciliation finish
  // rather than guessing from a one-line status message.
  useEffect(() => {
    const interval = setInterval(() => {
      refresh().catch(() => undefined);
      if (selectedCustomerId) {
        listReconciliationRuns(selectedCustomerId)
          .then(setRuns)
          .catch(() => undefined);
      }
    }, POLL_INTERVAL_MS);
    return () => clearInterval(interval);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedCustomerId]);

  useEffect(() => {
    if (!selectedCustomerId) {
      setRuns([]);
      return;
    }
    listReconciliationRuns(selectedCustomerId)
      .then(setRuns)
      .catch((err) => setStatus(String(err)));
  }, [selectedCustomerId]);

  async function handleCreateCustomer(e: FormEvent) {
    e.preventDefault();
    if (!newCustomerName.trim()) return;
    const customer = await createCustomer(newCustomerName.trim(), newCustomerCurrency);
    setNewCustomerName("");
    await refresh();
    setSelectedCustomerId(customer.id);
  }

  async function handleContractUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file || !selectedCustomerId) return;
    setStatus("Uploading contract...");
    try {
      await uploadContract(selectedCustomerId, file);
      setStatus(`Contract "${file.name}" uploaded — extraction queued. Status below updates automatically.`);
      await refresh();
    } catch (err) {
      setStatus(String(err));
    }
    e.target.value = "";
  }

  async function handleInvoiceUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file || !selectedCustomerId) return;
    setStatus("Uploading invoices...");
    try {
      const created = await uploadInvoicesCsv(selectedCustomerId, file);
      setStatus(`Imported ${created.length} invoice(s) from "${file.name}".`);
      await refresh();
    } catch (err) {
      setStatus(String(err));
    }
    e.target.value = "";
  }

  async function handleSyncXero() {
    if (!selectedCustomerId) return;
    setStatus("Syncing invoices from Xero...");
    try {
      const created = await syncXeroInvoices(selectedCustomerId);
      setStatus(
        created.length > 0
          ? `Imported ${created.length} invoice(s) from Xero.`
          : "Synced from Xero — no new invoices (already up to date, or none found)."
      );
      await refresh();
    } catch (err) {
      setStatus(String(err));
    }
  }

  async function handleDiscoverXeroContacts() {
    setLoadingXeroContacts(true);
    setXeroContactsError(null);
    try {
      setXeroContacts(await listXeroContacts());
    } catch (err) {
      setXeroContactsError(String(err));
    } finally {
      setLoadingXeroContacts(false);
    }
  }

  async function handleCreateCustomerFromXero(contact: XeroContact) {
    setCreatingContactName(contact.name);
    setXeroContactsError(null);
    try {
      const customer = await createCustomer(contact.name, contact.currency_code || "USD");
      await refresh();
      setXeroContacts(
        (prev) =>
          prev?.map((c) => (c.name === contact.name ? { ...c, matched_customer_id: customer.id } : c)) ?? prev
      );
      setStatus(`Created customer "${contact.name}" from Xero — select it above, then click "Sync from Xero".`);
    } catch (err) {
      setXeroContactsError(String(err));
    } finally {
      setCreatingContactName(null);
    }
  }

  async function handleRunReconciliation() {
    if (!selectedCustomerId) return;
    setStatus("Reconciliation run queued — watch \"Reconciliation runs\" below for live status.");
    try {
      await triggerReconciliation(selectedCustomerId);
      const updated = await listReconciliationRuns(selectedCustomerId);
      setRuns(updated);
    } catch (err) {
      setStatus(String(err));
    }
  }

  const customerContracts = contracts.filter((c) => c.customer_id === selectedCustomerId);
  const customerInvoices = invoices.filter((i) => i.customer_id === selectedCustomerId);
  const selectedCustomer = customers.find((c) => c.id === selectedCustomerId);
  const selectedCurrency = selectedCustomer?.currency ?? "USD";
  const xeroCustomerIds = new Set(invoices.filter((i) => i.source_system === "xero").map((i) => i.customer_id));

  return (
    <div className="page">
      <h2>Ingestion</h2>
      <p className="subtitle">
        This page auto-refreshes every few seconds — contract extraction status and reconciliation runs
        update live below without needing to reload.
      </p>

      <section className="card">
        <h3>1. Customer</h3>
        <div className="row">
          <select value={selectedCustomerId} onChange={(e) => setSelectedCustomerId(e.target.value)}>
            <option value="" disabled>
              Select a customer
            </option>
            {customers.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name} ({c.currency}){xeroCustomerIds.has(c.id) ? " · Xero" : ""}
              </option>
            ))}
          </select>
          <form onSubmit={handleCreateCustomer} className="row">
            <input
              placeholder="New customer name"
              value={newCustomerName}
              onChange={(e) => setNewCustomerName(e.target.value)}
            />
            <select value={newCustomerCurrency} onChange={(e) => setNewCustomerCurrency(e.target.value)}>
              {["USD", "EUR", "GBP", "INR", "AUD", "CAD", "JPY", "CNY", "SGD", "AED"].map((code) => (
                <option key={code} value={code}>
                  {code}
                </option>
              ))}
            </select>
            <button type="submit">Add customer</button>
          </form>
        </div>
        <p className="source-location">
          Set the customer&apos;s currency to match their contracts — a mismatch causes extracted price
          terms to fail verification and get stuck pending review.
        </p>

        <div style={{ marginTop: 14 }}>
          <button onClick={handleDiscoverXeroContacts} disabled={loadingXeroContacts}>
            {loadingXeroContacts ? "Checking Xero..." : "Discover Xero contacts"}
          </button>
          <p className="source-location">
            LedgerDrift customers don't sync from Xero automatically — this shows every contact Xero
            actually has invoices for, so you can create a matching customer here before syncing.
          </p>
          {xeroContactsError && <p className="error">{xeroContactsError}</p>}
          {xeroContacts && (
            <ul className="list">
              {xeroContacts.map((contact) => {
                const matchedCustomer = customers.find((c) => c.id === contact.matched_customer_id);
                return (
                  <li key={contact.contact_id} style={{ marginBottom: 6 }}>
                    <strong>{contact.name}</strong> — {contact.invoice_count} invoice(s),{" "}
                    {formatCurrency(contact.total_amount, contact.currency_code)}{" "}
                    {matchedCustomer ? (
                      <span className="badge resolved">this customer is found from Xero</span>
                    ) : (
                      <button
                        onClick={() => handleCreateCustomerFromXero(contact)}
                        disabled={creatingContactName === contact.name}
                      >
                        {creatingContactName === contact.name ? "Creating..." : "Create customer"}
                      </button>
                    )}
                  </li>
                );
              })}
              {xeroContacts.length === 0 && <li className="empty">No invoiced contacts found in Xero.</li>}
            </ul>
          )}
        </div>
      </section>

      <section className="card">
        <h3>2. Contract upload (PDF or text)</h3>
        {!selectedCustomerId && (
          <p className="status">Select or create a customer above to enable uploads.</p>
        )}
        <input type="file" accept=".pdf,.txt" onChange={handleContractUpload} disabled={!selectedCustomerId} />
        <ul className="list">
          {customerContracts.map((c) => (
            <li key={c.id}>
              {c.source_file.split(/[\\/]/).pop()} — <span className={`badge ${c.status}`}>{c.status}</span>
              {(c.status === "uploaded" || c.status === "extracting") && (
                <span className="source-location"> · updates automatically</span>
              )}
            </li>
          ))}
          {customerContracts.length === 0 && <li className="empty">No contracts yet.</li>}
        </ul>
      </section>

      <section className="card">
        <h3>3. Invoice upload (CSV: invoice_date, description, quantity, unit_price, amount)</h3>
        {!selectedCustomerId && (
          <p className="status">Select or create a customer above to enable uploads.</p>
        )}
        {selectedCustomer && (
          <p className="source-location">
            Showing invoices for <strong>{selectedCustomer.name}</strong> — switch customer above to see others.
          </p>
        )}
        <input type="file" accept=".csv" onChange={handleInvoiceUpload} disabled={!selectedCustomerId} />
        <div className="row" style={{ marginTop: 10 }}>
          <button onClick={handleSyncXero} disabled={!selectedCustomerId}>
            Sync from Xero
          </button>
          <span className="source-location">Requires XERO_ACCESS_TOKEN / XERO_TENANT_ID configured server-side.</span>
        </div>

        <ul className="list">
          {customerInvoices.map((i) => (
            <li key={i.id} style={{ marginBottom: 10 }}>
              <div>
                <strong>{i.invoice_date}</strong> <span className="badge term-type">{i.source_system}</span>
              </div>
              <ul style={{ margin: "4px 0 0 0" }}>
                {i.line_items.length === 0 && <li className="source-location">(no line items)</li>}
                {i.line_items.map((li, idx) => (
                  <li key={idx} className="source-location">
                    {li.description || "(no description)"} — {li.quantity} ×{" "}
                    {formatCurrency(li.unit_price, selectedCurrency)} = {formatCurrency(li.amount, selectedCurrency)}
                  </li>
                ))}
              </ul>
            </li>
          ))}
          {customerInvoices.length === 0 && <li className="empty">No invoices yet.</li>}
        </ul>
      </section>

      <section className="card">
        <h3>4. Run reconciliation</h3>
        <button className="primary" onClick={handleRunReconciliation} disabled={!selectedCustomerId}>
          Run reconciliation for this customer
        </button>

        <h4 style={{ marginTop: 16, marginBottom: 8 }}>Reconciliation runs</h4>
        <ul className="list">
          {runs.map((r) => (
            <li key={r.id}>
              <span className={`badge ${r.status === "completed" ? "resolved" : r.status === "failed" ? "dismissed" : "pending_review"}`}>
                {r.status}
              </span>{" "}
              {new Date(r.created_at).toLocaleString()} — {r.cases_created} case(s) created
              {r.status === "running" && <span className="source-location"> · updates automatically</span>}
              {r.error && <div className="error">{r.error}</div>}
            </li>
          ))}
          {runs.length === 0 && <li className="empty">No reconciliation runs yet for this customer.</li>}
        </ul>
      </section>

      {status && <p className="status">{status}</p>}
    </div>
  );
}
