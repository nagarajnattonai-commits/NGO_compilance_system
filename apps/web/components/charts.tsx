"use client";

// Lightweight SVG charts for dashboards. Colours come from the existing theme (see charts.css);
// every chart also renders its numbers as a visually hidden table for screen readers.
import { useId } from "react";
import "./charts.css";

export type Tone = "green" | "blue" | "amber" | "red" | "slate" | "lime" | "teal";
export type Segment = { label: string; value: number; tone: Tone };
export type SeriesPoint = { label: string; value: number };

const STATUS_TONES: Record<string, Tone> = {
  COMPLETED: "green", DONE: "green", FILED: "green", APPROVED: "green", ACTIVE: "green",
  IN_PROGRESS: "blue", UNDER_REVIEW: "amber", READY_TO_FILE: "lime", WAITING_FOR_DOCUMENTS: "amber",
  OVERDUE: "red", REJECTED: "red", BLOCKED: "red", CANCELLED: "slate", NOT_APPLICABLE: "slate",
  NOT_STARTED: "slate", PLANNED: "teal", TODO: "slate", PENDING: "amber",
};
const FALLBACK: Tone[] = ["green", "blue", "amber", "teal", "red", "lime", "slate"];

export function toneFor(status: string, index: number): Tone {
  return STATUS_TONES[status] ?? FALLBACK[index % FALLBACK.length];
}

function DataTable({ caption, rows }: { caption: string; rows: Array<[string, string | number]> }) {
  return <table className="sr-only"><caption>{caption}</caption><tbody>{rows.map(([label, value]) => <tr key={label}><th scope="row">{label}</th><td>{value}</td></tr>)}</tbody></table>;
}

export function DonutChart({ title, segments, totalLabel }: { title: string; segments: Segment[]; totalLabel: string }) {
  const total = segments.reduce((sum, segment) => sum + segment.value, 0);
  const radius = 42, circumference = 2 * Math.PI * radius;
  let offset = 0;
  return <figure className="chart chart-donut">
    <div className="chart-donut-graphic" aria-hidden="true">
      <svg viewBox="0 0 110 110" role="presentation">
        <circle cx="55" cy="55" r={radius} className="chart-donut-track" />
        {total > 0 && segments.filter((segment) => segment.value > 0).map((segment) => {
          const length = (segment.value / total) * circumference;
          const dash = `${Math.max(length - 1.5, 0.5)} ${circumference}`;
          const element = <circle key={segment.label} cx="55" cy="55" r={radius} className={`chart-donut-segment tone-${segment.tone}`}
            strokeDasharray={dash} strokeDashoffset={-offset} transform="rotate(-90 55 55)"><title>{`${segment.label}: ${segment.value}`}</title></circle>;
          offset += length;
          return element;
        })}
      </svg>
      <div className="chart-donut-center"><strong>{total}</strong><span>{totalLabel}</span></div>
    </div>
    <ul className="chart-legend">
      {segments.map((segment) => <li key={segment.label}>
        <i className={`tone-${segment.tone}`} />
        <span>{segment.label}</span>
        <strong>{segment.value}</strong>
        <small>{total ? Math.round((segment.value / total) * 100) : 0}%</small>
      </li>)}
    </ul>
    <DataTable caption={title} rows={segments.map((segment) => [segment.label, segment.value])} />
  </figure>;
}

export function ColumnChart({ title, points, tone = "green" }: { title: string; points: SeriesPoint[]; tone?: Tone }) {
  const max = Math.max(1, ...points.map((point) => point.value));
  const ticks = niceTicks(max);
  const top = ticks[ticks.length - 1];
  return <figure className="chart chart-columns">
    <div className="chart-plot" aria-hidden="true">
      <div className="chart-axis">{[...ticks].reverse().map((tick) => <span key={tick}>{tick}</span>)}</div>
      <div className="chart-columns-area">
        {ticks.map((tick) => <i key={tick} className="chart-gridline" style={{ bottom: `calc(18px + (100% - 18px) * ${tick / top})` }} />)}
        {points.map((point) => <div className="chart-column" key={point.label} title={`${point.label}: ${point.value}`}>
          <div className="chart-column-bar-wrap"><div className={`chart-column-bar tone-${tone}`} style={{ height: `${(point.value / top) * 100}%` }}>
            {point.value > 0 && <span>{point.value}</span>}
          </div></div>
          <small>{point.label}</small>
        </div>)}
      </div>
    </div>
    <DataTable caption={title} rows={points.map((point) => [point.label, point.value])} />
  </figure>;
}

export function TrendChart({ title, points, tone = "green", suffix = "" }: { title: string; points: SeriesPoint[]; tone?: Tone; suffix?: string }) {
  const gradient = useId().replace(/:/g, "");
  const width = 320, height = 120, pad = 6;
  const max = Math.max(1, ...points.map((point) => point.value));
  const step = points.length > 1 ? (width - pad * 2) / (points.length - 1) : 0;
  const xy = points.map((point, index) => [pad + index * step, height - pad - (point.value / max) * (height - pad * 2)] as const);
  const line = xy.map(([x, y], index) => `${index ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const area = xy.length ? `${line} L${xy[xy.length - 1][0].toFixed(1)},${height - pad} L${xy[0][0].toFixed(1)},${height - pad} Z` : "";
  const last = points[points.length - 1];
  const first = points[0];
  const change = last && first ? last.value - first.value : 0;
  return <figure className="chart chart-trend">
    {last && <p className="chart-trend-headline"><strong>{last.value}{suffix}</strong>
      <span className={change > 0 ? "up" : change < 0 ? "down" : "flat"}>{change > 0 ? "▲" : change < 0 ? "▼" : "•"} {Math.abs(change)}{suffix}</span></p>}
    <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" className={`tone-${tone}`} aria-hidden="true">
      <defs><linearGradient id={gradient} x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor="currentColor" stopOpacity=".28" /><stop offset="1" stopColor="currentColor" stopOpacity="0" /></linearGradient></defs>
      {[0.25, 0.5, 0.75].map((share) => <line key={share} x1="0" x2={width} y1={height * share} y2={height * share} className="chart-trend-grid" />)}
      {area && <path d={area} fill={`url(#${gradient})`} />}
      {line && <path d={line} className="chart-trend-line" />}
      {xy.map(([x, y], index) => <circle key={points[index].label} cx={x} cy={y} r="3" className="chart-trend-dot"><title>{`${points[index].label}: ${points[index].value}${suffix}`}</title></circle>)}
    </svg>
    <div className="chart-trend-labels" aria-hidden="true">{points.map((point) => <small key={point.label}>{point.label}</small>)}</div>
    <DataTable caption={title} rows={points.map((point) => [point.label, `${point.value}${suffix}`])} />
  </figure>;
}

export function Sparkline({ values, tone = "green" }: { values: number[]; tone?: Tone }) {
  if (values.length < 2) return null;
  const max = Math.max(1, ...values), width = 80, height = 24;
  const step = width / (values.length - 1);
  const path = values.map((value, index) => `${index ? "L" : "M"}${(index * step).toFixed(1)},${(height - 2 - (value / max) * (height - 4)).toFixed(1)}`).join(" ");
  return <svg className={`sparkline tone-${tone}`} viewBox={`0 0 ${width} ${height}`} aria-hidden="true"><path d={path} /></svg>;
}

export function niceTicks(max: number): number[] {
  const rough = max / 4;
  const magnitude = 10 ** Math.floor(Math.log10(Math.max(rough, 1)));
  const step = [1, 2, 5, 10].map((factor) => factor * magnitude).find((candidate) => candidate >= rough) ?? magnitude * 10;
  const ticks = [0];
  while (ticks[ticks.length - 1] < max) ticks.push(ticks[ticks.length - 1] + step);
  return ticks;
}

export function monthLabel(month: string, locale?: string): string {
  const [year, value] = month.split("-").map(Number);
  if (!year || !value) return month;
  return new Intl.DateTimeFormat(locale, { month: "short" }).format(new Date(Date.UTC(year, value - 1, 15)));
}
