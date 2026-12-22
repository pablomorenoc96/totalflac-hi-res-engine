r"""
Configuración central multiplataforma de SpotiFLAC Hi-Res Engine.

Prioridad:
1. Variables de entorno (útil para pruebas): SPOTIFLAC_LIBRARY, SPOTIFLAC_CONFIG.
2. Archivo ~/.config/spotiflac-hi-res-engine/config.json (Linux)
   o %APPDATA%\spotiflac-hi-res-engine\config.json (Windows).
3. Valores por defecto según el sistema.
"""

import json
import os
import shlex
import shutil
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent


def config_file():
    """Devuelve la ruta del archivo de configuración del usuario."""
    env = os.environ.get("SPOTIFLAC_CONFIG")
    if env:
        return Path(env).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home())
        return Path(base) / "spotiflac-hi-res-engine" / "config.json"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "spotiflac-hi-res-engine" / "config.json"


def load_config():
    """Lee la configuración; si no existe o está corrupta, usa valores vacíos."""
    path = config_file()
    if not path.exists():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        print(f"[!] No se pudo leer la configuración {path}: {exc}")
        return {}


def _path_value(value, default):
    if value:
        return Path(os.path.expandvars(str(value))).expanduser()
    return default


def default_library_root():
    env = os.environ.get("SPOTIFLAC_LIBRARY")
    if env:
        return Path(env).expanduser()
    if sys.platform == "win32":
        return Path(r"D:\MUSICA")
    candidate = Path("/mnt/d/MUSICA")
    if candidate.exists():
        return candidate
    return APP_DIR


def get_library_root():
    return _path_value(load_config().get("library_root"), default_library_root())


def get_staging_dir():
    return _path_value(load_config().get("staging_dir"), get_library_root() / "_staging")


def get_entrada_dir():
    return _path_value(load_config().get("entrada_dir"), get_library_root() / "_ENTRADA_DESCARGAS")


def get_quarantine_dir():
    return _path_value(load_config().get("quarantine_dir"), get_library_root() / "_CUARENTENA_INCOMPLETAS")


def get_quarantine_resolved_dir():
    return _path_value(load_config().get("quarantine_resolved_dir"), get_library_root() / "_CUARENTENA_RESUELTA")


def get_stats_cache_file():
    raw = os.environ.get("SPOTIFLAC_STATS_CACHE")
    if raw:
        return Path(raw).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "spotiflac-hi-res-engine" / "stats.json"


def get_cache_file():
    return _path_value(load_config().get("cache_file"), get_library_root() / "_MONITOR_LANZAMIENTOS.json")


def get_log_file():
    return _path_value(load_config().get("log_file"), get_library_root() / "HISTORIAL_ACTUALIZACIONES.txt")


def get_report_file():
    return _path_value(load_config().get("report_file"), get_library_root() / "_ALBUMES_INCOMPLETOS_DETECTADOS.txt")


def get_known_artists_file():
    root = get_library_root()
    configured = load_config().get("known_artists_file")
    if configured:
        return _path_value(configured, root)
    for candidate in (root / "data" / "known_artists.json", root / ".memory" / "known_artists.json"):
        if candidate.exists():
            return candidate
    return root / "data" / "known_artists.json"


def get_player_command():
    """Devuelve una lista con el comando del reproductor, o [] si no se encontró."""
    cfg = load_config()
    raw = os.environ.get("SPOTIFLAC_PLAYER") or cfg.get("player")
    if raw:
        if isinstance(raw, list):
            return [str(part) for part in raw]
        raw_str = os.path.expandvars(str(raw))
        candidate = Path(raw_str).expanduser()
        if candidate.exists():
            return [str(candidate)]
        return shlex.split(raw_str)

    if sys.platform == "win32":
        candidates = [
            Path(r"C:\Users\pablo\AppData\Roaming\foobar2000\foobar2000.exe"),
            get_library_root() / "foobar2000.exe",
        ]
    else:
        candidates = [
            Path.home() / ".local" / "bin" / "foobar2000",
            Path("/usr/bin/foobar2000"),
        ]
    for candidate in candidates:
        if candidate.exists():
            return [str(candidate)]
    found = shutil.which("foobar2000")
    return [found] if found else []


def get_effective_library_root():
    """Alias corto para pruebas y código nuevo."""
    return get_library_root()
