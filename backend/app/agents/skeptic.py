from ..investigation_schemas import SkepticOutput
from .opencode_client import generate_structured
from .prompts import SKEPTIC_INSTRUCTIONS


def challenge(investigation_id, investigator_output, evidence):
    payload = {
        "investigation_id": investigation_id,
        "investigator_proposal": investigator_output,
        "evidence_records": evidence,
    }
    return generate_structured(SKEPTIC_INSTRUCTIONS, payload, SkepticOutput)
