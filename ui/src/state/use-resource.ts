// Owns keyed async resources and discards stale results.
import { useCallback, useEffect, useState } from 'react'
import { message } from '../api/http.ts'
import type { Result } from '../api/http.ts'

/** Discard responses from a previous run or an unmounted screen. */
export function useResource<T>(key: string, load: (key: string) => Promise<Result<T>>) {
  const [state, setState] = useState<{ key: string; result: Result<T> | null }>({ key, result: null })
  const [version, setVersion] = useState(0)
  useEffect(() => {
    let active = true
    Promise.resolve().then(() => load(key)).catch((): Result<T> => ({ data: null, error: message }))
      .then(result => { if (active) setState({ key, result }) })
    return () => { active = false }
  }, [key, load, version])
  const retry = useCallback(() => setVersion(v => v + 1), [])
  return { result: state.key === key ? state.result : null, retry }
}

export type Resource<T> = ReturnType<typeof useResource<T>>
