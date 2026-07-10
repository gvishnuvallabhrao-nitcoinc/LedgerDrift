import { useEffect, useState } from "react";
import { listPendingReviewTerms, reviewContractTerm } from "../api/client";
import type { ContractTerm } from "../api/types";

export default function ReviewQueuePage() {
  const [terms, setTerms] = useState<ContractTerm[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [submittingId, setSubmittingId] = useState<string | null>(null);

  async function refresh() {
    try {
      setTerms(await listPendingReviewTerms());
    } catch (err) {
      setError(String(err));
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  async function handleAction(term: ContractTerm, action: "approve" | "reject") {
    setSubmittingId(term.id);
    setActionMessage(null);
    setActionError(null);
    try {
      await reviewContractTerm(term.id, action);
      await refresh();
      setActionMessage(
        action === "approve"
          ? `Approved ${term.term_type} term — reconciliation is running for its customer now, check the Finance Review Queue shortly.`
          : `Rejected ${term.term_type} term — it will not be used in reconciliation.`
      );
    } catch (err) {
      setActionError(String(err));
    } finally {
      setSubmittingId(null);
    }
  }

  return (
    <div className="page">
      <h2>Verification queue</h2>
      <p className="subtitle">
        Gate 1 of 2 — contract-ops data quality check: "is this extraction probably correct?" Low-confidence
        extractions never auto-flow into a recovery case. Approve or reject each one against its source
        clause before it becomes eligible for reconciliation. (Whether a resulting case is worth pursuing
        is a separate, later decision — see the Finance Review Queue.)
      </p>

      {error && <p className="error">{error}</p>}
      {actionMessage && <p className="status">✓ {actionMessage}</p>}
      {actionError && <p className="error">{actionError}</p>}
      {terms.length === 0 && !error && <p className="empty">Nothing pending review.</p>}

      <div className="card-list">
        {terms.map((term) => (
          <div key={term.id} className="card">
            <div className="card-header">
              <span className="badge term-type">{term.term_type}</span>
              <span className="confidence">confidence: {(term.confidence_score * 100).toFixed(0)}%</span>
            </div>
            <p className="value-line">
              value: <strong>{term.value}</strong> {term.unit} ·{" "}
              {term.effective_date
                ? `effective ${term.effective_date}`
                : term.no_expiration
                  ? "no expiration"
                  : "no date in source"}
            </p>
            <blockquote>{term.source_clause_text}</blockquote>
            {term.product_name && (
              <p className="source-location">Product: <strong>{term.product_name}</strong></p>
            )}
            <p className="source-location">{term.source_location}</p>
            <div className="sanity-checks">
              {Object.entries(term.sanity_checks).map(([check, passed]) => (
                <span key={check} className={`chip ${passed ? "pass" : "fail"}`}>
                  {check}
                </span>
              ))}
            </div>
            <div className="actions">
              <button
                className="primary"
                onClick={() => handleAction(term, "approve")}
                disabled={submittingId === term.id}
              >
                {submittingId === term.id ? "Working..." : "Approve"}
              </button>
              <button
                className="danger"
                onClick={() => handleAction(term, "reject")}
                disabled={submittingId === term.id}
              >
                {submittingId === term.id ? "Working..." : "Reject"}
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
