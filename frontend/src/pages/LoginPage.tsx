import { FormEvent, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";

const FLOW_STEPS = [
  { label: "Contract", detail: "PDF / text" },
  { label: "LLM Extraction", detail: "structured + verified" },
  { label: "Reconciliation", detail: "diff vs. invoices" },
  { label: "Recovery Case", detail: "$ + evidence" },
];

const HERO_FEATURES = [
  { title: "Evidence-backed", desc: "Every dollar traces to a clause and an invoice line." },
  { title: "Confidence-gated", desc: "Low-confidence extractions wait for human approval." },
  { title: "Continuous", desc: "Reconciliation reruns automatically, never duplicates." },
];

const HOW_IT_WORKS = [
  {
    n: "01",
    title: "Upload contracts & invoices",
    desc: "PDF/text contracts and ERP invoice CSVs, ingested in minutes. No live connector required to see your first result.",
  },
  {
    n: "02",
    title: "Structured LLM extraction",
    desc: "Every price, escalator, discount, and entitlement clause is extracted with a confidence score and the exact source citation — never free-text guessing.",
  },
  {
    n: "03",
    title: "Confidence-gated verification",
    desc: "High-confidence terms auto-approve. Everything else waits in a human review queue before it can ever affect a dollar figure.",
  },
  {
    n: "04",
    title: "Diff & recover",
    desc: "The reconciliation engine matches entitlements to invoice line items and opens a ranked, evidence-backed recovery case for every discrepancy found.",
  },
];

const STATS = [
  { value: "1–3%", label: "of ARR typically recovered from un-applied escalators & missed adjustments" },
  { value: "100%", label: "of dollar figures traceable to a source clause and invoice line — no black boxes" },
  { value: "0", label: "duplicate cases — reconciliation reruns are idempotent by design" },
];

const DETAILED_FEATURES = [
  { title: "Evidence-backed", desc: "Every recovery case shows the source clause, contract reference, and invoice line item — Finance verifies in one click." },
  { title: "Confidence-gated", desc: "Model-reported confidence plus rules-based sanity checks decide auto-approve vs. human review. No exceptions." },
  { title: "Continuous, not a one-time audit", desc: "Scheduled reconciliation sweeps catch drift as new invoices land, not just at onboarding." },
  { title: "No black-box numbers", desc: "Every dollar figure surfaced to a user is traceable to source data. If it can't be traced, it isn't shown." },
  { title: "Idempotent by design", desc: "Re-running reconciliation is always safe — the same term/invoice pair can never open a duplicate case." },
  { title: "Built for Finance, not a chatbot", desc: "A dollar-ranked review queue for CFOs and Controllers — never a chat-with-your-contracts feature." },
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
                  <div className="flow-step">
                    <span className="flow-dot" />
                    <div className="flow-label">{step.label}</div>
                    <div className="flow-detail">{step.detail}</div>
                  </div>
                  {i < FLOW_STEPS.length - 1 && (
                    <div className="flow-connector">
                      <span className="flow-pulse" style={{ animationDelay: `${i * 0.5}s` }} />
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
