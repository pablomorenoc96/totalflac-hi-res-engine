#!/usr/bin/env bash
# SpotiFLAC Hi-Res Engine - Lanzador de la interfaz de escritorio (Linux)
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
exec python3 app.py "$@"
