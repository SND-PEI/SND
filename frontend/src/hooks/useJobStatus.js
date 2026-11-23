import { useEffect, useState } from 'react'
import { getJob } from '../api/jobs.js'

const POLL_INTERVAL_MS = 2000

export function useJobStatus(jobId) {
    const [result, setResult] = useState({
        jobId: null,
        job: null,
        error: null
    })

    useEffect(() => {
        if (!jobId) return
        
        let cancelled = false
        let timerId

        async function poll() {
            try {
                const job = await getJob(jobId)

                if (cancelled) return

                setResult({ jobId, job, error: null })

                if (job.status === "pending" || job.status === "running") {
                    timerId = setTimeout(poll, POLL_INTERVAL_MS)
                }
            } catch (error) {
                if (cancelled) return

                setResult({ jobId, job: null, error })
            }
        }

        poll()

        return () => {
            cancelled = true
            clearTimeout(timerId)
        }
    }, [jobId])

    const job = result.jobId === jobId ? result.job : null
    const error = result.jobId === jobId ? result.error : null

    return {
        job,
        status: job?.status ?? null,
        error,
        loading: Boolean(jobId) && !job && !error
    }
}