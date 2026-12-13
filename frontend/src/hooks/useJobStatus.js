import { useEffect, useState } from 'react'
import { getJob } from '../api/jobs.js'

const POLL_INTERVAL_MS = 2000
const MAX_RETRY_MS = 30000

// attempt: bump it to poll the same job again (e.g. after a retry put it back in the queue).
export function useJobStatus(jobId, attempt = 0) {
    const [result, setResult] = useState({
        jobId: null,
        job: null,
        error: null
    })

    useEffect(() => {
        if (!jobId) return
        
        let cancelled = false
        let timerId
        let consecutiveErrors = 0

        async function poll() {
            try {
                const job = await getJob(jobId)

                if (cancelled) return

                consecutiveErrors = 0
                setResult({ jobId, job, error: null })

                if (job.status === "pending" || job.status === "running") {
                    timerId = setTimeout(poll, POLL_INTERVAL_MS)
                }
            } catch (error) {
                if (cancelled) return

                setResult((current) => ({
                    jobId,
                    job: current.jobId === jobId ? current.job : null,
                    error,
                }))

                const statusCode = Number(error.status)

                if (statusCode === 401 || statusCode === 403) {
                    return
                }

                consecutiveErrors += 1

                const retryDelay = Math.min(
                    POLL_INTERVAL_MS * 2 ** Math.min(consecutiveErrors - 1, 4),
                    MAX_RETRY_MS
                )

                timerId = setTimeout(poll, retryDelay)
            }
        }

        poll()

        return () => {
            cancelled = true
            clearTimeout(timerId)
        }
    }, [jobId, attempt])

    const job = result.jobId === jobId ? result.job : null
    const error = result.jobId === jobId ? result.error : null

    return {
        job,
        status: job?.status ?? null,
        error,
        loading: Boolean(jobId) && !job && !error
    }
}