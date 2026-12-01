from datetime import datetime, timezone
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .services.ingestion import validate_metadata


class EventCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    scenario_id: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._:-]+$")
    device_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    source_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    source_type: str = Field(min_length=1, max_length=64)
    source_sequence: int = Field(ge=0, le=9_223_372_036_854_775_807)
    timestamp: datetime
    event_type: str = Field(min_length=1, max_length=64)
    severity: str = Field(min_length=1, max_length=16)
    username: Optional[str] = Field(default=None, max_length=128)
    session_id: Optional[str] = Field(default=None, max_length=128)
    source_ip: Optional[str] = Field(default=None, max_length=64)
    description: str = Field(min_length=1, max_length=2000)
    metadata: dict[str, Any] = Field(default_factory=dict)
    synthetic: bool = False

    @field_validator("timestamp")
    @classmethod
    def require_timezone(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Timestamps must include a UTC-compatible timezone.")
        return value.astimezone(timezone.utc)

    @field_validator("metadata")
    @classmethod
    def bounded_metadata(cls, value):
        return validate_metadata(value)


class EventOut(BaseModel):
    event_id: str
    scenario_id: str
    device_id: str
    source_id: str
    source_type: str
    source_sequence: int
    timestamp: str
    event_type: str
    severity: str
    username: Optional[str]
    session_id: Optional[str]
    source_ip: Optional[str]
    description: str
    metadata: dict[str, Any]
    synthetic: bool
    receipt_timestamp: str
    event_hash: str
    previous_record_hash: str
    chain_sequence: int
    integrity_status: str = "unverified"


class SimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str = "A"
    device_id: str = Field(default="device-alpha", min_length=1, max_length=128)


class DemoTamperRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1, max_length=128)
