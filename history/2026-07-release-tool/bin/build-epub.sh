#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[[ $# -ge 1 ]] || { echo "Usage: $0 STORY --output-dir DIR" >&2; exit 1; }
exec "$ROOT/bin/vn" preview "$@"
