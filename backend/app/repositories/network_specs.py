"""Shared exact-version lookup and immutable version insertion for the Planner."""
from fastapi import HTTPException
from sqlalchemy import select
from pydantic import ValidationError
from app.api.dependencies import owned
from app.models.network_spec import NetworkSpecModel, NetworkSpecVersion
from shared.models.network_spec import NetworkSpec


async def get_version(db, spec_id, version, user_id, *, lock=False):
    spec = await owned(db, NetworkSpecModel, spec_id, user_id)
    query = select(NetworkSpecVersion).where(NetworkSpecVersion.spec_id == spec.id)
    if version is not None:
        query = query.where(NetworkSpecVersion.version == version)
    query = query.order_by(NetworkSpecVersion.version.desc()).limit(1)
    if lock:
        query = query.with_for_update()
    row = await db.scalar(query)
    if row is None:
        raise HTTPException(404, "Specification version not found")
    return row


def validated_spec(row):
    if row.status not in {"validated", "approved"}:
        raise HTTPException(409, "Specification version is not validated")
    try:
        return NetworkSpec.model_validate(row.spec_data)
    except ValidationError:
        raise HTTPException(409, "Stored specification is invalid") from None


async def add_version(db, spec_id, spec: NetworkSpec, *, produced_by_job_id=None):
    # Insert only: the composite primary key rejects rewriting a revision.
    row = NetworkSpecVersion(spec_id=spec_id, version=spec.revision,
        status="validated", spec_data=spec.model_dump(mode="json"),
        produced_by_job_id=produced_by_job_id)
    db.add(row)
    await db.flush()
    return row


def version_response(row):
    try:
        NetworkSpec.model_validate(row.spec_data)
    except ValidationError:
        raise HTTPException(409, "Stored specification is invalid") from None
    return {"id": str(row.spec_id), "status": row.status, "createdAt": row.created_at, "spec": row.spec_data}
