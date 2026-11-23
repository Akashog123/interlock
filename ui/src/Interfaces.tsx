import { useEffect, useRef, useState } from 'react'
import ConnectionMap from './ConnectionMap'
import {
  inputValue, interfaceFinding, interfaceKey, interfaceValue, label, latestInterfaces,
  signed, stepError, studyRequest, toolSteps,
} from './derive'
import type { MapResult } from './derive'
import { href } from './router'
import type { InterfaceInput, RunData } from './types'
import { Quote } from './components/evidence'
import { Fact, ListDetail } from './components/layout'
import { PageHeader } from './components/page-header'
import { EmptyState, ErrorState } from './components/states'
import { Confidence, StatusBadge } from './components/status'
import { Button } from './components/ui/button'
import { Card, CardHeader } from './components/ui/card'

const descriptions = {
  fault_duty: 'Transformer let-through current vs switchboard short-circuit rating',
  voltage_match: 'Source voltage, phases and frequency vs connected equipment',
  secondary_protection: 'Transformer current vs main breaker rating',
  ups_bypass: 'Source supply vs bypass requirements',
  chiller_feeder: 'Circuit ampacity and protection vs equipment ratings',
  generator_ats: 'Matching supply, continuous current and withstand and closing rating',
  ground_fault: 'Main disconnect equipment protection screening',
}

function InputEvidence({ input }: { input: InterfaceInput }) {
  return <div className="grid gap-2 border-b border-rule py-3 last:border-0">
    <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
      <p>{input.package} · {label(input.name)}</p>
      <p className="text-right">{input.cite.verified ? inputValue(input.value, input.unit) : 'Needs a person'}</p>
    </div>
    <Quote cite={input.cite} />
  </div>
}

function TextList({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null
  return <div className="grid gap-2">
    <h3>{title}</h3>
    <ul className="list-disc space-y-1 pl-4">{items.map((text, index) => <li key={index}>{text}</li>)}</ul>
  </div>
}

function Calculation({ row }: { row?: MapResult }) {
  if (!row) return <Card><EmptyState>Select an interface to inspect its inputs.</EmptyState></Card>
  return <Card aria-label="Selected interface calculation" className="grid gap-3 self-start min-[1300px]:sticky min-[1300px]:top-6">
    <CardHeader title={label(row.rule)} meta={<><Confidence value={row.confidence} /><StatusBadge value={row.state} /></>} className="mb-0" />
    <p>{descriptions[row.rule]}</p>
    {row.revision && <p className="text-xs text-muted-foreground">{row.revision}</p>}
    <div className="grid gap-3 sm:grid-cols-3">
      <Fact label="Result / limit"><p>{interfaceValue(row)}</p></Fact>
      <Fact label="Margin"><p>{signed(row.margin_pct)}{row.margin_pct != null && '%'}</p></Fact>
      <Fact label="Connection"><p>{row.from_package} → {row.to_package}</p></Fact>
    </div>
    <div className="grid gap-2 rounded-md bg-muted p-3">
      <h3>How it was calculated</h3>
      {/* One equation per line so FLA, Zmin, Isc and the PASS line read in order. */}
      {row.calc ? <div className="grid gap-1 font-mono text-xs [overflow-wrap:anywhere]">
        {row.calc.split(/;\s*/).filter(Boolean).map((line, index) => <p key={index}>{line}</p>)}
      </div> : <p>No calculation is available; a person must confirm the inputs.</p>}
    </div>
    <div>
      <h3>Inputs and evidence</h3>
      {row.inputs.length ? row.inputs.map((input, index) => <InputEvidence
        key={`${input.package}:${input.name}:${index}`} input={input}
      />) : <EmptyState>No verified inputs were supplied.</EmptyState>}
    </div>
    <TextList title="Assumptions" items={row.assumptions} />
    {row.action && <div className="grid gap-2"><h3>Action</h3><p>{row.action}</p></div>}
    {row.state === 'INDETERMINATE' && <TextList
      title="Needs a person"
      items={row.needs.length ? row.needs : ['Confirm the missing or ambiguous inputs before using this screening.']}
    />}
  </Card>
}

function StudyRequest({ request }: { request: string }) {
  const [copy, setCopy] = useState({ request: '', message: '' })
  useEffect(() => {
    if (copy.message !== 'Copied') return
    const timer = setTimeout(() => setCopy({ request: '', message: '' }), 2000)
    return () => clearTimeout(timer)
  }, [copy])
  const download = () => {
    const url = URL.createObjectURL(new Blob([request], { type: 'text/plain;charset=utf-8' }))
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = 'study-update-request.txt'
    anchor.click()
    URL.revokeObjectURL(url)
  }
  const copyRequest = async () => {
    try {
      await navigator.clipboard.writeText(request)
      setCopy({ request, message: 'Copied' })
    } catch {
      setCopy({ request, message: 'Copy unavailable. Download the request instead.' })
    }
  }
  return <Card id="study-request">
    <CardHeader title="Study-update request" meta={request && <div className="flex flex-wrap items-center gap-3">
      <span role="status">{copy.request === request && copy.message}</span>
      <Button variant="primary" onClick={() => { void copyRequest() }}>Copy request</Button>
      <Button onClick={download}>Download .txt</Button>
    </div>} />
    {request ? <pre className="whitespace-pre-wrap rounded-md border border-rule bg-muted p-3 font-sans text-sm [overflow-wrap:anywhere]">{request}</pre>
      : <EmptyState>No interface currently calls for a study-update request.</EmptyState>}
  </Card>
}

export default function Interfaces({ run, query, retry }: { run: RunData; query: URLSearchParams; retry: () => void }) {
  const revision = query.get('revision') ?? undefined
  const requested = query.get('interface')
  const rows = latestInterfaces(run, revision)
  const lastSelection = useRef(requested)
  const selected = rows.find(row => interfaceKey(row) === requested)
    ?? rows.find(row => interfaceKey(row) === lastSelection.current)
    ?? rows.find(row => row.state === 'INVESTIGATE') ?? rows[0]
  const records = toolSteps(run.steps).flatMap(([, step]) => 'package' in step && step.package ? [step.package] : [])
  const error = stepError(run.steps.interfaces)
  const layout = useRef<HTMLDivElement>(null)
  const listScroll = useRef(0)
  const previous = useRef(requested)
  const choose = (key: string) => {
    listScroll.current = window.scrollY
    lastSelection.current = key
    window.location.hash = href(run.id, 'interfaces', { ...(revision ? { revision } : {}), interface: key })
  }
  useEffect(() => {
    if (previous.current === requested) return
    const back = layout.current?.querySelector<HTMLElement>('[data-back]')
    if (requested && back?.getClientRects().length) back.focus()
    if (!requested) {
      layout.current?.querySelector<HTMLElement>('[data-interface-rule][aria-pressed=true]')?.focus({ preventScroll: true })
      window.scrollTo({ top: listScroll.current })
    }
    previous.current = requested
  }, [requested])
  const count = rows.filter(row => row.state === 'INVESTIGATE').length
  return <>
    <PageHeader
      title="Interfaces"
      finding={interfaceFinding(count, rows.length)}
      run={run}
    />
    <div className="grid gap-3" ref={layout}>
      {revision && <p className="text-xs text-muted-foreground">
        Screenings after the selected revision.{' '}
        <Button asChild variant="link" size="sm">
          <a href={href(run.id, 'interfaces')}>Return to latest screenings</a>
        </Button>
      </p>}
      <ListDetail
        selected={!!requested && !!selected}
        backHref={href(run.id, 'interfaces', revision ? { revision } : {})}
        backLabel="Back to interfaces"
        detailClassName="content-start self-stretch"
        className="min-[781px]:grid-cols-1 min-[1300px]:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]"
        list={<Card>
          <CardHeader title="Interface map" meta={revision ? 'Selected revision' : 'Latest screening'} />
          {error ? <ErrorState error={error} retry={retry} /> : <MapContent
            rows={rows} records={records} selected={selected && interfaceKey(selected)} select={choose}
          />}
          {toolSteps(run.steps).filter(([key, data]) => key.startsWith('changes') && stepError(data)).map(([key, data]) =>
            <ErrorState key={key} error={stepError(data)!} retry={retry} />)}
        </Card>}
        detail={<Calculation row={selected} />}
      />
      <StudyRequest request={studyRequest(run, revision)} />
    </div>
  </>
}

function MapContent(props: Parameters<typeof ConnectionMap>[0]) {
  if (!props.rows.length) return <EmptyState>No connections have been screened.</EmptyState>
  return <ConnectionMap {...props} />
}
