from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import select, insert, delete
from app.api.dependencies import DB, CurrentUser, owned
from app.models.conversation import Message
from app.models.job import Job
from app.models.saved_network import SavedNetwork, saved_network_config_generations
from app.models.configuration import ConfigGeneration, GeneratedConfig
from app.models.network_spec import NetworkSpecModel
from app.repositories.network_specs import get_version
from app.schemas.saved_networks import SaveNetworkRequest, SavedNetworkResponse, UpdateSavedNetworkRequest

router = APIRouter(prefix="/saved-networks", tags=["Saved networks"])


async def saved_response(db, row):
    configs = await db.scalars(select(GeneratedConfig).join(saved_network_config_generations,
        saved_network_config_generations.c.generation_id == GeneratedConfig.generation_id)
        .where(saved_network_config_generations.c.saved_network_id == row.id).order_by(GeneratedConfig.path))
    conversation_id = await db.scalar(select(NetworkSpecModel.conversation_id).where(NetworkSpecModel.id == row.spec_id))
    return {"id": str(row.id), "name": row.name, "savedAt": row.saved_at,
        "conversation_id": str(conversation_id) if conversation_id else None,
        "spec_id": str(row.spec_id), "version": row.version, "user_request": row.user_request,
        "configurations": [{"path": c.path, "content": c.content or "", "template": c.template, "version": c.version} for c in configs]}


@router.post("", status_code=201, response_model=SavedNetworkResponse, summary="Save a network plan for reuse", description="Save an exact revision, its originating user request and latest successful configuration generation, if present.")
async def save_network(data: SaveNetworkRequest, db: DB, user: CurrentUser):
    version = await get_version(db, data.spec_id, data.version, user.id)
    # Follow provenance, rather than attaching an arbitrary message from the conversation.
    request = await db.scalar(select(Message.text).join(Job, Job.triggering_message_id == Message.id)
        .where(Job.id == version.produced_by_job_id, Job.user_id == user.id))
    if request is None:
        raise HTTPException(409, "Specification has no originating user request")
    row = SavedNetwork(user_id=user.id, name=data.name, spec_id=version.spec_id,
                       version=version.version, user_request=request)
    db.add(row)
    await db.flush()
    generation = await db.scalar(select(ConfigGeneration).join(Job).where(
        ConfigGeneration.spec_id == version.spec_id, ConfigGeneration.version == version.version,
        Job.user_id == user.id, Job.status == "succeeded")
        .order_by(ConfigGeneration.created_at.desc(), ConfigGeneration.id).limit(1))
    if generation:
        await db.execute(insert(saved_network_config_generations).values(saved_network_id=row.id, generation_id=generation.id))
    return await saved_response(db, row)


@router.get("", response_model=list[SavedNetworkResponse], summary="List saved networks", description="List saved networks owned by the authenticated user.")
async def list_saved_networks(db: DB, user: CurrentUser):
    rows = await db.scalars(select(SavedNetwork).where(SavedNetwork.user_id == user.id).order_by(SavedNetwork.saved_at.desc(), SavedNetwork.id))
    return [await saved_response(db, r) for r in rows]


@router.get("/{network_id}", response_model=SavedNetworkResponse, summary="Reopen a saved network", description="Retrieve the saved exact revision and configuration snapshot.")
async def get_saved_network(network_id: str, db: DB, user: CurrentUser):
    return await saved_response(db, await owned(db, SavedNetwork, network_id, user.id))


@router.patch("/{network_id}", response_model=SavedNetworkResponse, summary="Update a saved network", description="Rename a saved network without changing its specification. Explicit null is rejected.")
async def update_saved_network(network_id: str, data: UpdateSavedNetworkRequest, db: DB, user: CurrentUser):
    row = await owned(db, SavedNetwork, network_id, user.id)
    if "name" in data.model_fields_set:
        if data.name is None:
            raise HTTPException(422, "Name cannot be null")
        row.name = data.name
        await db.flush()
    return await saved_response(db, row)


@router.delete("/{network_id}", status_code=204, summary="Delete a saved network", description="Remove the bookmark and its associations; retain specifications, generated files and deployment history.")
async def delete_saved_network(network_id: str, db: DB, user: CurrentUser):
    row = await owned(db, SavedNetwork, network_id, user.id)
    await db.execute(delete(saved_network_config_generations).where(saved_network_config_generations.c.saved_network_id == row.id))
    await db.delete(row)
    await db.flush()
    return Response(status_code=204)
