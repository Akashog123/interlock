/// <reference types="vite/client" />

interface Window { Charts: {
  bullet: (element: HTMLElement, rows: { label: string; value: number; target: number; tolerance: number }[], options: { max: number; format: (value: number) => string }) => void
  barList: (element: HTMLElement, rows: { label: string; value: number }[], options: { format: (value: number) => string; thin: boolean; colour?: string }) => void
} }
