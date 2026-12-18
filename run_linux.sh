#!/bin/sh
# Blob Studio for Linux. Needs uv (https://docs.astral.sh/uv/).
cd "$(dirname "$(readlink -f "$0")")" && exec uv run blob-studio "$@"
