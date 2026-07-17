export type ContractStatus = "uploaded" | "extracting" | "extracted" | "failed";
export type TermType = "price" | "escalator" | "discount" | "entitlement";
export type ReviewStatus = "auto_approved" | "pending_review" | "approved" | "rejected";
export type CaseStatus = "open" | "in_review" | "resolved" | "dismissed";
export type DismissReason = "not_a_leak" | "immaterial_amount" | "customer_relationship" | "duplicate" | "other";

export const DISMISS_REASON_LABELS: Record<DismissReason, string> = {
  not_a_leak: "Not actually a leak",
  immaterial_amount: "Amount too small to pursue",
  customer_relationship: "Customer relationship sensitivity",
  duplicate: "Duplicate of another case",
  other: "Other",
};

/** delta = expected - billed (see reconciliation.py). Positive: the
 * customer was under-billed — recoverable leakage. Negative: the customer
 * was over-billed and is owed a credit. Both are worth surfacing; this is
 * intentional, not a sign bug. */
export function deltaKind(deltaAmount: number): { label: string; className: string } {
  return deltaAmount >= 0
    ? { label: "Recoverable", className: "recoverable" }
    : { label: "Over-billed", className: "overbilled" };
}

/** Formats an amount using the customer's actual currency (e.g. ₹1,00,000
 * for INR), not a hardcoded $ — a hardcoded $ on a non-USD case is
 * genuinely misleading, not just cosmetic (found live: an INR case would
 * have displayed as "$92,000", ~83x its real USD-equivalent value). Falls
 * back to a plain "<code> <amount>" if the browser doesn't recognize the
 * currency code. */
export function formatCurrency(amount: number, currencyCode: string | undefined): string {
  const code = (currencyCode || "USD").toUpperCase();
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: code }).format(amount);
  } catch {
    return `${code} ${amount.toLocaleString(undefined, { minimumFractionDigits: 2 })}`;
  }
}

export interface Customer {
  id: string;
  name: string;
  currency: string;
  created_at: string;
}

export interface Contract {
  id: string;
  customer_id: string;
  source_file: string;
  status: ContractStatus;
  created_at: string;
}

export interface ContractTerm {
  id: string;
  contract_id: string;
  term_type: TermType;
  value: number;
  unit: string;
  effective_date: string | null;
  no_expiration: boolean;
  confidence_score: number;
  source_clause_text: string;
  product_name: string | null;
  source_location: string;
  review_status: ReviewStatus;
  sanity_checks: Record<string, boolean>;
}

export interface Invoice {
  id: string;
  customer_id: string;
  source_system: string;
  invoice_date: string;
  line_items: Array<{ description: string; quantity: number; unit_price: number; amount: number }>;
  raw_payload: Record<string, unknown>;
  source_file: string | null;
  created_at: string;
}

export interface XeroContact {
  contact_id: string;
  name: string;
  invoice_count: number;
  total_amount: number;
  currency_code: string;
  matched_customer_id: string | null;
}

export type RunStatus = "running" | "completed" | "failed";

/** An invoice line item the automatic keyword matcher linked to zero
 * approved contract terms — a silent false negative until a human either
 * approves a term that matches it or manually links it to one. */
export interface UnmatchedLine {
  invoice_id: string;
  invoice_date: string;
  source_system: string;
  line_index: number;
  description: string;
  quantity: number;
  unit_price: number;
  amount: number;
}

export interface ManualMatchResult {
  manual_match_id: string;
  recovery_case_id: string | null;
  expected_amount: number;
  billed_amount: number;
  delta_amount: number;
  case_created: boolean;
  message: string;
}

export interface ReconciliationRun {
  id: string;
  customer_id: string;
  status: RunStatus;
  cases_created: number;
  error: string;
  created_at: string;
}

/** One per currency — amounts are never summed across currencies (an
 * "all customers" total blending INR and USD would be meaningless). */
export interface DashboardTotals {
  currency: string;
  identified_recoverable: number;
  identified_overbilled: number;
  identified_count: number;
  pending_total: number;
  pending_count: number;
  resolved_total: number;
  resolved_count: number;
  dismissed_total: number;
  dismissed_count: number;
}

export interface DashboardTrendPoint {
  month: string;
  currency: string;
  recoverable: number;
  overbilled: number;
  case_count: number;
}

export interface DashboardData {
  totals: DashboardTotals[];
  trend: DashboardTrendPoint[];
}

/** One append-only audit-trail entry — who did what, when, and the values
 * at the time (e.g. the AI's original delta vs. a human's adjusted one). */
export interface AuditEntry {
  id: string;
  action: string;
  entity_type: string;
  actor_email: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface RecoveryCase {
  id: string;
  customer_id: string;
  contract_term_id: string;
  invoice_id: string;
  expected_amount: number;
  billed_amount: number;
  delta_amount: number;
  confidence_score: number;
  status: CaseStatus;
  /** "manual" when a human linked the invoice line to the term from the
   * Unmatched lines view, rather than the automatic keyword matcher. */
  match_source: "auto" | "manual";
  dismiss_reason: DismissReason | null;
  evidence: {
    clause_text: string;
    source_location: string;
    invoice_line_refs: Array<{ description: string; amount: number }>;
    matched_term_ids: string[];
    /** Item 4 currency guard: set when the matched term(s) are denominated
     * in a different currency than the invoice. Amounts on such a case are
     * zeroed — comparing them was refused, not computed. */
    currency_mismatch?: boolean;
    currency_mismatch_details?: { invoice_currency: string; term_currencies: string[] };
    calculation_breakdown?: Array<{
      term_id: string;
      label: string;
      term_type: "price" | "escalator" | "discount";
      amount: number | string;
      running_total: number;
    }>;
  };
  created_at: string;
}
