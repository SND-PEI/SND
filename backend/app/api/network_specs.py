from datetime import datetime, timezone
from fastapi import APIRouter
from sqlalchemy import select
from app.api.dependencies import DB, CurrentUser, owned
from app.models.network_spec import NetworkSpecModel, NetworkSpecVersion
from app.repositories.network_specs import get_version, validated_spec, version_response
from app.schemas.network_specs import ApprovalResponse, NetworkSpecDiffResponse, NetworkSpecResponse, NetworkSpecVersionResponse

router = APIRouter(prefix="/network-specs", tags=["Network specifications"])


@router.get("/{spec_id}", response_model=NetworkSpecResponse, summary="Retrieve a network specification", description="Return the latest stored revision owned by the authenticated user.")
async def get_network_spec(spec_id: str, db: DB, user: CurrentUser):
    return version_response(await get_version(db, spec_id, None, user.id))


@router.get("/{spec_id}/versions", response_model=list[NetworkSpecVersionResponse], summary="List specification versions", description="Return immutable revisions in ascending order.")
async def list_network_spec_versions(spec_id: str, db: DB, user: CurrentUser):
    spec = await owned(db, NetworkSpecModel, spec_id, user.id)
    rows = await db.scalars(select(NetworkSpecVersion).where(NetworkSpecVersion.spec_id == spec.id).order_by(NetworkSpecVersion.version))
    return [version_response(row) for row in rows]


@router.get("/{spec_id}/versions/{version}", response_model=NetworkSpecVersionResponse, summary="Retrieve an exact specification version", description="Retrieve the selected revision without replacing it with the latest.")
async def get_network_spec_version(spec_id: str, version: int, db: DB, user: CurrentUser):
    return version_response(await get_version(db, spec_id, version, user.id))


@router.get("/{spec_id}/versions/{version}/diff", response_model=NetworkSpecDiffResponse, summary="Review changes from the previous version", description="Compare top-level fields to the previous stored revision (compared to an empty object for the first revision). Changes contain field, before and after.")
async def get_network_spec_diff(spec_id: str, version: int, db: DB, user: CurrentUser):
    row = await get_version(db, spec_id, version, user.id)
    previous = await db.scalar(select(NetworkSpecVersion).where(NetworkSpecVersion.spec_id == row.spec_id,
        NetworkSpecVersion.version < version).order_by(NetworkSpecVersion.version.desc()).limit(1))
    before = previous.spec_data if previous else {}
    changes = [{"field": key, "before": before.get(key), "after": row.spec_data.get(key)}
        for key in sorted(before.keys() | row.spec_data.keys()) if before.get(key) != row.spec_data.get(key)]
    return {"spec_id": str(row.spec_id), "version": version, "changes": changes}


@router.post("/{spec_id}/versions/{version}/approve", response_model=ApprovalResponse, summary="Approve an exact specification version", description="Approve only a validated revision. Approval is idempotent and does not start deployment.")
async def approve_network_spec(spec_id: str, version: int, db: DB, user: CurrentUser):
    row = await get_version(db, spec_id, version, user.id, lock=True)
    validated_spec(row)
    if row.approved_at is None:
        row.approved_at = datetime.now(timezone.utc)
    row.status = "approved"
    await db.flush()
    return {"spec_id": str(row.spec_id), "version": version, "approved": True}
