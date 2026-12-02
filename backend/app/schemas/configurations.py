from pydantic import BaseModel, Field


class CreateConfigGenerationRequest(BaseModel):
    # spec_id is supplied in the URL; version maps to NetworkSpec.revision.
    version: int = Field(gt=0)


class GeneratedConfigResponse(BaseModel):
    path: str
    content: str
    template: str
    version: int = Field(gt=0)


class ConfigGenerationResponse(BaseModel):
    id: str
    job_id: str
    configurations: list[GeneratedConfigResponse]
    spec_id: str
    version: int = Field(gt=0)
