import networkx as nx


def build_dependency_graph(evidence, claims, recovery=None, eligibility=None):
    graph = nx.DiGraph()
    claim_by_id = {claim["claim_id"]: claim for claim in claims}
    for event in evidence:
        event_id = event["event_id"]
        graph.add_node(
            f"evidence:{event_id}",
            type="evidence",
            label=event.get("event_type", "Evidence"),
            state=event.get("state", "UNVERIFIED"),
            event_id=event_id,
            details={
                "timestamp": event.get("timestamp"),
                "device_id": event.get("device_id"),
                "username": event.get("username"),
                "session_id": event.get("session_id"),
                "source_id": event.get("source_id"),
                "description": event.get("description"),
                "simulated_for_stress_test": bool(event.get("simulated_for_stress_test")),
            },
        )
        for field, node_type in (
            ("source_id", "source"),
            ("username", "user"),
            ("device_id", "device"),
            ("session_id", "session"),
        ):
            value = event.get(field)
            if value:
                entity_id = f"{node_type}:{value}"
                graph.add_node(entity_id, type=node_type, label=str(value), state="VERIFIED")
                graph.add_edge(f"evidence:{event_id}", entity_id, type="ASSOCIATED_WITH")

    for claim in claims:
        claim_node = f"claim:{claim['claim_id']}"
        graph.add_node(
            claim_node,
            type="claim",
            label=claim["title"],
            state=claim["status"],
            claim_id=claim["claim_id"],
            details={"reason": claim["reason"]},
        )
        for event_id in claim["supporting_evidence_ids"]:
            graph.add_edge(f"evidence:{event_id}", claim_node, type="SUPPORTS")
        for event_id in claim["contradictory_evidence_ids"]:
            evidence_node = f"evidence:{event_id}"
            if evidence_node not in graph:
                graph.add_node(
                    evidence_node,
                    type="evidence",
                    label="Simulated contradictory evidence",
                    state="UNVERIFIED",
                    event_id=event_id,
                    details={"simulated_for_stress_test": True},
                )
            graph.add_edge(evidence_node, claim_node, type="CONTRADICTS")
        for requirement in claim.get("required_evidence_types", []):
            requirement_id = f"requirement:{claim['claim_id']}:{requirement}"
            missing = requirement in claim["missing_evidence_types"]
            graph.add_node(
                requirement_id,
                type="evidence_requirement",
                label=requirement,
                state="MISSING" if missing else "REQUIRED",
            )
            graph.add_edge(claim_node, requirement_id, type="REQUIRES")
            if missing:
                graph.add_edge(requirement_id, claim_node, type="MISSING_REQUIREMENT")
        for requirement in claim["missing_evidence_types"]:
            requirement_id = f"missing:{claim['claim_id']}:{requirement}"
            graph.add_node(requirement_id, type="missing", label=requirement, state="MISSING")
            graph.add_edge(requirement_id, claim_node, type="MISSING_REQUIREMENT")
    for source in recovery or []:
        source_id = f"alternative-source:{source['source_type']}"
        graph.add_node(
            source_id,
            type="alternative_source",
            label=source["label"],
            state="SUGGESTED",
            details={
                "exists_in_synthetic_environment": source["exists_in_synthetic_environment"],
                "independence_note": source["independence_note"],
            },
        )
        for claim_id in source["relevant_claim_ids"]:
            claim = claim_by_id[claim_id]
            for requirement in set(source["could_resolve_requirements"]) & set(claim["missing_evidence_types"]):
                graph.add_edge(source_id, f"missing:{claim_id}:{requirement}", type="ALTERNATIVE_SOURCE")
    if eligibility:
        response_id = "response:simulate_account_containment"
        graph.add_node(
            response_id,
            type="potential_response_action",
            label=eligibility["action_type"],
            state=eligibility["eligibility_status"],
            details={"explanation": eligibility["explanation"], "real_world_action_executed": False},
        )
        for claim_id in eligibility["required_claim_ids"]:
            graph.add_edge(f"claim:{claim_id}", response_id, type="REQUIRES")
    return {
        "nodes": [
            {"id": node_id, **attributes}
            for node_id, attributes in sorted(graph.nodes(data=True))
        ],
        "edges": [
            {"source": source, "target": target, **attributes}
            for source, target, attributes in sorted(graph.edges(data=True))
        ],
    }


def validate_graph_references(graph, evidence_ids, claim_ids):
    node_ids = {node["id"] for node in graph["nodes"]}
    allowed = {f"evidence:{item}" for item in evidence_ids} | {f"claim:{item}" for item in claim_ids}
    allowed |= {
        node["id"] for node in graph["nodes"]
        if node["type"] in {
            "source", "user", "device", "session", "missing",
            "evidence_requirement", "alternative_source", "potential_response_action",
        }
    }
    return all(
        edge["source"] in node_ids and edge["target"] in node_ids
        and edge["source"] in allowed and edge["target"] in allowed
        for edge in graph["edges"]
    )
