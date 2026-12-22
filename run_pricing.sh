#!/usr/bin/env bash
# Start the client onboarding & pricing app on http://localhost:${PORT:-8002}
set -euo pipefail
cd "$(dirname "$0")"
exec python -m uvicorn pricing_app.api:app --host "${HOST:-127.0.0.1}" --port "${PORT:-8002}"
