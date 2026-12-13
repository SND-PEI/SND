from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from app.api.dependencies import DB, CurrentUser, owned
from app.models.job import Job, JobStep
from shared.models.statuses import JobStatus
from app.models.configuration import ConfigGeneration
from app.schemas.jobs import JobAcceptedResponse, JobResponse, JobStepResponse

router = APIRouter(prefix="/jobs", tags=["Jobs"])


@router.get("/{job_id}", response_model=JobResponse, summary="Retrieve asynchronous operation progress", description="Retrieve a persisted job belonging to the authenticated user.")
async def get_job(job_id: str, db: DB, user: CurrentUser):
    row = await owned(db, Job, job_id, user.id)
    generation_id = await db.scalar(select(ConfigGeneration.id).where(ConfigGeneration.job_id == row.id))
    return {"id": str(row.id), "type": row.type, "status": row.status,
            "generation_id": str(generation_id) if generation_id else None}


@router.get("/{job_id}/steps", response_model=list[JobStepResponse], summary="Retrieve job execution steps", description="Retrieve persisted steps in execution order.")
async def get_job_steps(job_id: str, db: DB, user: CurrentUser):
    job = await owned(db, Job, job_id, user.id)
    rows = await db.scalars(select(JobStep).where(JobStep.job_id == job.id).order_by(JobStep.position))
    return [{"name": r.name, "status": r.status, "error": r.error, "error_lines": r.error_lines} for r in rows]


@router.post("/{job_id}/retry", status_code=202, response_model=JobAcceptedResponse,
             summary="Retry a failed planning job",
             description="Puts a failed planning job back in the queue for the same message, so the message is not "
                         "sent twice. 409 for other job types or statuses.")
async def retry_job(job_id: str, db: DB, user: CurrentUser):
    row = await owned(db, Job, job_id, user.id, lock=True)
    if row.type != "planning" or row.status != JobStatus.FAILED:
        raise HTTPException(409, "Only a failed planning job can be retried")
    row.status = JobStatus.PENDING
    await db.flush()
    return {"job_id": str(row.id)}
