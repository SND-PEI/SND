from pydantic import BaseModel


class GeneratedConfigResponse(BaseModel):
    path: str
    template: str
    version: int


class ConfigGenerationResponse(BaseModel):
    id: str
    job_id: str
    configurations: list[GeneratedConfigResponse]
    # TODO: Specify generation/version association and standalone file storage.
