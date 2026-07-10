import { useEffect, useMemo, useState } from "react";
import { getDashboard, listCustomers } from "../api/client";
import { formatCurrency } from "../api/types";
import type { Customer, DashboardData, DashboardTrendPoint } from "../api/types";

// Diverging pair for the trend chart (recoverable above the baseline,
// over-billed below — a polarity encoding, not two arbitrary series
// colors). Validated with the dataviz palette checker against the white
// card surface: lightness band, chroma floor, CVD ΔE 74.6, contrast ≥ 3:1.
const RECOVERABLE_COLOR = "#2a78d6";
const OVERBILLED_COLOR = "#e34948";

/** Round up to a "clean" tick step: 1/2/5 × 10^n. */
function niceStep(rough: number): number {
  if (rough <= 0) return 1;
  const power = Math.pow(10, Math.floor(Math.log10(rough)));
  const unit = rough / power;
  if (unit <= 1) return power;
  if (unit <= 2) return 2 * power;
  if (unit <= 5) return 5 * power;
  return 10 * power;
}

function compactAmount(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1_000_000) return `${(value / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
  if (abs >= 1_000) return `${(value / 1_000).toFixed(1).replace(/\.0$/, "")}K`;
  return `${value}`;
}

function TrendChart({ points, currency }: { points: DashboardTrendPoint[]; currency: string }) {
  const [hovered, setHovered] = useState<number | null>(null);

  const geometry = useMemo(() => {
    const maxPos = Math.max(0, ...points.map((p) => p.recoverable));
    const maxNeg = Math.max(0, ...points.map((p) => Math.abs(p.overbilled)));
    const step = niceStep(Math.max(maxPos, maxNeg, 1) / 3);
    const topTicks = Math.max(1, Math.ceil(maxPos / step));
    const bottomTicks = Math.ceil(maxNeg / step);

    const plotTop = 12;
    const pxPerStep = 44;
    const baselineY = plotTop + topTicks * pxPerStep;
    const plotBottom = baselineY + bottomTicks * pxPerStep;
    const axisBand = 24; // x labels live inside the SVG height, never clipped
    const leftPad = 64;
    const band = 64;
    const barWidth = 24;
    const width = leftPad + points.length * band + 16;
    const height = plotBottom + axisBand;
    const scale = pxPerStep / step;

    const ticks: number[] = [];
    for (let t = -bottomTicks; t <= topTicks; t += 1) ticks.push(t * step);

    return { step, baselineY, plotBottom, plotTop, leftPad, band, barWidth, width, height, scale, ticks };
  }, [points]);

  const { baselineY, leftPad, band, barWidth, width, height, scale, ticks } = geometry;
  // 4px rounded data-end, square at the baseline: a path with rounded
  // corners only on the end away from zero.
  const barPath = (x: number, value: number): string => {
    const h = Math.abs(value) * scale;
    if (h <= 0) return "";
    const r = Math.min(4, h);
    // 2px surface gap against the baseline so the two polarities never touch.
    if (value > 0) {
      const y0 = baselineY - 1;
      return `M ${x} ${y0} L ${x} ${y0 - h + r} Q ${x} ${y0 - h} ${x + r} ${y0 - h} L ${x + barWidth - r} ${y0 - h} Q ${x + barWidth} ${y0 - h} ${x + barWidth} ${y0 - h + r} L ${x + barWidth} ${y0} Z`;
    }
    const y0 = baselineY + 1;
    return `M ${x} ${y0} L ${x} ${y0 + h - r} Q ${x} ${y0 + h} ${x + r} ${y0 + h} L ${x + barWidth - r} ${y0 + h} Q ${x + barWidth} ${y0 + h} ${x + barWidth} ${y0 + h - r} L ${x + barWidth} ${y0} Z`;
  };

  const hoveredPoint = hovered !== null ? points[hovered] : null;

  return (
    <div className="chart-scroll">
      <svg width={width} height={height} role="img" aria-label={`Monthly leakage trend (${currency})`}>
        {ticks.map((t) => {
          const y = baselineY - t * scale;
          return (
            <g key={t}>
              <line
                x1={leftPad}
                x2={width - 8}
                y1={y}
                y2={y}
                stroke={t === 0 ? "#c6cad2" : "#eceef2"}
                strokeWidth={1}
              />
              <text x={leftPad - 8} y={y + 4} textAnchor="end" className="chart-tick">
                {compactAmount(t)}
              </text>
            </g>
          );
        })}
        {points.map((p, i) => {
          const x = leftPad + i * band + (band - barWidth) / 2;
          return (
            <g key={p.month}>
              {p.recoverable > 0 && <path d={barPath(x, p.recoverable)} fill={RECOVERABLE_COLOR} />}
              {p.overbilled < 0 && <path d={barPath(x, p.overbilled)} fill={OVERBILLED_COLOR} />}
              <text x={x + barWidth / 2} y={height - 8} textAnchor="middle" className="chart-tick">
                {p.month}
              </text>
              {/* Full-band transparent hover target — never pinpoint. */}
              <rect
                x={leftPad + i * band}
                y={0}
                width={band}
                height={height}
                fill="transparent"
                onMouseEnter={() => setHovered(i)}
                onMouseLeave={() => setHovered(null)}
              />
            </g>
          );
        })}
      </svg>
      {hoveredPoint && (
        <div
          className="chart-tooltip"
          style={{ left: leftPad + (hovered as number) * band + band / 2 }}
        >
          <strong>{hoveredPoint.month}</strong>
          <span>Recoverable: {formatCurrency(hoveredPoint.recoverable, currency)}</span>
          <span>Over-billed: {formatCurrency(hoveredPoint.overbilled, currency)}</span>
          <span>{hoveredPoint.case_count} case(s)</span>
        </div>
      )}
    </div>
  );
}

export default function DashboardPage() {
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [selectedCustomerId, setSelectedCustomerId] = useState("");
  const [data, setData] = useState<DashboardData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listCustomers()
      .then(setCustomers)
      .catch((err) => setError(String(err)));
  }, []);

  useEffect(() => {
    setError(null);
    getDashboard(selectedCustomerId || undefined)
      .then(setData)
      .catch((err) => setError(String(err)));
  }, [selectedCustomerId]);

  return (
    <div className="page">
      <h2>Dashboard</h2>
      <p className="subtitle">
        The ROI view: leakage identified, recovered, dismissed, and still pending — every number here is an
        aggregate over evidence-backed recovery cases, traceable case by case in the Finance Review Queue.
        Amounts are never summed across currencies.
      </p>

      <div className="row">
        <select value={selectedCustomerId} onChange={(e) => setSelectedCustomerId(e.target.value)}>
          <option value="">All customers</option>
          {customers.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name} ({c.currency})
            </option>
          ))}
        </select>
      </div>

      {error && <p className="error">{error}</p>}

      {data && data.totals.length === 0 && !error && (
        <p className="empty">No recovery cases yet — upload contracts and invoices, then run reconciliation.</p>
      )}

      {data?.totals.map((bucket) => {
        const trendPoints = data.trend.filter((p) => p.currency === bucket.currency);
        return (
          <section key={bucket.currency} className="dashboard-section">
            {data.totals.length > 1 && <h3>{bucket.currency}</h3>}

            <div className="kpi-tiles">
              <div className="kpi-tile">
                <span className="kpi-label">Leakage identified</span>
                <span className="kpi-value">
                  {formatCurrency(bucket.identified_recoverable, bucket.currency)}
                </span>
                <span className="kpi-note">
                  {bucket.identified_count} active case(s) · under-billed, recoverable
                </span>
              </div>
              <div className="kpi-tile">
                <span className="kpi-label">Over-billed (credit owed)</span>
                <span className="kpi-value">
                  {formatCurrency(bucket.identified_overbilled, bucket.currency)}
                </span>
                <span className="kpi-note">caught before the customer disputes it</span>
              </div>
              <div className="kpi-tile">
                <span className="kpi-label">Recovered</span>
                <span className="kpi-value">{formatCurrency(bucket.resolved_total, bucket.currency)}</span>
                <span className="kpi-note">{bucket.resolved_count} confirmed case(s)</span>
              </div>
              <div className="kpi-tile">
                <span className="kpi-label">Pending review</span>
                <span className="kpi-value">{formatCurrency(bucket.pending_total, bucket.currency)}</span>
                <span className="kpi-note">{bucket.pending_count} open / in-review case(s)</span>
              </div>
              <div className="kpi-tile">
                <span className="kpi-label">Dismissed</span>
                <span className="kpi-value">{formatCurrency(bucket.dismissed_total, bucket.currency)}</span>
                <span className="kpi-note">{bucket.dismissed_count} judged not worth pursuing</span>
              </div>
            </div>

            {trendPoints.length > 0 && (
              <div className="card chart-card">
                <div className="chart-header">
                  <h4>Flagged per month</h4>
                  <div className="chart-legend">
                    <span>
                      <i className="legend-swatch" style={{ background: RECOVERABLE_COLOR }} /> Recoverable
                    </span>
                    <span>
                      <i className="legend-swatch" style={{ background: OVERBILLED_COLOR }} /> Over-billed
                    </span>
                  </div>
                </div>
                <TrendChart points={trendPoints} currency={bucket.currency} />
                <table className="cases-table chart-table">
                  <thead>
                    <tr>
                      <th>Month</th>
                      <th>Recoverable</th>
                      <th>Over-billed</th>
                      <th>Cases</th>
                    </tr>
                  </thead>
                  <tbody>
                    {trendPoints.map((p) => (
                      <tr key={p.month}>
                        <td>{p.month}</td>
                        <td>{formatCurrency(p.recoverable, bucket.currency)}</td>
                        <td>{formatCurrency(p.overbilled, bucket.currency)}</td>
                        <td>{p.case_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        );
      })}
    </div>
  );
}
