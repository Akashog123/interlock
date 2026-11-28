// Owns workspace navigation, branding, run selection and model/theme indicators.
import { Cable, CalendarDays, CircleAlert, FileCheck2, GitCompareArrows, History, LayoutGrid, Moon, Receipt, Sun } from 'lucide-react'
import { Loading, ErrorState } from '../components/states.tsx'
import { Button } from '../components/ui/button.tsx'
import { Tooltip } from '../components/ui/tooltip.tsx'
import { NativeSelect } from '../components/ui/form.tsx'
import { modelLabel, openItems, runLabel } from '../domain/derive.ts'
import type { Config, RunData, SavedRun } from '../domain/types.ts'
import type { Resource } from '../state/use-resource.ts'
import { href, screens, screenNames } from '../state/router.ts'
import type { Screen } from '../state/router.ts'
import { cn } from '../lib/utils.ts'
export function Brand() {
  return <span className="inline-flex items-center gap-2 text-sm font-semibold tracking-tight">
    <span className="grid size-6 place-items-center rounded-md bg-primary text-primary-foreground">
    <svg className="size-4" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
      <rect x="1.5" y="3" width="10" height="14" rx="5" transform="rotate(-25 6.5 10)" />
      <rect x="8.5" y="3" width="10" height="14" rx="5" transform="rotate(25 13.5 10)" />
    </svg>
    </span>
    Interlock
  </span>
}

const icons = {
  overview: LayoutGrid, interfaces: Cable, compliance: FileCheck2, changes: GitCompareArrows,
  bids: Receipt, schedule: CalendarDays, needs: CircleAlert, runs: History,
}

export function WorkspaceNav({ run, screen, runId, onClose }: {
  run?: RunData | null
  screen?: Screen
  runId: string
  onClose: () => void
}) {
  const count = run ? openItems(run).length : 0
  return <nav aria-label="Workspace" className="grid gap-0.5">
    {screens.map(item => {
      const Icon = icons[item]
      return <a
        key={item}
        href={href(runId, item)}
        onClick={onClose}
        aria-current={screen === item ? 'page' : undefined}
        className={cn(
          'group flex h-8 items-center gap-2.5 rounded-md px-2 text-sm text-foreground/75 transition-colors hover:bg-foreground/5 hover:text-foreground max-[1100px]:h-11',
          screen === item && 'bg-card font-medium text-foreground shadow-card ring-1 ring-border hover:bg-card',
        )}
      >
        <Icon className={cn('size-4 shrink-0', screen === item ? 'text-foreground' : 'text-muted-foreground group-hover:text-foreground')} strokeWidth={1.75} aria-hidden="true" />
        <span>{screenNames[item]}</span>
        {item === 'needs' && count > 0 && <span data-open-count className="ml-auto grid h-5 min-w-5 place-items-center rounded-full bg-pill-warning px-1.5 text-[11px] font-medium text-pill-warning-ink">{count}</span>}
      </a>
    })}
  </nav>
}

export function ThemeToggle({ theme, onToggle }: { theme: string; onToggle: () => void }) {
  const Icon = theme === 'light' ? Moon : Sun
  const next = theme === 'light' ? 'dark' : 'light'
  return <Tooltip content={`Switch to ${next} theme`}>
    <Button variant="ghost" size="icon" className="size-8 max-[1100px]:size-11" onClick={onToggle} aria-label={`Switch to ${next} theme`}>
      <Icon aria-hidden="true" />
    </Button>
  </Tooltip>
}

export function RunSwitcher({ resource, selected, created, onClose }: {
  resource: Resource<SavedRun[]>
  selected?: string
  created: { id: string; project: string } | null
  onClose: () => void
}) {
  if (!resource.result) return <Loading rows={1} />
  if (!resource.result.data) return <ErrorState error={resource.result.error} onRetry={resource.retry} />
  if (!resource.result.data.length && !created) return <p className="text-xs text-muted-foreground">No saved runs.</p>
  const row = resource.result.data.find(run => run.id === selected)
  const title = row ? runLabel(row) : created?.project
  return <NativeSelect
    aria-label="Project run"
    title={title}
    className="text-xs"
    value={selected ?? ''}
    onChange={event => { window.location.hash = href(event.target.value, 'overview'); onClose() }}
  >
    {created && !resource.result.data.some(run => run.id === created.id) && <option value={created.id}>{created.project}</option>}
    {resource.result.data.map(run => <option key={run.id} value={run.id}>
      {runLabel(run)}
    </option>)}
  </NativeSelect>
}

/** Model status as a dot and a short label: grey while checking or replaying, green when a key is set. */
export function ModelLine({ resource }: { resource: Resource<Config> }) {
  const status = (label: string, live = false) => <p className="flex min-w-0 items-center gap-2">
    <span aria-hidden="true" className={cn('size-1.5 shrink-0 rounded-full', live ? 'bg-positive' : 'bg-faint')} />
    <span className="truncate" title={label}>{label}</span>
  </p>
  if (!resource.result) return status('Checking model…')
  const config = resource.result.data
  if (!config) return <div className="grid gap-1">
    {status('Replay · no model')}
    <Button variant="link" size="sm" className="justify-self-start" onClick={resource.retry}>Retry configuration</Button>
  </div>
  return status(modelLabel(config), !config.offline && config.key_set)
}
