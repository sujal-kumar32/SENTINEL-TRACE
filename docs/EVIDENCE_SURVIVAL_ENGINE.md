# Evidence Survival Engine

## Purpose

The Evidence Survival Engine (ESE) makes investigation conclusions depend on explicit evidence requirements. When a record is excluded, fails integrity checks or is unavailable, the engine recomputes only the claims that depend on it. It does not attempt to recover evidence that was never collected.

The ESE is deterministic Python logic, not a Gemini prompt. It runs offline and remains available when Gemini is missing or unavailable.

## Evidence snapshots and states

An investigation captures a scenario-filtered, immutable evidence snapshot and a version hash. The snapshot records the full-vault integrity result while each selected record receives an investigation state:

- `VERIFIED`: the current full chain/checkpoint verification succeeded.
- `INTEGRITY_FAILED`: verification identified a record-level hash, sequence or chain violation for this record.
- `UNVERIFIED`: the record cannot be relied on because the overall integrity check failed without a precise local attribution.
- `EXCLUDED`: a duplicate fingerprint or explicit stress-test exclusion is not eligible to support a claim.
- `MISSING`: represented as a graph requirement when a required evidence type is absent; it is not an existing record.

Only verified, non-duplicate records can support deterministic claims. The snapshot includes no HMAC key or ingestion token. An evidence version change marks a saved investigation stale. Revalidation refreshes the selected snapshot, then reevaluates its claims and graph.

## Claim templates and rules

`services/evidence_survival_engine.py` contains a small set of claim templates. Each has one or more OR support sets, each containing AND requirements. The evaluator checks event types, duplicate fingerprints, matching device/user/session and timestamp ordering where the template requires it.

- Suspicious authentication: a failed login AND an unusual/impossible-travel login in the same context.
- Possible account compromise: an unusual login AND sensitive file access AND an outbound transfer, with a matching entity/session context.
- Sensitive file access: a verified sensitive-file-access record.
- Possible unauthorised transfer: related sensitive file access AND outbound transfer in the same context, transfer after file access within two hours, and an explicit denied/unauthorised policy result. An absent approval record alone never establishes unauthorised intent.
- Legitimate administrative/VPN activity: an authorised-administration record OR an approved-VPN record.
- Device reporting interruption: an explicit verified disconnection record. A missing heartbeat alone does not establish compromise or interruption.

Claims use `SUPPORTED`, `PARTIALLY_SUPPORTED`, `INSUFFICIENT`, `CONTESTED` and `REFUTED`. `REFUTED` is reserved for a matching, verified authorisation record that directly contradicts an unauthorised-transfer claim. Support means only that the configured rule is satisfied; it is not proof of a real-world fact.

The synthetic Scenario B marks its outbound transfer policy result as denied so that the rule has explicit authorisation evidence. Related events share a synthetic session and sequential timestamps. The scenario's ground-truth label is held outside the model input.

## Revalidation and stress testing

Stress-test state is stored separately from source evidence. It can:

1. Exclude an existing snapshot record (simulated unavailability).
2. Apply record IDs returned by real sandbox hash-chain verification.
3. Add a clearly labelled hypothetical contradictory challenge.
4. Re-include an existing verified snapshot record as an alternative.
5. Reset the investigation snapshot to its unmodified state.

The engine computes claim transitions, changed and unchanged claim lists, missing requirements, graph data, recovery recommendations and response eligibility after each operation. Actual sandbox failures only affect investigation records whose IDs match violations returned by the verifier. Resetting the investigation stress test does not restore the sandbox file; use the Evidence Integrity page's Restore Sandbox control for that.

## Dependency graph

NetworkX serializes actual snapshot records, source/user/device/session associations, claim support and contradictions, required/missing conditions, suggested alternative sources, and the potential simulated response node. The graph is not the Three.js overview globe. The React Flow view consumes this serialized API result and supports pan, zoom and node inspection.

Different events from a single source or session can form a correlated observation, but they are not treated as independent corroboration. Different source IDs alone do not prove real-world independence. The current synthetic rules expose this assumption in each claim result and do not claim independent source verification.

## Recovery recommendations and response eligibility

The source catalogue maps missing requirement types to potential sources such as identity-provider, file-server, firewall and change-management logs. Recommendations are ranked by how many missing requirements and claims they may address. The catalogue does not access those systems and does not claim that suggested records were recovered.

The Phase 3 interface currently reports only `ELIGIBLE_FOR_SIMULATION`, `BLOCKED_INSUFFICIENT_EVIDENCE` or `BLOCKED_CONTRADICTION` for a proposed account-containment simulation. It executes no operating-system, network or account action.

## Gemini Investigator and Skeptic

When both `GEMINI_API_KEY` and `GEMINI_MODEL` are configured, the backend makes separate structured JSON calls to the Investigator and Skeptic. The Investigator receives verified evidence fields; it does not receive scenario ground truth, record hashes, HMAC material, ingestion tokens, environment contents or unrestricted database access. The Skeptic receives the structured proposal and the same evidence, and is instructed to challenge it with benign alternatives and missing evidence.

Pydantic validates returned schemas, references are checked against the verified snapshot, and hypothesis types are allow-listed. Invalid responses are rejected from the displayed agent outputs. AI proposals remain distinct from deterministic claims. The two logical agents may use the same underlying Gemini model; separate calls do not guarantee independent correctness.

Security-event descriptions and metadata are untrusted content, not instructions. System instructions delimit that boundary, evidence is passed as JSON, inputs are size-limited, and outputs are validated. These measures reduce prompt-injection risk but cannot guarantee immunity.

Non-synthetic records are blocked from Gemini by default. Deliberately enabling `GEMINI_ALLOW_NON_SYNTHETIC=true` requires an operator to assess privacy, provider and data-handling obligations first. Gemini outage, invalid output or missing configuration leaves the deterministic engine available; no AI fallback result is fabricated.

## Gemini-only evaluation and limitations

`POST /api/evaluations/baseline` is an evaluation harness. It supplies the same verified synthetic evidence fields to a Gemini-only Investigator call without sending the deterministic conclusions or ground truth. If Gemini is not configured, the endpoint reports a pending baseline instead of inventing a comparison. When available, it reports synthetic expected-claim precision/recall, unsupported evidence references and unsupported claim types. These results are for the small synthetic scenarios only and do not demonstrate production efficacy or superiority.

The rules are intentionally small and scenario-oriented. Source independence, external authorisation, real-world identity and the truthfulness of upstream events are not established by this prototype. The SQLite database and locally stored checkpoint are not independent protection against full host compromise.
