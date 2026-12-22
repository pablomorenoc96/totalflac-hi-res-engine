#!/usr/bin/env bash
# SpotiFLAC Hi-Res Engine - Procesador y auditor de descargas (Linux)
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
exec python3 procesar_descargas.py "$@"
