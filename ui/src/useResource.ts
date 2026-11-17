import { useEffect, useState } from 'react'
import type { Result } from './api'

/** Discard responses from a previous run or an unmounted screen. */
export function useResource<T>(key: string, load: (key: string) => Promise<Result<T>>) {
  const [state, setState] = useState<{ key: string; result: Result<T> | null }>({ key, result: null })
  const [version, setVersion] = useState(0)
  useEffect(() => {
    let active = true
    load(key).then(result => { if (active) setState({ key, result }) })
    return () => { active = false }
  }, [key, load, version])
  return { result: state.key === key ? state.result : null, retry: () => setVersion(v => v + 1) }
}
