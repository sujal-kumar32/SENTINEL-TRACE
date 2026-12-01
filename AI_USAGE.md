# AI usage

## Development tools

GitHub Copilot/Copilot CLI was used to implement and validate the FastAPI, React, SQLite, evidence, collector, authentication and verification changes.

## Application AI

SENTINEL TRACE uses OpenCode inference only for optional Investigator and Skeptic proposals. The Evidence Survival Engine remains deterministic and authoritative.

## Current status

- Provider: OpenCode.
- Configured model: `deepseek-v4.1-flash`.
- Model catalog discovery: PASS.
- Model discovery connection: PASS.
- Minimal live structured generation: NOT AVAILABLE.
- Paid variant: HTTP 402; available credit or a subscription is required.
- Explicit free variant: HTTP 429; quota/rate limit reached.
- Deterministic investigation: PASS.

No key is stored in source or documentation. Live evidence is not sent externally unless `AI_ALLOW_NON_SYNTHETIC=true` is explicitly enabled after privacy review.

## Configuration

```text
AI_PROVIDER=opencode
AI_ENABLED=true
OPENCODE_API_KEY=<configured outside source control>
OPENCODE_BASE_URL=https://opencode.ai/inference/openai/v1
OPENCODE_MODEL=deepseek-v4.1-flash
AI_TIMEOUT_SECONDS=30
AI_MAX_OUTPUT_TOKENS=2048
AI_ALLOW_NON_SYNTHETIC=false
```
