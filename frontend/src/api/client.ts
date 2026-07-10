import type {
  AuditEntry,
  Contract,
  ContractTerm,
  Customer,
  DashboardData,
  DismissReason,
  Invoice,
  ManualMatchResult,
  ReconciliationRun,
  RecoveryCase,
  UnmatchedLine,
  XeroContact,
} from "./types";

const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";
const TOKEN_KEY = "ledgerdrift_token";

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers = new Headers(options.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${API_URL}${path}`, { ...options, headers });
  if (!response.ok) {
    const detail = await response.text();
    // A 401 from anywhere other than login/signup means the stored session
    // token is invalid or expired (e.g. the server's JWT secret rotated) —
    // bounce to login instead of leaving the user staring at a raw error.
    if (response.status === 401 && !path.startsWith("/auth/")) {
      clearToken();
      window.location.assign("/login");
    }
    throw new Error(`${response.status} ${response.statusText}: ${detail}`);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export async function signup(orgName: string, email: string, password: string): Promise<string> {
  const res = await request<{ access_token: string }>("/auth/signup", {
    method: "POST",
    body: JSON.stringify({ org_name: orgName, email, password }),
  });
  return res.access_token;
}

export async function login(email: string, password: string): Promise<string> {
  const form = new URLSearchParams();
  form.set("username", email);
  form.set("password", password);
  const res = await request<{ access_token: string }>("/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: form.toString(),
  });
  return res.access_token;
}

export const listCustomers = () => request<Customer[]>("/customers");

export const createCustomer = (name: string, currency = "USD") =>
  request<Customer>("/customers", { method: "POST", body: JSON.stringify({ name, currency }) });

export const listContracts = () => request<Contract[]>("/contracts");

export async function uploadContract(customerId: string, file: File): Promise<Contract> {
  const formData = new FormData();
  formData.append("file", file);
  return request<Contract>(`/contracts/upload?customer_id=${customerId}`, {
    method: "POST",
    body: formData,
  });
}

export const listContractTerms = (contractId: string) =>
  request<ContractTerm[]>(`/contracts/${contractId}/terms`);

export const listPendingReviewTerms = () =>
  request<ContractTerm[]>("/contracts/terms/pending-review");

export const getContractTerm = (termId: string) => request<ContractTerm>(`/contracts/terms/${termId}`);

// Not routed through request<T>() — that assumes a JSON body, but this
// returns the raw contract file (PDF or text) for viewing in a new tab.
export async function fetchContractFile(contractId: string): Promise<Blob> {
  const token = getToken();
  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(`${API_URL}/contracts/${contractId}/file`, { headers });
  if (!response.ok) {
    throw new Error(`${response.status} ${response.statusText}: ${await response.text()}`);
  }
  return response.blob();
}

export const reviewContractTerm = (termId: string, action: "approve" | "reject", correctedValue?: number) =>
  request<ContractTerm>(`/contracts/terms/${termId}/review`, {
    method: "POST",
    body: JSON.stringify({ action, corrected_value: correctedValue ?? null }),
  });

export const listInvoices = () => request<Invoice[]>("/invoices");

export const getInvoice = (invoiceId: string) => request<Invoice>(`/invoices/${invoiceId}`);

// Same reasoning as fetchContractFile: binary response, not routed through
// request<T>()'s JSON assumption. Only meaningful for CSV-uploaded invoices
// (source_file set) — Xero-synced ones 404 here, their original data is
// raw_payload instead, shown client-side with no API call.
export async function fetchInvoiceFile(invoiceId: string): Promise<Blob> {
  const token = getToken();
  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(`${API_URL}/invoices/${invoiceId}/file`, { headers });
  if (!response.ok) {
    throw new Error(`${response.status} ${response.statusText}: ${await response.text()}`);
  }
  return response.blob();
}

export async function uploadInvoicesCsv(customerId: string, file: File): Promise<Invoice[]> {
  const formData = new FormData();
  formData.append("file", file);
  return request<Invoice[]>(`/invoices/upload?customer_id=${customerId}`, {
    method: "POST",
    body: formData,
  });
}

export const syncXeroInvoices = (customerId: string) =>
  request<Invoice[]>(`/invoices/sync/xero?customer_id=${customerId}`, { method: "POST" });

export const listXeroContacts = () => request<XeroContact[]>("/invoices/xero/contacts");

export const triggerReconciliation = (customerId: string) =>
  request<{ task_id: string; status: string }>("/reconciliation/run", {
    method: "POST",
    body: JSON.stringify({ customer_id: customerId }),
  });

export const listReconciliationRuns = (customerId: string) =>
  request<ReconciliationRun[]>(`/reconciliation/runs?customer_id=${customerId}`);

export const getDashboard = (customerId?: string) =>
  request<DashboardData>(`/dashboard${customerId ? `?customer_id=${customerId}` : ""}`);

export const listUnmatchedLines = (customerId: string) =>
  request<UnmatchedLine[]>(`/reconciliation/unmatched-lines?customer_id=${customerId}`);

export const listApprovedTerms = (customerId: string) =>
  request<ContractTerm[]>(`/contracts/terms/approved?customer_id=${customerId}`);

export const createManualMatch = (invoiceId: string, lineIndex: number, contractTermId: string) =>
  request<ManualMatchResult>("/reconciliation/manual-match", {
    method: "POST",
    body: JSON.stringify({
      invoice_id: invoiceId,
      line_index: lineIndex,
      contract_term_id: contractTermId,
    }),
  });

export const listCases = (status?: string) =>
  request<RecoveryCase[]>(`/cases${status ? `?status_filter=${status}` : ""}`);

export const getCase = (caseId: string) => request<RecoveryCase>(`/cases/${caseId}`);

export const getCaseActivity = (caseId: string) =>
  request<AuditEntry[]>(`/cases/${caseId}/activity`);

export const actOnCase = (
  caseId: string,
  action: "confirm" | "adjust" | "dismiss",
  opts: { adjustedAmount?: number; dismissReason?: DismissReason } = {}
) =>
  request<RecoveryCase>(`/cases/${caseId}/action`, {
    method: "POST",
    body: JSON.stringify({
      action,
      adjusted_amount: opts.adjustedAmount ?? null,
      dismiss_reason: opts.dismissReason ?? null,
    }),
  });
