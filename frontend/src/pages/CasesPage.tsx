import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { listCases } from "../api/client";
import { deltaKind, DISMISS_REASON_LABELS } from "../api/types";
import type { CaseStatus, RecoveryCase } from "../api/types";

const STATUS_FILTERS: Array<CaseStatus | "all"> = ["all", "open", "in_review", "resolved", "dismissed"];

export default function CasesPage() {
  const [cases, setCases] = useState<RecoveryCase[]>([]);
  const [statusFilter, setStatusFilter] = useState<CaseStatus | "all">("open");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listCases(statusFilter === "all" ? undefined : statusFilter)
      .then(setCases)
      .catch((err) => setError(String(err)));
  }, [statusFilter]);

  const totalRecoverable = cases.reduce((sum, c) => sum + c.delta_amount, 0);

  return (
    <div className="page">
      <h2>Finance review queue</h2>
      <p className="subtitle">
        Gate 2 of 2 — a business judgment call: "is this worth pursuing?" Every case here already passed
        the Verification Queue's data-quality gate. Ranked by dollar impact and confidence, and traceable to
        a contract clause and an invoice line item — no black-box numbers.
      </p>

      <div className="row filters">
        {STATUS_FILTERS.map((s) => (
          <button key={s} className={statusFilter === s ? "active" : ""} onClick={() => setStatusFilter(s)}>
            {s}
          </button>
        ))}
      </div>

      <p className="total-line">
        Total in view: <strong>${totalRecoverable.toLocaleString(undefined, { minimumFractionDigits: 2 })}</strong>{" "}
        across {cases.length} case(s)
      </p>

      {error && <p className="error">{error}</p>}

      <table className="cases-table">
        <thead>
          <tr>
            <th>Delta</th>
            <th>Kind</th>
            <th>Expected</th>
            <th>Billed</th>
            <th>Confidence</th>
            <th>Status</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {cases.map((c) => {
            const kind = deltaKind(c.delta_amount);
            return (
            <tr key={c.id}>
              <td className={kind.className}>
                ${c.delta_amount.toLocaleString(undefined, { minimumFractionDigits: 2 })}
              </td>
              <td>
                <span className={`badge ${kind.className === "positive" ? "resolved" : "dismissed"}`}>
                  {kind.label}
                </span>
              </td>
              <td>${c.expected_amount.toLocaleString(undefined, { minimumFractionDigits: 2 })}</td>
              <td>${c.billed_amount.toLocaleString(undefined, { minimumFractionDigits: 2 })}</td>
              <td>{(c.confidence_score * 100).toFixed(0)}%</td>
              <td>
                <span className={`badge ${c.status}`}>{c.status}</span>
                {c.dismiss_reason && (
                  <span className="source-location" style={{ display: "block" }}>
                    {DISMISS_REASON_LABELS[c.dismiss_reason]}
                  </span>
                )}
              </td>
              <td>
                <Link to={`/cases/${c.id}`}>View evidence</Link>
              </td>
            </tr>
            );
          })}
        </tbody>
      </table>
      {cases.length === 0 && !error && <p className="empty">No cases in this view.</p>}
    </div>
  );
}
