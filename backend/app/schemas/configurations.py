from pydantic import BaseModel


class CreateConfigGenerationRequest(BaseModel):
    # spec_id is supplied in the URL; version maps to NetworkSpec.revision.
    version: int


class GeneratedConfigResponse(BaseModel):
    path: str
    content: str
    template: str
    version: int


class ConfigGenerationResponse(BaseModel):
    id: str
    job_id: str
    configurations: list[GeneratedConfigResponse]
    spec_id: str
    version: int
    # TODO: Specify standalone file storage and download packaging.
