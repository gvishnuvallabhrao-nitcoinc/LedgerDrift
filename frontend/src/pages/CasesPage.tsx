import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { listCases, listCustomers, listInvoices } from "../api/client";
import { deltaKind, DISMISS_REASON_LABELS, formatCurrency } from "../api/types";
import type { CaseStatus, Customer, Invoice, RecoveryCase } from "../api/types";

const STATUS_FILTERS: Array<CaseStatus | "all"> = ["all", "open", "in_review", "resolved", "dismissed"];

export default function CasesPage() {
  const [cases, setCases] = useState<RecoveryCase[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  // "grouped" combines a customer's invoices into one block with a
  // per-invoice outcome line (including invoices with no case at all) —
  // requested for multi-year contracts like Nova Systems' three annual
  // invoices, which read as three disconnected rows in the flat list.
  // "ranked" is the original dollar-ranked queue.
  const [viewMode, setViewMode] = useState<"grouped" | "ranked">("grouped");
  const [statusFilter, setStatusFilter] = useState<CaseStatus | "all">("open");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([listCustomers(), listInvoices()])
      .then(([custs, invs]) => {
        setCustomers(custs);
        setInvoices(invs);
      })
      .catch((err) => setError(String(err)));
  }, []);

  // The grouped view always shows every case regardless of status — the
  // point is the whole per-invoice story ("year 2 clean, year 3
  // over-billed"), which a status filter would punch holes in.
  const effectiveFilter = viewMode === "grouped" ? "all" : statusFilter;
  useEffect(() => {
    listCases(effectiveFilter === "all" ? undefined : effectiveFilter)
      .then(setCases)
      .catch((err) => setError(String(err)));
  }, [effectiveFilter]);

  const currencyByCustomer = new Map(customers.map((c) => [c.id, c.currency]));
  const currencyFor = (customerId: string) => currencyByCustomer.get(customerId) ?? "USD";
  const nameByCustomer = new Map(customers.map((c) => [c.id, c.name]));
  const nameFor = (customerId: string) => nameByCustomer.get(customerId) ?? "Unknown customer";

  // Cases can span customers with different currencies — summing raw
  // numbers across currencies would be meaningless (e.g. INR + USD), so
  // totals are grouped per currency rather than added together blindly.
  const totalsByCurrency = cases.reduce<Record<string, number>>((acc, c) => {
    const currency = currencyFor(c.customer_id);
    acc[currency] = (acc[currency] ?? 0) + c.delta_amount;
    return acc;
  }, {});

  // Customers with at least one invoice or case, ranked by total absolute
  // delta (largest exposure first) so grouping doesn't lose the
  // dollar-ranked spirit of the queue.
  const groups = useMemo(() => {
    const byCustomer = new Map<string, { invoices: Invoice[]; cases: RecoveryCase[] }>();
    for (const inv of invoices) {
      const g = byCustomer.get(inv.customer_id) ?? { invoices: [], cases: [] };
      g.invoices.push(inv);
      byCustomer.set(inv.customer_id, g);
    }
    for (const c of cases) {
      const g = byCustomer.get(c.customer_id) ?? { invoices: [], cases: [] };
      g.cases.push(c);
      byCustomer.set(c.customer_id, g);
    }
    return [...byCustomer.entries()]
      .map(([customerId, g]) => ({
        customerId,
        invoices: [...g.invoices].sort((a, b) => a.invoice_date.localeCompare(b.invoice_date)),
        cases: g.cases,
        totalAbsDelta: g.cases.reduce((sum, c) => sum + Math.abs(c.delta_amount), 0),
      }))
      .filter((g) => g.invoices.length > 0 || g.cases.length > 0)
      .sort((a, b) => b.totalAbsDelta - a.totalAbsDelta);
  }, [invoices, cases]);

  function caseRow(c: RecoveryCase, currency: string, label?: string) {
    const kind = deltaKind(c.delta_amount);
    const mismatch = c.evidence.currency_mismatch === true;
    return (
      <tr key={c.id}>
        <td>{label ?? nameFor(c.customer_id)}</td>
        <td className={mismatch ? "" : kind.className}>
          {mismatch ? "—" : formatCurrency(c.delta_amount, currency)}
        </td>
        <td>
          {mismatch ? (
            <span className="badge mismatch" title="Term and invoice are in different currencies — amounts were not compared">
              ⚠ Currency mismatch
            </span>
          ) : (
            <span className={`badge ${kind.className === "positive" ? "resolved" : "dismissed"}`}>
              {kind.label}
            </span>
          )}
          {c.match_source === "manual" && (
            <span className="source-location" style={{ display: "block" }}>
              manual match
            </span>
          )}
        </td>
        <td>{mismatch ? "—" : formatCurrency(c.expected_amount, currency)}</td>
        <td>{formatCurrency(c.billed_amount, currency)}</td>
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
  }

  return (
    <div className="page">
      <h2>Finance review queue</h2>
      <p className="subtitle">
        Gate 2 of 2 — a business judgment call: "is this worth pursuing?" Every case here already passed
        the Verification Queue's data-quality gate. Ranked by dollar impact and confidence, and traceable to
        a contract clause and an invoice line item — no black-box numbers.
      </p>

      <div className="row filters">
        <button className={viewMode === "grouped" ? "active" : ""} onClick={() => setViewMode("grouped")}>
          By customer
        </button>
        <button className={viewMode === "ranked" ? "active" : ""} onClick={() => setViewMode("ranked")}>
          Ranked list
        </button>
      </div>

      {viewMode === "ranked" && (
        <div className="row filters">
          {STATUS_FILTERS.map((s) => (
            <button key={s} className={statusFilter === s ? "active" : ""} onClick={() => setStatusFilter(s)}>
              {s}
            </button>
          ))}
        </div>
      )}

      <p className="total-line">
        Total in view:{" "}
        <strong>
          {Object.entries(totalsByCurrency)
            .map(([currency, total]) => formatCurrency(total, currency))
            .join(" + ") || formatCurrency(0, "USD")}
        </strong>{" "}
        across {cases.length} case(s)
      </p>

      {error && <p className="error">{error}</p>}

      {viewMode === "ranked" ? (
        <>
          <table className="cases-table">
            <thead>
              <tr>
                <th>Customer</th>
                <th>Delta</th>
                <th>Kind</th>
                <th>Expected</th>
                <th>Billed</th>
                <th>Confidence</th>
                <th>Status</th>
                <th></th>
              </tr>
            </thead>
            <tbody>{cases.map((c) => caseRow(c, currencyFor(c.customer_id)))}</tbody>
          </table>
          {cases.length === 0 && !error && <p className="empty">No cases in this view.</p>}
        </>
      ) : (
        <>
          {groups.length === 0 && !error && <p className="empty">No invoices or cases yet.</p>}
          {groups.map((group) => {
            const currency = currencyFor(group.customerId);
            const casesByInvoice = new Map<string, RecoveryCase[]>();
            for (const c of group.cases) {
              casesByInvoice.set(c.invoice_id, [...(casesByInvoice.get(c.invoice_id) ?? []), c]);
            }
            // Cases whose invoice isn't in the loaded list (shouldn't
            // happen, but never silently drop a case).
            const orphanCases = group.cases.filter(
              (c) => !group.invoices.some((inv) => inv.id === c.invoice_id)
            );
            return (
              <div key={group.customerId} className="customer-group">
                <div className="customer-group-header">
                  <h3>{nameFor(group.customerId)}</h3>
                  <span className="source-location">
                    {group.invoices.length} invoice(s) ·{" "}
                    {group.cases.length > 0
                      ? `${group.cases.length} case(s), ${formatCurrency(
                          group.cases.reduce((s, c) => s + c.delta_amount, 0),
                          currency
                        )} net delta`
                      : "no cases"}
                  </span>
                </div>
                <table className="cases-table">
                  <thead>
                    <tr>
                      <th>Invoice</th>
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
                    {group.invoices.map((inv, idx) => {
                      const invCases = casesByInvoice.get(inv.id) ?? [];
                      const label = `#${idx + 1} · ${inv.invoice_date}`;
                      if (invCases.length === 0) {
                        const billed = inv.line_items.reduce((s, li) => s + (li.amount ?? 0), 0);
                        return (
                          <tr key={inv.id}>
                            <td>{label}</td>
                            <td>—</td>
                            <td>
                              <span className="badge resolved">No discrepancy</span>
                            </td>
                            <td>—</td>
                            <td>{formatCurrency(billed, currency)}</td>
                            <td>—</td>
                            <td>—</td>
                            <td />
                          </tr>
                        );
                      }
                      return invCases.map((c) => caseRow(c, currency, label));
                    })}
                    {orphanCases.map((c) => caseRow(c, currency))}
                  </tbody>
                </table>
              </div>
            );
          })}
          {groups.length > 0 && (
            <p className="source-location group-footnote">
              "No discrepancy" means no case was opened for that invoice: either it matches the contract
              within a cent, or none of its lines matched a contract term at all — check the Unmatched lines
              tab to tell which.
            </p>
          )}
        </>
      )}
    </div>
  );
}
