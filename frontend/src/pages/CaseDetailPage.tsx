import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  actOnCase,
  fetchContractFile,
  fetchInvoiceFile,
  getCase,
  getCaseActivity,
  getContractTerm,
  getInvoice,
  listCustomers,
} from "../api/client";
import {
  AuditEntry,
  deltaKind,
  DISMISS_REASON_LABELS,
  DismissReason,
  formatCurrency,
  Invoice,
  RecoveryCase,
} from "../api/types";

const DISMISS_REASONS = Object.keys(DISMISS_REASON_LABELS) as DismissReason[];

const AUDIT_ACTION_LABELS: Record<string, string> = {
  term_approved: "Contract term approved (Verification queue)",
  term_rejected: "Contract term rejected (Verification queue)",
  case_confirmed: "Case confirmed",
  case_adjusted: "Case adjusted",
  case_dismissed: "Case dismissed",
  manual_match_created: "Invoice line manually linked to contract term",
};

/** The one detail worth surfacing inline per action — the full details
 * object stays in the API response for anyone who needs everything. */
function auditDetailLine(entry: AuditEntry, currency: string): string | null {
  const d = entry.details;
  switch (entry.action) {
    case "term_approved":
    case "term_rejected":
      return typeof d.confidence_score === "number"
        ? `confidence at time of review: ${(d.confidence_score * 100).toFixed(0)}%` +
            (typeof d.corrected_value === "number" ? ` · value corrected to ${d.corrected_value}` : "")
        : null;
    case "case_adjusted":
      return typeof d.original_delta_amount === "number" && typeof d.adjusted_delta_amount === "number"
        ? `AI-calculated ${formatCurrency(d.original_delta_amount, currency)} overridden to ${formatCurrency(d.adjusted_delta_amount, currency)}`
        : null;
    case "case_dismissed":
      return typeof d.dismiss_reason === "string"
        ? `reason: ${DISMISS_REASON_LABELS[d.dismiss_reason as DismissReason] ?? d.dismiss_reason}`
        : null;
    case "case_confirmed":
      return typeof d.delta_amount === "number"
        ? `delta at confirmation: ${formatCurrency(d.delta_amount, currency)}`
        : null;
    case "manual_match_created":
      return typeof d.delta_amount === "number"
        ? `human-asserted match · delta ${formatCurrency(d.delta_amount, currency)}`
        : null;
    default:
      return null;
  }
}

export default function CaseDetailPage() {
  const { caseId } = useParams<{ caseId: string }>();
  const [recoveryCase, setRecoveryCase] = useState<RecoveryCase | null>(null);
  const [activity, setActivity] = useState<AuditEntry[]>([]);
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [currency, setCurrency] = useState("USD");
  const [adjustedAmount, setAdjustedAmount] = useState<string>("");
  const [dismissReason, setDismissReason] = useState<DismissReason>("not_a_leak");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [loadingContract, setLoadingContract] = useState(false);
  const [contractViewError, setContractViewError] = useState<string | null>(null);
  const [loadingInvoiceFile, setLoadingInvoiceFile] = useState(false);
  const [invoiceViewError, setInvoiceViewError] = useState<string | null>(null);
  const navigate = useNavigate();

  async function refresh() {
    if (!caseId) return;
    try {
      const c = await getCase(caseId);
      setRecoveryCase(c);
      setAdjustedAmount(String(c.delta_amount));
      const [customers, inv, auditEntries] = await Promise.all([
        listCustomers(),
        getInvoice(c.invoice_id),
        getCaseActivity(caseId),
      ]);
      setCurrency(customers.find((cust) => cust.id === c.customer_id)?.currency ?? "USD");
      setInvoice(inv);
      setActivity(auditEntries);
    } catch (err) {
      setLoadError(String(err));
    }
  }

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId]);

  async function handleViewOriginalContract() {
    if (!recoveryCase) return;
    setLoadingContract(true);
    setContractViewError(null);
    try {
      const term = await getContractTerm(recoveryCase.contract_term_id);
      const blob = await fetchContractFile(term.contract_id);
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank");
    } catch (err) {
      setContractViewError(String(err));
    } finally {
      setLoadingContract(false);
    }
  }

  async function handleViewOriginalInvoice() {
    if (!invoice) return;
    setLoadingInvoiceFile(true);
    setInvoiceViewError(null);
    try {
      let blob: Blob;
      if (invoice.source_file) {
        blob = await fetchInvoiceFile(invoice.id);
      } else if (invoice.source_system === "xero") {
        // No uploaded file for an API-synced invoice — the raw Xero
        // response is already in raw_payload, format and show that instead
        // of a network call.
        blob = new Blob([JSON.stringify(invoice.raw_payload, null, 2)], { type: "application/json" });
      } else {
        setInvoiceViewError("No original data available for this invoice.");
        return;
      }
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank");
    } catch (err) {
      setInvoiceViewError(String(err));
    } finally {
      setLoadingInvoiceFile(false);
    }
  }

  async function handleAction(action: "confirm" | "adjust" | "dismiss") {
    if (!caseId) return;
    setSubmitting(true);
    setActionMessage(null);
    setActionError(null);
    try {
      await actOnCase(caseId, action, {
        adjustedAmount: action === "adjust" ? Number(adjustedAmount) : undefined,
        dismissReason: action === "dismiss" ? dismissReason : undefined,
      });
      await refresh();
      if (action === "confirm") {
        setActionMessage("Case confirmed — marked resolved.");
      } else if (action === "adjust") {
        setActionMessage(`Case adjusted to ${formatCurrency(Number(adjustedAmount), currency)} — marked resolved.`);
      } else {
        setActionMessage(`Case dismissed — reason: ${DISMISS_REASON_LABELS[dismissReason]}.`);
      }
    } catch (err) {
      setActionError(String(err));
    } finally {
      setSubmitting(false);
    }
  }

  if (loadError) return <p className="error">{loadError}</p>;
  if (!recoveryCase) return <p>Loading...</p>;

  return (
    <div className="page">
      <button className="link-back" onClick={() => navigate(-1)}>
        &larr; Back
      </button>
      <h2>Recovery case</h2>
      <p className="subtitle">
        Finance Review Queue — this case already passed the Verification Queue's data-quality gate.
        The question here is a business one: is this worth pursuing?
      </p>

      <section className="card">
        <h3>Delta</h3>
        {recoveryCase.evidence.currency_mismatch ? (
          <div className="mismatch-banner">
            <strong>⚠ Currency mismatch — amounts were not compared.</strong>
            <p>
              The matched contract term is denominated in{" "}
              {recoveryCase.evidence.currency_mismatch_details?.term_currencies.join("/")} but this invoice
              is in {recoveryCase.evidence.currency_mismatch_details?.invoice_currency}. Computing a delta
              across currencies would be a confident, wrong number, so it was refused. Decide manually:
              if this is a real match, adjust with the converted amount; if it isn't, dismiss it.
            </p>
            <p>Billed (as invoiced): {formatCurrency(recoveryCase.billed_amount, recoveryCase.evidence.currency_mismatch_details?.invoice_currency ?? currency)}</p>
          </div>
        ) : (
          <>
            <p className="delta-amount">{formatCurrency(recoveryCase.delta_amount, currency)}</p>
            <p>
              Expected {formatCurrency(recoveryCase.expected_amount, currency)} vs. billed{" "}
              {formatCurrency(recoveryCase.billed_amount, currency)}
            </p>
          </>
        )}
        <p>Confidence: {(recoveryCase.confidence_score * 100).toFixed(0)}%</p>
        {(() => {
          if (recoveryCase.evidence.currency_mismatch) {
            return <span className="badge mismatch">⚠ Currency mismatch</span>;
          }
          const kind = deltaKind(recoveryCase.delta_amount);
          return (
            <span className={`badge ${kind.className === "positive" ? "resolved" : "dismissed"}`}>
              {kind.label}
            </span>
          );
        })()}{" "}
        <span className={`badge ${recoveryCase.status}`}>{recoveryCase.status}</span>
        {recoveryCase.dismiss_reason && (
          <p className="source-location">Dismissed: {DISMISS_REASON_LABELS[recoveryCase.dismiss_reason]}</p>
        )}

        {recoveryCase.evidence.calculation_breakdown && recoveryCase.evidence.calculation_breakdown.length > 0 && (
          <div style={{ marginTop: 16 }}>
            <h4 style={{ marginBottom: 8 }}>How this was calculated</h4>
            <table className="calc-breakdown">
              <tbody>
                {recoveryCase.evidence.calculation_breakdown.map((step) => (
                  <tr key={step.term_id}>
                    <td>{step.label}</td>
                    <td className="source-location">
                      {typeof step.amount === "number" ? formatCurrency(step.amount, currency) : step.amount}
                    </td>
                    <td style={{ textAlign: "right" }}>{formatCurrency(step.running_total, currency)}</td>
                  </tr>
                ))}
                <tr style={{ borderTop: "1px solid #ddd" }}>
                  <td>
                    <strong>Expected Invoice Amount</strong>
                  </td>
                  <td />
                  <td style={{ textAlign: "right" }}>
                    <strong>{formatCurrency(recoveryCase.expected_amount, currency)}</strong>
                  </td>
                </tr>
                <tr>
                  <td>Actual Invoice Amount</td>
                  <td />
                  <td style={{ textAlign: "right" }}>{formatCurrency(recoveryCase.billed_amount, currency)}</td>
                </tr>
                <tr style={{ borderTop: "1px solid #ddd" }}>
                  <td>
                    <strong>{deltaKind(recoveryCase.delta_amount).label}</strong>
                  </td>
                  <td />
                  <td style={{ textAlign: "right" }}>
                    <strong>{formatCurrency(Math.abs(recoveryCase.delta_amount), currency)}</strong>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="card">
        <h3>Source clause</h3>
        <blockquote>{recoveryCase.evidence.clause_text}</blockquote>
        <p className="source-location">{recoveryCase.evidence.source_location}</p>
        <button onClick={handleViewOriginalContract} disabled={loadingContract}>
          {loadingContract ? "Opening..." : "View original contract"}
        </button>
        {contractViewError && <p className="error">{contractViewError}</p>}
      </section>

      <section className="card">
        <h3>Invoice line item(s)</h3>
        <ul className="list">
          {recoveryCase.evidence.invoice_line_refs.map((li, idx) => (
            <li key={idx}>
              {li.description} — {formatCurrency(li.amount, currency)}
            </li>
          ))}
        </ul>
        <button onClick={handleViewOriginalInvoice} disabled={!invoice || loadingInvoiceFile}>
          {loadingInvoiceFile
            ? "Opening..."
            : invoice?.source_file
              ? "View original invoice (CSV)"
              : "View raw Xero data"}
        </button>
        {invoiceViewError && <p className="error">{invoiceViewError}</p>}
      </section>

      <section className="card">
        <h3>Activity</h3>
        {activity.length === 0 ? (
          <p className="empty">
            No human decisions recorded yet — this case (and its underlying term, if auto-approved) hasn't
            been touched since extraction.
          </p>
        ) : (
          <ul className="list activity-list">
            {activity.map((entry) => (
              <li key={entry.id}>
                <span className="activity-when">{new Date(entry.created_at).toLocaleString()}</span>{" "}
                <strong>{AUDIT_ACTION_LABELS[entry.action] ?? entry.action}</strong> by {entry.actor_email}
                {auditDetailLine(entry, currency) && (
                  <span className="source-location" style={{ display: "block" }}>
                    {auditDetailLine(entry, currency)}
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="card">
        <h3>Review action</h3>

        {actionMessage && <p className="status">✓ {actionMessage}</p>}
        {actionError && <p className="error">{actionError}</p>}

        {recoveryCase.status === "resolved" || recoveryCase.status === "dismissed" ? (
          <p className="empty">
            This case is already {recoveryCase.status}
            {recoveryCase.dismiss_reason ? ` (${DISMISS_REASON_LABELS[recoveryCase.dismiss_reason]})` : ""}. No
            further action needed.
          </p>
        ) : (
          <>
            <div className="row">
              <button className="primary" onClick={() => handleAction("confirm")} disabled={submitting}>
                {submitting ? "Working..." : "Confirm"}
              </button>
              <input
                type="number"
                step="0.01"
                value={adjustedAmount}
                onChange={(e) => setAdjustedAmount(e.target.value)}
                disabled={submitting}
              />
              <button onClick={() => handleAction("adjust")} disabled={submitting}>
                Adjust &amp; resolve
              </button>
            </div>
            <div className="row" style={{ marginTop: 10 }}>
              <select
                value={dismissReason}
                onChange={(e) => setDismissReason(e.target.value as DismissReason)}
                disabled={submitting}
              >
                {DISMISS_REASONS.map((reason) => (
                  <option key={reason} value={reason}>
                    {DISMISS_REASON_LABELS[reason]}
                  </option>
                ))}
              </select>
              <button className="danger" onClick={() => handleAction("dismiss")} disabled={submitting}>
                Dismiss with reason
              </button>
            </div>
          </>
        )}
      </section>
    </div>
  );
}
