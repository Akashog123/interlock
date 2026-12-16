/** A project typed into the New project screen, turned into the run manifest the server checks again. */

import { packageTypes } from './types.ts'
import type { PackageType } from './types.ts'
export { packageTypes }
export type { PackageType }
export const typeNames: Record<PackageType, string> = {
  transformer: 'Transformer', switchboard: 'Switchboard', switchgear: 'Switchgear', panelboard: 'Panelboard',
  ups: 'UPS', chiller: 'Chiller', feeder: 'Feeder', generator: 'Generator', utility: 'Utility service',
  ats: 'Transfer switch', other: 'Other equipment',
}

/** `file` is the name the server stored it under (sent in the manifest); `name` is what the person chose. */
export interface Upload { file: string; name: string; pages: number; empty_pages: number[] }
/** CSV schedule. `file` is the stored name (`manifest.schedule`); `rows` is how many data rows parsed, not a spreadsheet row number. */
export interface ScheduleFile { file: string; name: string; rows: number }
export interface PackageDraft {
  id: number; name: string; type: PackageType; section: string
  submittal?: Upload; revised?: Upload
  site: string; leadMin: string; leadMax: string; review: string
}
interface LinkDraft { from: string; to: string }
export interface BidDraft {
  id: number; bidder: string; upload?: Upload
  price: string; currency: string; pricePage: string; priceQuote: string
  leadMin: string; leadMax: string; leadPage: string; leadQuote: string; leadBasis: string
}
/** Currencies the server's award rule accepts (interlock.inputs.CURRENCIES). */
export const currencies = ['USD', 'EUR', 'GBP', 'INR', 'JPY', 'CNY', 'CAD', 'AUD', 'CHF', 'NZD', 'SEK', 'NOK', 'DKK',
  'SGD', 'HKD', 'AED', 'SAR', 'ZAR', 'BRL', 'MXN'] as const
const currencySet = new Set<string>(currencies)
export interface ProjectDraft {
  title: string; spec?: Upload; revisedSpec?: Upload; schedule?: ScheduleFile; first: string; last: string
  packages: PackageDraft[]; links: LinkDraft[]; bidPackage: string; bids: BidDraft[]
}

let nextId = 0
export const newPackage = (type: PackageType = 'transformer', name = ''): PackageDraft =>
  ({ id: ++nextId, name, type, section: '', site: '', leadMin: '', leadMax: '', review: '' })
export const newBid = (): BidDraft =>
  ({ id: ++nextId, bidder: '', price: '', currency: 'USD', pricePage: '', priceQuote: '', leadMin: '', leadMax: '', leadPage: '', leadQuote: '', leadBasis: 'unknown' })
export const emptyDraft = (): ProjectDraft =>
  ({ title: '', first: '', last: '', packages: [newPackage('transformer', 't1')], links: [], bidPackage: '', bids: [] })

/** Replace one package; a rename carries its connections with it. */
export function replacePackage(draft: ProjectDraft, index: number, next: PackageDraft): Pick<ProjectDraft, 'packages' | 'links'> {
  const before = draft.packages[index]?.name.trim(), after = next.name.trim()
  const rename = (name: string) => before && name === before ? after : name
  return {
    packages: draft.packages.map((p, i) => i === index ? next : p),
    links: before === after ? draft.links : draft.links.map(link => ({ from: rename(link.from), to: rename(link.to) })),
  }
}

/** Folder and run names allow letters, digits, dot, dash and underscore only (the server's rule). */
export function slug(title: string): string {
  return title.normalize('NFKD').replace(/[^\w.-]+/g, '-').replace(/^[-.]+|-+$/g, '').slice(0, 40).toLowerCase() || 'project'
}
/** Local clock digits shared by project, demo and upload names. */
export function stamp(now = new Date(), separator = ''): string {
  const two = (value: number) => String(value).padStart(2, '0')
  return `${now.getFullYear()}${two(now.getMonth() + 1)}${two(now.getDate())}${separator}${two(now.getHours())}${two(now.getMinutes())}`
}
export function runName(title: string, now = new Date()): string {
  return `${slug(title)}-${stamp(now)}`
}

const whole = (text: string) => /^\d+$/.test(text.trim()) ? Number(text) : NaN
const weeks = (text: string) => /^\d+(\.\d+)?$/.test(text.trim()) ? Number(text) : NaN
const isoDate = (text: string) => /^\d{4}-\d{2}-\d{2}$/.test(text) && !Number.isNaN(Date.parse(text))

/** Every problem in one pass, in screen order, so the person fixes them together. */
export function buildManifest(draft: ProjectDraft): { manifest: Record<string, unknown> | null; problems: string[] } {
  const problems: string[] = []
  if (!draft.title.trim()) problems.push('Give the project a name.')
  if (!draft.spec) problems.push('Upload the spec PDF.')
  const first = draft.first.trim() ? whole(draft.first) : 1
  const last = draft.last.trim() ? whole(draft.last) : draft.spec?.pages ?? NaN
  if (draft.spec && !(first >= 1 && last >= first && last <= draft.spec.pages)) {
    problems.push(`Spec pages must be a range within 1 to ${draft.spec.pages}.`)
  }
  if (!draft.packages.length) problems.push('Add at least one package.')
  const names = draft.packages.map(p => p.name.trim())
  draft.packages.forEach((p, i) => {
    const label = names[i] || `Package ${i + 1}`
    if (!names[i]) problems.push(`${label}: give it a short name, such as t1.`)
    else if (!/^[A-Za-z0-9_.-]{1,40}$/.test(names[i]) || /^\.{1,2}$/.test(names[i])) {
      problems.push(`${label}: use letters, digits, dot, dash or underscore only (no spaces).`)
    } else if (names.indexOf(names[i]) !== i) problems.push(`${label}: another package has the same name.`)
    if (p.revised && !p.submittal) problems.push(`${label}: a revised submittal needs the original submittal too.`)
    const dated = [p.site, p.leadMin, p.leadMax, p.review].some(value => value.trim())
    if (dated) {
      const low = weeks(p.leadMin), high = weeks(p.leadMax)
      // The schedule's earliest need-by is the required-on-site date. A blank date is then not a problem.
      const site = p.site.trim()
      if (site && !isoDate(site)) problems.push(`${label}: required-on-site date is not a date written YYYY-MM-DD.`)
      else if (!isoDate(site) && !(draft.schedule?.file.trim() && !site)) problems.push(`${label}: required-on-site date is missing.`)
      if (!(low >= 0 && high >= low)) problems.push(`${label}: lead time needs a minimum and a maximum in weeks, minimum first.`)
      if (p.review.trim() && !(whole(p.review) >= 0)) problems.push(`${label}: review days must be a whole number.`)
    }
  })
  draft.links.forEach((link, i) => {
    if (!names.includes(link.from) || !names.includes(link.to)) problems.push(`Connection ${i + 1}: choose two packages.`)
    else if (link.from === link.to) problems.push(`Connection ${i + 1}: a package cannot feed itself.`)
  })
  const bidRows = draft.bids.filter(b => b.bidder.trim() || b.upload || b.price.trim() || b.pricePage.trim() || b.priceQuote.trim()
    || [b.leadMin, b.leadMax, b.leadPage, b.leadQuote].some(v => v.trim()) || b.leadBasis !== 'unknown')
  if (bidRows.length) {
    if (!draft.bidPackage.trim() || !names.includes(draft.bidPackage.trim())) problems.push('Bids: choose the package these bids are for.')
    const bidders: string[] = []
    bidRows.forEach(b => {
      const label = b.bidder.trim() || `Bid ${draft.bids.indexOf(b) + 1}`
      const bidder = b.bidder.trim()
      if (!bidder) problems.push(`${label}: enter the supplier name.`)
      else if (bidders.includes(bidder)) problems.push(`${label}: another bid has the same supplier name.`)
      else bidders.push(bidder)
      if (!b.upload) problems.push(`${label}: upload the bid PDF.`)
      const amount = b.price.trim() ? Number(b.price) : NaN
      if (!(Number.isFinite(amount) && amount >= 0)) problems.push(`${label}: price must be a number ≥ 0.`)
      const cur = b.currency.trim().toUpperCase()
      if (!currencySet.has(cur)) problems.push(`${label}: choose a supported currency (ISO code).`)
      const pricePage = b.pricePage.trim() ? whole(b.pricePage) : NaN
      if (b.upload && !(pricePage >= 1 && pricePage <= b.upload.pages)) problems.push(`${label}: price page must be within 1 to ${b.upload.pages}.`)
      else if (!b.upload && b.pricePage.trim() && !(pricePage >= 1)) problems.push(`${label}: price page must be a whole number.`)
      const quote = b.priceQuote.trim()
      if (!quote) problems.push(`${label}: copy the price line from the bid.`)
      else if (quote.length > 300) problems.push(`${label}: price quote must be at most 300 characters.`)
      const lead = [b.leadMin, b.leadMax, b.leadPage, b.leadQuote].map(v => v.trim())
      const leadAny = lead.some(Boolean) || b.leadBasis !== 'unknown'
      if (leadAny) {
        const low = weeks(b.leadMin), high = weeks(b.leadMax)
        const leadPage = b.leadPage.trim() ? whole(b.leadPage) : NaN
        if (!(low >= 0 && high >= low)) problems.push(`${label}: lead time needs a minimum and a maximum in weeks, minimum first.`)
        if (b.upload && !(leadPage >= 1 && leadPage <= b.upload.pages)) problems.push(`${label}: lead-time page must be within 1 to ${b.upload.pages}.`)
        else if (!b.leadPage.trim() || !(leadPage >= 1)) problems.push(`${label}: lead-time page must be a whole number.`)
        if (!b.leadQuote.trim()) problems.push(`${label}: copy the lead-time line from the bid.`)
        else if (b.leadQuote.trim().length > 300) problems.push(`${label}: lead-time quote must be at most 300 characters.`)
        if (!['approval', 'order', 'unknown'].includes(b.leadBasis)) problems.push(`${label}: lead time basis must be approval, order or unknown.`)
      }
    })
  }
  if (problems.length || !draft.spec) return { manifest: null, problems }
  const manifest: Record<string, unknown> = {
    project: draft.title.trim(),
    spec: { doc: draft.spec.file, first_page: first, last_page: last },
    packages: draft.packages.map((p, i) => ({
      name: names[i], type: p.type, spec_section: p.section.trim() || p.type,
      ...(p.submittal ? { submittal: p.submittal.file } : {}),
    })),
  }
  if (draft.links.length) manifest.links = draft.links.map(link => ({ from: link.from, to: link.to }))
  const changes: Record<string, unknown>[] = []
  if (draft.revisedSpec) changes.push({ old: draft.spec.file, new: draft.revisedSpec.file })
  draft.packages.forEach((p, i) => {
    if (p.submittal && p.revised) changes.push({ old: p.submittal.file, new: p.revised.file, package: names[i] })
  })
  if (changes.length) manifest.changes = changes
  if (bidRows.length) {
    manifest.bids = {
      package: draft.bidPackage.trim(),
      bids: bidRows.map(b => {
        const entry: Record<string, unknown> = {
          bidder: b.bidder.trim(), doc: b.upload!.file,
          price: Number(b.price), currency: b.currency.trim().toUpperCase(),
          price_page: whole(b.pricePage), price_quote: b.priceQuote.trim(),
        }
        const lead = [b.leadMin, b.leadMax, b.leadPage, b.leadQuote].map(v => v.trim())
        if (lead.some(Boolean) || b.leadBasis !== 'unknown') {
          entry.lead_time_weeks_min = weeks(b.leadMin)
          entry.lead_time_weeks_max = weeks(b.leadMax)
          entry.lead_time_page = whole(b.leadPage)
          entry.lead_time_quote = b.leadQuote.trim()
          entry.lead_time_basis = b.leadBasis
        }
        return entry
      }),
    }
  }
  const scheduleName = draft.schedule?.file.trim() ?? ''
  if (scheduleName) manifest.schedule = scheduleName
  const dates = draft.packages.flatMap((p, i) => {
    const site = p.site.trim()
    const filled = [site, p.leadMin, p.leadMax, p.review].some(value => value.trim())
    if (!filled || (!site && !scheduleName)) return []
    // A typed date is sent only when the person entered one. The server fills it from the schedule otherwise.
    return [{
      item: names[i], package: names[i],
      ...(site ? { required_on_site: site } : {}),
      lead_time_weeks_min: weeks(p.leadMin), lead_time_weeks_max: weeks(p.leadMax),
      ...(p.review.trim() ? { review_days: whole(p.review) } : {}),
    }]
  })
  if (dates.length) manifest.dates = dates
  return { manifest, problems }
}
