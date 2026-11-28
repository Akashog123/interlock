// Owns the bid comparison bars formerly drawn by the chart vendor.
import { useEffect, useState } from 'react'
import type { Bid } from '../domain/types.ts'
import { number } from '../domain/derive.ts'

export function BarList({ bids, unit, recommended, description }: { bids: Bid[]; unit: string; recommended?: string | null; description: string }) {
  // Match the former effect-driven chart: server markup contains only its image wrapper.
  const [mounted, setMounted] = useState(false)
  useEffect(() => setMounted(true), [])
  const max = Math.max(...bids.map(bid => bid.price!.value)) || 1
  const format = (value: number) => `${unit} ${number(value)}`
  const valueCol = Math.max(...bids.map(bid => String(format(bid.price!.value)).length)) + 1
  return <div role="img" aria-label={`Price comparison: ${description}`}>
    {mounted && <ol style={{ listStyle: 'none', margin: 0, padding: 0, display: 'grid', gap: '2px', fontVariantNumeric: 'tabular-nums' }}>
      {bids.map(bid => <li key={bid.bidder} style={{ display: 'grid', gridTemplateColumns: `minmax(0,1fr) ${valueCol}ch`, alignItems: 'center', columnGap: '12px' }}>
        <span style={{ position: 'relative', padding: '10px 12px', borderRadius: '6px', isolation: 'isolate', minWidth: 0 }}>
          <span style={{ position: 'absolute', inset: '0 auto 0 0', width: `${bid.price!.value / max * 100}%`, background: bid.bidder === recommended ? 'color-mix(in srgb, var(--chart-3) 26%, transparent)' : 'color-mix(in srgb, var(--chart-2) 14%, transparent)', borderRadius: 'inherit', zIndex: -1 }} />
          <span style={{ position: 'relative', display: 'block', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{`Bidder ${bid.bidder}`}</span>
        </span>
        <span style={{ fontWeight: 500, textAlign: 'right' }}>{format(bid.price!.value)}</span>
      </li>)}
    </ol>}
  </div>
}
