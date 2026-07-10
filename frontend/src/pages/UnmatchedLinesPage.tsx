import { useEffect, useState } from "react";
import {
  createManualMatch,
  listApprovedTerms,
  listCustomers,
  listUnmatchedLines,
} from "../api/client";
import { formatCurrency } from "../api/types";
import type { ContractTerm, Customer, UnmatchedLine } from "../api/types";

/** Surfaces the automatic matcher's silent false negatives: invoice lines
 * that matched zero contract terms, so no case could ever open for them —
 * previously invisible. A human can link a line to one of the customer's
 * approved terms; the link is stored as matcher training data and, if the
 * term reveals a discrepancy, opens a normal recovery case marked as a
 * manual match. */
export default function UnmatchedLinesPage() {
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [selectedCustomerId, setSelectedCustomerId] = useState("");
  const [lines, setLines] = useState<UnmatchedLine[]>([]);
  const [terms, setTerms] = useState<ContractTerm[]>([]);
  const [loaded, setLoaded] = useState(false);
  // Selected term per line, keyed by "invoiceId:lineIndex".
  const [selectedTermByLine, setSelectedTermByLine] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [submittingKey, setSubmittingKey] = useState<string | null>(null);

  useEffect(() => {
    listCustomers()
      .then(setCustomers)
      .catch((err) => setError(String(err)));
  }, []);

  async function refresh(customerId: string) {
    setError(null);
    setLoaded(false);
    try {
      const [unmatched, approvedTerms] = await Promise.all([
        listUnmatchedLines(customerId),
        listApprovedTerms(customerId),
      ]);
      setLines(unmatched);
      setTerms(approvedTerms);
      setLoaded(true);
    } catch (err) {
      setError(String(err));
    }
  }

  useEffect(() => {
    setLines([]);
    setTerms([]);
    setLoaded(false);
    setSelectedTermByLine({});
    setActionMessage(null);
    setActionError(null);
    if (selectedCustomerId) refresh(selectedCustomerId);
  }, [selectedCustomerId]);

  const currency = customers.find((c) => c.id === selectedCustomerId)?.currency;

  function termLabel(term: ContractTerm): string {
    const clause = term.source_clause_text.length > 60
      ? `${term.source_clause_text.slice(0, 60)}...`
      : term.source_clause_text;
    return `${term.term_type}: ${term.value} ${term.unit} — ${term.product_name ?? clause}`;
  }

  async function handleLink(line: UnmatchedLine) {
    const key = `${line.invoice_id}:${line.line_index}`;
    const termId = selectedTermByLine[key];
    if (!termId) return;
    setSubmittingKey(key);
    setActionMessage(null);
    setActionError(null);
    try {
      const result = await createManualMatch(line.invoice_id, line.line_index, termId);
      setActionMessage(
        result.case_created
          ? `${result.message} Expected ${formatCurrency(result.expected_amount, currency)}, billed ${formatCurrency(result.billed_amount, currency)}, delta ${formatCurrency(result.delta_amount, currency)}.`
          : result.message
      );
      await refresh(selectedCustomerId);
    } catch (err) {
      setActionError(String(err));
    } finally {
      setSubmittingKey(null);
    }
  }

  return (
    <div className="page">
      <h2>Unmatched invoice lines</h2>
      <p className="subtitle">
        Invoice lines the automatic matcher could not link to any approved contract term — no recovery case
        can open for these, so a real leak here would otherwise stay invisible. If a line does belong to a
        contract term, link it manually: the link opens a case the same way an automatic match would (marked
        as a manual match), and every link is kept as training data for improving the matcher.
      </p>

      <div className="row">
        <select value={selectedCustomerId} onChange={(e) => setSelectedCustomerId(e.target.value)}>
          <option value="">Select a customer</option>
          {customers.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name} ({c.currency})
            </option>
          ))}
        </select>
      </div>

      {error && <p className="error">{error}</p>}
      {actionMessage && <p className="status">✓ {actionMessage}</p>}
      {actionError && <p className="error">{actionError}</p>}

      {!selectedCustomerId && <p className="empty">Select a customer to see its unmatched invoice lines.</p>}

      {selectedCustomerId && loaded && lines.length === 0 && !error && (
        <p className="empty">
          No unmatched lines — every invoice line for this customer matches at least one approved contract
          term (or has already been manually linked).
        </p>
      )}

      {selectedCustomerId && loaded && lines.length > 0 && (
        <>
          {terms.length === 0 && (
            <p className="error">
              This customer has no approved contract terms to link against — approve terms in the
              Verification queue first.
            </p>
          )}
          <table className="cases-table">
            <thead>
              <tr>
                <th>Invoice date</th>
                <th>Description</th>
                <th>Qty</th>
                <th>Unit price</th>
                <th>Amount</th>
                <th>Source</th>
                <th>Link to contract term</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {lines.map((line) => {
                const key = `${line.invoice_id}:${line.line_index}`;
                return (
                  <tr key={key}>
                    <td>{line.invoice_date}</td>
                    <td>{line.description || <em>(no description)</em>}</td>
                    <td>{line.quantity}</td>
                    <td>{formatCurrency(line.unit_price, currency)}</td>
                    <td>{formatCurrency(line.amount, currency)}</td>
                    <td>{line.source_system}</td>
                    <td>
                      <select
                        value={selectedTermByLine[key] ?? ""}
                        onChange={(e) =>
                          setSelectedTermByLine((prev) => ({ ...prev, [key]: e.target.value }))
                        }
                        disabled={terms.length === 0}
                      >
                        <option value="">Select a term</option>
                        {terms.map((term) => (
                          <option key={term.id} value={term.id}>
                            {termLabel(term)}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <button
                        className="primary"
                        onClick={() => handleLink(line)}
                        disabled={!selectedTermByLine[key] || submittingKey === key}
                      >
                        {submittingKey === key ? "Working..." : "Link"}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
