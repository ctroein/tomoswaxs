#!/usr/bin/env bash
# Update package metadata, create a release commit/tag, and push both.
set -euo pipefail
exec python3 "$(dirname -- "${BASH_SOURCE[0]}")/tools/version_bump.py" "$@"
