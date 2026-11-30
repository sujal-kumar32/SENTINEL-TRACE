from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OrganisationSyncRequest(StrictModel):
    investigation_id: str = Field(min_length=1, max_length=80)
    evidence_version: str = Field(min_length=64, max_length=64)


class ResponseActionRequest(StrictModel):
    investigation_id: str = Field(min_length=1, max_length=80)
    evidence_version: str = Field(min_length=64, max_length=64)
    action_type: str = Field(min_length=1, max_length=80)
    target_entity_id: str | None = Field(default=None, max_length=200)


class ResponseExecutionRequest(StrictModel):
    response_id: str = Field(min_length=1, max_length=80)
    human_approved: bool


class InvestigationReportRequest(StrictModel):
    investigation_id: str = Field(min_length=1, max_length=80)
