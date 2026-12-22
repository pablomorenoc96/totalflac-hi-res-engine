#!/usr/bin/env bash
# SpotiFLAC Hi-Res Engine - Descargador de discografías completas (Linux)
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
exec python3 descargar_discografia.py "$@"
