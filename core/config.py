r"""
Configuración central multiplataforma de TotalFLAC Hi-Res Engine.

Prioridad:
1. Variables de entorno (útil para pruebas): TOTALFLAC_LIBRARY, TOTALFLAC_CONFIG.
2. Archivo ~/.config/totalflac-hi-res-engine/config.json (Linux)
   o %APPDATA%\totalflac-hi-res-engine\config.json (Windows).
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
    env = os.environ.get("TOTALFLAC_CONFIG")
    if env:
        return Path(env).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home())
        return Path(base) / "totalflac-hi-res-engine" / "config.json"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "totalflac-hi-res-engine" / "config.json"


_config_cache = None
_config_mtime = 0.0


def load_config():
    """Lee la configuración con caché en memoria; relee solo si el archivo cambió."""
    global _config_cache, _config_mtime
    path = config_file()
    if not path.exists():
        _config_cache = {}
        _config_mtime = 0.0
        return {}
    try:
        mtime = path.stat().st_mtime
        if _config_cache is not None and mtime == _config_mtime:
            return _config_cache
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        _config_cache = data if isinstance(data, dict) else {}
        _config_mtime = mtime
        return _config_cache
    except Exception as exc:
        print(f"[!] No se pudo leer la configuración {path}: {exc}")
        return _config_cache or {}


def _path_value(value, default):
    if value:
        return Path(os.path.expandvars(str(value))).expanduser()
    return default


def default_library_root():
    env = os.environ.get("TOTALFLAC_LIBRARY")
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


def get_lossless_inbox_dirs():
    """
    Carpetas donde el usuario puede dejar FLAC sin pérdida propios
    (compras, copias de CD, descargas legítimas) para que la app los importe.
    Por defecto: <biblioteca>/_ENTRADA_DESCARGAS.
    Configurable con TOTALFLAC_LOSSLESS_INBOX (separado por os.pathsep) o
    config.json -> "lossless_inbox": "ruta" | ["ruta1", "ruta2"].
    """
    raw = os.environ.get("TOTALFLAC_LOSSLESS_INBOX")
    if raw is None:
        raw = load_config().get("lossless_inbox")
    items = []
    if isinstance(raw, (list, tuple)):
        items = [str(item) for item in raw if item]
    elif raw:
        items = [part for part in str(raw).split(os.pathsep) if part]
    dirs = [_path_value(item, get_entrada_dir()) for item in items]
    return dirs or [get_entrada_dir()]


def get_stats_cache_file():
    raw = os.environ.get("TOTALFLAC_STATS_CACHE")
    if raw:
        return Path(raw).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "totalflac-hi-res-engine" / "stats.json"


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
    raw = os.environ.get("TOTALFLAC_PLAYER") or cfg.get("player")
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


def get_ytdlp_config_file():
    """Archivo de configuración opcional de yt-dlp para Linux."""
    env = os.environ.get("TOTALFLAC_YTDLP_CONFIG")
    if env:
        return Path(env).expanduser()
    if sys.platform == "win32":
        return None
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "totalflac-hi-res-engine" / "yt-dlp.conf"


def get_ytdlp_base_args():
    """
    Argumentos comunes para yt-dlp.

    En Windows se conserva el comportamiento actual (yt-dlp lee yt-dlp.conf de
    su carpeta local). En Linux se ignora esa configuración para no cargar
    rutas de Windows (node.exe, perfil de Firefox de Windows) que hacían fallar
    todas las descargas desde /mnt/d/MUSICA. Se puede usar una configuración
    propia de Linux en ~/.config/totalflac-hi-res-engine/yt-dlp.conf.
    """
    if sys.platform == "win32":
        return []
    args = ["--ignore-config"]
    conf = get_ytdlp_config_file()
    if conf is not None and conf.is_file():
        args.extend(["--config-locations", str(conf)])
    else:
        # Resolvedor de retos de YouTube; node se detecta desde el PATH de Linux.
        args.extend(["--remote-components", "ejs:github"])
    return args
