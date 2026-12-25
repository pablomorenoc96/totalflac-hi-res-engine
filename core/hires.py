"""
Motor Hi-Res nativo de TotalFLAC.

Busca artistas y discografías con la API pública de Deezer (sin auth),
y descarga cada track con Apollo (el binario ya autenticado de Flacora)
a calidad Hi-Res → CD → lossy.  No depende de Flacora como proceso.

Cuando Deezer no sirve el audio (HTTP 404, restricción regional),
intenta resolver la pista en Tidal o Qobuz vía el resolver odesli de Flacora.
"""

import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

_FLACORA_DIR = Path.home() / ".local/share/flacora"
APOLLO_BIN = _FLACORA_DIR / "extensions/apollo/bin/linux-x64/apollo"
APOLLO_HOME = _FLACORA_DIR / "data/apollo"
ODESLI_BIN = _FLACORA_DIR / "extensions/odesli/bin/linux-x64/odesli"
ARES_BIN = _FLACORA_DIR / "extensions/ares/bin/linux-x64/ares"
HADES_BIN = _FLACORA_DIR / "extensions/hades/bin/linux-x64/hades"
TRITON_BIN = _FLACORA_DIR / "extensions/triton/bin/linux-x64/triton"
NEREUS_BIN = _FLACORA_DIR / "extensions/nereus/bin/linux-x64/nereus"
DEEZER_API = "https://api.deezer.com"
_HEADERS = {"User-Agent": "TotalFLAC/3.0"}


def _deezer_get(path, timeout=10, retries=3):
    url = f"{DEEZER_API}/{path}"
    delay = 1.0
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=_HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code == 429 or e.code >= 500:
                import time
                time.sleep(delay)
                delay *= 2
                continue
            raise
        except (urllib.error.URLError, OSError) as e:
            last_err = e
            if attempt < retries - 1:
                import time
                time.sleep(delay)
                delay *= 2
                continue
            raise
    raise last_err




def is_available():
    return APOLLO_BIN.exists() and APOLLO_HOME.exists()


def apollo_status():
    if not is_available():
        return {"ok": False, "detail": "Apollo no encontrado."}
    try:
        r = subprocess.run(
            [str(APOLLO_BIN), "--status"],
            capture_output=True, text=True, timeout=15,
            env={**os.environ, "APOLLO_HOME": str(APOLLO_HOME)},
        )
        line = r.stdout.strip()
        ok = "Working" in line
        return {"ok": ok, "detail": line or r.stderr.strip()}
    except Exception as e:
        return {"ok": False, "detail": str(e)}


def search_artist(query):
    data = _deezer_get(f"search/artist?q={urllib.parse.quote(query)}&limit=10")
    return [
        {"id": a["id"], "name": a["name"], "picture": a.get("picture_medium", "")}
        for a in data.get("data", [])
    ]


def get_discography(artist_id):
    data = _deezer_get(f"artist/{artist_id}/albums?limit=100")
    albums = []
    for a in data.get("data", []):
        albums.append({
            "id": a["id"],
            "title": a["title"],
            "type": a.get("record_type", "album"),
            "cover": a.get("cover_xl") or a.get("cover_big") or a.get("cover_medium", ""),
            "release_date": a.get("release_date", ""),
            "nb_tracks": a.get("nb_tracks", 0),
        })
    return albums


def get_album_tracks(album_id):
    data = _deezer_get(f"album/{album_id}")
    artist = data.get("artist", {}).get("name", "")
    title = data.get("title", "")
    year = (data.get("release_date") or "")[:4]
    cover = data.get("cover_xl") or data.get("cover_big") or ""
    tracks = []
    for i, t in enumerate(data.get("tracks", {}).get("data", []), 1):
        tracks.append({
            "id": t["id"],
            "title": t.get("title", ""),
            "position": i,
            "duration": t.get("duration", 0),
            "artist": t.get("artist", {}).get("name", artist),
            "url": f"https://www.deezer.com/track/{t['id']}",
        })
    return {
        "artist": artist,
        "title": title,
        "year": year,
        "cover": cover,
        "tracks": tracks,
    }


def _resolve_alternate_urls(deezer_track_url, timeout=15):
    if not ODESLI_BIN.exists():
        return []
    try:
        proc = subprocess.run(
            [str(ODESLI_BIN), deezer_track_url],
            capture_output=True, text=True, timeout=timeout,
        )
        urls = []
        for line in proc.stdout.splitlines():
            if "Tidal:" in line:
                urls.insert(0, line.split("Tidal:", 1)[1].strip())
            elif "Qobuz:" in line or "open.qobuz.com" in line:
                url = line.split(":", 1)[1].strip() if ":" in line else ""
                if url:
                    urls.append(url)
        return urls
    except Exception:
        return []


def _is_404_error(output):
    return "404" in output or "not found" in output.lower()


def _parse_download_output(output, returncode=0):
    saved_match = re.search(r"Saved (.+\.flac)", output)
    already_match = re.search(r"(?:already exists|File already exists).*?([^\n]*\.flac)?", output, re.IGNORECASE)
    quality_match = re.search(r"(?:Quality:|FLAC)\s*(\S+)", output)
    sha_match = re.search(r"SHA-256: (\w+)", output)

    if saved_match:
        return {
            "success": True,
            "path": saved_match.group(1),
            "quality": quality_match.group(1) if quality_match else "unknown",
            "sha256": sha_match.group(1) if sha_match else "",
            "output": output.strip(),
        }
    if already_match or "already exists" in output.lower() or "skipping" in output.lower():
        return {
            "success": True,
            "path": already_match.group(1) if already_match and already_match.group(1) else "",
            "quality": "existing",
            "sha256": "",
            "output": output.strip(),
        }
    if returncode == 0 and quality_match:
        return {
            "success": True,
            "path": "",
            "quality": quality_match.group(1),
            "sha256": sha_match.group(1) if sha_match else "",
            "output": output.strip(),
        }
    return {
        "success": False,
        "error": output.strip() or f"exit code {returncode}",
        "output": output.strip(),
        "is_404": _is_404_error(output),
    }


def _apollo_download(track_url, output_dir, quality="hires", fallback="cd", timeout=300):
    os.makedirs(output_dir, exist_ok=True)
    env = {**os.environ, "APOLLO_HOME": str(APOLLO_HOME)}
    cmd = [
        str(APOLLO_BIN), track_url,
        "--quality", quality,
        "--fallback", fallback,
        "--output", str(output_dir),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    return _parse_download_output(proc.stdout + proc.stderr, proc.returncode)


def _alt_download(binary, track_url, output_dir, timeout=120):
    if not binary.exists():
        return {"success": False, "error": f"{binary.name} no encontrado."}
    os.makedirs(output_dir, exist_ok=True)
    cmd = [str(binary), track_url, "--output", str(output_dir)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return _parse_download_output(proc.stdout + proc.stderr, proc.returncode)


def download_track(track_url, output_dir, quality="hires", fallback="cd",
                   timeout=300, on_fallback=None):
    # 1. Apollo + Deezer
    result = _apollo_download(track_url, output_dir, quality, fallback, timeout)
    if result["success"]:
        return result

    # 2. Ares (Deezer alt backend) — always try, different backend/session
    if ARES_BIN.exists():
        if on_fallback:
            on_fallback("Intentando Ares (Deezer alt)...")
        ares_res = _alt_download(ARES_BIN, track_url, output_dir)
        if ares_res["success"]:
            ares_res["provider"] = "Deezer (Ares)"
            return ares_res

    # 3. Hades (Deezer alt backend)
    if HADES_BIN.exists():
        if on_fallback:
            on_fallback("Intentando Hades (Deezer alt)...")
        hades_res = _alt_download(HADES_BIN, track_url, output_dir)
        if hades_res["success"]:
            hades_res["provider"] = "Deezer (Hades)"
            return hades_res

    # 4. Resolve to Tidal/Qobuz via odesli + try Apollo, Triton, Nereus
    if on_fallback:
        on_fallback("Resolviendo en Tidal/Qobuz...")
    alt_urls = _resolve_alternate_urls(track_url)
    for alt_url in alt_urls:
        provider = "Tidal" if "tidal" in alt_url else "Qobuz"

        if on_fallback:
            on_fallback(f"Apollo → {provider}...")
        alt_res = _apollo_download(alt_url, output_dir, quality, fallback, timeout)
        if alt_res["success"]:
            alt_res["provider"] = provider
            return alt_res

        if "tidal" in alt_url and TRITON_BIN.exists():
            if on_fallback:
                on_fallback(f"Triton → {provider}...")
            tri_res = _alt_download(TRITON_BIN, alt_url, output_dir)
            if tri_res["success"]:
                tri_res["provider"] = f"{provider} (Triton)"
                return tri_res

        if "tidal" in alt_url and NEREUS_BIN.exists():
            if on_fallback:
                on_fallback(f"Nereus → {provider}...")
            ner_res = _alt_download(NEREUS_BIN, alt_url, output_dir)
            if ner_res["success"]:
                ner_res["provider"] = f"{provider} (Nereus)"
                return ner_res

    result["error"] = "No disponible en ningún proveedor (Deezer, Tidal, Qobuz)."
    result["is_404"] = True
    return result


def download_artist_discography(artist_name, output_dir, on_progress=None, quality="hires", fallback="cd"):
    """Busca un artista, obtiene su discografía y descarga todo.

    Cadena de fallback por pista: Apollo → Ares → Hades (Deezer),
    luego odesli → Apollo/Triton/Nereus (Tidal/Qobuz).
    """
    def emit(msg):
        if on_progress:
            on_progress(msg)

    emit(f"Buscando artista «{artist_name}»...")
    artists = search_artist(artist_name)
    if not artists:
        return {"artist": artist_name, "albums_total": 0, "tracks_total": 0,
                "tracks_ok": 0, "tracks_failed": 0, "error": "Artista no encontrado."}

    artist = artists[0]
    artist_id = artist["id"]
    emit(f"Artista: {artist['name']} (ID: {artist_id})")

    emit("Obteniendo discografía...")
    albums = get_discography(artist_id)
    studio_albums = [a for a in albums if a["type"] == "album"]
    emit(f"Encontrados {len(studio_albums)} álbumes de estudio, {len(albums)} lanzamientos totales.")

    all_results = []
    tracks_ok = 0
    tracks_failed = 0
    tracks_total = 0
    deezer_404_count = 0

    for i, alb in enumerate(studio_albums):
        emit(f"\n[{i+1}/{len(studio_albums)}] {alb['title']} ({alb['release_date'][:4] if alb['release_date'] else '?'})")
        album_data = get_album_tracks(alb["id"])
        tracks = album_data["tracks"]
        tracks_total += len(tracks)

        album_dir = os.path.join(output_dir, f"[{album_data['year']}] {_safe_name(album_data['title'])}")

        for j, t in enumerate(tracks):
            tag = f"[{j+1}/{len(tracks)}]"
            emit(f"  {tag} {t['title']}...")

            def on_fb(msg, _tag=tag, _title=t["title"]):
                emit(f"  {_tag} {_title} — {msg}")

            try:
                res = download_track(
                    t["url"], album_dir,
                    quality=quality, fallback=fallback,
                    on_fallback=on_fb,
                )

                if res["success"]:
                    tracks_ok += 1
                    prov = res.get("provider", "Deezer")
                    q = res.get("quality", "?")
                    emit(f"  {tag} {t['title']} — {q} ({prov})")
                else:
                    tracks_failed += 1
                    if res.get("is_404"):
                        deezer_404_count += 1
                    emit(f"  {tag} {t['title']} — FALLÓ: {res['error'][:120]}")
                all_results.append({"track": t["title"], "album": alb["title"], **res})
            except subprocess.TimeoutExpired:
                tracks_failed += 1
                emit(f"  {tag} {t['title']} — TIMEOUT")
                all_results.append({"track": t["title"], "album": alb["title"],
                                    "success": False, "error": "Timeout"})

    if tracks_ok == 0 and deezer_404_count > 0:
        emit(f"\n⚠ Ningún track se pudo descargar.")
        emit("   La mayoría falló por restricción regional en Deezer (404).")
        emit("   Para este artista, usa un enlace directo de Tidal o Qobuz.")
    emit(f"\nResumen: {tracks_ok}/{tracks_total} tracks descargados, {tracks_failed} fallidos.")
    return {
        "artist": artist["name"],
        "albums_total": len(studio_albums),
        "tracks_total": tracks_total,
        "tracks_ok": tracks_ok,
        "tracks_failed": tracks_failed,
        "deezer_404_count": deezer_404_count,
        "results": all_results,
    }


def _safe_name(name):
    return re.sub(r'[<>:"/\\|?*]', '_', name).strip('. ')


def repair_fake_flacs(fake_list, on_progress=None):
    """Reemplaza FLACs falsos con FLAC real del motor Hi-Res.

    fake_list: lista de dicts con al menos 'path' (ruta completa del FLAC falso).
    Extrae artista y título del nombre del archivo o de los metadatos,
    busca en Deezer y descarga el FLAC real en su lugar.

    Returns {"total": int, "repaired": int, "failed": int, "results": [...]}.
    """
    import shutil
    import tempfile

    def emit(msg):
        if on_progress:
            on_progress(msg)

    results = []
    repaired = 0
    failed = 0
    total = len(fake_list)

    for i, item in enumerate(fake_list):
        filepath = item.get("path", "")
        if not filepath or not os.path.isfile(filepath):
            failed += 1
            results.append({"path": filepath, "success": False, "error": "Archivo no encontrado."})
            continue

        fname = os.path.splitext(os.path.basename(filepath))[0]
        parent_dir = os.path.dirname(filepath)

        # Try to extract artist - title from filename patterns:
        # "Artist - Title.flac" or just "Title.flac"
        artist_name = ""
        track_title = fname
        if " - " in fname:
            parts = fname.split(" - ", 1)
            artist_name = parts[0].strip()
            track_title = parts[1].strip()
        else:
            # Try parent directory name as artist hint
            # Typical: .../Genre/Artist/[Year] Album/file.flac
            path_parts = Path(filepath).parts
            if len(path_parts) >= 3:
                artist_name = path_parts[-3]
                # Skip if it looks like a year-album folder
                if artist_name.startswith("["):
                    artist_name = path_parts[-4] if len(path_parts) >= 4 else ""

        search_q = f"{artist_name} {track_title}".strip() if artist_name else track_title
        emit(f"[{i+1}/{total}] Buscando: {search_q}")

        # Search Deezer for this track
        try:
            data = _deezer_get(f"search/track?q={urllib.parse.quote(search_q)}&limit=5")
            tracks = data.get("data", [])
        except Exception as e:
            failed += 1
            emit(f"  FALLÓ: Error en búsqueda Deezer: {e}")
            results.append({"path": filepath, "success": False, "error": str(e)})
            continue

        if not tracks:
            failed += 1
            emit(f"  FALLÓ: No encontrado en Deezer")
            results.append({"path": filepath, "success": False, "error": "No encontrado en Deezer."})
            continue

        # Pick best match (first result, Deezer relevance order)
        best = tracks[0]
        track_url = f"https://www.deezer.com/track/{best['id']}"
        emit(f"  Encontrado: {best.get('artist',{}).get('name','')} - {best.get('title','')} → descargando...")

        # Download to temp dir, then replace
        with tempfile.TemporaryDirectory(prefix="totalflac_repair_") as tmpdir:
            try:
                res = download_track(track_url, tmpdir)
            except Exception as e:
                failed += 1
                emit(f"  FALLÓ: {e}")
                results.append({"path": filepath, "success": False, "error": str(e)})
                continue

            if not res["success"]:
                failed += 1
                emit(f"  FALLÓ: {res['error'][:100]}")
                results.append({"path": filepath, "success": False, "error": res["error"]})
                continue

            # Find the downloaded FLAC in tmpdir
            new_flacs = [f for f in os.listdir(tmpdir) if f.lower().endswith(".flac")]
            if not new_flacs:
                failed += 1
                emit(f"  FALLÓ: No se generó FLAC")
                results.append({"path": filepath, "success": False, "error": "Descarga no produjo FLAC."})
                continue

            new_path = os.path.join(tmpdir, new_flacs[0])
            # Backup old file and replace
            backup = filepath + ".fake_backup"
            try:
                shutil.move(filepath, backup)
                shutil.move(new_path, filepath)
                os.remove(backup)
                repaired += 1
                q = res.get("quality", "?")
                prov = res.get("provider", "Deezer")
                emit(f"  OK: Reemplazado con FLAC real ({q}, {prov})")
                results.append({"path": filepath, "success": True, "quality": q, "provider": prov})
            except Exception as e:
                # Restore backup if replace failed
                if os.path.exists(backup) and not os.path.exists(filepath):
                    shutil.move(backup, filepath)
                failed += 1
                emit(f"  FALLÓ: Error al reemplazar: {e}")
                results.append({"path": filepath, "success": False, "error": str(e)})

    emit(f"\nReparación: {repaired}/{total} reemplazados, {failed} fallidos.")
    return {"total": total, "repaired": repaired, "failed": failed, "results": results}
