import assert from 'node:assert/strict'
import { readFileSync, readdirSync, existsSync } from 'node:fs'
import { resolve, dirname } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { registerHooks } from 'node:module'
import ts from 'typescript'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

// Exercise actual screen markup without a browser or a DOM testing package.
registerHooks({
  resolve(specifier, context, next) {
    if (specifier.startsWith('.') && context.parentURL && !/\.[a-z]+$/.test(specifier)) {
      const base = resolve(dirname(fileURLToPath(context.parentURL)), specifier)
      const found = ['.ts', '.tsx'].map(extension => base + extension).find(existsSync)
      if (found) return next(pathToFileURL(found).href, context)
    }
    return next(specifier, context)
  },
  load(url, context, next) {
    if (/\.tsx?$/.test(url)) return { format: 'module', shortCircuit: true, source: ts.transpileModule(readFileSync(fileURLToPath(url), 'utf8'), { compilerOptions: { module: ts.ModuleKind.ESNext, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022 } }).outputText }
    return next(url, context)
  },
})
globalThis.window = {}
globalThis.document = { createElement: () => ({ style: {} }) }
globalThis.matchMedia = () => ({ matches: false })
const folder = resolve(process.env.UI_REFERENCE ?? '../../../interlock/tasks/ui_reference')
const steps = Object.fromEntries(readdirSync(folder).filter(name => name.endsWith('.json') && name !== 'summary.json').map(name => [name.slice(0, -5), JSON.parse(readFileSync(resolve(folder, name), 'utf8'))]))
const run = { id: 'reference', summary: JSON.parse(readFileSync(resolve(folder, 'summary.json'), 'utf8')), steps, reviews: [] }
const { getRun } = await import('../src/api.ts')
const originalFetch = globalThis.fetch
globalThis.fetch = async () => Response.json(run)
const decoded = await getRun('reference')
globalThis.fetch = originalFetch
assert.ok(decoded.data)
assert.ok(Object.values(decoded.data.steps).every(step => Array.isArray(step) || !step.error), 'Every reference step must pass API validation')
for (const name of ['Overview', 'Interfaces', 'Compliance']) {
  const Screen = (await import(`../src/${name}.tsx`)).default
  const html = renderToStaticMarkup(React.createElement(Screen, { run: decoded.data, retry() {}, reviewed() {}, query: new URLSearchParams('step=submittal_ours_t1_submittal_rev1_substitution&req=R013') }))
  assert.ok(html.length > 2000, `${name} renders its real content`)
  assert.ok(!html.includes('F:\\Projects'), `${name} must not display full document paths`)
  if (name === 'Overview') assert.match(html, /59 of 59 text units accounted for/)
  if (name === 'Interfaces') { assert.match(html, /67.8/); assert.match(html, /Copy request/); assert.match(html, /Show page/) }
  if (name === 'Compliance') { assert.match(html, /Override/); assert.match(html, /winding material/); assert.match(html, /Confidence/) }
}
console.log('Render checks passed: three populated screens, reference API shapes and file names.')
