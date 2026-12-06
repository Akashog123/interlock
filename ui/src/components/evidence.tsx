import { useEffect, useState } from 'react'
import { FileText } from 'lucide-react'
import { getPage } from '../api/client.ts'
import type { Result } from '../api/client.ts'
import { fileName } from '../domain/derive.ts'
import type { Cite } from '../domain/types.ts'
import { Button } from './ui/button.tsx'
import { Dialog } from './ui/dialog.tsx'
import { EmptyState, ErrorState, Loading } from './states.tsx'

/** A document is always named by its file name, never its path. */
export function FileRef({ doc, page }: { doc: string; page?: number }) {
  return <span className="min-w-0 max-w-full text-xs text-muted-foreground [overflow-wrap:anywhere]">
    <span className="text-foreground/80">{fileName(doc)}</span>{page != null && ` · page ${page}`}
  </span>
}

/** The rendered page with the quote highlighted by the server. */
export function PageImage({ cite }: { cite: Cite }) {
  const [version, setVersion] = useState(0)
  const [state, setState] = useState<{ key: string; result: Result<{ url: string; highlight: boolean; ocr: boolean }> } | null>(null)
  const { doc, page, quote, verified } = cite
  const key = `${doc}:${page}:${quote}`
  useEffect(() => {
    if (!verified) return
    let active = true
    let url: string | undefined
    getPage(doc, page, quote).then(result => {
      url = result.data?.url
      if (active) setState({ key: `${doc}:${page}:${quote}`, result })
      else if (url) URL.revokeObjectURL(url)
    })
    return () => { active = false; if (url) URL.revokeObjectURL(url) }
  }, [doc, page, quote, verified, version])
  if (!verified) return <EmptyState>Needs a person: this quote was not verified on its page.</EmptyState>
  const result = state?.key === key ? state.result : null
  let content = <Loading height={360} />
  if (result?.data) content = <img
    className="block h-auto w-full" src={result.data.url}
    alt={`${fileName(doc)}, page ${page}, with the cited passage highlighted`}
    onError={() => setState({ key, result: { data: null, error: 'This page image could not be displayed.' } })}
  />
  else if (result) content = <div className="p-4">
    <ErrorState error={result.error} onRetry={() => setVersion(v => v + 1)} />
  </div>
  return <div className="grid gap-2">
    <div className="overflow-hidden rounded-md border border-rule bg-muted">{content}</div>
    {result?.data && !result.data.highlight && <p className="text-xs text-muted-foreground">
      Quote not found on this rendering; text verified by Interlock.
    </p>}
    {result?.data?.ocr && <p className="text-xs text-muted-foreground">
      Read by OCR. Check the words and numbers against the image.
    </p>}
  </div>
}

/** "Show page" opens the cited page in a side sheet. */
export function ShowPage({ cite, label = 'Show page' }: { cite: Cite; label?: string }) {
  const [open, setOpen] = useState(false)
  return <Dialog
    side="right" open={open} onOpenChange={setOpen} title={fileName(cite.doc)}
    description={`Page ${cite.page} of ${fileName(cite.doc)}.`}
    trigger={<Button size="sm" variant="ghost" className="px-2"><FileText />{label}</Button>}
  >
    <Quote cite={cite} page={false} />
    {open && <PageImage cite={cite} />}
  </Dialog>
}

/** A verified quote with where it came from. Unverified quotes are never shown as evidence. */
export function Quote({ cite, page = true }: { cite: Cite; page?: boolean }) {
  if (!cite.verified) return <p className="text-xs text-muted-foreground">
    Needs a person: this quote was not verified on {fileName(cite.doc)}, page {cite.page}.
  </p>
  return <figure className="grid gap-2">
    <blockquote className="border-l-2 border-input pl-3 text-[13px] leading-5 [overflow-wrap:anywhere]">“{cite.quote}”</blockquote>
    <figcaption className="flex flex-wrap items-center justify-between gap-2">
      <FileRef doc={cite.doc} page={cite.page} />{page && <ShowPage cite={cite} />}
    </figcaption>
  </figure>
}
