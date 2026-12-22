#!/usr/bin/env bash
# SpotiFLAC Hi-Res Engine - Instalador de accesos e iconos para el usuario (Linux)
# No usa sudo: todo se instala en ~/.local/share (o $XDG_DATA_HOME).
#
# Uso:
#   ./instalar_linux.sh              Instala iconos y lanzador de escritorio
#   ./instalar_linux.sh --desinstalar  Quita los accesos y los iconos instalados
set -euo pipefail

APP_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APPLICATIONS_DIR="$DATA_HOME/applications"
ICONS_DIR="$DATA_HOME/icons/hicolor"
DESKTOP_FILE="$APPLICATIONS_DIR/spotiflac-hi-res-engine.desktop"
SIZES=(16 24 32 48 64 128 256 512)

# Acceso directo opcional en el escritorio del usuario (KDE/XFCE/GNOME)
resolve_desktop_dir() {
  if [[ -n "${XDG_DESKTOP_DIR:-}" ]]; then
    echo "$XDG_DESKTOP_DIR"
    return
  fi
  if command -v xdg-user-dir >/dev/null 2>&1; then
    xdg-user-dir DESKTOP 2>/dev/null || true
    return
  fi
  for d in "$HOME/Escritorio" "$HOME/Desktop"; do
    if [[ -d "$d" ]]; then
      echo "$d"
      return
    fi
  done
}
DESKTOP_DIR="$(resolve_desktop_dir || true)"
DESKTOP_SHORTCUT=""
if [[ -n "$DESKTOP_DIR" && -d "$DESKTOP_DIR" && "$DESKTOP_DIR" != "$HOME" ]]; then
  DESKTOP_SHORTCUT="$DESKTOP_DIR/SpotiFLAC-Hi-Res-Engine.desktop"
fi

refresh_caches() {
  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPLICATIONS_DIR" >/dev/null 2>&1 || true
  fi
  if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f "$ICONS_DIR" >/dev/null 2>&1 || true
  fi
  if command -v kbuildsycoca6 >/dev/null 2>&1; then
    kbuildsycoca6 >/dev/null 2>&1 || true
  elif command -v kbuildsycoca5 >/dev/null 2>&1; then
    kbuildsycoca5 >/dev/null 2>&1 || true
  fi
}

if [[ "${1:-}" == "--desinstalar" ]]; then
  rm -f "$DESKTOP_FILE"
  [[ -n "$DESKTOP_SHORTCUT" ]] && rm -f "$DESKTOP_SHORTCUT"
  for size in "${SIZES[@]}"; do
    rm -f "$ICONS_DIR/${size}x${size}/apps/spotiflac-hi-res-engine.png"
  done
  refresh_caches
  echo "[OK] Accesos e iconos de SpotiFLAC Hi-Res Engine desinstalados de $DATA_HOME"
  exit 0
fi

if [[ ! -f "$APP_DIR/assets/icon.svg" ]]; then
  echo "[ERROR] No se encontró $APP_DIR/assets/icon.svg" >&2
  exit 1
fi

mkdir -p "$APPLICATIONS_DIR"
for size in "${SIZES[@]}"; do
  src="$APP_DIR/assets/icons/spotiflac-hi-res-engine-${size}.png"
  if [[ ! -f "$src" ]]; then
    echo "[ERROR] Falta el icono $src" >&2
    exit 1
  fi
  dest_dir="$ICONS_DIR/${size}x${size}/apps"
  mkdir -p "$dest_dir"
  install -m 644 "$src" "$dest_dir/spotiflac-hi-res-engine.png"
done

sed "s|__APP_DIR__|$APP_DIR|g" \
  "$APP_DIR/assets/spotiflac-hi-res-engine.desktop" > "$DESKTOP_FILE"
chmod 644 "$DESKTOP_FILE"
if [[ -n "$DESKTOP_SHORTCUT" ]]; then
  install -m 755 "$DESKTOP_FILE" "$DESKTOP_SHORTCUT"
  gio set "$DESKTOP_SHORTCUT" metadata::trusted true >/dev/null 2>&1 || true
fi

chmod +x "$APP_DIR"/INICIAR_APP.sh \
  "$APP_DIR"/ACTUALIZAR_BIBLIOTECA.sh \
  "$APP_DIR"/DESCARGAR_DISCOGRAFIA.sh \
  "$APP_DIR"/DESCARGAR_MUSICA.sh \
  "$APP_DIR"/REPARAR_INCOMPLETOS.sh \
  "$APP_DIR"/PROCESAR_DESCARGAS.sh 2>/dev/null || true

refresh_caches
echo "[OK] Instalados iconos y lanzador de SpotiFLAC Hi-Res Engine"
echo "     Lanzador: $DESKTOP_FILE"
echo "     Iconos:   $ICONS_DIR/<tamaño>/apps/spotiflac-hi-res-engine.png"
[[ -n "$DESKTOP_SHORTCUT" ]] && echo "     Escritorio: $DESKTOP_SHORTCUT"
