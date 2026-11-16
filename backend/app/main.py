from fastapi import FastAPI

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
app.include_router(admin.router)
app.include_router(users.router)
