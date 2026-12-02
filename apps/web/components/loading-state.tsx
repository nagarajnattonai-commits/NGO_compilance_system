// Skeleton placeholder shown while a screen loads. The label stays visible (and announced) so
// people and tests still get the same "Loading…" text; the shimmer only hints at the layout.
type Variant = "panel" | "cards" | "table" | "dashboard";

export default function LoadingState({ label, variant = "panel" }: { label: string; variant?: Variant }) {
  return (
    <div className={`loading-state loading-${variant}`} role="status" aria-busy="true">
      <p className="loading-label">{label}</p>
      <div className="loading-shapes" aria-hidden="true">
        {(variant === "cards" || variant === "dashboard") && <div className="skeleton-cards">{Array.from({ length: 4 }, (_, i) => <span key={i} className="skeleton skeleton-card" />)}</div>}
        {variant === "dashboard" && <div className="skeleton-charts"><span className="skeleton skeleton-chart" /><span className="skeleton skeleton-chart" /></div>}
        {(variant === "table" || variant === "dashboard") && <div className="skeleton-rows">{Array.from({ length: 5 }, (_, i) => <span key={i} className="skeleton skeleton-row" />)}</div>}
        {variant === "panel" && <div className="skeleton-lines"><span className="skeleton skeleton-line wide" /><span className="skeleton skeleton-line" /><span className="skeleton skeleton-line short" /></div>}
      </div>
    </div>
  );
}
