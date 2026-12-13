from app.api import diagnosis_results
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, OperationalError

from app.api import (
    auth, conversations, network_specs, configurations, deployments,
    jobs, saved_networks, diagnoses, admin, users,
)

app = FastAPI(
    title="SND API",
    description="Backend API for the SND"
)

@app.get("/health", tags=["Health"])
def health_check():
    return {"status": "ok"}

app.include_router(auth.router)
app.include_router(conversations.router)
app.include_router(network_specs.router)
app.include_router(configurations.router)
app.include_router(deployments.router)
app.include_router(jobs.router)
app.include_router(saved_networks.router)
app.include_router(diagnoses.router)
app.include_router(diagnosis_results.router)
app.include_router(admin.router)
app.include_router(users.router)


@app.exception_handler(IntegrityError)
async def integrity_error(request, exc):
    return JSONResponse(status_code=409, content={"detail": "Operation conflicts with existing data"})


@app.exception_handler(OperationalError)
async def database_unavailable(request, exc):
    return JSONResponse(status_code=503, content={"detail": "Database unavailable"})
