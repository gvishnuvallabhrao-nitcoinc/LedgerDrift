import { FormEvent, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";

// The two review gates are the product's core architecture (they serve
// different people and are never merged) — the flow must show BOTH, not
// imply extraction feeds reconciliation directly.
const FLOW_STEPS = [
  { label: "Contract", detail: "PDF / text / Xero" },
  { label: "LLM Extraction", detail: "structured output" },
  { label: "Verify", detail: "Gate 1 · contract ops", gate: true },
  { label: "Reconcile", detail: "diff vs. invoices" },
  { label: "Recovery Case", detail: "$ + evidence" },
  { label: "Finance Review", detail: "Gate 2 · confirm / dismiss", gate: true },
];

const HERO_FEATURES = [
  { title: "Evidence-backed", desc: "Every dollar traces to a clause, an invoice line, and the exact calculation." },
  { title: "Two human gates", desc: "A data-quality gate after extraction, a business gate before any claim — never merged." },
  { title: "Continuous", desc: "Reconciliation re-runs on every approval and on a daily sweep — idempotent, never duplicated." },
];

const HOW_IT_WORKS = [
  {
    n: "01",
    title: "Upload or sync",
    desc: "PDF/text contracts and invoice CSVs, or pull invoices straight from Xero. No manual data entry — ingested in minutes.",
  },
  {
    n: "02",
    title: "Structured LLM extraction",
    desc: "Every price, escalator, discount, and entitlement clause is extracted as structured output with a confidence score and the exact source citation — never free-text guessing.",
  },
  {
    n: "03",
    title: "Gate 1 — verification",
    desc: "Model confidence plus rules-based sanity checks route each term: high confidence auto-approves, everything else waits for contract ops in the Verification queue before it can affect a dollar figure.",
  },
  {
    n: "04",
    title: "Reconcile & flag",
    desc: "The diff engine matches approved terms to invoice line items and opens an evidence-backed case per discrepancy. Lines that match nothing are surfaced, not silently dropped; cross-currency comparisons are refused, not guessed.",
  },
  {
    n: "05",
    title: "Gate 2 — Finance decides",
    desc: "Finance confirms, adjusts, or dismisses each dollar-ranked case — dismissing requires a reason code, and every decision lands in an append-only audit trail.",
  },
];

const STATS = [
  { value: "1–3%", label: "of ARR typically recovered from un-applied escalators & missed adjustments" },
  { value: "100%", label: "of dollar figures traceable to a source clause and invoice line — no black boxes" },
  { value: "0", label: "duplicate cases — reconciliation reruns are idempotent by design" },
];

const DETAILED_FEATURES = [
  {
    title: "Evidence-backed, down to the arithmetic",
    desc: "Every case shows the source clause, the original contract file, the invoice line, and a step-by-step calculation breakdown. If a number can't be traced, it isn't shown.",
  },
  {
    title: "Two separate review gates",
    desc: "Contract ops answers \"is this extraction correct?\" before a term enters reconciliation; Finance answers \"is this worth pursuing?\" before anything reaches a customer. Different people, different questions — never one queue.",
  },
  {
    title: "Append-only audit trail",
    desc: "Who approved a term, at what confidence; who adjusted a case, and what the AI's original figure was; who dismissed, and why. Every decision is logged and none can be edited away.",
  },
  {
    title: "Nothing slips silently",
    desc: "Invoice lines the matcher can't link are surfaced for manual matching instead of vanishing, and a term in one currency is never compared against an invoice in another — flagged for review, not guessed.",
  },
  {
    title: "Continuous, not a one-time audit",
    desc: "Reconciliation re-runs on every term approval and a daily scheduled sweep. Re-runs are idempotent — the same term/invoice pair can never open a duplicate case.",
  },
  {
    title: "Built for Finance, not a chatbot",
    desc: "A dollar-ranked review queue and an ROI dashboard for CFOs and Controllers — never a chat-with-your-contracts feature.",
  },
];

export default function LoginPage() {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [orgName, setOrgName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const { login, signup } = useAuth();
  const navigate = useNavigate();
  const formRef = useRef<HTMLFormElement>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      if (mode === "login") {
        await login(email, password);
      } else {
        await signup(orgName, email, password);
      }
      navigate("/cases");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setSubmitting(false);
    }
  }

  // import.meta.env.DEV is false in a production build (Vite strips it at
  // build time), so this never ships — it's purely a local time-saver for
  // not retyping the seeded demo login on every reload during development.
  async function handleDevLogin() {
    setError(null);
    setSubmitting(true);
    try {
      await login("demo@acme.com", "password123");
      navigate("/cases");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setSubmitting(false);
    }
  }

  function scrollToForm() {
    formRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  return (
    <div className="landing-page">
      <div className="auth-shell">
        <div className="hero-panel">
          <div className="aurora" aria-hidden="true">
            <span className="blob blob-a" />
            <span className="blob blob-b" />
            <span className="blob blob-c" />
            <span className="grid-overlay" />
          </div>

          <div className="hero-content">
            <div className="hero-logo fade-in-up" style={{ animationDelay: "0ms" }}>
              <span className="logo-mark">LD</span>
              LedgerDrift
            </div>

            <h1 className="hero-title fade-in-up" style={{ animationDelay: "80ms" }}>
              Stop leaving revenue
              <br />
              on the table.
            </h1>

            <p className="hero-desc fade-in-up" style={{ animationDelay: "160ms" }}>
              LedgerDrift continuously reconciles what customers <em>agreed to pay</em> against what
              they were <em>actually billed</em> — surfacing every discrepancy as a dollar-quantified,
              evidence-backed recovery case.
            </p>

            <div className="flow-diagram fade-in-up" style={{ animationDelay: "260ms" }}>
              {FLOW_STEPS.map((step, i) => (
                <div className="flow-step-wrap" key={step.label}>
                  <div className={`flow-step${step.gate ? " gate" : ""}`}>
                    <span className="flow-dot" />
                    <div className="flow-label">{step.label}</div>
                    <div className="flow-detail">{step.detail}</div>
                  </div>
                  {i < FLOW_STEPS.length - 1 && (
                    <div className="flow-connector">
                      <span className="flow-pulse" style={{ animationDelay: `${i * 0.4}s` }} />
                    </div>
                  )}
                </div>
              ))}
            </div>

            <div className="hero-features fade-in-up" style={{ animationDelay: "340ms" }}>
              {HERO_FEATURES.map((f) => (
                <div className="feature-chip" key={f.title}>
                  <div className="feature-title">{f.title}</div>
                  <div className="feature-desc">{f.desc}</div>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="form-panel">
          <div className="form-panel-glow" aria-hidden="true" />
          <form className="auth-card fade-in-up" onSubmit={handleSubmit} ref={formRef}>
            <h2 className="form-title">{mode === "login" ? "Welcome back" : "Create your workspace"}</h2>
            <p className="form-subtitle">
              {mode === "login" ? "Log in to your recovery case queue." : "Start recovering leaked revenue."}
            </p>

            <div className="tabs">
              <button type="button" className={mode === "login" ? "active" : ""} onClick={() => setMode("login")}>
                Log in
              </button>
              <button type="button" className={mode === "signup" ? "active" : ""} onClick={() => setMode("signup")}>
                Sign up
              </button>
            </div>

            {mode === "signup" && (
              <label>
                Organization name
                <input value={orgName} onChange={(e) => setOrgName(e.target.value)} required />
              </label>
            )}
            <label>
              Email
              <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
            </label>
            <label>
              Password
              <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            </label>

            {error && <p className="error">{error}</p>}

            <button type="submit" className="primary submit-btn" disabled={submitting}>
              {submitting ? "Please wait..." : mode === "login" ? "Log in" : "Create account"}
            </button>

            {import.meta.env.DEV && (
              <button
                type="button"
                className="submit-btn"
                style={{ marginTop: 8 }}
                onClick={handleDevLogin}
                disabled={submitting}
              >
                Dev quick login (demo@acme.com)
              </button>
            )}
          </form>
        </div>
      </div>

      <section className="section how-section">
        <div className="section-inner">
          <div className="section-kicker">How it works</div>
          <h2 className="section-title">From contract to cash, continuously reconciled</h2>
          <div className="how-grid">
            {HOW_IT_WORKS.map((step) => (
              <div className="how-card" key={step.n}>
                <div className="how-number">{step.n}</div>
                <div className="how-title">{step.title}</div>
                <div className="how-desc">{step.desc}</div>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="section stats-section">
        <div className="section-inner stats-grid">
          {STATS.map((s) => (
            <div className="stat-tile" key={s.label}>
              <div className="stat-value">{s.value}</div>
              <div className="stat-label">{s.label}</div>
            </div>
          ))}
        </div>
      </section>

      <section className="section features-section">
        <div className="section-inner">
          <div className="section-kicker">Why LedgerDrift</div>
          <h2 className="section-title">Built so Finance can trust every number</h2>
          <div className="features-grid">
            {DETAILED_FEATURES.map((f) => (
              <div className="feature-card" key={f.title}>
                <div className="feature-card-title">{f.title}</div>
                <div className="feature-card-desc">{f.desc}</div>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="section cta-section">
        <div className="section-inner cta-inner">
          <h2 className="cta-title">Ready to see what you're leaking?</h2>
          <p className="cta-desc">
            Connect a contract and an invoice file, and get your first evidence-backed recovery case
            in minutes.
          </p>
          <button className="primary cta-button" onClick={scrollToForm}>
            Get started
          </button>
        </div>
      </section>

      <footer className="landing-footer">
        <div className="section-inner footer-inner">
          <div className="hero-logo">
            <span className="logo-mark">LD</span>
            LedgerDrift
          </div>
          <p>Contract-to-cash revenue leakage intelligence.</p>
        </div>
      </footer>
    </div>
  );
}
