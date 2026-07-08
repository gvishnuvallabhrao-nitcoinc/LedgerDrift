import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { actOnCase, getCase } from "../api/client";
import { deltaKind, DISMISS_REASON_LABELS, DismissReason, RecoveryCase } from "../api/types";

const DISMISS_REASONS = Object.keys(DISMISS_REASON_LABELS) as DismissReason[];

export default function CaseDetailPage() {
  const { caseId } = useParams<{ caseId: string }>();
  const [recoveryCase, setRecoveryCase] = useState<RecoveryCase | null>(null);
  const [adjustedAmount, setAdjustedAmount] = useState<string>("");
  const [dismissReason, setDismissReason] = useState<DismissReason>("not_a_leak");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const navigate = useNavigate();

  async function refresh() {
    if (!caseId) return;
    try {
      const c = await getCase(caseId);
      setRecoveryCase(c);
      setAdjustedAmount(String(c.delta_amount));
    } catch (err) {
      setLoadError(String(err));
    }
  }

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId]);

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
        setActionMessage(`Case adjusted to $${Number(adjustedAmount).toLocaleString()} — marked resolved.`);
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
        <h3>Dollar delta</h3>
        <p className="delta-amount">
          ${recoveryCase.delta_amount.toLocaleString(undefined, { minimumFractionDigits: 2 })}
        </p>
        <p>
          Expected ${recoveryCase.expected_amount.toLocaleString(undefined, { minimumFractionDigits: 2 })} vs.
          billed ${recoveryCase.billed_amount.toLocaleString(undefined, { minimumFractionDigits: 2 })}
        </p>
        <p>Confidence: {(recoveryCase.confidence_score * 100).toFixed(0)}%</p>
        {(() => {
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
      </section>

      <section className="card">
        <h3>Source clause</h3>
        <blockquote>{recoveryCase.evidence.clause_text}</blockquote>
        <p className="source-location">{recoveryCase.evidence.source_location}</p>
      </section>

      <section className="card">
        <h3>Invoice line item(s)</h3>
        <ul className="list">
          {recoveryCase.evidence.invoice_line_refs.map((li, idx) => (
            <li key={idx}>
              {li.description} — ${li.amount.toLocaleString(undefined, { minimumFractionDigits: 2 })}
            </li>
          ))}
        </ul>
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
