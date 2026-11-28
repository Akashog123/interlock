// Owns connection map presentation.
import { typeNames } from '../domain/project.ts'
import { interfaceKey, interfaceUnit, interfaceValue, label } from '../domain/derive.ts'
import type { MapResult } from '../domain/derive.ts'
import type { PackageRecord } from '../domain/types.ts'
import { Card } from './ui/card.tsx'
import { Meter, MeterKey } from './meter.tsx'
import { StatusBadge, StatusLegend } from './status.tsx'
import { interfaceStates } from '../lib/status.ts'
import { cn } from '../lib/utils.ts'

type MapProps = {
  rows: MapResult[]
  records: PackageRecord[]
  selected?: string
  onSelect: (key: string) => void
  compact?: boolean
}

function PackageNode({ name, type }: { name: string; type: string }) {
  return <Card className="z-10 w-40 shrink-0 px-3 py-2">
    <p className="text-sm font-semibold">{name}</p>
    <p className="text-xs text-muted-foreground">{type}</p>
  </Card>
}

function RuleRow({ row, selected, onSelect, compact }: {
  row: MapResult
  selected: boolean
  onSelect: () => void
  compact: boolean
}) {
  const numeric = row.result != null && row.limit != null
  const meter = interfaceUnit(row.rule) === 'kA' && numeric && row.limit! > 0
  return <button
    type="button"
    data-interface-rule={interfaceKey(row)}
    aria-pressed={selected}
    onClick={onSelect}
    className={cn(
      'grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 border-b border-rule p-3 text-left',
      'last:border-0 hover:bg-accent focus-visible:-outline-offset-2 @min-[520px]:grid-cols-[minmax(0,1fr)_220px_112px]',
      selected && 'bg-active hover:bg-active',
    )}
  >
    <span className="min-w-0 text-sm [overflow-wrap:anywhere]">{label(row.rule)}</span>
    <span className={cn(
      'col-span-2 row-start-2 flex min-w-0 flex-wrap items-center gap-2 text-xs',
      '@min-[520px]:col-span-1 @min-[520px]:col-start-2 @min-[520px]:row-start-1 @min-[520px]:justify-end',
      !numeric && 'text-muted-foreground',
    )}>
      {meter && <Meter value={row.result!} limit={row.limit!} />}
      <span>{interfaceValue(row)}</span>
    </span>
    <span className="col-start-2 row-start-1 justify-self-end @min-[520px]:col-start-3">
      <StatusBadge value={row.state} />
    </span>
    {!compact && row.revision && <span className="col-span-full text-xs text-muted-foreground [overflow-wrap:anywhere]">
      {row.revision}
    </span>}
  </button>
}

/** One directed pair per row; CSS keeps the same selectable rules on every viewport. */
export default function ConnectionMap({ rows, records, selected, onSelect, compact = false }: MapProps) {
  const pairs = [...new Set(rows.map(row => JSON.stringify([row.from_package, row.to_package])))]
  const type = (name: string) => {
    const value = records.find(record => record.package === name)?.type
    if (!value) return 'Type not supplied'
    return value === 'ats' ? typeNames.ats.toLowerCase() : value
  }
  return <div className="@container grid min-w-0 gap-3" aria-label="Package connections and latest interface screening">
    {pairs.map(pair => {
      const rules = rows.filter(row => JSON.stringify([row.from_package, row.to_package]) === pair)
      const { from_package: from, to_package: to } = rules[0]
      return <section key={pair} data-connection={pair} className="min-w-0" aria-label={`${from} ${type(from)} to ${to} ${type(to)}`}>
        <h3 className="mb-3 [overflow-wrap:anywhere] sm:hidden">{from} {type(from)} → {to} {type(to)}</h3>
        <div className="mb-3 hidden items-center sm:flex" aria-hidden="true">
          <PackageNode name={from} type={type(from)} />
          <div className="h-10 min-w-3 flex-1 translate-y-3 self-end border-t border-r border-input" />
          <div className="h-10 min-w-3 flex-1 translate-y-3 self-end border-t border-l border-input" />
          <span className="-ml-1.5 border-y-4 border-l-[6px] border-y-transparent border-l-input" />
          <PackageNode name={to} type={type(to)} />
        </div>
        <div className="overflow-hidden rounded-md border border-input">
          {rules.map(row => <RuleRow
            key={interfaceKey(row)}
            row={row}
            compact={compact}
            selected={selected === interfaceKey(row)}
            onSelect={() => onSelect(interfaceKey(row))}
          />)}
        </div>
      </section>
    })}
    <MeterKey />
    <StatusLegend values={interfaceStates} />
  </div>
}
