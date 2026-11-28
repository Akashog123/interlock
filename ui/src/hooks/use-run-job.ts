// Owns non-overlapping job polling and elapsed time for run screens.
import { useEffect, useState } from 'react'
import { pollRun } from '../api/client.ts'

export function useRunJob(onOpened: (id: string) => void) {
  const [job, setJob] = useState<{ id: string; started: number } | null>(null)
  const [seconds, setSeconds] = useState(0)
  const [pollError, setPollError] = useState('')
  const [version, setVersion] = useState(0)
  useEffect(() => {
    if (!job) return
    const tick = setInterval(() => setSeconds((Date.now() - job.started) / 1000), 1000)
    const stop = pollRun(job.id, status => {
      setPollError('')
      if (status.state !== 'running') { setJob(null); onOpened(job.id) }
    }, setPollError)
    return () => { stop(); clearInterval(tick) }
  }, [job, onOpened, version])
  const startJob = (id: string) => {
    setPollError('')
    setSeconds(0)
    setJob({ id, started: Date.now() })
  }
  const retryPoll = () => { setPollError(''); setVersion(value => value + 1) }
  return { job, seconds, pollError, startJob, retryPoll }
}
