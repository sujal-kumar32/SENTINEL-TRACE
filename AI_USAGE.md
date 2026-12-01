# AI usage

## Development tools

GitHub Copilot/Copilot CLI was used to implement and validate the FastAPI, React, SQLite, evidence, collector, authentication and verification changes.

## Application AI

SENTINEL TRACE can use OpenCode or the Anthropic Claude API only for optional Investigator and Skeptic proposals. The Evidence Survival Engine remains deterministic and authoritative.

## Current status

- Default provider: OpenCode.
- Anthropic provider: implemented and covered by mocked API tests; no live Claude request has been made.
- OpenCode model catalog discovery: PASS.
- OpenCode live structured generation: NOT AVAILABLE in the last recorded check (paid variant HTTP 402; free variant HTTP 429).
- Deterministic investigation: PASS.

No key is stored in source or documentation. Live evidence is not sent externally unless `AI_ALLOW_NON_SYNTHETIC=true` is explicitly enabled after privacy review.

## Configuration

```text
AI_PROVIDER=opencode
AI_ENABLED=true
OPENCODE_API_KEY=<configured outside source control>
OPENCODE_BASE_URL=https://opencode.ai/inference/openai/v1
OPENCODE_MODEL=deepseek-v4.1-flash
# To use Claude, set AI_PROVIDER=anthropic and configure:
ANTHROPIC_API_KEY=<configured outside source control>
ANTHROPIC_BASE_URL=https://api.anthropic.com
ANTHROPIC_MODEL=claude-sonnet-4-5
AI_TIMEOUT_SECONDS=30
AI_MAX_OUTPUT_TOKENS=2048
AI_ALLOW_NON_SYNTHETIC=false
```

Claude Max is a Claude app subscription and does not include Anthropic API usage; API requests require an Anthropic Console key and API billing. Never paste API keys into chat, frontend configuration or source files.
