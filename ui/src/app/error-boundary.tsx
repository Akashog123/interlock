// Owns recovery from an unexpected error in routed content.
import { Component } from 'react'
import type { ReactNode } from 'react'
import { ErrorState } from '../components/states.tsx'

export class ErrorBoundary extends Component<{ children: ReactNode }, { error: boolean }> {
  state = { error: false }
  static getDerivedStateFromError() { return { error: true } }
  // The screen shows a plain retry; the console keeps the stack for debugging.
  componentDidCatch(error: unknown) { console.error('Screen failed to render', error) }
  render() {
    if (this.state.error) return <ErrorState error="Could not load this information. Please retry." onRetry={() => window.location.reload()} />
    return this.props.children
  }
}
