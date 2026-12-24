"""
Motor de descarga vía Flacora (JSON-RPC sobre Unix socket).

Flacora descarga de Tidal, Qobuz, Deezer y Amazon a calidad máxima (Hi-Res
→ CD → lossy). TotalFLAC lo lanza como subproceso gestionado: el usuario
nunca necesita abrirlo manualmente.
"""

import json
import os
import re
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

RPC_SOCK = Path("/tmp/flacora-rpc.sock")
FLACORA_BIN = Path.home() / "Descargas" / "Flacora-1.0.9-linux-x64.AppImage"
LOCK_PATH = Path.home() / ".local/share/flacora/.queue.lock"

_managed_proc = None
_launch_lock = threading.Lock()
_shutdown_lock = threading.Lock()


def rpc_call(method, params=None, timeout=10):
    msg = {"jsonrpc": "2.0", "method": method, "id": 1}
    if params:
        msg["params"] = params
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(str(RPC_SOCK))
        sock.sendall(json.dumps(msg).encode())
        sock.shutdown(socket.SHUT_WR)
        chunks = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
    finally:
        sock.close()
    resp = json.loads(b"".join(chunks))
    if "error" in resp:
        raise RuntimeError(resp["error"].get("message", str(resp["error"])))
    return resp.get("result")


def rpc_action(key, action, **extra):
    r = rpc_call("find", {"key": key})
    params = {"revision": r["revision"], "key": key, "action": action}
    params.update(extra)
    return rpc_call("action", params)


def is_alive():
    if not RPC_SOCK.exists():
        return False
    try:
        rpc_call("hello", timeout=2)
        return True
    except Exception:
        return False


def launch():
    global _managed_proc
    with _launch_lock:
        if is_alive():
            return True
        if not FLACORA_BIN.exists():
            return False
        if LOCK_PATH.exists():
            LOCK_PATH.unlink(missing_ok=True)
        if RPC_SOCK.exists():
            RPC_SOCK.unlink(missing_ok=True)
        cmd = [str(FLACORA_BIN), "--inspect-socket", str(RPC_SOCK)]
        try:
            _managed_proc = subprocess.Popen(cmd, start_new_session=True)
        except OSError:
            _managed_proc = None
            return False
        for _ in range(75):
            if RPC_SOCK.exists() and is_alive():
                return True
            if _managed_proc.poll() is not None:
                _managed_proc = None
                return False
            time.sleep(0.2)
        return False


def shutdown():
    global _managed_proc
    with _shutdown_lock:
        try:
            rpc_call("quit", {"confirm": True}, timeout=3)
        except Exception:
            pass
        if _managed_proc is not None:
            try:
                os.killpg(os.getpgid(_managed_proc.pid), signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass
            _managed_proc = None


def _find_node(node, target_key):
    if node.get("key") == target_key:
        return node
    for c in node.get("children", []):
        found = _find_node(c, target_key)
        if found:
            return found
    return None


def _emit(cb, msg):
    if cb:
        cb(msg)


def search_artist(artist_name, on_progress=None, max_pages=10):
    """Busca un artista en el catálogo de Tidal dentro de Flacora.

    Devuelve una lista de dicts: [{"track": str, "artist_label": str, "key": str}]
    con solo los tracks que coinciden con el artista.
    """

    if not launch():
        raise RuntimeError("No se pudo iniciar Flacora.")

    time.sleep(0.5)

    # Navigate to catalog
    _emit(on_progress, "Abriendo catálogo...")
    rpc_call("input", {"event": {"type": "click", "key": "nav-catalog"}})
    time.sleep(0.5)

    # Clear previous state
    try:
        rpc_call("input", {"event": {"type": "click", "key": "catalog-back"}})
        time.sleep(0.3)
    except Exception:
        pass

    # Select Tidal
    _emit(on_progress, "Seleccionando Tidal...")
    rpc_action("catalog-provider-tidal-web", "click")
    time.sleep(0.5)

    # Focus input, type, submit
    _emit(on_progress, f"Buscando «{artist_name}» en Tidal...")
    rpc_call("input", {"event": {"type": "click", "key": "input"}})
    time.sleep(0.3)
    rpc_action("input", "focus")
    time.sleep(0.3)
    rpc_call("input", {"event": {"type": "type", "text": artist_name}})
    time.sleep(0.3)
    rpc_action("catalog-submit", "click")
    time.sleep(6)

    # Check for errors
    r = rpc_call("find", {"key": "catalog-error-banner"})
    if r["matched"]:
        raise RuntimeError(r["match"].get("label", "Error en catálogo"))

    # Check for results
    r = rpc_call("find", {"key": "catalog-select-all"})
    if not r["matched"]:
        return []

    # Load more pages
    loaded = 0
    while loaded < max_pages:
        r = rpc_call("find", {"key": "catalog-more"})
        if not r["matched"]:
            break
        loaded += 1
        _emit(on_progress, f"Cargando más resultados ({loaded})...")
        rpc_action("catalog-more", "click")
        time.sleep(3)

    # Get tree and filter by artist
    _emit(on_progress, "Filtrando resultados por artista...")
    tree = rpc_call("tree", timeout=15)
    acc = tree.get("tree", {}).get("accessibility", {})
    rows_node = _find_node(acc, "catalog-rows")

    if not rows_node:
        return []

    artist_lower = artist_name.lower()
    results = []

    for row in rows_node.get("children", []):
        has_artist = False
        select_key = None
        track_name = ""
        artist_label = ""
        for child in row.get("children", []):
            name = child.get("name") or ""
            if name and not name.startswith(("Select", "Download", "Quick")):
                if "·" in name:
                    artist_label = name
                    after = name.lower().split("·", 1)[1].strip()
                    if artist_lower in after:
                        has_artist = True
                elif not (child.get("key") or "").startswith("catalog-"):
                    track_name = name
            ckey = child.get("key") or ""
            if child.get("role") == "button" and ckey.startswith("catalog-item-"):
                select_key = ckey
        if has_artist and select_key:
            results.append({
                "track": track_name,
                "artist_label": artist_label,
                "key": select_key,
            })

    return results


def download_artist(artist_name, on_progress=None):
    """Busca, selecciona y descarga toda la discografía de un artista vía Flacora.

    Devuelve {"matched": int, "queued": int}.
    """
    tracks = search_artist(artist_name, on_progress=on_progress)

    if not tracks:
        return {"matched": 0, "queued": 0}

    _emit(on_progress, f"Encontrados {len(tracks)} tracks de «{artist_name}». Seleccionando...")

    for i, t in enumerate(tracks):
        rpc_action(t["key"], "scrollIntoView")
        time.sleep(0.05)
        rpc_call("input", {"event": {"type": "click", "key": t["key"]}})
        if (i + 1) % 20 == 0:
            _emit(on_progress, f"  Seleccionados {i + 1}/{len(tracks)}...")
            time.sleep(0.2)
    time.sleep(0.3)

    # To Downloads
    r = rpc_call("find", {"key": "catalog-use"})
    if not r["matched"]:
        raise RuntimeError("No apareció el botón 'To Downloads'.")

    label = r["match"].get("label", "")
    _emit(on_progress, f"Enviando a descargas: {label}")
    rpc_action("catalog-use", "click")
    time.sleep(1)

    # Click Download
    r = rpc_call("find", {"key": "download"})
    if r["matched"]:
        dl_label = r["match"].get("label", "Download")
        _emit(on_progress, f"Iniciando: {dl_label}")
        rpc_action("download", "click")
    else:
        raise RuntimeError("No se encontró el botón Download.")

    m = re.search(r"\((\d+)\)", label)
    queued = int(m.group(1)) if m else len(tracks)

    return {"matched": len(tracks), "queued": queued}
