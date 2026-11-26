import assert from 'node:assert/strict'
import { buildManifest, emptyDraft, newPackage, replacePackage, runName, slug } from './project.ts'
import type { ProjectDraft } from './project.ts'

const spec = { file: 'a1_Spec 26.pdf', name: 'Spec 26.pdf', pages: 40, empty_pages: [] }
const sheet = (file: string) => ({ file, name: file, pages: 2, empty_pages: [] })
const ready = (): ProjectDraft => ({
  ...emptyDraft(), title: 'Building A', spec, first: '12', last: '20',
  packages: [{ ...newPackage('transformer', 't1'), submittal: sheet('t1.pdf') }, { ...newPackage('switchboard', 'msb1'), section: 'Switchboards', submittal: sheet('msb.pdf') }],
  links: [{ from: 't1', to: 'msb1' }],
})

const good = buildManifest(ready())
assert.deepEqual(good.problems, [])
assert.deepEqual(good.manifest, {
  project: 'Building A', spec: { doc: 'a1_Spec 26.pdf', first_page: 12, last_page: 20 },
  packages: [{ name: 't1', type: 'transformer', spec_section: 'transformer', submittal: 't1.pdf' },
    { name: 'msb1', type: 'switchboard', spec_section: 'Switchboards', submittal: 'msb.pdf' }],
  links: [{ from: 't1', to: 'msb1' }],
})

// Optional parts appear only when filled in.
const dated = ready()
dated.packages[0] = { ...dated.packages[0], revised: sheet('t1 rev1.pdf'), site: '2027-09-01', leadMin: '30', leadMax: '38.5', review: '21' }
const full = buildManifest(dated).manifest!
assert.deepEqual(full.changes, [{ old: 't1.pdf', new: 't1 rev1.pdf', package: 't1' }])
assert.deepEqual(full.dates, [{ item: 't1', package: 't1', required_on_site: '2027-09-01', lead_time_weeks_min: 30, lead_time_weeks_max: 38.5, review_days: 21 }])

// Every problem is named in one pass, and nothing is sent.
const bad = ready()
bad.title = ' '
bad.first = '30'; bad.last = '50'
bad.packages[1] = { ...bad.packages[1], name: 't1', revised: sheet('x.pdf'), submittal: undefined, site: '2027-02-30x', leadMin: '9', leadMax: '3' }
bad.links = [{ from: 't1', to: 't1' }, { from: 't1', to: 'ghost' }]
const result = buildManifest(bad)
assert.equal(result.manifest, null)
assert.deepEqual(result.problems, [
  'Give the project a name.', 'Spec pages must be a range within 1 to 40.', 't1: another package has the same name.',
  't1: a revised submittal needs the original submittal too.', 't1: required-on-site date is missing.',
  't1: lead time needs a minimum and a maximum in weeks, minimum first.',
  'Connection 1: a package cannot feed itself.', 'Connection 2: choose two packages.',
])
assert.deepEqual(buildManifest(emptyDraft()).problems, ['Give the project a name.', 'Upload the spec PDF.'])

// Blank page range means the whole spec.
assert.deepEqual(buildManifest({ ...ready(), first: '', last: '' }).manifest!.spec, { doc: 'a1_Spec 26.pdf', first_page: 1, last_page: 40 })

// Renaming a package carries its connections; ids stay unique.
const renamed = replacePackage(ready(), 1, { ...ready().packages[1], name: 'MSB-A' })
assert.deepEqual(renamed.links, [{ from: 't1', to: 'MSB-A' }])
assert.notEqual(newPackage().id, newPackage().id)

// Names the server accepts: letters, digits, dot, dash, underscore.
for (const title of ['Building A / Phase 2', '../../etc', 'Ünïcode — room', '']) assert.match(slug(title), /^[\w.-]{1,40}$/)
assert.equal(slug('../../etc'), 'etc')
// Built from local parts, so the stamp matches the clock on the person's machine.
assert.equal(runName('Building A', new Date(2026, 10, 25, 3, 4)), 'building-a-202611250304')
assert.equal(runName('x', new Date(2026, 0, 2, 23, 59)), 'x-202601022359')
console.log('New project checks passed: manifest shape, optional parts, all problems at once, renames and safe names.')
// Package names follow the server's rule: they become parts of output file names.
for (const name of ['msb 1', 'x/../y', '..', 'a'.repeat(41)]) {
  const draft = ready(); draft.packages[1] = { ...draft.packages[1], name }; draft.links = []
  assert.ok(buildManifest(draft).problems.some(p => p.includes('letters, digits')), name)
}
console.log('Package name rule matches the server.')
