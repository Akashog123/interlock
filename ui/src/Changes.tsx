import { useState } from 'react'
import { Empty, ErrorBlock, Pill, Value } from './components'
import { label, interfaceKey, revisions, signed, stepError, wordDiff, words } from './derive'
import { href } from './router'
import type { ChangeResult, DateRun, RunData } from './types'

function Revision({ run, revision, retry }: { run: RunData; revision: ReturnType<typeof revisions>[number]; retry: () => void }) {
  const [unchanged, setUnchanged] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const data: ChangeResult = revision.data
  const hidden = data.repointed?.filter(row => row.status === 'unchanged').length ?? 0
  const repointed = data.repointed?.filter(row => unchanged || row.status !== 'unchanged') ?? []
  const handoff = data.addendum_like || !data.same_document
  return <section className="panel stack">
    <header className="stack"><h2><span className="mono">{revision.old ?? 'Old document unavailable'}</span> → <span className="mono">{revision.new ?? 'New document unavailable'}</span></h2>{!handoff && !data.error && <p className="muted small">{revision.counts}</p>}</header>
    {data.error ? <ErrorBlock error={data.error} retry={retry} /> : handoff ? <div className="warning-notice" role="status">{data.needs_human.length ? data.needs_human.map(text => <p key={text}>{text}</p>) : <p>Needs a person: confirm these documents and the revision instructions before reviewing changes.</p>}</div> : <>
      {(!revision.old || !revision.new) && <p className="muted small">Needs a person: revision source file names were not saved with this run.</p>}
      <div><h3>Changes</h3>{!data.changes.length ? <Empty>No text changes recorded.</Empty> : <ul className="change-list">{data.changes.slice(0, expanded ? undefined : 6).map((change, index) => <li key={index} className="change-row"><div className="inline spread"><span className="pill">{words(change.class)}{change.requirement ? ' Requirement' : ''}</span><span className="muted small">Page {change.old?.page ?? '—'} → {change.new?.page ?? '—'}</span></div><p className="diff-text">{wordDiff(change).map((part, index) => <span key={index}>{index > 0 && ' '}{part.kind === 'removed' ? <del>{part.text}</del> : part.kind === 'added' ? <ins>{part.text}</ins> : part.text}</span>)}</p></li>)}</ul>}{data.changes.length > 6 && <button className="text-button small" onClick={() => setExpanded(value => !value)}>{expanded ? 'Show fewer' : `View all ${data.changes.length} changes`}</button>}</div>
      <div className="stack"><div className="inline spread"><h3>Re-pointed findings and requirements</h3><button className="text-button small" aria-pressed={unchanged} onClick={() => setUnchanged(value => !value)}>{unchanged ? `Hide unchanged (${hidden})` : `Show unchanged (${hidden})`}</button></div>{repointed.length ? <div className="table-wrap"><table><thead><tr><th>Id</th><th className="num">Old page</th><th className="num">New page</th><th>Status</th></tr></thead><tbody>{repointed.map(row => <tr key={row.id}><td className="mono">{row.id}</td><td className="num" data-label="Old page">{row.old_page}</td><td className="num" data-label="New page"><Value value={row.new_page} /></td><td>{row.status === 'stale' || row.status === 'removed' ? <span className={`pill ${row.status === 'stale' ? 'warn' : 'neg'}`}>{row.status}</span> : <span className={row.status === 'unchanged' ? 'muted' : ''}>{row.status}</span>}</td></tr>)}</tbody></table></div> : <Empty>No moved, stale or removed findings.</Empty>}</div>
      <div className="stack"><h3>Screens re-run</h3>{!data.rerun.length ? <p className="muted small">No screens re-run for this revision.</p> : <ul className="rerun-list">{data.rerun.map(row => { const verified = row.inputs.every(input => input.cite.verified); return <li key={interfaceKey(row)}><a href={href(run.id, 'interfaces', { revision: revision.key, interface: interfaceKey(row) })}>{label(row.rule)} · {row.from_package} → {row.to_package}</a><Pill value={verified ? row.state : 'INDETERMINATE'} /><span className="num"><Value value={verified ? row.result : null} /> / <Value value={verified ? row.limit : null} />{row.rule === 'fault_duty' && ' kA'}</span></li> })}</ul>}{data.untouched.length > 0 && <p className="muted small">Unchanged: {data.untouched.map(key => `${label(key.split(':')[0])} ${key.split(':')[1]?.replace('->', '→') ?? ''}`).join(', ')}</p>}</div>
    </>}
  </section>
}

export default function Changes({ run, retry }: { run: RunData; retry: () => void }) {
  const rows = revisions(run)
  const dates = run.steps.dates as DateRun | undefined
  return <div className="stack">{rows.length ? rows.map(revision => <Revision key={revision.key} run={run} revision={revision} retry={retry} />) : <section className="panel"><Empty>No revisions recorded in this run.</Empty></section>}
    <section className="panel stack"><h2>Date consequence</h2>{stepError(dates) ? <ErrorBlock error={stepError(dates)!} retry={retry} /> : !dates?.results.length ? <Empty>No date consequences recorded.</Empty> : dates.results.map(row => <article className="date-item stack" key={row.item}><div className="inline spread"><h3>{row.item}</h3><Pill value={row.state} /></div><p>Order by <time dateTime={row.order_by_earliest}>{row.order_by_earliest}</time> to <time dateTime={row.order_by_latest}>{row.order_by_latest}</time></p><p>{signed(row.spare_days_min)} to {signed(row.spare_days_max)} spare days</p><p className="muted small">{row.calc}</p></article>)}</section>
  </div>
}
