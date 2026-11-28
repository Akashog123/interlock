import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Cable, CalendarDays, CircleAlert, FileCheck2, FilePlus2, GitCompareArrows, History, LayoutGrid, Menu, Moon, Receipt, Sun,
} from 'lucide-react'
import { getConfig, getRun, getRuns, RUNNING } from './api'
import { EmptyState, ErrorState, Loading } from './components/states'
import { PageHeader } from './components/page-header'
import { Button } from './components/ui/button'
import { Card } from './components/ui/card'
import { Dialog } from './components/ui/dialog'
import { Tooltip } from './components/ui/tooltip'
import { NativeSelect } from './components/ui/form'
import { useResource } from './useResource'
import Compliance from './Compliance'
import Interfaces from './Interfaces'
import Overview from './Overview'
import Changes from './Changes'
import Bids from './Bids'
import Schedule from './Schedule'
import Needs from './Needs'
import Runs from './Runs'
import NewProject from './NewProject'
import { openItems, runLabel } from './derive'
import { href, newProjectHref, parseRoute, screenNames, screens, useHash } from './router'
import type { Screen } from './router'
import type { Config, Review, RunData, SavedRun } from './types'
import { cn } from './lib/utils'

function Brand() {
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

export function WorkspaceNav({ run, screen, runId, close }: {
  run?: RunData | null
  screen?: Screen
  runId: string
  close: () => void
}) {
  const count = run ? openItems(run).length : 0
  return <nav aria-label="Workspace" className="grid gap-0.5">
    {screens.map(item => {
      const Icon = icons[item]
      return <a
        key={item}
        href={href(runId, item)}
        onClick={close}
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

function useTheme() {
  const [theme, setTheme] = useState(() => {
    try {
      const value = localStorage.getItem('interlock-theme')
      if (value === 'light' || value === 'dark') return value
    } catch { /* Storage can be disabled in a private session. */ }
    return matchMedia('(prefers-color-scheme:dark)').matches ? 'dark' : 'light'
  })
  const manual = useRef(false)
  useEffect(() => {
    try { manual.current = ['light', 'dark'].includes(localStorage.getItem('interlock-theme') ?? '') }
    catch { /* Follow the OS when storage is unavailable. */ }
    const query = matchMedia('(prefers-color-scheme:dark)')
    const change = () => { if (!manual.current) setTheme(query.matches ? 'dark' : 'light') }
    query.addEventListener('change', change)
    return () => query.removeEventListener('change', change)
  }, [])
  useEffect(() => { document.documentElement.dataset.theme = theme }, [theme])
  const toggle = () => {
    const next = theme === 'light' ? 'dark' : 'light'
    manual.current = true
    setTheme(next)
    try { localStorage.setItem('interlock-theme', next) }
    catch { /* Theme remains usable for this session. */ }
  }
  return { theme, toggle }
}

function ThemeToggle({ theme, toggle }: { theme: string; toggle: () => void }) {
  const Icon = theme === 'light' ? Moon : Sun
  const next = theme === 'light' ? 'dark' : 'light'
  return <Tooltip content={`Switch to ${next} theme`}>
    <Button variant="ghost" size="icon" className="size-8 max-[1100px]:size-11" onClick={toggle} aria-label={`Switch to ${next} theme`}>
      <Icon aria-hidden="true" />
    </Button>
  </Tooltip>
}

type Resource<T> = ReturnType<typeof useResource<T>>

export function RunSwitcher({ resource, selected, created, close }: {
  resource: Resource<SavedRun[]>
  selected?: string
  created: { id: string; project: string } | null
  close: () => void
}) {
  if (!resource.result) return <Loading rows={1} />
  if (!resource.result.data) return <ErrorState error={resource.result.error} retry={resource.retry} />
  if (!resource.result.data.length && !created) return <p className="text-xs text-muted-foreground">No saved runs.</p>
  const row = resource.result.data.find(run => run.id === selected)
  const title = row ? runLabel(row) : created?.project
  return <NativeSelect
    aria-label="Project run"
    title={title}
    className="text-xs"
    value={selected ?? ''}
    onChange={event => { window.location.hash = href(event.target.value, 'overview'); close() }}
  >
    {created && !resource.result.data.some(run => run.id === created.id) && <option value={created.id}>{created.project}</option>}
    {resource.result.data.map(run => <option key={run.id} value={run.id}>
      {runLabel(run)}
    </option>)}
  </NativeSelect>
}

/** Model status as a dot and a short label: grey while checking or replaying, green when a key is set. */
function ModelLine({ resource }: { resource: Resource<Config> }) {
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
  if (config.offline || !config.key_set) return status('Replay · no model')
  return status(`${config.model ?? 'Model unavailable'} · key set`, true)
}

function RunScreen({ run, screen, query, retry, reviewed, opened }: {
  run: RunData
  screen: Screen
  query: URLSearchParams
  retry: () => void
  reviewed: (review: Review) => void
  opened: (id: string) => void
}) {
  switch (screen) {
    case 'overview': return <Overview run={run} retry={retry} />
    case 'interfaces': return <Interfaces key={run.id} run={run} query={query} retry={retry} />
    case 'compliance': return <Compliance run={run} query={query} retry={retry} reviewed={reviewed} />
    case 'changes': return <Changes run={run} retry={retry} />
    case 'bids': return <Bids run={run} retry={retry} />
    case 'schedule': return <Schedule run={run} retry={retry} />
    case 'needs': return <Needs run={run} query={query} reviewed={reviewed} />
    case 'runs': return <Runs run={run} opened={opened} retry={retry} />
  }
}

function RunContent({ resource, screen, query, opened }: {
  resource: Resource<RunData>
  screen: Screen
  query: URLSearchParams
  opened: (id: string) => void
}) {
  const running = resource.result?.error === RUNNING
  const retry = resource.retry
  useEffect(() => {
    if (!running) return
    const timer = setTimeout(retry, 3000)
    return () => clearTimeout(timer)
  }, [running, retry, resource.result])
  if (!resource.result) return <><PageHeader title={screenNames[screen]} /><Card><Loading /></Card></>
  const run = resource.result.data
  if (!run) return <>
    <PageHeader title={screenNames[screen]} />
    <Card><ErrorState error={resource.result.error} retry={resource.retry} /></Card>
  </>
  return <>
    {run.summary.error && <Card className="mb-3">
      <ErrorState error={`This run did not finish: ${run.summary.error} The steps that did run are shown below.`} retry={resource.retry} />
    </Card>}
    <RunScreen run={run} screen={screen} query={query} retry={resource.retry} reviewed={resource.retry} opened={opened} />
  </>
}

export default function App() {
  const { theme, toggle } = useTheme()
  const [createdRun, setCreatedRun] = useState<{ id: string; project: string } | null>(null)
  const runs = useResource(createdRun?.id ?? 'runs', getRuns)
  const config = useResource('config', getConfig)
  // A run started from the command line or by Amber appears when the person returns to this window.
  const refreshRuns = useRef(runs.retry)
  refreshRuns.current = runs.retry
  useEffect(() => {
    const refresh = () => refreshRuns.current()
    window.addEventListener('focus', refresh)
    return () => window.removeEventListener('focus', refresh)
  }, [])
  const hash = useHash()
  const route = parseRoute(hash)
  const creating = hash.startsWith(newProjectHref)
  const [menu, setMenu] = useState(false)
  const selected = runs.result?.data?.find(run => run.id === route?.run)
    ?? (createdRun?.id === route?.run ? createdRun : null)
  const resource = useResource(selected?.id ?? '', getRun)
  const opened = useCallback((id: string) => {
    setCreatedRun({ id, project: 'New project run' })
    window.location.hash = href(id, 'runs')
  }, [])
  const openedNew = useCallback((id: string) => {
    setCreatedRun({ id, project: 'New project run' })
    window.location.hash = href(id, 'overview')
  }, [])
  const screen = route?.screen ?? 'overview'
  useEffect(() => {
    if (creating) return
    const latest = runs.result?.data?.[0]
    const known = runs.result?.data?.some(run => run.id === route?.run) || createdRun?.id === route?.run
    if (latest && (!route || !known)) window.location.replace(href(latest.id, 'overview'))
  }, [runs.result, route, createdRun, creating])
  const navigation = <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-3">
    <div className="flex items-center justify-between gap-2 pl-1"><Brand /><ThemeToggle theme={theme} toggle={toggle} /></div>
    <RunSwitcher resource={runs} selected={creating ? undefined : selected?.id} created={createdRun} close={() => setMenu(false)} />
    <a href={newProjectHref} onClick={() => setMenu(false)} aria-current={creating ? 'page' : undefined}
      className={cn('flex h-8 items-center gap-2.5 rounded-md border border-border bg-card px-2 text-sm font-medium shadow-card transition-colors hover:border-input max-[1100px]:h-11', creating && 'bg-active ring-1 ring-foreground')}>
      <FilePlus2 className="size-4 shrink-0 text-muted-foreground" strokeWidth={1.5} aria-hidden="true" />
      <span>New project</span>
    </a>
    <WorkspaceNav
      run={resource.result?.data} screen={creating ? undefined : screen} runId={selected?.id ?? route?.run ?? runs.result?.data?.[0]?.id ?? ''} close={() => setMenu(false)}
    />
    <div className="mt-auto px-2 pt-6 text-xs text-muted-foreground"><ModelLine resource={config} /></div>
  </div>
  return <>
    <a
      className="sr-only z-50 rounded-md bg-card p-3 focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      href="#main"
      onClick={event => { event.preventDefault(); document.getElementById('main')?.focus() }}
    >Skip to content</a>
    <div className="sticky top-0 z-40 flex h-12 items-center justify-between border-b bg-background px-4 min-[1101px]:hidden">
      <Brand />
      <Dialog
        side="left" open={menu} onOpenChange={setMenu} title="Project navigation"
        trigger={<Button size="sm" aria-label="Open navigation"><Menu />Menu</Button>}
      >{navigation}</Dialog>
    </div>
    <div className="min-h-svh min-[1101px]:grid min-[1101px]:grid-cols-[232px_minmax(0,1fr)]">
      <aside aria-label="Project navigation" className="sticky top-0 hidden h-svh flex-col overflow-y-auto px-3 py-4 min-[1101px]:flex">
        {navigation}
      </aside>
      <div className="min-w-0 min-[1101px]:py-2 min-[1101px]:pr-2">
      <div className="min-w-0 min-[1101px]:min-h-[calc(100svh-16px)] min-[1101px]:rounded-xl min-[1101px]:border min-[1101px]:bg-panel">
      <main id="main" tabIndex={-1} className="mx-auto focus:outline-none w-full min-w-0 max-w-[1600px] p-4 min-[640px]:p-6 min-[1101px]:px-8 min-[1101px]:py-7">
        {creating ? <NewProject opened={openedNew} /> : selected ? <RunContent
          key={selected.id} resource={resource} screen={screen} query={route?.query ?? new URLSearchParams()} opened={opened}
        /> : <>
          <PageHeader title={screenNames[screen]} />
          <Card><InitialState runs={runs} /></Card>
        </>}
      </main>
      </div>
      </div>
    </div>
  </>
}

function InitialState({ runs }: { runs: Resource<SavedRun[]> }) {
  if (!runs.result) return <Loading />
  if (!runs.result.data) return <ErrorState error={runs.result.error} retry={runs.retry} />
  return <EmptyState>No saved project runs. <a className="underline underline-offset-4" href={newProjectHref}>Start a new project</a> with your own documents.</EmptyState>
}
