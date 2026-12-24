#!/usr/bin/env bash
# TotalFLAC Hi-Res Engine - Descargador interactivo de un álbum (Linux)
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
exec python3 descargar_musica.py "$@"
