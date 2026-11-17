import { useCallback, useEffect, useRef, useState } from 'react'
import { getConfig, getRun, getRuns } from './api'
import { Empty, ErrorBlock, Loading } from './components'
import { useResource } from './useResource'
import Compliance from './Compliance'
import Interfaces from './Interfaces'
import Overview from './Overview'
import Changes from './Changes'
import Bids from './Bids'
import Needs from './Needs'
import Runs from './Runs'
import { interfaceKey, latestInterfaces, openItems, projectFinding } from './derive'
import { href, screenNames, screens, useRoute } from './router'
import type { Screen } from './router'
import type { Review, RunData } from './types'

function Brand() { return <span className="brand"><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><rect x="1.5" y="3" width="10" height="14" rx="5" transform="rotate(-25 6.5 10)" /><rect x="8.5" y="3" width="10" height="14" rx="5" transform="rotate(25 13.5 10)" /></svg>Interlock</span> }
function Icon({ screen }: { screen: Screen }) {
  const paths: Record<Screen, string> = { overview: 'M2 2h5v5H2z M11 2h5v5h-5z M2 11h5v5H2z M11 11h5v5h-5z', interfaces: 'M1 6h5v6H1z M12 6h5v6h-5z M6 9h6 M9 3v12', compliance: 'M4 1h8l3 3v13H3V1h1 M6 7l2 2 4-4 M6 13h6', changes: 'M3 6a6 6 0 0 1 11-2 M14 1v4h-4 M15 12A6 6 0 0 1 4 14 M4 17v-4h4', bids: 'M3 1h12v16H3z M6 5h6 M6 9h6 M6 13h4', needs: 'M9 1a8 8 0 1 1 0 16A8 8 0 0 1 9 1 M9 5v5 M9 12v1', runs: 'M3 3h12v4H3z M3 11h12v4H3z' }
  return <svg width="16" height="16" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[screen]} /></svg>
}
function ThemeToggle() {
  const [theme, setTheme] = useState(() => {
    try { const value = localStorage.getItem('interlock-theme'); if (value === 'light' || value === 'dark') return value } catch { /* Storage can be disabled in a private session. */ }
    return matchMedia('(prefers-color-scheme:dark)').matches ? 'dark' : 'light'
  })
  const manual = useRef(false)
  useEffect(() => {
    try { manual.current = ['light', 'dark'].includes(localStorage.getItem('interlock-theme') ?? '') } catch { /* Follow the OS when storage is unavailable. */ }
    const query = matchMedia('(prefers-color-scheme:dark)')
    const change = () => { if (!manual.current) setTheme(query.matches ? 'dark' : 'light') }
    query.addEventListener('change', change)
    return () => query.removeEventListener('change', change)
  }, [])
  useEffect(() => { document.documentElement.dataset.theme = theme; document.documentElement.style.colorScheme = theme }, [theme])
  return <button className="btn theme-toggle" aria-label={`Switch to ${theme === 'light' ? 'dark' : 'light'} theme`} onClick={() => { const next = theme === 'light' ? 'dark' : 'light'; manual.current = true; setTheme(next); try { localStorage.setItem('interlock-theme', next) } catch { /* Theme remains usable for this session. */ } }}><span>{theme === 'light' ? 'Light' : 'Dark'} theme</span><span aria-hidden="true">◐</span></button>
}
function RunScreen({ run, screen, query, retry, reviewed, opened }: { run: RunData; screen: Screen; query: URLSearchParams; retry: () => void; reviewed: (review: Review) => void; opened: (id: string) => void }) {
  return <>
    <header className="title-row"><div><h1>{screenNames[screen]}</h1>{screen === 'overview' && <p className="sub">{projectFinding(run)}</p>}{screen === 'interfaces' && <p className="sub">Connections, calculations and the pages behind them.</p>}{screen === 'compliance' && <p className="sub">Supplier evidence against each specification requirement.</p>}</div>{screen === 'overview' && latestInterfaces(run).some(row => row.state === 'INVESTIGATE') && <a className="btn primary" href={href(run.id, 'interfaces', { interface: interfaceKey(latestInterfaces(run).find(row => row.state === 'INVESTIGATE')!) })}>Open study-update request</a>}</header>
    {run.summary.error && <section className="panel"><ErrorBlock error="This run is incomplete. Review the available steps and retry loading." retry={retry} /></section>}
    {screen === 'overview' ? <Overview run={run} retry={retry} /> : screen === 'interfaces' ? <Interfaces key={run.id} run={run} query={query} retry={retry} /> : screen === 'compliance' ? <Compliance run={run} query={query} retry={retry} reviewed={reviewed} /> : screen === 'changes' ? <Changes run={run} retry={retry} /> : screen === 'bids' ? <Bids run={run} retry={retry} /> : screen === 'needs' ? <Needs run={run} query={query} reviewed={reviewed} /> : <Runs run={run} opened={opened} />}
  </>
}
function RunContent({ id, screen, query, count, opened }: { id: string; screen: Screen; query: URLSearchParams; count: (value: number) => void; opened: (id: string) => void }) {
  const resource = useResource(id, getRun)
  const [localReviews, setLocalReviews] = useState<Review[]>([])
  const data = resource.result?.data
  const run = data ? { ...data, reviews: [...data.reviews, ...localReviews.filter(review => !data.reviews.some(saved => saved.time === review.time && saved.key === review.key))] } : null
  const open = run ? openItems(run).length : 0
  useEffect(() => { count(open) }, [open, count])
  if (!resource.result && ['changes', 'bids', 'needs', 'runs'].includes(screen)) return <><header className="title-row"><h1>{screenNames[screen]}</h1></header><div className={screen === 'needs' ? 'inbox-workspace' : screen === 'bids' ? 'bids-top' : 'stack'}><section className="panel stack"><h2>{screen === 'changes' ? 'Revisions' : screen === 'bids' ? 'Award decision' : screen === 'needs' ? 'Review queue' : 'Saved runs'}</h2><Loading /></section><section className="panel stack"><h2>{screen === 'changes' ? 'Date consequence' : screen === 'bids' ? 'Price comparison' : screen === 'needs' ? 'Decision evidence' : 'Tool accounting'}</h2><Loading kind={screen === 'needs' ? 'page' : 'rows'} /></section></div></>
  if (!resource.result) return <><header className="title-row"><h1>{screenNames[screen]}</h1></header><div className="stack">{screen === 'compliance' ? <><Loading kind="control" /><div className="count-filters">{[0, 1, 2, 3].map(value => <div className="count-filter skeleton" key={value} />)}</div><div className="compliance-workspace"><section className="panel"><h2>Requirements</h2><Loading /></section><div className="document-pair"><section className="panel"><Loading kind="page" /></section><section className="panel"><Loading kind="page" /></section></div></div></> : <><div className={screen === 'interfaces' ? 'interface-layout' : 'overview-top'}><section className="panel"><h2>Interface map</h2><Loading kind="map" /></section><section className="panel"><h2>{screen === 'interfaces' ? 'Calculation' : 'Needs a person'}</h2><Loading /></section></div><section className="panel"><h2>{screen === 'interfaces' ? 'All interfaces' : 'Packages'}</h2><Loading /></section></>}</div></>
  if (!run) return <><header className="title-row"><h1>{screenNames[screen]}</h1></header><section className="panel"><ErrorBlock error={resource.result.error ?? 'Could not load this run.'} retry={resource.retry} /></section></>
  return <RunScreen run={run} screen={screen} query={query} retry={resource.retry} reviewed={review => setLocalReviews(current => [...current, review])} opened={opened} />
}
export default function App() {
  const [createdRun, setCreatedRun] = useState<{ id: string; project: string } | null>(null)
  const runs = useResource(createdRun?.id ?? 'runs', getRuns), config = useResource('config', getConfig)
  const route = useRoute()
  const [menu, setMenu] = useState(false)
  const [count, setCount] = useState(0)
  const menuRef = useRef<HTMLElement>(null)
  const toggleRef = useRef<HTMLButtonElement>(null)
  const selected = runs.result?.data?.find(run => run.id === route?.run) ?? (createdRun?.id === route?.run ? createdRun : null)
  const opened = useCallback((id: string) => { setCreatedRun({ id, project: id }); window.location.hash = href(id, 'runs') }, [])
  const screen = route?.screen ?? 'overview'
  useEffect(() => {
    const latest = runs.result?.data?.[0]
    if (latest && (!route || (!runs.result?.data?.some(run => run.id === route.run) && createdRun?.id !== route.run))) window.location.replace(href(latest.id, 'overview'))
  }, [runs.result, route, createdRun])
  useEffect(() => {
    if (!menu) return
    const previous = document.activeElement as HTMLElement | null
    menuRef.current?.querySelector<HTMLElement>('button')?.focus()
    const close = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMenu(false)
      if (event.key === 'Tab') {
        const controls = menuRef.current?.querySelectorAll<HTMLElement>('button,a,select')
        if (!controls?.length) return
        const first = controls[0], last = controls[controls.length - 1]
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
        if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
      }
    }
    document.addEventListener('keydown', close)
    return () => { document.removeEventListener('keydown', close); previous?.focus() }
  }, [menu])
  return <><a className="skip-link" href="#main" onClick={event => { event.preventDefault(); document.getElementById('main')?.focus() }}>Skip to content</a><div className="mobile-bar"><Brand /><button ref={toggleRef} className="btn menu-toggle" aria-label="Open navigation" aria-expanded={menu} aria-controls="sidebar" onClick={() => setMenu(true)}>Menu</button></div><div className="app">
    {menu && <button className="menu-scrim" aria-label="Close navigation" tabIndex={-1} onClick={() => setMenu(false)} />}
    <aside id="sidebar" ref={menuRef} className={`sidebar ${menu ? 'open' : ''}`} aria-label="Project navigation"><button className="btn close-menu" onClick={() => setMenu(false)}>Close menu</button><Brand />
      {!runs.result ? <Loading kind="control" /> : !runs.result.data ? <ErrorBlock error={runs.result.error} retry={runs.retry} /> : !runs.result.data.length ? <p className="muted small">No saved runs.</p> : <label className="sr-only-label"><span className="sr-only">Project run</span><select aria-label="Project run" className="input" value={selected?.id ?? ''} onChange={event => { window.location.hash = href(event.target.value, 'overview'); setMenu(false) }}>{createdRun && !runs.result.data.some(run => run.id === createdRun.id) && <option value={createdRun.id}>{createdRun.project}</option>}{runs.result.data.map(run => <option key={run.id} value={run.id}>{run.project.split(/[\\/]/).pop() || run.id}{run.updated ? ` · ${new Date(run.updated).toLocaleDateString()}` : ''}</option>)}</select></label>}
      <nav aria-label="Workspace">{screens.map(item => <a className="nav-item" aria-current={screen === item ? 'page' : undefined} key={item} href={href(selected?.id ?? route?.run ?? '', item)} onClick={() => setMenu(false)}><Icon screen={item} /><span>{screenNames[item]}</span>{item === 'needs' && count > 0 && <span className="nav-count">{count}</span>}</a>)}</nav>
      <div className="bottom"><div className="model-line">{!config.result ? <span className="skeleton" aria-label="Loading model configuration">Checking model…</span> : !config.result.data ? <div className="stack"><span>Replay — no model</span><button className="text-button small" onClick={config.retry}>Retry configuration</button></div> : config.result.data.offline || !config.result.data.key_set ? 'Replay — no model' : `${config.result.data.model} · key set`}</div><ThemeToggle /></div>
    </aside>
    <main className="canvas" id="main" tabIndex={-1}>{selected ? <RunContent key={selected.id} id={selected.id} screen={screen} query={route?.query ?? new URLSearchParams()} count={setCount} opened={opened} /> : <><header className="title-row"><h1>{screenNames[screen]}</h1></header><section className="panel">{!runs.result ? <Loading kind="map" /> : !runs.result.data ? <ErrorBlock error={runs.result.error} retry={runs.retry} /> : <Empty>No saved project runs. Add a run through Interlock to begin reviewing.</Empty>}</section></>}</main>
  </div></>
}
