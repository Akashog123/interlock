// Owns the shared runs/config context shape; the provider lives in app-data.tsx.
import { createContext, useContext } from 'react'
import type { Resource } from '../state/use-resource.ts'
import type { Config, SavedRun } from '../domain/types.ts'

export type AppData = { runs: Resource<SavedRun[]>; config: Resource<Config>; refresh: () => void }
// Standalone server renders retain the same loading state as useResource.
const pending = { result: null, retry() {} }
export const AppDataContext = createContext<AppData>({ runs: pending, config: pending, refresh() {} })

export function useAppData() { return useContext(AppDataContext) }
