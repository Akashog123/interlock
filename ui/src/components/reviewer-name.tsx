import { useId, useState } from 'react'
import { setReviewer, useReviewer, validName } from '../state/reviewer.ts'
import { Button } from './ui/button.tsx'
import { Input, Label } from './ui/form.tsx'

/** Shown next to review actions: asks for a name until one is set, then says whose name is recorded. */
export function ReviewerName() {
  const name = useReviewer()
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const id = useId()
  if (validName(name) && !editing) {
    return <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground" data-reviewer="set">
      Recording as <span className="text-foreground">{name}</span>
      <Button variant="link" size="sm" onClick={() => { setDraft(name); setEditing(true) }}>Change</Button>
    </p>
  }
  const save = () => { if (validName(draft)) { setReviewer(draft); setEditing(false) } }
  return <form className="grid gap-1.5" data-reviewer="needed" onSubmit={event => { event.preventDefault(); save() }}>
    <Label htmlFor={id}>Your name</Label>
    <div className="flex flex-wrap items-center gap-2">
      <Input id={id} className="w-56 max-w-full" maxLength={80} value={draft} autoComplete="name"
        onChange={event => setDraft(event.target.value)} />
      <Button type="submit" disabled={!validName(draft)}>Save name</Button>
    </div>
    <p className="text-xs text-muted-foreground">Saved with each decision you record.</p>
  </form>
}
