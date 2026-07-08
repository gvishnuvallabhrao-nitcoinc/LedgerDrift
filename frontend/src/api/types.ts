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
    ? { label: "Recoverable", className: "positive" }
    : { label: "Over-billed", className: "negative" };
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
  dismiss_reason: DismissReason | null;
  evidence: {
    clause_text: string;
    source_location: string;
    invoice_line_refs: Array<{ description: string; amount: number }>;
    matched_term_ids: string[];
  };
  created_at: string;
}
