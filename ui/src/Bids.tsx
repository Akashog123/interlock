import { useEffect, useRef, useState } from 'react'
import './vendor/charts.js'
import { Empty, ErrorBlock, Modal, PageImage, Pill } from './components'
import { bidMatrix, fileName, findingTarget, number, priceGroups, reasonParts, stepError, words } from './derive'
import { href } from './router'
import type { Bid, Cite, LevelResult, RunData } from './types'

function Prices({ bids, unit, recommended, show }: { bids: Bid[]; unit: string; recommended?: string | null; show: (cite: Cite) => void }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!ref.current) return
    window.Charts.barList(ref.current, bids.map(bid => ({ label: `Bidder ${bid.bidder}`, value: bid.price!.value })), { thin: true, colour: 'var(--chart-2)', format: value => `${unit} ${number(value)}` })
    const rows = ref.current.querySelectorAll('li')
    rows.forEach((row, index) => { const bar = row.lastElementChild as HTMLElement | null; if (bar) bar.style.background = bids[index].bidder === recommended ? 'var(--chart-1)' : 'var(--chart-2)' })
  }, [bids, unit, recommended])
  return <div className="stack price-group"><h3>{unit}</h3><div ref={ref} className="bid-bars" aria-hidden="true" /><ul className="price-evidence">{bids.map(bid => <li key={bid.bidder}><span>Bidder {bid.bidder}{bid.bidder === recommended && <span className="muted small"> · Recommended</span>}</span><span className="price-amount">{unit} {number(bid.price!.value)}</span><button className="text-button small" onClick={() => show(bid.price!.cite)}><span className="mono">{fileName(bid.doc)}</span> · page {bid.price!.cite.page}</button></li>)}</ul></div>
}
function Reason({ run, text, show }: { run: RunData; text: string; show: (cite: Cite) => void }) {
  return <li className="award-reason">{reasonParts(run, text).map((part, index) => part.cite ? <div className="reason-cite stack" key={index}><blockquote>“{part.cite.quote}”</blockquote><div className="inline spread"><span className="small muted"><span className="mono">{fileName(part.cite.doc)}</span> · page {part.cite.page}</span><button className="text-button small" onClick={() => show(part.cite!)}>Show page</button></div>{!part.cite.verified && <p className="muted small">Needs a person: this quote has no verified citation in the saved run.</p>}</div> : <span key={index}>{part.text}</span>)}</li>
}
export default function Bids({ run, retry }: { run: RunData; retry: () => void }) {
  const [onlyDifferences, setOnlyDifferences] = useState(true)
  const [page, setPage] = useState<Cite | null>(null)
  const matrix = bidMatrix(run)
  const level = run.steps.level as LevelResult | undefined
  const award = level?.award
  const prices = priceGroups(run)
  const rows = matrix.rows.filter(row => !onlyDifferences || row.difference)
  const hidden = matrix.rows.length - rows.length
  return <div className="stack">
    <div className="bids-top"><section className="panel stack"><h2>{award?.state === 'recommend' && award.bidder ? `Recommend bidder ${award.bidder}` : 'Needs a person'}</h2>{stepError(level) ? <ErrorBlock error={stepError(level)!} retry={retry} /> : award ? <><ul className="award-reasons">{award.reasons.map((text, index) => <Reason key={index} run={run} text={text} show={setPage} />)}</ul>{award.state === 'needs_human' && <div className="stack"><h3>Open items</h3>{award.open_items.length ? <ul className="assumptions">{award.open_items.map((text, index) => <li key={index}>{text}</li>)}</ul> : <p className="muted small">Review the reasons above before making an award.</p>}</div>}<p className="confidence">Confidence {number(award.confidence)}</p></> : <Empty>No award decision recorded.</Empty>}</section>
      <section className="panel stack"><h2>Price comparison</h2>{stepError(run.steps.bids) ? <ErrorBlock error={stepError(run.steps.bids)!} retry={retry} /> : <>{prices.groups.length > 1 && <p className="muted small">Different printed currencies or units are shown on separate scales.</p>}{prices.groups.map(group => <Prices key={group.unit} {...group} recommended={award?.state === 'recommend' ? award.bidder : null} show={setPage} />)}{prices.unpriced.map(bid => <div className="unpriced stack" key={bid.bidder}><div className="inline spread"><span>Bidder {bid.bidder}</span><Pill value="needs_human" /></div><p className="muted small">{bid.price ? 'Price quote is unverified, or its amount or unit is unavailable.' : 'No price was supplied.'} <span className="mono">{fileName(bid.doc)}</span></p></div>)}{!prices.groups.length && !prices.unpriced.length && <Empty>No bids recorded.</Empty>}</>}</section></div>
    <section className="panel stack"><div className="inline spread"><h2>Leveling matrix</h2><a className="btn" href={`/api/runs/${encodeURIComponent(run.id)}/report.xlsx`}>Export to Excel</a></div><div className="inline spread"><nav className="tabs" aria-label="Leveling rows"><button aria-pressed={!onlyDifferences} onClick={() => setOnlyDifferences(false)}>All rows</button><button aria-pressed={onlyDifferences} onClick={() => setOnlyDifferences(true)}>Only differences</button></nav><p className="muted small">{hidden} rows hidden</p></div>
      {stepError(level) ? <ErrorBlock error={stepError(level)!} retry={retry} /> : !rows.length ? <Empty>{matrix.rows.length ? 'No differences between the recorded bids.' : 'No requirements were leveled.'}</Empty> : <div className="table-wrap matrix-wrap"><table className="level-matrix"><thead><tr><th>Shared gap</th><th>Requirement</th>{matrix.bidders.map(bidder => <th key={bidder}>Bidder {bidder}</th>)}</tr></thead><tbody>{rows.map(row => <tr key={row.requirement_id}><td className="shared-gap">{row.shared_gap ? <span className="pill warn">No bidder meets this</span> : <span className="sr-only">No shared gap</span>}</td><td><details><summary><span className="mono muted">{row.requirement_id}</span> {row.requirement ? words(row.requirement.parameter) : 'Requirement unavailable'}</summary><p className="muted small">{row.requirement?.verified ? `“${row.requirement.quote}”` : 'Needs a person: no verified requirement quote recorded.'}</p></details></td>{matrix.bidders.map(bidder => { const finding = row.cells.find(cell => cell.bidder === bidder)?.finding; return <td key={bidder} data-label={`Bidder ${bidder}`}>{finding ? <a className="matrix-cell" href={href(run.id, 'compliance', findingTarget(run, finding))} aria-label={`${row.requirement_id}, bidder ${bidder}: ${finding.verdict === 'needs_human' ? 'Needs a person' : finding.verdict}`}>{finding.verdict === 'complies' ? <span className="muted">complies</span> : <Pill value={finding.verdict} />}</a> : <span className="missing">—</span>}</td> })}</tr>)}</tbody></table></div>}
    </section>
    {page && <Modal title="Document page" close={() => setPage(null)} drawer><PageImage cite={page} title="Bid evidence" /></Modal>}
  </div>
}
