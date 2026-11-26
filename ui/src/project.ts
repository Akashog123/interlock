/** A project typed into the New project screen, turned into the run manifest the server checks again. */

export const packageTypes = ['transformer', 'switchboard', 'switchgear', 'panelboard', 'ups', 'chiller', 'feeder',
  'generator', 'utility', 'ats', 'other'] as const
export type PackageType = typeof packageTypes[number]
export const typeNames: Record<PackageType, string> = {
  transformer: 'Transformer', switchboard: 'Switchboard', switchgear: 'Switchgear', panelboard: 'Panelboard',
  ups: 'UPS', chiller: 'Chiller', feeder: 'Feeder', generator: 'Generator', utility: 'Utility service',
  ats: 'Transfer switch', other: 'Other equipment',
}

/** `file` is the name the server stored it under (sent in the manifest); `name` is what the person chose. */
export interface Upload { file: string; name: string; pages: number; empty_pages: number[] }
export interface PackageDraft {
  id: number; name: string; type: PackageType; section: string
  submittal?: Upload; revised?: Upload
  site: string; leadMin: string; leadMax: string; review: string
}
export interface LinkDraft { from: string; to: string }
export interface ProjectDraft { title: string; spec?: Upload; first: string; last: string; packages: PackageDraft[]; links: LinkDraft[] }

let nextId = 0
export const newPackage = (type: PackageType = 'transformer', name = ''): PackageDraft =>
  ({ id: ++nextId, name, type, section: '', site: '', leadMin: '', leadMax: '', review: '' })
export const emptyDraft = (): ProjectDraft =>
  ({ title: '', first: '', last: '', packages: [newPackage('transformer', 't1')], links: [] })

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
export function runName(title: string, now = new Date()): string {
  // Local time, as the person reads their clock (a run started at 03:52 IST is ...0352, not ...2222).
  const two = (n: number) => String(n).padStart(2, '0')
  const stamp = `${now.getFullYear()}${two(now.getMonth() + 1)}${two(now.getDate())}${two(now.getHours())}${two(now.getMinutes())}`
  return `${slug(title)}-${stamp}`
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
      if (!isoDate(p.site)) problems.push(`${label}: required-on-site date is missing.`)
      if (!(low >= 0 && high >= low)) problems.push(`${label}: lead time needs a minimum and a maximum in weeks, minimum first.`)
      if (p.review.trim() && !(whole(p.review) >= 0)) problems.push(`${label}: review days must be a whole number.`)
    }
  })
  draft.links.forEach((link, i) => {
    if (!names.includes(link.from) || !names.includes(link.to)) problems.push(`Connection ${i + 1}: choose two packages.`)
    else if (link.from === link.to) problems.push(`Connection ${i + 1}: a package cannot feed itself.`)
  })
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
  const changes = draft.packages.flatMap((p, i) => p.submittal && p.revised
    ? [{ old: p.submittal.file, new: p.revised.file, package: names[i] }] : [])
  if (changes.length) manifest.changes = changes
  const dates = draft.packages.flatMap((p, i) => p.site.trim() ? [{
    item: names[i], package: names[i], required_on_site: p.site,
    lead_time_weeks_min: weeks(p.leadMin), lead_time_weeks_max: weeks(p.leadMax),
    ...(p.review.trim() ? { review_days: whole(p.review) } : {}),
  }] : [])
  if (dates.length) manifest.dates = dates
  return { manifest, problems }
}
