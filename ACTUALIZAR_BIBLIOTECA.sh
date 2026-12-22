#!/usr/bin/env bash
# SpotiFLAC Hi-Res Engine - Monitor y actualizador de biblioteca (Linux)
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
exec python3 actualizar_biblioteca.py "$@"
