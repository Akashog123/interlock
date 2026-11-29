// The 90% line is Interlock's screening margin, not a standard requirement.
const PASS_FRACTION = 0.9

/** Screened value as a bar against its rating (ink tick) and the PASS line (dashed tick). */
export function Meter({ value, limit }: { value: number; limit: number }) {
  const max = Math.max(value, limit) * 1.15
  const at = (x: number) => `${(x / max) * 100}%`
  return <span aria-hidden="true" className="relative inline-block h-4 w-[120px] shrink-0">
    <span className="absolute inset-x-0 top-1/2 h-1.5 -translate-y-1/2 rounded-full bg-raised ring-1 ring-border ring-inset" />
    <span className="absolute top-1/2 left-0 h-1.5 origin-left -translate-y-1/2 animate-[meter-fill_400ms_cubic-bezier(0.22,1,0.36,1)] rounded-full bg-chart" style={{ width: at(value) }} />
    <span className="absolute inset-y-0 w-px bg-foreground" style={{ left: at(limit) }} />
    <span className="absolute inset-y-0 border-l border-dashed border-muted-foreground" style={{ left: at(limit * PASS_FRACTION) }} />
  </span>
}

/** Key for the meter, shown once under the map. */
export function MeterKey() {
  return <span className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
    <span className="inline-flex items-center gap-1.5"><span className="h-1.5 w-4 rounded-full bg-chart" />Screened value</span>
    <span className="inline-flex items-center gap-1.5"><span className="h-3 w-px bg-foreground" />Rating</span>
    <span className="inline-flex items-center gap-1.5"><span className="h-3 border-l border-dashed border-muted-foreground" />90% PASS line</span>
  </span>
}
