// Owns needs presentation.
import { useListDetailFocus } from '../hooks/use-list-detail-focus.ts'
import { useState } from 'react'
import { useReviewSubmit } from '../hooks/use-review-submit.ts'
import { itemTarget, openItems, reviewItems, updatedWords } from '../domain/derive.ts'
import type { OpenItem } from '../domain/derive.ts'
import { href } from '../state/router.ts'
import { reviewerLabel } from '../state/reviewer.ts'
import { ReviewerName } from '../components/reviewer-name.tsx'
import type { Review, RunData } from '../domain/types.ts'
import { FileRef, Quote } from '../components/evidence.tsx'
import { ListDetail, TabBar } from '../components/layout.tsx'
import { listRow } from '../lib/list-row.ts'
import { PageHeader } from '../components/page-header.tsx'
import { ExportReport } from '../components/export-report.tsx'
import { EmptyState, ErrorState } from '../components/states.tsx'
import { Badge } from '../components/ui/badge.tsx'
import { Button } from '../components/ui/button.tsx'
import { Card, CardHeader } from '../components/ui/card.tsx'
import { Dialog } from '../components/ui/dialog.tsx'
import { Input, Label, Textarea } from '../components/ui/form.tsx'

function Item({ run, item, onReviewed }: { run: RunData; item: OpenItem; onReviewed: (review: Review) => void }) {
  const [resolving, setResolving] = useState(false)
  const [note, setNote] = useState('')
  const { busy, error, setError, named, submitReview } = useReviewSubmit(run.id, onReviewed)
  const resolved = item.review?.decision === 'resolve'
  const needs = item.needs.filter(text => text.trim() !== item.reason.trim())
  const submit = async (decision: 'resolve' | 'reopen') => {
    if (!named || (decision === 'resolve' && !note.trim())) return
    await submitReview({ key: item.key, decision, note: decision === 'resolve' ? note.trim() : '' }, () => { setResolving(false); setNote('') })
  }
  return <Card className="grid gap-3" aria-label="Selected decision">
    <CardHeader title={<span className="[overflow-wrap:anywhere]">{item.title}</span>} className="mb-0" />
    <p className="text-xs text-muted-foreground flex flex-wrap items-center gap-2">{item.where} · {item.tool}
      <Badge tone="neutral" className="capitalize">{item.owner}</Badge></p>
    {item.cite ? <Quote cite={item.cite} />
      : <div className="grid gap-2">{item.doc && <FileRef doc={item.doc} />}
        <p className="text-xs text-muted-foreground">No page evidence was attached to this hand-off.</p></div>}
    <div className="grid gap-2"><h3>Why it needs a person</h3><p>{item.reason}</p></div>
    {item.evidence_needed && <div className="grid gap-2"><h3>Evidence needed</h3><p>{item.evidence_needed}</p></div>}
    {item.release_consequence && <div className="grid gap-2"><h3>Release consequence</h3><p>{item.release_consequence}</p></div>}
    {needs.length > 0 && <div className="grid gap-2">
      <h3>What to check</h3>
      <ul className="list-disc space-y-1 pl-4">{needs.map((text, index) => <li key={index}>{text}</li>)}</ul>
    </div>}
    {resolved && item.review && <div className="grid gap-2 border-t border-rule pt-3">
      <h3>Resolved</h3>
      <p className="text-xs text-muted-foreground">{reviewerLabel(item.review)} ·{' '}
        <time dateTime={item.review.time}>{updatedWords(item.review.time)}</time></p>
      <p>{item.review.note || 'No note was recorded.'}</p>
    </div>}
    {error && !resolving && <ErrorState error={error} onRetry={() => { void submit('reopen') }} />}
    <ReviewerName />
    <div className="flex flex-wrap gap-3">
      {resolved ? <Button disabled={busy || !named} onClick={() => { void submit('reopen') }}>{busy ? 'Saving…' : 'Reopen'}</Button>
        : <Dialog open={resolving} onOpenChange={open => { if (!busy) { setError(''); setResolving(open) } }}
          title="Resolve item" trigger={<Button variant="primary" disabled={busy || !named}>Resolve…</Button>}>
          <form className="grid gap-3" onSubmit={event => { event.preventDefault(); void submit('resolve') }}>
            <Label htmlFor="resolve-note">Resolution note (required)</Label>
            <Textarea id="resolve-note" required maxLength={1900} value={note} onChange={event => setNote(event.target.value)} />
            {error && <p role="alert" className="text-negative">{error}</p>}
            <Button variant="primary" disabled={busy || !note.trim()} type="submit">{busy ? 'Saving…' : 'Resolve item'}</Button>
          </form>
        </Dialog>}
      {item.requirement && <Button asChild>
        <a href={itemTarget(run.id, item, 'needs')}>
          Open in Compliance
        </a>
      </Button>}
      {item.key.startsWith('interface:') && <Button asChild>
        <a href={itemTarget(run.id, item, 'needs')}>Open in Interfaces</a>
      </Button>}
      {item.key.startsWith('dates:') && <Button asChild><a href={itemTarget(run.id, item, 'needs')}>Open in Schedule</a></Button>}
      {item.tool === 'Changes' && <Button asChild><a href={itemTarget(run.id, item, 'needs')}>Open in Changes</a></Button>}
    </div>
  </Card>
}

export default function Needs({ run, query, onReviewed }: {
  run: RunData; query: URLSearchParams; onReviewed: (review: Review) => void
}) {
  const [search, setSearch] = useState('')
  const items = reviewItems(run)
  const open = openItems(run)
  const resolved = items.filter(item => item.review?.decision === 'resolve')
  const tab = query.get('tab') === 'resolved' ? 'resolved' : 'open'
  const rows = (tab === 'open' ? open : resolved).filter(item =>
    `${item.title} ${item.text} ${item.where} ${item.tool}`.toLocaleLowerCase().includes(search.toLocaleLowerCase()))
  const selected = rows.find(item => item.key === query.get('item')) ?? rows[0]
  const requested = query.get('item')
  const { workspace: workspace, rememberScroll } = useListDetailFocus(requested, '[data-decision][aria-current=true]')

  let empty = tab === 'open' ? 'No open decisions in this run.' : 'No resolved decisions yet.'
  if (search) empty = 'No review items match this search.'
  return <>
    <PageHeader title="Needs a person" finding={`${open.length} open decisions · ${resolved.length} resolved`} run={run}
      action={<ExportReport run={run} showCount={false} />} />
    <div ref={workspace}>
      <ListDetail selected={!!requested && !!selected} backHref={href(run.id, 'needs', { tab })} backLabel="Back to queue"
        list={<Card className="overflow-hidden p-0">
          <div className="grid gap-3 p-4">
            <TabBar label="Review queue" items={[
              { label: `Open (${open.length})`, active: tab === 'open', href: href(run.id, 'needs') },
              { label: `Resolved (${resolved.length})`, active: tab === 'resolved', href: href(run.id, 'needs', { tab: 'resolved' }) },
            ]} />
            <Label htmlFor="review-search" className="sr-only">Search review items</Label>
            <Input id="review-search" type="search" placeholder="Search review items" value={search}
              onChange={event => setSearch(event.target.value)} />
          </div>
          {!rows.length ? <div className="p-4"><EmptyState>{empty}</EmptyState></div> : <div>{rows.map(item => <a
            key={item.key} data-decision className={listRow(selected?.key === item.key)}
            aria-current={selected?.key === item.key ? 'true' : undefined} href={href(run.id, 'needs', { tab, item: item.key })}
            onClick={() => { rememberScroll() }}>
            <span className="flex min-w-0 items-baseline justify-between gap-2">
              <span className="min-w-0 truncate font-medium" title={item.title}>{item.title}</span>
              <span className="flex shrink-0 items-center gap-2">
                <Badge tone="neutral" className="capitalize">{item.owner}</Badge>
                <span className="text-xs text-muted-foreground">{item.tool}</span>
              </span>
            </span>
            <span className="truncate text-xs text-muted-foreground">{item.reason}</span>
          </a>)}</div>}
        </Card>}
        detail={selected ? <Item key={selected.key} run={run} item={selected} onReviewed={onReviewed} />
          : <Card><EmptyState>Select a decision to inspect its evidence.</EmptyState></Card>}
      />
    </div>
  </>
}
