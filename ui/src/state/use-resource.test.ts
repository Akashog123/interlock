/** Owns resource lifecycle regressions with a minimal React hook scheduler. */
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import type { Result } from '../api/http.ts'

// React effects cannot run in server rendering. Substitute only the hooks this
// module consumes, keeping its actual loader/cancellation logic under test.
const hookSource = `export const useState = value => globalThis.__resourceHooks.useState(value);
export const useEffect = (effect, deps) => globalThis.__resourceHooks.useEffect(effect, deps);
export const useCallback = fn => fn;`
const registration = registerHooks({
  resolve(specifier, context, next) {
    if (specifier === 'react' && context.parentURL?.endsWith('/state/use-resource.ts')) {
      return { url: 'data:text/javascript,' + encodeURIComponent(hookSource), shortCircuit: true }
    }
    return next(specifier, context)
  },
})
let cursor = 0
const values: unknown[] = []
let dependencies: unknown[] | undefined
let cleanup: (() => void) | undefined
let effect: (() => void | (() => void)) | undefined
let writes = 0
const hooks = {
  useState(initial: unknown) {
    const index = cursor++
    if (!(index in values)) values[index] = initial
    return [values[index], (next: unknown) => {
      writes++
      values[index] = typeof next === 'function' ? next(values[index]) : next
    }]
  },
  useEffect(next: () => void | (() => void), deps: unknown[]) {
    if (!dependencies || deps.some((value, index) => !Object.is(value, dependencies![index]))) {
      cleanup?.()
      cleanup = undefined
      effect = next
      dependencies = deps
    }
  },
}
;(globalThis as unknown as { __resourceHooks: typeof hooks }).__resourceHooks = hooks
const { useResource } = await import('./use-resource.ts')
const ResourceHost = (key: string, load: (key: string) => Promise<Result<string>>) => {
  cursor = 0
  const resource = useResource(key, load)
  if (effect) { const pending = effect; effect = undefined; cleanup = pending() || undefined }
  return resource
}
const reset = () => {
  cleanup?.()
  cleanup = undefined
  dependencies = undefined
  effect = undefined
  values.length = 0
  writes = 0
}
const settle = () => new Promise<void>(resolve => setImmediate(resolve))
const deferred = () => {
  let resolve!: (value: Result<string>) => void
  const promise = new Promise<Result<string>>(done => { resolve = done })
  return { promise, resolve }
}
try {
  for (const load of [
    async () => { throw new Error('loader rejected') },
    () => { throw new Error('loader threw synchronously') },
  ]) {
    reset()
    assert.equal(ResourceHost('ours', load).result, null)
    await settle()
    assert.deepEqual(ResourceHost('ours', load).result, { data: null, error: 'Could not load this information. Please retry.' })
  }

  reset()
  const first = deferred(), second = deferred()
  const load = (key: string) => key === 'first' ? first.promise : second.promise
  ResourceHost('first', load)
  await settle()
  assert.equal(ResourceHost('second', load).result, null, 'Changing keys hides old data')
  await settle()
  second.resolve({ data: 'current', error: null })
  await settle()
  first.resolve({ data: 'stale', error: null })
  await settle()
  assert.equal(ResourceHost('second', load).result?.data, 'current', 'An earlier response cannot overwrite the current key')

  reset()
  const pending = deferred()
  const pendingLoad = () => pending.promise
  ResourceHost('ours', pendingLoad)
  await settle()
  cleanup?.()
  cleanup = undefined
  const beforeUnmount = writes
  pending.resolve({ data: 'late', error: null })
  await settle()
  assert.equal(writes, beforeUnmount, 'Unmount discards an in-flight response')

  reset()
  const earlier = deferred(), refreshed = deferred()
  let calls = 0
  const reload = () => (++calls === 1 ? earlier.promise : refreshed.promise)
  const resource = ResourceHost('ours', reload)
  await settle()
  resource.retry()
  ResourceHost('ours', reload)
  await settle()
  refreshed.resolve({ data: 'refreshed', error: null })
  await settle()
  earlier.resolve({ data: 'stale', error: null })
  await settle()
  assert.equal(ResourceHost('ours', reload).result?.data, 'refreshed', 'Retry cancels the previous request for the same key')
  console.log('Resource checks passed: rejected/thrown loaders, key changes, unmount and retry cancellation.')
} finally {
  reset()
  registration.deregister()
  delete (globalThis as unknown as { __resourceHooks?: typeof hooks }).__resourceHooks
}
