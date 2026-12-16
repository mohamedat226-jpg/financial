#!/usr/bin/env bash
# Start Masar ERP (standalone accounting app) on http://localhost:${PORT:-8001}
set -euo pipefail
cd "$(dirname "$0")"
exec python -m uvicorn erp_app.api:app --host "${HOST:-127.0.0.1}" --port "${PORT:-8001}"
