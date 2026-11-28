// Owns the shared runs/config resources and refreshes them on focus or creation.
import { useCallback, useEffect, useMemo } from 'react'
import type { ReactNode } from 'react'
import { getConfig, getRuns } from '../api/client.ts'
import { useResource } from '../state/use-resource.ts'
import { AppDataContext } from './app-data-context.ts'

export function AppDataProvider({ children }: { children: ReactNode }) {
  const runs = useResource('runs', getRuns)
  const config = useResource('config', getConfig)
  const refreshRuns = runs.retry
  const refreshConfig = config.retry
  const refresh = useCallback(() => { refreshRuns(); refreshConfig() }, [refreshRuns, refreshConfig])
  useEffect(() => {
    window.addEventListener('focus', refresh)
    return () => window.removeEventListener('focus', refresh)
  }, [refresh])
  const value = useMemo(() => ({ runs, config, refresh }), [runs, config, refresh])
  return <AppDataContext.Provider value={value}>{children}</AppDataContext.Provider>
}

