from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, Field

class EventCreate(BaseModel):
    event_id: str = Field(min_length=1, max_length=128)
    scenario_id: str
    device_id: str
    source_id: str
    source_type: str
    source_sequence: int = Field(ge=0)
    timestamp: datetime
    event_type: str
    severity: str
    username: Optional[str] = None
    session_id: Optional[str] = None
    source_ip: Optional[str] = None
    description: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    synthetic: bool = True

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
    scenario_id: str = "A"
    device_id: str = "device-alpha"

class DemoTamperRequest(BaseModel):
    event_id: str = Field(min_length=1, max_length=128)
