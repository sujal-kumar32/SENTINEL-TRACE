from enum import Enum
from typing import Literal
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class HypothesisType(str, Enum):
    SUSPICIOUS_AUTHENTICATION = "suspicious_authentication_activity"
    ACCOUNT_COMPROMISE = "possible_account_compromise"
    SENSITIVE_FILE_ACCESS = "sensitive_file_access"
    UNAUTHORISED_TRANSFER = "possible_unauthorised_data_transfer"
    LEGITIMATE_ADMIN = "legitimate_administrative_or_vpn_activity"
    DEVICE_INTERRUPTION = "device_reporting_interruption"


class PreliminaryAssessment(str, Enum):
    POSSIBLE = "Possible"
    UNCERTAIN = "Uncertain"
    CONTRADICTED = "Contradicted"
    REQUIRES_INVESTIGATION = "Requires investigation"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentObservation(StrictModel):
    statement: str = Field(max_length=1000)
    evidence_ids: list[str] = Field(default_factory=list, max_length=50)
    classification: Literal["observation", "interpretation"] = "observation"


class AgentHypothesis(StrictModel):
    hypothesis_id: str = Field(max_length=80)
    hypothesis_type: HypothesisType
    title: str = Field(max_length=200)
    description: str = Field(max_length=1500)
    supporting_evidence_ids: list[str] = Field(default_factory=list, max_length=50)
    contradictory_evidence_ids: list[str] = Field(default_factory=list, max_length=50)
    required_evidence_types: list[str] = Field(default_factory=list, max_length=30)
    missing_evidence_types: list[str] = Field(default_factory=list, max_length=30)
    preliminary_assessment: PreliminaryAssessment


class AffectedEntity(StrictModel):
    entity_type: Literal["user", "device", "session", "source"]
    entity_id: str = Field(max_length=200)
    evidence_ids: list[str] = Field(default_factory=list, max_length=50)


class TimelineEntry(StrictModel):
    timestamp: str = Field(max_length=64)
    event_id: str
    summary: str = Field(max_length=500)


class InvestigatorOutput(StrictModel):
    investigation_id: str
    summary: str = Field(max_length=2000)
    observations: list[AgentObservation] = Field(default_factory=list, max_length=50)
    hypotheses: list[AgentHypothesis] = Field(default_factory=list, max_length=20)
    affected_entities: list[AffectedEntity] = Field(default_factory=list, max_length=50)
    timeline: list[TimelineEntry] = Field(default_factory=list, max_length=100)
    supporting_evidence_ids: list[str] = Field(default_factory=list, max_length=100)
    contradictory_evidence_ids: list[str] = Field(default_factory=list, max_length=100)
    missing_evidence: list[str] = Field(default_factory=list, max_length=50)
    recommended_investigation_steps: list[str] = Field(default_factory=list, max_length=30)
    limitations: list[str] = Field(default_factory=list, max_length=30)


class SkepticOutput(StrictModel):
    reviewed_hypothesis_id: str
    objections: list[str] = Field(default_factory=list, max_length=30)
    alternative_explanations: list[str] = Field(default_factory=list, max_length=30)
    contradictory_evidence_ids: list[str] = Field(default_factory=list, max_length=100)
    unsupported_claims: list[str] = Field(default_factory=list, max_length=30)
    missing_evidence: list[str] = Field(default_factory=list, max_length=50)
    recommended_checks: list[str] = Field(default_factory=list, max_length=30)
    assessment: PreliminaryAssessment


class InvestigationRequest(StrictModel):
    scenario_id: str = Field(min_length=1, max_length=32)
    device_id: str | None = Field(default=None, max_length=128)
    start_time: datetime | None = None
    end_time: datetime | None = None
    account_filter: str | None = Field(default=None, max_length=128)
    session_filter: str | None = Field(default=None, max_length=128)
    include_ai: bool = True


class StressTestRequest(StrictModel):
    action: Literal[
        "exclude",
        "restore",
        "apply_sandbox_integrity",
        "add_contradiction",
        "add_alternative",
    ]
    evidence_id: str | None = Field(default=None, max_length=128)
    claim_id: str | None = Field(default=None, max_length=128)


class RevalidationRequest(StrictModel):
    excluded_evidence_ids: list[str] | None = Field(default=None, max_length=100)


class EvidenceSelectionRequest(StrictModel):
    evidence_id: str = Field(min_length=1, max_length=128)


class BaselineEvaluationRequest(StrictModel):
    scenario_id: str = Field(min_length=1, max_length=32)
    device_id: str | None = Field(default=None, max_length=128)
