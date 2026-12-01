# SENTINEL TRACE Architecture

## Authentication, tenant storage and data realms
User sessions and memberships are validated against the platform database. Each authenticated request receives its organisation from server-side membership; tenant selection is not accepted from request data. Each organisation has separate live and demo SQLite stores, checkpoints, sandbox copies, investigation data, response state/audit and reports. The synthetic simulator logs in as an Overseer and calls the authorized demo-simulation API; it does not use a shared ingestion token or write synthetic events to live evidence.

Live device ingestion requires a device credential issued to an organisation and device ID. The backend validates each event, writes it to that organisation's live SQLite database inside an immediate transaction and appends it to the SHA-256 hash chain. The event's chain sequence and previous record hash are committed atomically with the evidence record. Synthetic scenario events are written only to the same organisation's separate demo realm.

## Evidence and trust boundary

The frontend communicates through REST endpoints and never accesses SQLite directly. Original evidence rows are not edited by investigation, stress-test or AI endpoints. Investigation snapshots, claims, graph data and stress-test state are persisted in the active organisation's database. Historical legacy databases are preserved in backups and are not opened or migrated by tenant APIs.

The HMAC-SHA256 checkpoint stores the chain sequence and latest event hash at the configured checkpoint path. The prototype trust boundary is not independent protection from a fully compromised server.

## Investigation pipeline
1. Select existing vault evidence by scenario and optional device.
2. Verify the complete vault chain and checkpoint; tag each snapshot record as `VERIFIED`, `INTEGRITY_FAILED`, `UNVERIFIED` or `EXCLUDED`.
3. Keep scenario ground truth out of all model inputs.
4. Evaluate predefined claim templates deterministically. Each template has AND requirements, optional OR support sets, entity/session/time predicates and direct-contradiction checks.
5. If configured and privacy-eligible, send only verified structured evidence fields to the Gemini Investigator. The Skeptic receives a separate call with the Investigator proposal and the same evidence.
6. Validate agent schemas and all evidence references. AI hypotheses remain separate from deterministic claim results.
7. Serialize evidence, entity, claim, missing-requirement, suggested-source and potential-response nodes with NetworkX.
8. Persist the snapshot and deterministic results. Evidence changes make the saved snapshot stale until revalidation.

The deterministic engine does not require network access. The two agents may use the same underlying Gemini model and do not guarantee independent correctness.

## Simulated response and reports
The response router stores virtual devices, accounts, sessions, connections, response records and append-only lifecycle events in `response-simulation.db`, separate from the evidence vault. Synthetic scenario sessions can be synchronized only from a current investigation snapshot with verified integrity. Response evaluation independently rechecks snapshot freshness, current and snapshot integrity, both required deterministic claims, contradictions, required evidence states, identity correlation and the active virtual target.

The only executable action is `REVOKE_SUSPICIOUS_SESSION`, and it requires a separate explicit human approval. Execution re-evaluates policy and changes only the matching virtual session and its simulated connections. Policy blocks and approvals are recorded in the response audit. Resetting the virtual organisation preserves both the original evidence vault and response history. No endpoint changes the host operating system, firewall, real accounts, processes or external services.

Investigation reports are persisted snapshots containing evidence counts and IDs, integrity/staleness state, deterministic claims, recovery recommendations, response eligibility and response audit history. They explicitly describe synthetic-data and attribution limitations. The existing Gemini baseline evaluation may remain pending when quota is exhausted; pending results are not converted into scores.

## Stress-test isolation
Exclusions, sandbox-derived integrity findings and explicit hypothetical contradictions are recorded only in an investigation's stress state. These operations never update the source evidence table. Cryptographic integrity status is obtained by verifying the existing sandbox database against the configured checkpoint. A simulated contradiction is clearly labelled as hypothetical and is not presented as collected evidence.

## Device state and limitations
Device heartbeats are derived from received evidence and simulation state. A missing heartbeat creates uncertainty, not a conclusion of compromise. Recovery-source recommendations do not query external systems. Response eligibility can permit only a simulated action; it executes no real remediation. The local checkpoint and SQLite store do not provide protection against complete host compromise.
