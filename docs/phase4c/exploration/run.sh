#!/usr/bin/env bash
# Run one exploration script with a package's environment, from the repo root:
#   docs/phase4c/exploration/run.sh <mazecore|model> <script.py> args...
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
cd "$HERE/../../../$1"
shift
script="$1"
shift
PYTHONPATH=.:$HERE exec uv run python "$HERE/$script" "$@"
