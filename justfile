# Windows uses PowerShell, Unix-like systems use sh
set windows-shell := ["pwsh.exe", "-NoLogo", "-Command"]
set shell := ["sh", "-cu"]

# `just check` is the gate. People, agents and CI run this one recipe, in this order,
# and each step fails the whole. The workflow names no tool this file does not, which is
# what makes green here mean green in CI. The Python steps run first, then the PWA's.
check: lint format-check typecheck vulture test web-check

# The auto-fixing half of the gate, both halves.
fix: lint-fix format web-fix

# One shared .venv at the repo root, the PWA's node_modules from the lock, and the
# Chromium its story tests run in.
sync:
    uv sync --group dev
    cd web && npm ci
    cd web && npx playwright install chromium

# --- The gate's Python steps ------------------------------------------------------

lint:
    uv run ruff check

lint-fix:
    uv run ruff check --fix

format:
    uv run ruff format

format-check:
    uv run ruff format --check

typecheck:
    uv run mypy

vulture:
    uv run vulture

# The whole suite, with the coverage floor. A single file is `uv run pytest tests/x.py`,
# which measures nothing and so can never fail on the floor. Four workers, not `auto`:
# each builds its own session fixtures, and one per core swamps a big machine.
test:
    uv run pytest -q -n 4 --cov --cov-report=term

# --- The gate's PWA steps (web/, ADR 0002) ----------------------------------------

# Install from the lock, check the generated API client against docs/openapi.json, lint,
# format-check, type-check, test, build the PWA, then drive the build in a real browser
# against a real daemon (`npm run e2e`).
# `npm test` runs the unit tests in jsdom and every Storybook story in Chromium.
web-check:
    cd web && npm ci --no-audit --no-fund
    cd web && npm run api:check
    cd web && npm run lint
    cd web && npm run format:check
    cd web && npm run typecheck
    cd web && npm test
    cd web && npm run build
    cd web && npm run e2e

web-fix:
    cd web && npm run lint -- --fix
    cd web && npm run format

# --- Not the gate -----------------------------------------------------------------

# The component gallery (Storybook), at http://localhost:6006. Dev-only.
storybook:
    cd web && npm run storybook

# Rewrite docs/openapi.json from the daemon's served schema, after an API change, then
# the PWA's generated client (web/src/api/schema.ts) from it.
openapi:
    uv run python tools/export_openapi.py docs/openapi.json
    cd web && npm ci --no-audit --no-fund
    cd web && npm run api

# The suite five times over, shuffled, to find flakes before a run does.
stress count="5":
    uv run pytest -q -n 4 --count={{count}} --junitxml=stress-report.xml

# The commit hooks: the fast checks and a secret scan before a commit, the message
# convention on it, and a secret scan of what a push sends.
install-hooks:
    uv run pre-commit install
    uv run pre-commit install --hook-type commit-msg
    uv run pre-commit install --hook-type pre-push

# The wayfinder map's takeable tickets, in map order. `--all` adds blocked and claimed ones.
frontier *args:
    @sh tools/frontier.sh {{args}}

# Refresh recordings by hand; never run in CI. `just record agentmail [scenario...]`
# re-records the AgentMail API into tests/recordings/agentmail (needs AGENTMAIL_API_KEY),
# and `just record drive` the Google Drive API (needs GOOGLE_ACCESS_TOKEN,
# see tools/record_http.py). Anything else is a launcher scenario recorded against real
# Claude (cheap model) into tests/cassettes: `just record reply tool_use error`, which
# spends the subscription. Read what changed before committing it.
record +names:
    #!/usr/bin/env sh
    set -eu
    case "{{names}}" in
        agentmail*|drive*) exec uv run python tools/record_http.py {{names}} ;;
        *) exec uv run python tools/record_launcher.py {{names}} ;;
    esac

# Recall@5 per query type against labelled queries (docs/recall-eval.md). Not the gate.
# No arguments: the synthetic store and its label set. Or `just recall-eval STORE LABELS`
# for a real store and label file outside the repo.
recall-eval store="" labels="":
    #!/usr/bin/env sh
    set -eu
    if [ -n "{{store}}" ]; then
        exec uv run ea eval recall --store "{{store}}" --labels "{{labels}}"
    fi
    dir=$(mktemp -d)
    uv run ea eval synth "$dir/synthetic.db"
    uv run ea eval recall --store "$dir/synthetic.db" --labels docs/recall-eval/synthetic-labels.jsonl
