import { useEffect, useRef, useState } from 'react'
import { getConfig, getRun, getRuns, pollRun, startDemo } from './api'
import { Empty, ErrorBlock, Loading } from './components'
import { demoName, elapsed, errorCount, number, projectName, runCost, runIssues, runNotes, toolUsage, updatedWords, usd } from './derive'
import { href } from './router'
import type { ExtractResult, RunData, SavedRun } from './types'
import { useResource } from './useResource'

/** The list endpoint omits cache hits; inspect saved steps before calling zero cost a replay. */
export function SavedRow({ row, run, choose }: { row: SavedRun; run: RunData; choose: () => void }) {
  const resource = useResource(row.id === run.id || row.running ? '' : row.id, getRun)
  const detail = row.id === run.id ? run : resource.result?.data
  const summary = detail?.summary ?? row
  const errors = errorCount(summary, detail?.steps)
  const cost = detail || row.cost_usd !== 0 ? runCost(summary, detail?.steps) : resource.result?.error ? 'USD 0.000 · replay status unavailable' : 'Checking recorded answers…'
  return <tr className="clickable" onClick={event => { if (!(event.target as HTMLElement).closest('a,button')) choose() }}><td>{projectName(summary, (detail?.steps.extract as ExtractResult | undefined)?.doc)}</td><td><button className="text-button mono" onClick={choose}>{row.id}</button>{row.id === run.id && <span className="muted small"> · Open</span>}{row.running && <span className="muted small"> · Running…</span>}</td><td data-label="Updated">{updatedWords(row.updated)}</td><td className="num run-cost" data-label="Cost">{cost}</td><td className="num" data-label="Time (s)">{number(row.seconds)}</td><td className={`num ${errors ? 'negative' : ''}`} data-label="Steps with errors">{errors}</td></tr>
}

export default function Runs({ run, opened }: { run: RunData; opened: (id: string) => void }) {
  const runs = useResource('runs', getRuns)
  const config = useResource('config', getConfig)
  const [job, setJob] = useState<{ id: string; started: number } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [pollError, setPollError] = useState('')
  const [pollVersion, setPollVersion] = useState(0)
  const [seconds, setSeconds] = useState(0)
  const pending = useRef(false)
  useEffect(() => {
    if (!job) return
    const tick = setInterval(() => setSeconds((Date.now() - job.started) / 1000), 1000)
    const stop = pollRun(job.id, status => {
      setPollError('')
      if (status.state !== 'running') { setJob(null); opened(job.id) }
    }, setPollError)
    return () => { stop(); clearInterval(tick) }
  }, [job, opened, pollVersion])
  const start = async () => {
    if (pending.current || job) return
    pending.current = true; setBusy(true); setError('')
    const result = await startDemo(demoName())
    pending.current = false; setBusy(false)
    if (result.error) setError(result.error)
    else if (result.data) { setPollError(''); setSeconds(0); setJob({ id: result.data.id, started: Date.now() }) }
  }
  const tools = toolUsage(run)
  const issues = runIssues(run)
  const notes = runNotes(run)
  const extract = run.steps.extract as ExtractResult | undefined
  return <div className="stack"><section className="panel stack"><div className="inline spread"><h2>Saved runs</h2><button className="btn" disabled={busy || !!job} onClick={() => { void start() }}>{busy ? 'Starting…' : 'Run demo again'}</button></div>
    {error && <ErrorBlock error={error} retry={() => { void start() }} />}{job && <div className="stack"><p role="status">Running… {elapsed(seconds)} <span className="mono small muted">{job.id}</span></p>{pollError && <ErrorBlock error={pollError} retry={() => { setPollError(''); setPollVersion(value => value + 1) }} />}</div>}
    {!runs.result ? <Loading /> : !runs.result.data ? <ErrorBlock error={runs.result.error} retry={runs.retry} /> : !runs.result.data.length ? <Empty>No saved runs.</Empty> : <div className="table-wrap"><table><thead><tr><th>Project</th><th>Run id</th><th>Updated</th><th className="num">Cost</th><th className="num">Time (s)</th><th className="num">Steps with errors</th></tr></thead><tbody>{runs.result.data.map(row => <SavedRow key={row.id} row={row} run={run} choose={() => { if (row.running) { setPollError(''); setJob({ id: row.id, started: Date.now() }) } else window.location.hash = href(row.id, 'runs') }} />)}</tbody></table></div>}
    </section>
    <section className="panel stack"><h2>Open run · {projectName(run.summary, extract?.doc)} · <span className="mono">{run.id}</span></h2><p className="muted small">{runCost(run.summary, run.steps)}</p><div className="inline spread"><p className="muted small">{extract?.coverage ? `${extract.coverage.accounted} of ${extract.coverage.units} text units accounted for` : 'Extraction coverage unavailable.'}</p><p className="muted small">{!config.result ? 'Checking model…' : !config.result.data ? 'Model configuration unavailable.' : config.result.data.offline || !config.result.data.key_set ? 'Replay — no model' : `${config.result.data.model ?? 'Model unavailable'} · key set`}</p></div>{config.result?.error && <ErrorBlock error={config.result.error} retry={config.retry} />}
      {tools.length ? <div className="table-wrap"><table><thead><tr><th>Tool</th><th className="num">Calls</th><th className="num">Cost</th><th className="num">Seconds</th></tr></thead><tbody>{tools.map(row => <tr key={row.tool}><td>{row.tool}</td><td className="num" data-label="Calls">{row.calls}</td><td className="num" data-label="Cost">{usd(row.cost)}</td><td className="num" data-label="Seconds">{number(row.seconds)}</td></tr>)}</tbody></table></div> : <Empty>No tool-call accounting was saved.</Empty>}
    </section>
    <section className="panel stack"><h2>Run notes</h2>{notes.length ? notes.map(group => <details className="run-notes" key={group.step}><summary>{group.step} ({group.notes.length})</summary><ul className="assumptions">{group.notes.map((note, index) => <li key={index}>{note}</li>)}</ul></details>) : <Empty>No run notes recorded.</Empty>}</section>
    <section className="panel stack"><h2>Errors and skipped steps</h2>{run.summary.error && <p className="muted">{run.summary.error}</p>}{issues.length ? <ul className="run-issues">{issues.map(row => <li key={row.step}><span>{row.step}</span><p className="muted small">{row.reason}</p></li>)}</ul> : <Empty>No errors or skipped steps recorded.</Empty>}</section>
  </div>
}
