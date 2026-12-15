import io
import logging
import zipfile
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import DB, CurrentUser, owned, resource_id
from app.db.session import session_factory
from app.models.configuration import ConfigGeneration, GeneratedConfig
from app.models.job import Job, JobStep
from app.repositories.network_specs import get_version, validated_spec
from app.schemas.configurations import ConfigGenerationResponse, CreateConfigGenerationRequest
from app.schemas.jobs import JobAcceptedResponse
from shared.models.network_spec import NetworkSpec
from worker.config_generator.render import render, EXPECTED
from worker.config_generator.package import readme

router = APIRouter(tags=["Configurations"])
logger = logging.getLogger(__name__)


def generate_files(data):
    spec = NetworkSpec.model_validate(data)
    files = render(spec)
    files.pop(EXPECTED, None)
    files["/README.md"] = readme(spec)
    return files


async def run_generation(job_id: UUID, generation_id: UUID, data: dict):
    """In-process execution, using a separate transaction after acceptance is committed."""
    factory = session_factory()
    try:
        async with factory.begin() as db:
            job = await db.get(Job, job_id)
            job.status = "running"
        files = await run_in_threadpool(generate_files, data)
        async with factory.begin() as db:
            job = await db.get(Job, job_id)
            db.add_all([GeneratedConfig(generation_id=generation_id, path=path, content=content,
                template="config_generator", version=data["revision"]) for path, content in files.items()])
            job.status = "succeeded"
            db.add(JobStep(job_id=job_id, position=0, name="generate_configurations", status="succeeded"))
    except Exception:
        logger.exception("Configuration generation failed for job %s", job_id)
        async with factory.begin() as db:
            job = await db.get(Job, job_id)
            job.status = "failed"
            db.add(JobStep(job_id=job_id, position=0, name="generate_configurations", status="failed",
                           error="Configuration generation failed", error_lines=[]))


@router.post("/network-specs/{spec_id}/config-generations", status_code=202, response_model=JobAcceptedResponse,
    summary="Request configuration generation", description="Persist a generation job for the selected validated revision, then render files in a background task.")
async def generate_configurations(spec_id: str, data: CreateConfigGenerationRequest,
                                  tasks: BackgroundTasks, db: DB, user: CurrentUser):
    version = await get_version(db, spec_id, data.version, user.id)
    spec = validated_spec(version)
    job = Job(user_id=user.id, type="config_generation")
    db.add(job)
    await db.flush()
    generation = ConfigGeneration(job_id=job.id, spec_id=version.spec_id, version=version.version)
    db.add(generation)
    await db.flush()
    # Background work may start before a yield dependency is finalized.
    await db.commit()
    tasks.add_task(run_generation, job.id, generation.id, spec.model_dump(mode="json"))
    return {"job_id": str(job.id)}


async def generation_for_user(db, generation_id, user_id):
    row = await db.get(ConfigGeneration, resource_id(generation_id))
    if row is None:
        raise HTTPException(404, "Resource not found")
    job = await owned(db, Job, str(row.job_id), user_id)
    if job.status != "succeeded":
        raise HTTPException(409, "Configuration generation is not complete")
    return row


async def generated_files(db, generation_id):
    files = list(await db.scalars(select(GeneratedConfig).where(
        GeneratedConfig.generation_id == generation_id).order_by(GeneratedConfig.path)))
    if not files or any(config.content is None for config in files):
        raise HTTPException(409, "Generated artifacts are unavailable")
    return files


@router.get("/config-generations/{generation_id}", response_model=ConfigGenerationResponse,
    summary="Retrieve configuration generation results", description="Retrieve persisted files from a successful generation owned by the authenticated user.")
async def get_config_generation(generation_id: str, db: DB, user: CurrentUser):
    row = await generation_for_user(db, generation_id, user.id)
    return {"id": str(row.id), "job_id": str(row.job_id), "spec_id": str(row.spec_id), "version": row.version,
        "configurations": [{"path": c.path, "content": c.content, "template": c.template, "version": c.version}
                           for c in await generated_files(db, row.id)]}


@router.get("/config-generations/{generation_id}/download", response_class=Response,
    responses={200: {"content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}}},
    summary="Download generated configuration files", description="Download stored file contents as a ZIP, preserving the VM directory layout plus README.md.")
async def download_configurations(generation_id: str, db: DB, user: CurrentUser):
    row = await generation_for_user(db, generation_id, user.id)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for config in await generated_files(db, row.id):
            archive.writestr(config.path.lstrip("/"), config.content)
    return Response(output.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="snd-{row.id}.zip"'})
