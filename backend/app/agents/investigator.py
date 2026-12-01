from ..investigation_schemas import InvestigatorOutput
from .opencode_client import generate_structured
from .prompts import INVESTIGATOR_INSTRUCTIONS


def investigate(investigation_id, evidence):
    payload = {
        "investigation_id": investigation_id,
        "evidence_records": evidence,
    }
    return generate_structured(INVESTIGATOR_INSTRUCTIONS, payload, InvestigatorOutput)
