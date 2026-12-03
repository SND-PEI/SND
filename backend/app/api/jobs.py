from fastapi import APIRouter
from sqlalchemy import select
from app.api.dependencies import DB, CurrentUser, owned
from app.models.job import Job, JobStep
from app.models.configuration import ConfigGeneration
from app.schemas.jobs import JobResponse, JobStepResponse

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
