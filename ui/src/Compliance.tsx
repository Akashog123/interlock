import { useEffect, useRef, useState } from 'react'
import { saveReview } from './api'
import { complianceRows, fileName, findingKey, label, latestReview, problemsFirst, updatedWords, verdicts } from './derive'
import { href } from './router'
import { reviewerLabel, useReviewer, validName } from './reviewer'
import { ReviewerName } from './components/reviewer-name'
import type { Cite, ExtractResult, Finding, Requirement, Review, RunData, Verdict } from './types'
import { FileRef, PageImage, Quote, ShowPage } from './components/evidence'
import { ListDetail, StatFilter } from './components/layout'
import { listRow } from './lib/list-row'
import { PageHeader } from './components/page-header'
import { EmptyState, ErrorState } from './components/states'
import { Confidence, StatusBadge, StatusLegend } from './components/status'
import { statuses, verdictStates } from './lib/status'
import { Button } from './components/ui/button'
import { Card, CardHeader } from './components/ui/card'
import { Dialog } from './components/ui/dialog'
import { Label, NativeSelect, Textarea } from './components/ui/form'

function DocumentEvidence({ title, cite, missing, confidence }: { title: string; cite?: Cite | null; missing: string; confidence?: number | null }) {
  // Subgrid rows keep both page images on one line when the cards sit side by side.
  return <Card className="grid content-start gap-3 @min-[700px]:row-span-3 @min-[700px]:grid-rows-subgrid">
    <CardHeader title={title} meta={cite && <><FileRef doc={cite.doc} page={cite.page} />
      {confidence !== undefined && <Confidence value={confidence} />}</>} className="mb-0" />
    {cite ? <><PageImage cite={cite} /><div className="grid content-start gap-3">
      <Quote cite={cite} page={false} />{cite.verified && <div><ShowPage cite={cite} /></div>}
    </div></> : <EmptyState>{missing}</EmptyState>}
  </Card>
}

function FindingDetail({ run, step, finding, requirement, reviewed }: {
  run: RunData; step: string; finding: Finding; requirement?: Requirement; reviewed: (review: Review) => void
}) {
  const [override, setOverride] = useState(false)
  const [verdict, setVerdict] = useState<Verdict>('needs_human')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pending = useRef(false)
  const reviewer = useReviewer()
  const named = validName(reviewer)
  const key = findingKey(step, finding.requirement_id)
  const history = run.reviews.filter(review => review.key === key)
  const submit = async (decision: 'accept' | 'override') => {
    if (pending.current || !named || (decision === 'override' && !reason.trim())) return
    pending.current = true
    setBusy(true)
    setError('')
    const note = decision === 'override' ? `${verdict}: ${reason.trim()}` : ''
    const result = await saveReview(run.id, { key, decision, note, reviewer })
    setBusy(false)
    pending.current = false
    if (result.error) setError(result.error)
    else if (result.data) {
      reviewed(result.data)
      setOverride(false)
      setReason('')
    }
  }
  const supplier = finding.verdict === 'missing' ? null : finding.evidence
  const missing = finding.verdict === 'missing'
    ? `Not found in ${fileName(finding.doc)}; confirm it is not in another volume`
    : 'Needs a person: no verified supplier evidence was supplied.'
  return <div className="@container grid min-w-0 gap-3">
    <Card aria-label="Selected finding" className="grid gap-3">
      <CardHeader title={<span className="flex flex-wrap items-center gap-2">
        <StatusBadge value={finding.verdict} />
        <span className="font-mono text-xs text-muted-foreground">{finding.requirement_id}</span>
        {requirement && label(requirement.parameter)}
      </span>} meta={<><Confidence value={finding.confidence} /><span>· decided by {finding.decided_by === 'none'
        ? 'none (needs a person)' : finding.decided_by}</span></>} className="mb-0" />
      {/* decided_by already says the model judged it; drop the repeated machine prefix. */}
      <p>{finding.reason.replace(/^model reading: \w+;\s*/, '')}</p>
      {finding.needs.length > 0 && <div className="grid gap-2">
        <h3>What to check</h3>
        <ul className="list-disc space-y-1 pl-4">{finding.needs.map(text => <li key={text}>{text}</li>)}</ul>
      </div>}
      {error && !override && <ErrorState error={error} retry={() => { void submit('accept') }} />}
      <ReviewerName />
      <div className="flex flex-wrap gap-3">
        <Button disabled={busy || !named} onClick={() => { void submit('accept') }}>{busy && !override ? 'Saving…' : 'Accept'}</Button>
        <Dialog open={override} onOpenChange={open => { if (!busy) { setError(''); setOverride(open) } }}
          title="Override finding" trigger={<Button disabled={busy || !named}>Override…</Button>}>
          <form className="grid gap-3" onSubmit={event => { event.preventDefault(); void submit('override') }}>
            <Label htmlFor="new-verdict">New verdict</Label>
            <NativeSelect id="new-verdict" value={verdict} onChange={event => setVerdict(event.target.value as Verdict)}>
              {verdicts.map(value => <option value={value} key={value}>{statuses[value].label}</option>)}
            </NativeSelect>
            <Label htmlFor="override-reason">Reason (required)</Label>
            <Textarea id="override-reason" required maxLength={1900} value={reason}
              onChange={event => setReason(event.target.value)} />
            {error && <p role="alert" className="text-negative">{error}</p>}
            <Button type="submit" disabled={busy || !reason.trim()}>{busy ? 'Saving…' : 'Save override'}</Button>
          </form>
        </Dialog>
      </div>
      {history.length > 0 && <div className="grid gap-2 border-t border-rule pt-3">
        <h3>Reviews</h3>
        <ul className="space-y-2 text-xs text-muted-foreground">{history.map((review, index) =>
          <li key={`${review.time}:${index}`}>
            <p>{reviewerLabel(review)} · <time dateTime={review.time}>{updatedWords(review.time)}</time>
              {' · '}{review.decision}</p>
            {review.note && <p>{review.note}</p>}
          </li>)}</ul>
      </div>}
    </Card>
    <div className="grid min-w-0 gap-3 @min-[700px]:grid-cols-2 @min-[700px]:grid-rows-[auto_auto_1fr]">
      <DocumentEvidence title="Specification" cite={requirement} confidence={requirement?.confidence ?? null}
        missing="Needs a person: the source requirement is missing from this run." />
      <DocumentEvidence title="Supplier document" cite={supplier} missing={missing} />
    </div>
  </div>
}

export default function Compliance({ run, query, retry, reviewed }: {
  run: RunData; query: URLSearchParams; retry: () => void; reviewed: (review: Review) => void
}) {
  const rows = complianceRows(run)
  const current = rows.find(row => row.step === query.get('step')) ?? rows.find(row => row.name === query.get('pkg')) ?? rows[0]
  const filter = verdicts.find(value => value === query.get('verdict'))
  const findings = problemsFirst(current?.data.findings.filter(finding => !filter || finding.verdict === filter) ?? [])
  const [compliesOpen, setCompliesOpen] = useState<string>()
  const lastSelection = useRef({ step: current?.step, requirement: query.get('req') })
  const selected = findings.find(finding => finding.requirement_id === query.get('req'))
    ?? findings.find(finding => lastSelection.current.step === current?.step
      && finding.requirement_id === lastSelection.current.requirement) ?? findings[0]
  // Compliant rows fold away behind a toggle while there are problems to look at, unless one is selected.
  const complying = findings.filter(finding => finding.verdict === 'complies').length
  const foldable = !filter && complying > 0 && complying < findings.length
  const folded = foldable && compliesOpen !== current?.step && selected?.verdict !== 'complies'
  const shown = folded ? findings.filter(finding => finding.verdict !== 'complies') : findings
  const extract = run.steps.extract as ExtractResult | undefined
  const requirements = new Map((extract?.requirements ?? []).map(row => [row.id, row]))
  const queryFor = (extra: Record<string, string> = {}) => ({
    step: current?.step ?? '', pkg: current?.name ?? '', ...(filter ? { verdict: filter } : {}), ...extra,
  })
  const workspace = useRef<HTMLDivElement>(null)
  const listScroll = useRef(0)
  const requested = query.get('req')
  const previous = useRef(requested)
  const select = (id: string) => {
    listScroll.current = window.scrollY
    lastSelection.current = { step: current?.step, requirement: id }
    window.location.hash = href(run.id, 'compliance', queryFor({ req: id }))
  }
  useEffect(() => {
    if (previous.current === requested) return
    const back = workspace.current?.querySelector<HTMLElement>('[data-back]')
    if (requested && back?.getClientRects().length) back.focus()
    if (!requested) {
      workspace.current?.querySelector<HTMLElement>('[role=option][aria-selected=true]')?.focus({ preventScroll: true })
      window.scrollTo({ top: listScroll.current })
    }
    previous.current = requested
  }, [requested])
  const finding = current ? `${current.name} · ${fileName(current.doc)}: ${current.counts.deviates} deviates, `
    + `${current.counts.needs_human} need a person` : 'Supplier evidence against each specification requirement.'
  if (!current) return <><PageHeader title="Compliance" finding={finding} run={run} />
    <Card><EmptyState>No submittal steps in this run.</EmptyState></Card></>
  return <>
    <PageHeader title="Compliance" finding={finding} run={run} />
    <div className="grid gap-3" ref={workspace}>
      {extract?.coverage && <p className="text-xs text-muted-foreground">Specification: {extract.coverage.accounted} of
        {' '}{extract.coverage.units} text units accounted for · {extract.coverage.requirements} requirements</p>}
      <div className="grid min-w-0 gap-2">
        <Label htmlFor="supplier-document">Supplier document</Label>
        <NativeSelect id="supplier-document" value={current.step} title={`${current.name} · ${fileName(current.doc)}`}
          onChange={event => {
            const row = rows.find(row => row.step === event.target.value)!
            window.location.hash = href(run.id, 'compliance', { step: row.step, pkg: row.name })
          }}>
          {rows.map(row => <option key={row.step} value={row.step}>{row.name} · {fileName(row.doc)}</option>)}
        </NativeSelect>
      </div>
      <div role="group" className="grid grid-cols-2 gap-3 sm:grid-cols-4" aria-label="Filter findings by verdict">
        {verdicts.map(value => <StatFilter key={value} label={statuses[value].label} value={current.counts[value]}
          pressed={filter === value} onClick={() => {
            const next: Record<string, string> = filter === value ? {} : { verdict: value }
            window.location.hash = href(run.id, 'compliance', { step: current.step, pkg: current.name, ...next })
          }} />)}
      </div>
      <StatusLegend values={verdictStates} />
      {current.data.error ? <Card><ErrorState error={current.data.error} retry={retry} /></Card> : <ListDetail
        selected={!!requested && !!selected} backHref={href(run.id, 'compliance', queryFor())} backLabel="Back to requirements"
        list={<Card className="overflow-hidden p-0" aria-label="Requirements">
          <div className="px-4 pt-3"><CardHeader title="Requirements" meta={<>
            {findings.length} {filter ? statuses[filter].label.toLowerCase() : 'findings'}
            {filter && <Button asChild variant="link" size="sm">
              <a href={href(run.id, 'compliance', { step: current.step, pkg: current.name })}>Show all</a>
            </Button>}
          </>} /></div>
          {!findings.length ? <div className="p-4"><EmptyState>No findings match this filter.</EmptyState></div>
            : <><div role="listbox" aria-label="Requirement findings">{shown.map((finding, index) => {
              const requirement = requirements.get(finding.requirement_id)
              const review = latestReview(run.reviews, findingKey(current.step, finding.requirement_id))
              return <button className={listRow(selected?.requirement_id === finding.requirement_id)} role="option"
                aria-selected={selected?.requirement_id === finding.requirement_id} key={finding.requirement_id}
                tabIndex={selected?.requirement_id === finding.requirement_id ? 0 : -1}
                onClick={() => select(finding.requirement_id)} onKeyDown={event => {
                  const moves: Record<string, number> = { ArrowUp: index - 1, ArrowDown: index + 1, Home: 0, End: shown.length - 1 }
                  if (!(event.key in moves)) return
                  event.preventDefault()
                  const nextIndex = Math.max(0, Math.min(shown.length - 1, moves[event.key]))
                  // Selection follows focus only where the detail pane sits beside the list; on phones Enter opens it.
                  if (matchMedia('(min-width: 781px)').matches) select(shown[nextIndex].requirement_id)
                  ;(event.currentTarget.parentElement?.children[nextIndex] as HTMLElement)?.focus()
                }}>
                <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="font-mono text-xs text-muted-foreground">{finding.requirement_id}</span>
                  <span className="min-w-[8rem] flex-1 truncate">
                    {requirement ? label(requirement.parameter) : 'Requirement unavailable'}
                  </span>
                  <StatusBadge value={finding.verdict} />
                  {(review?.decision === 'accept' || review?.decision === 'override') && <span
                    data-review-mark className="text-xs text-muted-foreground">
                    {review.decision === 'override' ? 'Overridden' : 'Reviewed'}
                  </span>}
                </span>
                <span className="truncate text-xs text-muted-foreground">
                  {requirement?.verified ? requirement.quote : 'Needs a person: quote not verified'}
                </span>
                {requirement && <Confidence value={requirement.confidence} />}
              </button>
            })}</div>
            {foldable && (folded || compliesOpen === current.step) && <div className="border-t px-4 py-2">
              <Button variant="link" size="sm" data-complies-toggle aria-expanded={!folded}
                onClick={() => setCompliesOpen(folded ? current.step : undefined)}>
                {folded ? `Show ${complying} that comply` : `Hide ${complying} that comply`}
              </Button>
            </div>}</>}
        </Card>}
        detail={<>
          {extract?.error && <Card><ErrorState error={extract.error} retry={retry} /></Card>}
          {selected ? <FindingDetail key={findingKey(current.step, selected.requirement_id)} run={run} step={current.step}
            finding={selected} requirement={requirements.get(selected.requirement_id)} reviewed={reviewed} />
            : <Card><EmptyState>Select a requirement to view its evidence.</EmptyState></Card>}
        </>}
      />}
    </div>
  </>
}
