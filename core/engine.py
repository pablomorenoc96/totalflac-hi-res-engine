import os
import sys
import re
import json
import time
import shutil
import subprocess
import urllib.request
import urllib.parse
from core import config
from core.auditor import inspect_audio, apply_vorbis_tags, detect_fake_flac
from core.lossless_sources import (
    download_to_file,
    find_archive_candidates,
    find_local_candidates,
    is_lossless_origin,
    probe_native_flac,
)

NO_LOSSLESS_LABEL = "Sin fuente FLAC sin pérdida"

ROOT_DIR = str(config.get_library_root())
DEFAULT_STAGING = str(config.get_staging_dir())

def sanitize_filename(s):
    return re.sub(r'[<>:"/\\|?*]', '', str(s)).strip()

def safe_move(src, dst, max_retries=5, delay=0.3):
    """
    Mueve un archivo de forma atómica y segura, con reintentos para
    bloqueos temporales en Windows (WinError 32/183) y fallback por copia.
    Nunca borra el destino antes de tener un reemplazo listo.
    """
    dst_dir = os.path.dirname(os.path.abspath(dst))
    if dst_dir:
        os.makedirs(dst_dir, exist_ok=True)
    last_err = None
    for _ in range(max_retries):
        try:
            os.replace(src, dst)
            return True
        except (PermissionError, OSError) as exc:
            last_err = exc
            time.sleep(delay)
    temp_dst = f"{dst}.reemplazo.tmp"
    try:
        shutil.copy2(src, temp_dst)
        os.replace(temp_dst, dst)
        os.remove(src)
        return True
    except Exception as exc:
        if os.path.exists(temp_dst):
            try:
                os.remove(temp_dst)
            except Exception:
                pass
        print(f"[!] Error safe_move: {last_err or exc}")
        return False

def fetch_deezer_metadata(query_or_id, is_album_id=False):
    """
    Retrieves album metadata, tracks, and 1000x1000 cover_xl from Deezer.
    """
    if is_album_id:
        url = f"https://api.deezer.com/album/{query_or_id}"
    else:
        q = urllib.parse.quote(str(query_or_id))
        url = f"https://api.deezer.com/search/album?q={q}"

    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if not is_album_id:
                items = data.get("data", [])
                if not items:
                    return None
                alb_id = items[0]["id"]
                return fetch_deezer_metadata(alb_id, is_album_id=True)
            return data
    except Exception as e:
        print(f"[!] Deezer API Error: {e}")
        return None

def download_cover(cover_url, dest_path):
    """
    Downloads official HD cover art (1000x1000).
    """
    if os.path.exists(dest_path):
        return True
    try:
        req = urllib.request.Request(cover_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            with open(dest_path, "wb") as f:
                f.write(resp.read())
        return True
    except Exception as e:
        print(f"[!] Cover download error: {e}")
        return False

def _existing_lossless_label(filepath):
    """Devuelve la etiqueta real si el archivo existente es FLAC nativo sin pérdida."""
    if not probe_native_flac(filepath):
        return None
    if not is_lossless_origin(filepath):
        return None
    fake = detect_fake_flac(filepath, deep=True)
    if fake.get("is_fake") or fake.get("is_suspicious"):
        return None
    valid, label, _bits, _sr = inspect_audio(filepath, is_native_lossless=True)
    return label if valid else None


def _copy_candidate_to_staging(candidate, staging_file):
    if candidate.get("source") == "local":
        try:
            src = candidate.get("path")
            if not src or not os.path.isfile(src):
                return False
            shutil.copy2(src, staging_file)
            return os.path.exists(staging_file) and os.path.getsize(staging_file) > 10000
        except Exception as exc:
            print(f"[!] No se pudo copiar FLAC local: {exc}")
            return False
    return download_to_file(candidate.get("url"), staging_file)


def _remove_if_exists(path):
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def download_single_track(artist, album, track_title, track_pos, track_total, year, genre, target_dir, staging_dir=None, track_artist=None):
    """
    Descarga una pista SOLO desde fuentes FLAC sin pérdida real:
      1. Carpeta local de entrada (FLAC aportado por el usuario).
      2. Internet Archive (etree / Creative Commons / dominio público).

    Nunca convierte Opus/AAC/MP3 a FLAC ni recodifica el audio. Si no hay
    fuente lossless verificable devuelve (False, NO_LOSSLESS_LABEL) y no crea
    ningún archivo falso.
    """
    if staging_dir is None:
        staging_dir = str(config.get_staging_dir())
    os.makedirs(target_dir, exist_ok=True)
    os.makedirs(staging_dir, exist_ok=True)

    clean_artist = sanitize_filename(artist)
    clean_title = sanitize_filename(track_title)
    final_filename = f"{track_pos:02d} - {clean_artist} - {clean_title}.flac"
    final_path = os.path.join(target_dir, final_filename)

    if os.path.exists(final_path):
        existing_label = _existing_lossless_label(final_path)
        if existing_label:
            return True, existing_label
        # Si existe un FLAC antiguo marcado como Opus/AAC, no se da por bueno:
        # se intenta conseguir un FLAC nativo real y solo se reemplaza si se logra.

    staging_file = os.path.join(staging_dir, f"{clean_artist}_{track_pos:02d}.flac")
    _remove_if_exists(staging_file)
    _remove_if_exists(staging_file + ".part")

    candidates = []
    try:
        candidates.extend(find_local_candidates(artist, album, track_title, track_artist=track_artist))
    except Exception as exc:
        print(f"[!] Error buscando FLAC locales: {exc}")
    try:
        candidates.extend(find_archive_candidates(artist, album, track_title, track_artist=track_artist))
    except Exception as exc:
        print(f"[!] Error buscando FLAC en Internet Archive: {exc}")

    if not candidates:
        print(f"[!] Sin FLAC sin pérdida para: {artist} - {track_title}")
        return False, NO_LOSSLESS_LABEL

    for candidate in candidates:
        _remove_if_exists(staging_file)
        _remove_if_exists(staging_file + ".part")
        provider = candidate.get("provider") or "Fuente lossless"
        if not _copy_candidate_to_staging(candidate, staging_file):
            continue

        probe = probe_native_flac(staging_file)
        if not probe:
            print(f"[!] Descartado (no es FLAC nativo): {provider} - {candidate.get('title') or ''}")
            _remove_if_exists(staging_file)
            continue
        if not is_lossless_origin(staging_file):
            print(f"[!] Descartado (origen con pérdida etiquetado): {provider}")
            _remove_if_exists(staging_file)
            continue
        fake = detect_fake_flac(staging_file, deep=True)
        if fake.get("is_fake") or fake.get("is_suspicious"):
            print(f"[!] Descartado (FLAC falso/sospechoso): {provider} - {fake.get('message')}")
            _remove_if_exists(staging_file)
            continue

        valid, label, _bits, _sr = inspect_audio(staging_file, is_native_lossless=True)
        if not valid:
            print(f"[!] Descartado (auditoría ffmpeg): {provider} - {label}")
            _remove_if_exists(staging_file)
            continue

        tag_artist = track_artist if track_artist else artist
        source_url = candidate.get("url") or candidate.get("path") or ""
        apply_vorbis_tags(
            staging_file,
            tag_artist,
            album,
            track_title,
            track_pos,
            track_total,
            year,
            genre,
            source_codec="FLAC",
            audio_fidelity=label,
            source_provider=provider,
            source_url=source_url,
        )
        if not safe_move(staging_file, final_path):
            _remove_if_exists(staging_file)
            continue
        time.sleep(0.3)
        return True, label

    print(f"[!] Ningún candidato era FLAC sin pérdida válido para: {artist} - {track_title}")
    return False, NO_LOSSLESS_LABEL
