#!/usr/bin/env bash
# SpotiFLAC Hi-Res Engine - Reparador de álbumes incompletos (Linux)
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
exec python3 actualizar_biblioteca.py --reparar-incompletos "$@"
