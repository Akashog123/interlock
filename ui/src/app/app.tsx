// Owns routing and the responsive application shell.
import { Brand, WorkspaceNav, RunSwitcher, ModelLine, ThemeToggle, SidebarToggle } from './nav.tsx'
import { useTheme } from './use-theme.ts'
import { useSidebar } from './use-sidebar.ts'
import { useAppData } from './app-data-context.ts'
import { ErrorBoundary } from './error-boundary.tsx'
import type { Resource } from '../state/use-resource.ts'
import { useCallback, useEffect, useState, type CSSProperties } from 'react'
import { FilePlus2, Menu } from 'lucide-react'
import { getRun, RUNNING } from '../api/client.ts'
import { EmptyState, ErrorState, Loading } from '../components/states.tsx'
import { PageHeader } from '../components/page-header.tsx'
import { Button } from '../components/ui/button.tsx'
import { Tooltip } from '../components/ui/tooltip.tsx'
import { Card } from '../components/ui/card.tsx'
import { Dialog } from '../components/ui/dialog.tsx'
import { useResource } from '../state/use-resource.ts'
import Compliance from '../screens/compliance.tsx'
import Interfaces from '../screens/interfaces.tsx'
import Overview from '../screens/overview.tsx'
import Changes from '../screens/changes.tsx'
import Bids from '../screens/bids.tsx'
import Schedule from '../screens/schedule.tsx'
import Needs from '../screens/needs.tsx'
import Runs from '../screens/runs.tsx'
import NewProject from '../screens/new-project.tsx'
import { href, newProjectHref, parseRoute, screenNames, useHash } from '../state/router.ts'
import type { Screen } from '../state/router.ts'
import type { Review, RunData, SavedRun } from '../domain/types.ts'
import { cn } from '../lib/utils.ts'

function RunScreen({ run, screen, query, onRetry, onReviewed, onOpened }: {
  run: RunData
  screen: Screen
  query: URLSearchParams
  onRetry: () => void
  onReviewed: (review: Review) => void
  onOpened: (id: string) => void
}) {
  switch (screen) {
    case 'overview': return <Overview run={run} onRetry={onRetry} />
    case 'interfaces': return <Interfaces key={run.id} run={run} query={query} onRetry={onRetry} />
    case 'compliance': return <Compliance run={run} query={query} onRetry={onRetry} onReviewed={onReviewed} />
    case 'changes': return <Changes run={run} onRetry={onRetry} />
    case 'bids': return <Bids run={run} onRetry={onRetry} />
    case 'schedule': return <Schedule run={run} onRetry={onRetry} />
    case 'needs': return <Needs run={run} query={query} onReviewed={onReviewed} />
    case 'runs': return <Runs run={run} onOpened={onOpened} onRetry={onRetry} />
  }
}

function RunContent({ resource, screen, query, onOpened }: {
  resource: Resource<RunData>
  screen: Screen
  query: URLSearchParams
  onOpened: (id: string) => void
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
    <Card><ErrorState error={resource.result.error} onRetry={resource.retry} /></Card>
  </>
  return <>
    {run.summary.error && <Card className="mb-3">
      <ErrorState error={`This run did not finish: ${run.summary.error} The steps that did run are shown below.`} onRetry={resource.retry} />
    </Card>}
    <RunScreen run={run} screen={screen} query={query} onRetry={resource.retry} onReviewed={resource.retry} onOpened={onOpened} />
  </>
}

export default function App() {
  const { theme, toggle } = useTheme()
  const sidebar = useSidebar()
  const [createdRun, setCreatedRun] = useState<{ id: string; project: string } | null>(null)
  const { runs, config, refresh } = useAppData()
  const hash = useHash()
  const route = parseRoute(hash)
  const creating = hash.startsWith(newProjectHref)
  const [menu, setMenu] = useState(false)
  const selected = runs.result?.data?.find(run => run.id === route?.run)
    ?? (createdRun?.id === route?.run ? createdRun : null)
  const resource = useResource(selected?.id ?? '', getRun)
  const onOpened = useCallback((id: string) => {
    setCreatedRun({ id, project: 'New project run' })
    refresh()
    window.location.hash = href(id, 'runs')
  }, [refresh])
  const openedNew = useCallback((id: string) => {
    setCreatedRun({ id, project: 'New project run' })
    refresh()
    window.location.hash = href(id, 'overview')
  }, [refresh])
  const screen = route?.screen ?? 'overview'
  useEffect(() => {
    if (creating) return
    const latest = runs.result?.data?.[0]
    const known = runs.result?.data?.some(run => run.id === route?.run) || createdRun?.id === route?.run
    if (latest && (!route || !known)) window.location.replace(href(latest.id, 'overview'))
  }, [runs.result, route, createdRun, creating])
  // One navigation, two homes: the desktop aside (which can collapse to a 56px icon rail) and the phone sheet (always full).
  const navigation = (collapsed: boolean) => <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-3">
    <div className={cn('flex items-center justify-between gap-2', collapsed ? 'flex-col' : 'pl-1')}>
      <Brand compact={collapsed} />
      <div className={cn('flex items-center gap-0.5', collapsed && 'flex-col')}>
        <ThemeToggle theme={theme} onToggle={toggle} />
        {/* The phone sheet has its own close button; collapsing only applies to the desktop aside. */}
        <span className="contents max-[1100px]:hidden"><SidebarToggle collapsed={collapsed} onToggle={sidebar.toggle} /></span>
      </div>
    </div>
    <RunSwitcher resource={runs} selected={creating ? undefined : selected?.id} created={createdRun} collapsed={collapsed} onClose={() => setMenu(false)} />
    {(() => {
      const link = <a href={newProjectHref} onClick={() => setMenu(false)} aria-current={creating ? 'page' : undefined}
        className={cn('flex h-8 items-center gap-2.5 rounded-md border border-border bg-card px-2 text-sm font-medium shadow-card transition-colors hover:border-input max-[1100px]:h-11', collapsed && 'justify-center px-0', creating && 'bg-active ring-1 ring-foreground')}>
        <FilePlus2 className="size-4 shrink-0 text-muted-foreground" strokeWidth={1.5} aria-hidden="true" />
        <span className={cn(collapsed && 'sr-only')}>New project</span>
      </a>
      return collapsed ? <Tooltip content="New project" side="right">{link}</Tooltip> : link
    })()}
    <WorkspaceNav
      run={resource.result?.data} screen={creating ? undefined : screen} runId={selected?.id ?? route?.run ?? runs.result?.data?.[0]?.id ?? ''} collapsed={collapsed} onClose={() => setMenu(false)}
    />
    <div className={cn('mt-auto pt-6 text-xs text-muted-foreground', collapsed ? 'flex justify-center' : 'px-2')}><ModelLine resource={config} collapsed={collapsed} /></div>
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
        side="left" open={menu} onOpenChange={setMenu} title="Project navigation" className="sidebar-doodles"
        trigger={<Button size="sm" aria-label="Open navigation"><Menu />Menu</Button>}
      >{navigation(false)}</Dialog>
    </div>
    {/* --sidebar drives the grid column and the doodle inset (index.css), so both glide together. */}
    <div style={{ '--sidebar': sidebar.collapsed ? '56px' : '232px' } as CSSProperties}
      className="min-h-svh min-[1101px]:grid min-[1101px]:grid-cols-[var(--sidebar)_minmax(0,1fr)] min-[1101px]:transition-[grid-template-columns] min-[1101px]:duration-250 min-[1101px]:ease-[cubic-bezier(0.22,1,0.36,1)]">
      <aside aria-label="Project navigation" data-collapsed={sidebar.collapsed || undefined} className="sidebar-doodles sticky top-0 hidden h-svh flex-col overflow-x-hidden overflow-y-auto px-3 py-4 min-[1101px]:flex">
        {navigation(sidebar.collapsed)}
      </aside>
      <div className="min-w-0 min-[1101px]:py-2 min-[1101px]:pr-2">
      <div className="doodles min-w-0 min-[1101px]:min-h-[calc(100svh-16px)] min-[1101px]:rounded-xl min-[1101px]:border min-[1101px]:bg-panel">
      <main id="main" tabIndex={-1} className="mx-auto focus:outline-none w-full min-w-0 max-w-[1600px] p-4 min-[640px]:p-6 min-[1101px]:px-8 min-[1101px]:py-7">
        <ErrorBoundary key={hash}>
        {creating ? <NewProject onOpened={openedNew} /> : selected ? <RunContent
          key={selected.id} resource={resource} screen={screen} query={route?.query ?? new URLSearchParams()} onOpened={onOpened}
        /> : <>
          <PageHeader title={screenNames[screen]} />
          <Card><InitialState runs={runs} /></Card>
        </>}
        </ErrorBoundary>
      </main>
      </div>
      </div>
    </div>
  </>
}

function InitialState({ runs }: { runs: Resource<SavedRun[]> }) {
  if (!runs.result) return <Loading />
  if (!runs.result.data) return <ErrorState error={runs.result.error} onRetry={runs.retry} />
  return <EmptyState>No saved project runs. <a className="underline underline-offset-4" href={newProjectHref}>Start a new project</a> with your own documents.</EmptyState>
}
