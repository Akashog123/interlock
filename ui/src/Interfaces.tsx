import { useEffect, useRef, useState } from 'react'
import InterfaceMap from './InterfaceMap'
import { Empty, ErrorBlock, Modal, PageImage, Pill, Value } from './components'
import { label, stepError, fileName, interfaceKey, latestInterfaces, number, signed, studyRequest, toolSteps } from './derive'
import { href } from './router'
import type { Cite, PackageRecord, RunData } from './types'

const descriptions = { fault_duty: 'Fault duty: transformer let-through current vs switchboard short-circuit rating', voltage_match: 'Voltage match: source voltage, phases and frequency vs connected equipment', secondary_protection: 'Secondary protection: transformer current vs main breaker rating', ups_bypass: 'UPS bypass: source supply vs bypass requirements', chiller_feeder: 'Chiller feeder: circuit ampacity and protection vs equipment ratings', generator_ats: 'Generator to transfer switch: matching supply, continuous current and withstand and closing rating', ground_fault: 'Ground-fault protection: main disconnect equipment protection screening' }
export default function Interfaces({ run, query, retry }: { run: RunData; query: URLSearchParams; retry: () => void }) {
  const revision = query.get('revision') ?? undefined
  const rows = latestInterfaces(run, revision)
  const lastSelection = useRef(query.get('interface'))
  const listScroll = useRef(0)
  const selected = rows.find(row => interfaceKey(row) === query.get('interface')) ?? rows.find(row => interfaceKey(row) === lastSelection.current) ?? rows.find(row => row.state === 'INVESTIGATE') ?? rows[0]
  const [page, setPage] = useState<Cite | null>(null)
  const [copy, setCopy] = useState('')
  const request = studyRequest(run, revision)
  const records = toolSteps(run.steps).flatMap(([, step]) => 'package' in step && step.package ? [step.package] : []) as PackageRecord[]
  const choose = (key: string) => { listScroll.current = window.scrollY; lastSelection.current = key; window.location.hash = href(run.id, 'interfaces', { ...(revision ? { revision } : {}), interface: key }) }
  const layout = useRef<HTMLDivElement>(null)
  const requested = query.get('interface')
  const previousSelection = useRef(requested)
  useEffect(() => {
    if (matchMedia('(max-width:640px)').matches && previousSelection.current !== requested) {
      if (requested) layout.current?.querySelector<HTMLElement>('.back-link')?.focus()
      else { layout.current?.querySelector<HTMLElement>('.edge-button[aria-pressed=true]')?.focus({ preventScroll: true }); window.scrollTo({ top: listScroll.current }) }
    }
    previousSelection.current = requested
  }, [requested])
  const download = () => {
    const url = URL.createObjectURL(new Blob([request], { type: 'text/plain;charset=utf-8' }))
    const anchor = document.createElement('a'); anchor.href = url; anchor.download = 'study-update-request.txt'; anchor.click(); URL.revokeObjectURL(url)
  }
  return <div className="stack">
    {revision && <p className="muted small">Screenings after the selected revision. <a className="text-button" href={href(run.id, 'interfaces')}>Return to latest screenings</a></p>}
    <div ref={layout} className={`interface-layout ${query.has('interface') ? 'phone-detail' : ''}`}>
      <div className="stack interface-left"><section className="panel map-panel"><div className="section-head"><h2>Interface map</h2><span className="muted small">Latest screening</span></div>
        {stepError(run.steps.interfaces) ? <ErrorBlock error={stepError(run.steps.interfaces)!} retry={retry} /> : rows.length ? <InterfaceMap rows={rows} records={records} selected={selected && interfaceKey(selected)} select={choose} /> : <Empty>No connections have been screened.</Empty>}
        {toolSteps(run.steps).filter(([key, data]) => key.startsWith('changes') && stepError(data)).map(([key, data]) => <ErrorBlock key={key} error={stepError(data)!} retry={retry} />)}
      </section>
    <section className="panel"><div className="section-head"><h2>All interfaces</h2><span className="muted small">{rows.length} results</span></div>{!rows.length ? <Empty>No interface results in this run.</Empty> : <div className="table-wrap"><table><thead><tr><th>Rule</th><th>Connection</th><th>State</th><th className="num">Result / limit</th><th className="num">Margin</th></tr></thead><tbody>{rows.map(row => <tr className="clickable" aria-selected={interfaceKey(row) === (selected && interfaceKey(selected))} key={interfaceKey(row)} onClick={event => { if (!(event.target as HTMLElement).closest('a')) choose(interfaceKey(row)) }}><td><a href={href(run.id, 'interfaces', { ...(revision ? { revision } : {}), interface: interfaceKey(row) })}>{label(row.rule)}</a></td><td>{row.from_package} → {row.to_package}</td><td><Pill value={row.state} /></td><td className="num" data-label="Result / limit"><Value value={row.result} /> / <Value value={row.limit} />{['fault_duty', 'generator_ats'].includes(row.rule) && ' kA'}</td><td className={`num ${row.margin_pct == null ? 'missing' : ''}`} data-label="Margin">{signed(row.margin_pct)}{row.margin_pct != null && '%'}</td></tr>)}</tbody></table></div>}</section>
      </div>
      <section className="panel calc-card stack" aria-label="Selected interface calculation">
        <a className="back-link text-button small" href={href(run.id, 'interfaces', revision ? { revision } : {})}>← Back to interfaces</a>
        {!selected ? <Empty>Select an interface to inspect its inputs.</Empty> : <>
          <div className="inline spread"><h2>{label(selected.rule)}</h2><Pill value={selected.state} /></div>
          <p>{descriptions[selected.rule]}</p><p className="muted small">{selected.from_package} → {selected.to_package}{selected.revision && ` · ${selected.revision}`}</p>
          <div className="calc-values"><div><p className="muted small">Result / limit{['fault_duty', 'generator_ats'].includes(selected.rule) ? ' · kA' : ''}</p><p className="calc-value"><Value value={selected.result} /> <small>/ <Value value={selected.limit} /></small></p></div><div><p className="muted small">Margin</p><p className={`calc-value ${selected.margin_pct == null ? 'missing' : ''}`}>{signed(selected.margin_pct)}{selected.margin_pct != null && <small>%</small>}</p></div></div>
          <p className="calc-line">{selected.calc || 'No calculation is available; a person must confirm the inputs.'}</p>
          <div><h3>Inputs and evidence</h3>{selected.inputs.length ? selected.inputs.map((input, index) => <div className="input-row" key={`${input.package}:${input.name}:${index}`}><div className="inline spread"><span>{input.package} · {label(input.name)}</span><span>{input.cite.verified ? `${number(input.value)} ${input.unit}` : <span className="muted">Needs a person</span>}</span></div>{input.cite.verified ? <><blockquote>“{input.cite.quote}”</blockquote><div className="inline spread"><p className="input-meta"><span className="mono">{fileName(input.cite.doc)}</span> · page {input.cite.page}</p><button className="btn" onClick={() => setPage(input.cite)}>Show page</button></div></> : <p className="muted small">Quote has not been verified; confirm this input.</p>}</div>) : <Empty>No verified inputs were supplied.</Empty>}</div>
          {selected.assumptions.length > 0 && <><h3>Assumptions</h3><ul className="assumptions">{selected.assumptions.map((text, index) => <li key={index}>{text}</li>)}</ul></>}
          {selected.action && <p>{selected.action}</p>}
          {selected.state === 'INDETERMINATE' && <div><h3>Needs a person</h3>{selected.needs.length ? <ul className="assumptions">{selected.needs.map(text => <li key={text}>{text}</li>)}</ul> : <p className="muted small">Confirm the missing or ambiguous inputs before using this screening.</p>}</div>}
        </>}
      </section>
    </div>
    <section className="panel stack" id="study-request"><div className="inline spread"><h2>Study-update request</h2>{request && <div className="inline"><span className="copy-stamp" role="status">{copy}</span><button className="btn primary" onClick={async () => { try { await navigator.clipboard.writeText(request); setCopy('Copied') } catch { setCopy('Copy unavailable. Download the request instead.') } }}>Copy request</button><button className="btn" onClick={download}>Download .txt</button></div>}</div>{request ? <pre className="request-text">{request}</pre> : <Empty>No interface currently calls for a study-update request.</Empty>}</section>

    {page && <Modal title="Document page" close={() => setPage(null)} drawer><PageImage cite={page} title="Verified input" /></Modal>}
  </div>
}
