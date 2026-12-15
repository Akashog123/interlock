// Owns new project presentation.
import { useAppData } from '../app/app-data-context.ts'
import { useRunJob } from '../hooks/use-run-job.ts'
import { useId, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { removeUpload, startProject, uploadCsv, uploadPdf } from '../api/client.ts'
import { elapsed } from '../domain/derive.ts'
import { buildManifest, currencies, emptyDraft, newBid, newPackage, packageTypes, replacePackage, runName, stamp, typeNames } from '../domain/project.ts'
import type { BidDraft, PackageDraft, PackageType, ProjectDraft, ScheduleFile, Upload } from '../domain/project.ts'
import { PageHeader } from '../components/page-header.tsx'
import { ErrorState } from '../components/states.tsx'
import { Button } from '../components/ui/button.tsx'
import { Card, CardHeader } from '../components/ui/card.tsx'
import { Input, Label, NativeSelect } from '../components/ui/form.tsx'

/** One upload folder per visit; the project name can change without moving files. */
const uploadFolder = () => `upload-${stamp()}-${Math.random().toString(36).slice(2, 6)}`

function Field({ label, hint, children }: { label: string; hint?: string; children: (id: string) => ReactNode }) {
  const id = useId()
  return <div className="grid min-w-0 content-start gap-1.5">
    <Label htmlFor={id}>{label}</Label>
    {children(id)}
    {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
  </div>
}

/** Uploads as soon as a file is chosen, so a bad PDF is named before the run. */
function PdfPicker({ label, folder, value, onChanged, hint }: {
  label: string; folder: string; value?: Upload; onChanged: (upload?: Upload) => void; hint?: string
}) {
  const [state, setState] = useState<{ busy: boolean; error: string }>({ busy: false, error: '' })
  const onChoose = async (file?: File) => {
    if (!file) return
    setState({ busy: true, error: '' })
    const result = await uploadPdf(folder, file)
    setState({ busy: false, error: result.error ?? '' })
    if (result.data && value) void removeUpload(folder, value.file)  // Best-effort cleanup must not block using the replacement; the server keeps files referenced by a run.
    onChanged(result.data ?? undefined)
  }
  const remove = async () => {
    if (!value) return
    setState({ busy: true, error: '' })
    const result = await removeUpload(folder, value.file)
    setState({ busy: false, error: result.error ?? '' })
    if (!result.error) onChanged(undefined)
  }
  let status = hint ?? 'PDF, up to 100 MB.'
  if (state.busy) status = 'Uploading…'
  else if (value) status = `${value.name} · ${value.pages} page${value.pages === 1 ? '' : 's'}`
    + (value.empty_pages.length ? ` · ${value.empty_pages.length} without a text layer (handed to a person)` : '')
  return <Field label={label}>{id => <>
    <input id={id} type="file" accept="application/pdf,.pdf" disabled={state.busy}
      className="w-full text-sm file:mr-3 file:h-9 file:rounded-md file:border file:border-input file:bg-card file:px-3 file:text-sm file:font-medium hover:file:bg-accent"
      onChange={event => { void onChoose(event.target.files?.[0]); event.target.value = '' }} />
    <p role="status" className={state.error ? 'text-xs text-negative' : 'text-xs text-muted-foreground [overflow-wrap:anywhere]'}>
      {state.error || status}
    </p>
    {value && !state.busy && <Button variant="link" size="sm" className="justify-self-start" onClick={() => { void remove() }}>Remove file</Button>}
  </>}</Field>
}

/** Uploads as soon as a file is chosen. Row errors from the server stay plain text. */
function CsvPicker({ label, folder, value, onChanged, hint }: {
  label: string; folder: string; value?: ScheduleFile; onChanged: (upload?: ScheduleFile) => void; hint?: string
}) {
  const [state, setState] = useState<{ busy: boolean; error: string }>({ busy: false, error: '' })
  const onChoose = async (file?: File) => {
    if (!file) return
    setState({ busy: true, error: '' })
    const result = await uploadCsv(folder, file)
    setState({ busy: false, error: result.error ?? '' })
    if (result.data && value) void removeUpload(folder, value.file)
    onChanged(result.data ?? undefined)
  }
  const remove = async () => {
    if (!value) return
    setState({ busy: true, error: '' })
    const result = await removeUpload(folder, value.file)
    setState({ busy: false, error: result.error ?? '' })
    if (!result.error) onChanged(undefined)
  }
  let status = hint ?? 'CSV whose first line is activity,need_by,item; item is the package name.'
  if (state.busy) status = 'Uploading…'
  else if (value) status = `${value.name} · ${value.rows} row${value.rows === 1 ? '' : 's'}`
  return <Field label={label}>{id => <>
    <input id={id} type="file" accept=".csv,text/csv" disabled={state.busy}
      className="w-full text-sm file:mr-3 file:h-9 file:rounded-md file:border file:border-input file:bg-card file:px-3 file:text-sm file:font-medium hover:file:bg-accent"
      onChange={event => { void onChoose(event.target.files?.[0]); event.target.value = '' }} />
    {state.error
      ? <ul role="status" className="list-disc space-y-1 pl-4 text-xs text-negative [overflow-wrap:anywhere]">{state.error.split('\n').map((line, index) => <li key={index}>{line}</li>)}</ul>
      : <p role="status" className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{status}</p>}
    {value && !state.busy && <Button variant="link" size="sm" className="justify-self-start" onClick={() => { void remove() }}>Remove file</Button>}
  </>}</Field>
}

function PackageCard({ value, index, folder, hasSchedule, onChanged, onRemove }: {
  value: PackageDraft; index: number; folder: string; hasSchedule: boolean; onChanged: (next: PackageDraft) => void; onRemove?: () => void
}) {
  const set = (patch: Partial<PackageDraft>) => onChanged({ ...value, ...patch })
  return <div className="grid gap-4 rounded-md border p-4">
    <div className="flex items-center justify-between gap-3">
      <h3>{value.name.trim() || `Package ${index + 1}`}</h3>
      {onRemove && <Button variant="ghost" size="sm" onClick={onRemove} aria-label={`Remove ${value.name || `package ${index + 1}`}`}><Trash2 />Remove</Button>}
    </div>
    <div className="grid gap-4 min-[640px]:grid-cols-2 min-[1100px]:grid-cols-4">
      <Field label="Name" hint="Short tag, such as t1 or msb1.">{id =>
        <Input id={id} value={value.name} maxLength={40} onChange={event => set({ name: event.target.value })} />}</Field>
      <Field label="Equipment">{id =>
        <NativeSelect id={id} value={value.type} onChange={event => set({ type: event.target.value as PackageType })}>
          {packageTypes.map(type => <option key={type} value={type}>{typeNames[type]}</option>)}
        </NativeSelect>}</Field>
      <Field label="Spec section heading" hint="A word from its heading in the spec. Blank uses the equipment name.">{id =>
        <Input id={id} value={value.section} placeholder={value.type} maxLength={80} onChange={event => set({ section: event.target.value })} />}</Field>
      <PdfPicker label="Supplier submittal" folder={folder} value={value.submittal} onChanged={submittal => set({ submittal })}
        hint="Optional. Data sheet or submittal to check against the spec." />
    </div>
    <details className="group">
      <summary className="cursor-pointer text-sm text-muted-foreground">Revision and delivery dates (optional)</summary>
      <div className="grid gap-4 pt-4 min-[640px]:grid-cols-2 min-[1100px]:grid-cols-5">
        <PdfPicker label="Revised submittal or substitution" folder={folder} value={value.revised} onChanged={revised => set({ revised })}
          hint="Shows what changed and re-runs only the checks it touches." />
        <Field label="Required on site" hint={hasSchedule ? "Blank uses the earliest date for this package in the schedule. A typed date must match the schedule's earliest date, or the run stops." : undefined}>{id => <Input id={id} type="date" value={value.site} onChange={event => set({ site: event.target.value })} />}</Field>
        <Field label="Lead time, min weeks">{id => <Input id={id} inputMode="decimal" value={value.leadMin} onChange={event => set({ leadMin: event.target.value })} />}</Field>
        <Field label="Lead time, max weeks">{id => <Input id={id} inputMode="decimal" value={value.leadMax} onChange={event => set({ leadMax: event.target.value })} />}</Field>
        <Field label="Engineer review, days">{id => <Input id={id} inputMode="numeric" value={value.review} onChange={event => set({ review: event.target.value })} />}</Field>
      </div>
    </details>
  </div>
}

function BidCard({ value, index, folder, onChanged, onRemove }: {
  value: BidDraft; index: number; folder: string; onChanged: (next: BidDraft) => void; onRemove: () => void
}) {
  const set = (patch: Partial<BidDraft>) => onChanged({ ...value, ...patch })
  return <div className="grid gap-4 rounded-md border p-4">
    <div className="flex items-center justify-between gap-3">
      <h3>{value.bidder.trim() || `Bid ${index + 1}`}</h3>
      <Button variant="ghost" size="sm" onClick={onRemove} aria-label={`Remove bid ${index + 1}`}><Trash2 />Remove</Button>
    </div>
    <div className="grid gap-4 min-[640px]:grid-cols-2 min-[1100px]:grid-cols-4">
      <Field label="Supplier name">{id =>
        <Input id={id} value={value.bidder} maxLength={80} onChange={event => set({ bidder: event.target.value })} />}</Field>
      <PdfPicker label="Bid PDF" folder={folder} value={value.upload} onChanged={upload => set({ upload })}
        hint="Priced bid for the chosen package." />
      <Field label="Price">{id =>
        <Input id={id} inputMode="decimal" value={value.price} onChange={event => set({ price: event.target.value })} />}</Field>
      <Field label="Currency">{id =>
        <NativeSelect id={id} value={value.currency} onChange={event => set({ currency: event.target.value })}>
          {currencies.map(code => <option key={code} value={code}>{code}</option>)}
        </NativeSelect>}</Field>
      <Field label="Price page" hint="Page where the total appears.">{id =>
        <Input id={id} inputMode="numeric" value={value.pricePage} disabled={!value.upload} onChange={event => set({ pricePage: event.target.value })} />}</Field>
      <Field label="Price quote" hint="Exact line from the bid, up to 300 characters.">{id =>
        <Input id={id} value={value.priceQuote} maxLength={300} onChange={event => set({ priceQuote: event.target.value })} />}</Field>
    </div>
    <details className="group">
      <summary className="cursor-pointer text-sm text-muted-foreground">Lead time (optional)</summary>
      <div className="grid gap-4 pt-4 min-[640px]:grid-cols-2 min-[1100px]:grid-cols-5">
        <Field label="Lead time, min weeks">{id => <Input id={id} inputMode="decimal" value={value.leadMin} onChange={event => set({ leadMin: event.target.value })} />}</Field>
        <Field label="Lead time, max weeks">{id => <Input id={id} inputMode="decimal" value={value.leadMax} onChange={event => set({ leadMax: event.target.value })} />}</Field>
        <Field label="Lead time page">{id => <Input id={id} inputMode="numeric" value={value.leadPage} disabled={!value.upload} onChange={event => set({ leadPage: event.target.value })} />}</Field>
        <Field label="Lead time quote">{id => <Input id={id} value={value.leadQuote} maxLength={300} onChange={event => set({ leadQuote: event.target.value })} />}</Field>
        <Field label="Counts from">{id =>
          <NativeSelect id={id} value={value.leadBasis} onChange={event => set({ leadBasis: event.target.value })}>
            <option value="unknown">Not stated</option>
            <option value="approval">Approval</option>
            <option value="order">Order</option>
          </NativeSelect>}</Field>
      </div>
    </details>
  </div>
}

export default function NewProject({ onOpened }: { onOpened: (id: string) => void }) {
  const { refresh } = useAppData()
  const [folder] = useState(uploadFolder)
  const [draft, setDraft] = useState<ProjectDraft>(emptyDraft)
  const [problems, setProblems] = useState<string[]>([])
  const [error, setError] = useState('')
  const { job, seconds, pollError, startJob, retryPoll } = useRunJob(onOpened)
  const pending = useRef(false)
  const update = (patch: Partial<ProjectDraft>) => { setDraft(current => ({ ...current, ...patch })); setProblems([]) }
  const setPackage = (index: number, next: PackageDraft) => update(replacePackage(draft, index, next))
  const names = draft.packages.map(p => p.name.trim()).filter(Boolean)

  const run = async () => {
    if (pending.current || job) return
    const { manifest, problems: found } = buildManifest(draft)
    setProblems(found)
    if (!manifest) return
    pending.current = true
    setError('')
    const name = runName(draft.title)
    const result = await startProject(folder, name, manifest)
    pending.current = false
    if (result.error) setError(result.error)
    else { refresh(); startJob(name) }
  }

  return <>
    <PageHeader title="New project" finding="Run Interlock on your own spec and supplier documents."
      note="Files are stored on this machine (data/uploads) and sent only to the model configured for this server." />
    <div className="grid gap-3">
      <Card className="grid gap-4">
        <CardHeader title="Project and spec" className="mb-0" />
        <div className="grid gap-4 min-[640px]:grid-cols-2 min-[1100px]:grid-cols-4">
          <Field label="Project name">{id =>
            <Input id={id} value={draft.title} maxLength={120} placeholder="Building A electrical room" onChange={event => update({ title: event.target.value })} />}</Field>
          <PdfPicker label="Spec" folder={folder} value={draft.spec}
            onChanged={spec => update({ spec, first: spec ? '1' : '', last: spec ? String(spec.pages) : '' })} />
          <Field label="First page" hint="Limit the run to the equipment sections.">{id =>
            <Input id={id} inputMode="numeric" value={draft.first} disabled={!draft.spec} onChange={event => update({ first: event.target.value })} />}</Field>
          <Field label="Last page">{id =>
            <Input id={id} inputMode="numeric" value={draft.last} disabled={!draft.spec} onChange={event => update({ last: event.target.value })} />}</Field>
        </div>
        <PdfPicker label="Revised spec (optional)" folder={folder} value={draft.revisedSpec}
          onChanged={revisedSpec => update({ revisedSpec })}
          hint="A later issue of the spec; bid leveling can list gaps against what the bids used." />
        <CsvPicker label="Schedule (optional)" folder={folder} value={draft.schedule}
          onChanged={schedule => update({ schedule })}
          hint="CSV whose first line is activity,need_by,item; item is the package name." />
      </Card>

      <Card className="grid gap-4">
        <CardHeader title="Packages" className="mb-0" meta={<span>Each piece of equipment bought on its own</span>} />
        {draft.packages.map((p, index) => <PackageCard key={p.id} value={p} index={index} folder={folder} hasSchedule={!!draft.schedule}
          onChanged={next => setPackage(index, next)}
          onRemove={draft.packages.length > 1 ? () => {
            // Best-effort cleanup leaves removal responsive; the server keeps files referenced by a run.
            for (const upload of [p.submittal, p.revised]) if (upload) void removeUpload(folder, upload.file)
            update({
            packages: draft.packages.filter((_, i) => i !== index),
              links: draft.links.filter(link => link.from !== p.name.trim() && link.to !== p.name.trim()),
            })
          } : undefined} />)}
        <Button className="justify-self-start" onClick={() => update({
          packages: [...draft.packages, newPackage('switchboard', draft.packages.length === 1 ? 'msb1' : '')],
        })}><Plus />Add package</Button>
      </Card>

      <Card className="grid gap-4">
        <CardHeader title="Connections" className="mb-0" meta={<span>Which package feeds which: the interface screens run on these</span>} />
        {draft.links.length ? <ul className="grid gap-3">{draft.links.map((link, index) => <li key={index} className="flex flex-wrap items-end gap-3">
          {(['from', 'to'] as const).map(end => <div key={end} className="w-44 max-w-full">
            <Field label={end === 'from' ? 'Feeds from' : 'Feeds into'}>{id =>
              <NativeSelect id={id} value={link[end]} onChange={event => update({
                links: draft.links.map((l, i) => i === index ? { ...l, [end]: event.target.value } : l),
              })}>
                <option value="">Choose…</option>
                {names.map(name => <option key={name} value={name}>{name}</option>)}
              </NativeSelect>}</Field>
          </div>)}
          <Button variant="ghost" size="sm" aria-label={`Remove connection ${index + 1}`}
            onClick={() => update({ links: draft.links.filter((_, i) => i !== index) })}><Trash2 />Remove</Button>
        </li>)}</ul> : <p className="text-sm text-muted-foreground">No connections. Without them, packages are checked against the spec only.</p>}
        <Button className="justify-self-start" disabled={names.length < 2}
          onClick={() => update({ links: [...draft.links, { from: names[0] ?? '', to: names[1] ?? '' }] })}><Plus />Add connection</Button>
      </Card>

      <Card className="grid gap-4">
        <CardHeader title="Bids (optional)" className="mb-0" meta={<span>Priced bids for one package; Interlock levels them after submittal checks</span>} />
        <Field label="Package">{id =>
          <NativeSelect id={id} value={draft.bidPackage} onChange={event => update({ bidPackage: event.target.value })}>
            <option value="">Choose…</option>
            {names.map(name => <option key={name} value={name}>{name}</option>)}
          </NativeSelect>}</Field>
        {draft.bids.map((b, index) => <BidCard key={b.id} value={b} index={index} folder={folder}
          onChanged={next => update({ bids: draft.bids.map((row, i) => i === index ? next : row) })}
          onRemove={() => {
            if (b.upload) void removeUpload(folder, b.upload.file)
            update({ bids: draft.bids.filter((_, i) => i !== index) })
          }} />)}
        <Button className="justify-self-start" onClick={() => update({ bids: [...draft.bids, newBid()] })}><Plus />Add bid</Button>
      </Card>

      <Card className="grid gap-3">
        {problems.length > 0 && <div role="alert" className="grid gap-1">
          <p className="font-medium">Fix these before running:</p>
          <ul className="list-disc pl-4 text-sm text-negative">{problems.map(problem => <li key={problem}>{problem}</li>)}</ul>
        </div>}
        {error && <ErrorState error={error} onRetry={() => { void run() }} />}
        {job ? <div className="grid gap-2">
          <p role="status">Running… {elapsed(seconds)} <span className="font-mono text-xs text-muted-foreground">{job.id}</span></p>
          <p className="text-xs text-muted-foreground">A live model reads each document; expect about a minute per 10 pages. The results open when the run ends.</p>
          {pollError && <ErrorState error={pollError} onRetry={retryPoll} />}
        </div> : <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-xs text-muted-foreground">Fill in bids above to run bid leveling on this upload; quotes are verified on the server before any award.</p>
          <Button variant="primary" onClick={() => { void run() }}>Run project</Button>
        </div>}
      </Card>
    </div>
  </>
}
