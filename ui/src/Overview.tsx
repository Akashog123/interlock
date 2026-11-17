import { Empty, ErrorBlock, Pill } from './components'
import InterfaceMap from './InterfaceMap'
import { bidMatrix, label, stepError, fileName, interfaceKey, labels, latestInterfaces, number, openItems, packages, runCost, signed, toolSteps, verdicts } from './derive'
import { href } from './router'
import type { DateRun, ExtractResult, LevelResult, PackageRecord, Reverify, RunData } from './types'

export default function Overview({ run, retry }: { run: RunData; retry: () => void }) {
  const rows = packages(run), interfaces = latestInterfaces(run), items = openItems(run)
  const records = toolSteps(run.steps).flatMap(([, step]) => 'package' in step && step.package ? [step.package] : []) as PackageRecord[]
  const extract = run.steps.extract as ExtractResult | undefined
  const dates = run.steps.dates as DateRun | undefined
  const audit = !stepError(run.steps.reverify) ? run.steps.reverify as Reverify | undefined : undefined
  const { bidders, packageNames: bidPackages } = bidMatrix(run)
  const award = (run.steps.level as LevelResult | undefined)?.award
  return <div className="stack">
    <div className="overview-top">
      <section className="panel map-panel"><div className="section-head"><h2>Interface map</h2><a className="text-button small" href={href(run.id, 'interfaces')}>View all</a></div>
        {stepError(run.steps.interfaces) ? <ErrorBlock error={stepError(run.steps.interfaces)!} retry={retry} /> : !interfaces.length ? <Empty>No interface results in this run.</Empty> : <InterfaceMap rows={interfaces} records={records} select={key => { window.location.hash = href(run.id, 'interfaces', { interface: key }) }} />}
      </section>
      <section className="panel"><div className="section-head"><h2>Needs a person</h2><span className="muted small">{items.length} open</span></div>
        {items.length ? <ul className="needs-list">{items.slice(0, 5).map(item => <li key={item.key}><a href={item.requirement && item.step ? href(run.id, 'compliance', { step: item.step, req: item.requirement }) : item.key.startsWith('interface:') ? href(run.id, 'interfaces', { interface: item.key.slice(10) }) : href(run.id, 'needs', { item: item.key })}><span className="need-title">{item.title}</span><span className="need-location">{item.where} · {item.tool}</span></a></li>)}</ul> : <Empty>No open human checks.</Empty>}
        <a className="text-button small view-all" href={href(run.id, 'needs')}>View all</a>
      </section>
    </div>
    <section className="panel"><div className="section-head"><h2>Packages</h2><span className="muted small">{rows.length} packages</span></div>
      {!rows.length ? <Empty>No supplier documents in this run.</Empty> : <div className="table-wrap"><table className="package-table"><thead><tr><th>Package</th><th>Type</th><th>Supplier document</th><th className="num">Requirements</th>{verdicts.map(verdict => <th className="num" key={verdict}>{labels[verdict]}</th>)}<th>Interfaces</th></tr></thead><tbody>
        {rows.map(row => {
          if (row.data.error) return <tr key={row.step}><td colSpan={9}><ErrorBlock error={row.data.error} retry={retry} /></td></tr>
          const target = href(run.id, 'compliance', { pkg: row.name, step: row.step })
          const related = interfaces.filter(item => item.from_package === row.name || item.to_package === row.name)
          return <tr className="clickable" key={row.step} onClick={event => { if (!(event.target as HTMLElement).closest('a')) window.location.hash = target }}><td><a href={target}>{row.name}</a></td><td data-label="Type">{row.type === 'ats' ? label(row.type) : row.type}</td><td className="doc-cell"><span className="mono">{fileName(row.doc)}</span>{row.replaces && <p className="muted small">replaces {row.replaces}</p>}{row.data.error && <ErrorBlock error={row.data.error} retry={retry} />}</td><td className="num" data-label="Requirements">{row.requirements}</td>{verdicts.map(verdict => <td data-label={labels[verdict]} className={`num ${verdict === 'deviates' && row.counts[verdict] > 0 ? 'negative' : ''}`} key={verdict}>{row.counts[verdict]}</td>)}<td><div className="interface-states">{related.length ? <a href={href(run.id, 'interfaces', { interface: interfaceKey(related.find(item => item.state === 'INVESTIGATE') ?? related[0]) })}><Pill value={related.some(item => item.state === 'INVESTIGATE') ? 'INVESTIGATE' : related.some(item => item.state === 'INDETERMINATE') ? 'INDETERMINATE' : 'PASS'} /></a> : <span className="missing">—</span>}</div></td></tr>
        })}
      </tbody></table></div>}
      {bidders.length > 0 && <p className="bid-summary"><a className="text-button small" href={href(run.id, 'bids')}>{bidders.length} bids{bidPackages.length ? ` for ${bidPackages.join(', ')}` : ''} · {award?.state === 'recommend' ? `recommend ${award.bidder}` : 'award needs a person'}</a></p>}
    </section>
    <section className="panel run-strip" aria-label="Run accounting">
      <div><p className="strip-label">Requirements extracted</p>{extract?.error ? <ErrorBlock error={extract.error} retry={retry} /> : <p className="strip-value">{extract?.coverage ? `${extract.coverage.accounted} of ${extract.coverage.units} text units accounted for` : <span className="missing">—</span>}</p>}</div>
      <div><p className="strip-label">Run cost</p><p className="strip-value">{runCost(run.summary, run.steps)}</p></div>
      <div><p className="strip-label">Run time</p><p className="strip-value">{number(run.summary.seconds)}{run.summary.seconds != null && ' seconds'}</p></div>
      <div><p className="strip-label">Quotes re-found</p><p className={`strip-value ${!audit ? 'muted' : audit.found < audit.total ? 'negative' : ''}`}>{audit ? `${audit.found} of ${audit.total}` : 'not checked'}</p>{stepError(run.steps.reverify) && <ErrorBlock error={stepError(run.steps.reverify)!} retry={retry} />}</div>
      <div><p className="strip-label">Dates</p>{dates?.error ? <ErrorBlock error={dates.error} retry={retry} /> : dates?.results.length ? dates.results.map(row => <div key={row.item} className="strip-value"><Pill value={row.state} /><p>{row.item} · {signed(row.spare_days_min)} to {signed(row.spare_days_max)} spare days</p></div>) : <p className="muted">No date results.</p>}</div>
    </section>
  </div>
}
