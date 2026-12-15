#!/usr/bin/env bash
set -euo pipefail

# Move to the repository root, even when launched from another folder.
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

if [[ ! -x .venv/bin/python ]]; then
    echo "Virtual environment not found. Run the following from the repository root:" >&2
    echo "  python3 -m venv .venv" >&2
    echo "  .venv/bin/python -m pip install -r requirements/macos.txt" >&2
    exit 1
fi

exec .venv/bin/python -m uvicorn app.main:app "$@"