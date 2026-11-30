from datetime import datetime


def validate_agent_references(agent_output, available_evidence_ids):
    evidence_records = {}
    if available_evidence_ids and isinstance(available_evidence_ids[0], dict):
        evidence_records = {item["event_id"]: item for item in available_evidence_ids}
        available = set(evidence_records)
    else:
        available = set(available_evidence_ids)
    cited = set(agent_output.get("supporting_evidence_ids", []))
    cited.update(agent_output.get("contradictory_evidence_ids", []))
    for item in agent_output.get("observations", []):
        cited.update(item.get("evidence_ids", []))
    for item in agent_output.get("hypotheses", []):
        cited.update(item.get("supporting_evidence_ids", []))
        cited.update(item.get("contradictory_evidence_ids", []))
    for item in agent_output.get("affected_entities", []):
        cited.update(item.get("evidence_ids", []))
    cited.update(item.get("event_id") for item in agent_output.get("timeline", []))
    invalid = sorted(cited - available)
    invalid_timeline_entries = []
    for entry in agent_output.get("timeline", []):
        event = evidence_records.get(entry.get("event_id"))
        if not event:
            continue
        try:
            actual_time = datetime.fromisoformat(str(event["timestamp"]).replace("Z", "+00:00"))
            proposed_time = datetime.fromisoformat(str(entry["timestamp"]).replace("Z", "+00:00"))
            if actual_time != proposed_time:
                invalid_timeline_entries.append(entry["event_id"])
        except (KeyError, ValueError, TypeError):
            invalid_timeline_entries.append(entry["event_id"])
    entity_fields = {
        "user": "username",
        "device": "device_id",
        "session": "session_id",
        "source": "source_id",
    }
    invalid_entities = []
    for entity in agent_output.get("affected_entities", []):
        field = entity_fields[entity["entity_type"]]
        cited_records = [
            evidence_records[event_id]
            for event_id in entity.get("evidence_ids", [])
            if event_id in evidence_records
        ]
        if not any(record.get(field) == entity["entity_id"] for record in cited_records):
            invalid_entities.append(entity["entity_id"])
    return {
        "valid": not invalid and not invalid_timeline_entries and not invalid_entities,
        "invalid_evidence_ids": invalid,
        "accepted_evidence_ids": sorted(cited & available),
        "invalid_timeline_entries": sorted(set(invalid_timeline_entries)),
        "invalid_entities": sorted(set(invalid_entities)),
        "unsupported_claims": [
            {
                "hypothesis_id": hypothesis["hypothesis_id"],
                "reason": "The hypothesis cites evidence IDs that are not in this verified snapshot.",
            }
            for hypothesis in agent_output.get("hypotheses", [])
            if set(hypothesis.get("supporting_evidence_ids", []) + hypothesis.get("contradictory_evidence_ids", [])) - available
        ],
    }


def validate_hypotheses_against_claims(hypotheses, claims, reference_validation):
    claim_by_type = {claim["claim_type"]: claim for claim in claims}
    result = []
    for hypothesis in hypotheses:
        evaluated = claim_by_type.get(hypothesis["hypothesis_type"])
        invalid_refs = sorted(
            set(hypothesis["supporting_evidence_ids"] + hypothesis["contradictory_evidence_ids"])
            - set(reference_validation["accepted_evidence_ids"])
        )
        result.append({
            "hypothesis_id": hypothesis["hypothesis_id"],
            "ai_proposed_hypothesis": hypothesis,
            "deterministic_claim": evaluated,
            "unsupported_evidence_ids": invalid_refs,
            "validation_status": (
                "UNSUPPORTED" if invalid_refs
                else evaluated["status"] if evaluated
                else "UNSUPPORTED"
            ),
            "validation_reason": (
                "AI output referenced evidence outside the verified investigation snapshot."
                if invalid_refs
                else evaluated["reason"] if evaluated
                else "No deterministic claim template supports this hypothesis type."
            ),
        })
    return result
