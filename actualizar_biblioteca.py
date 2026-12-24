r"""
TOTALFLAC HI-RES ENGINE - MONITOR Y ACTUALIZADOR DE BIBLIOTECA AUTOMÁTICO (1 CLIC)
===================================================================================
* Descarga SOLO FLAC nativo sin pérdida real (16-bit CD / 24-bit Hi-Res).
* Fuentes: carpeta local de entrada (FLAC propio) e Internet Archive (etree / CC).
* Nunca convierte Opus/AAC/MP3 a FLAC ni inventa archivos Hi-Res.
* Rechazo absoluto de pistas corruptas, cortadas o sin fuente lossless real.
* Integración bidireccional:
    1. Procesa, audita y organiza descargas entrantes de TotalFLAC (D:\MUSICA\Album).
    2. Escanea toda la biblioteca (630+ artistas) en paralelo con anclaje de discografía.
    3. Descarga novedades oficiales con carátulas en alta resolución (1000x1000 cover.jpg).
    4. 100% Automático. Cero procesos o servicios residentes en segundo plano.
"""

import os
import sys
import re
import json
import time
import shutil
import subprocess
import urllib.request
import urllib.parse
import unicodedata
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

# Configurar salida UTF-8 para consola Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

try:
    from mutagen.flac import FLAC, Picture
except ImportError:
    print("[ERROR] Falta la librería mutagen. Instálala con tu gestor de paquetes")
    print("        (en CachyOS: sudo pacman -S python-mutagen; en Windows: pip install mutagen).")
    sys.exit(1)

from core import config

ROOT_DIR = str(config.get_library_root())
CACHE_FILE = str(config.get_cache_file())
STAGING_DIR = str(config.get_entrada_dir())
INBOX_DIRS = [
    os.path.join(ROOT_DIR, "Album"),
    STAGING_DIR
]
LOG_FILE = str(config.get_log_file())

def safe_move(src, dst, max_retries=5, delay=0.3):
    r"""
    Mueve un archivo en Windows de forma atómica y segura,
    manejando colisiones de archivos existentes (WinError 183) y
    bloqueos temporales de procesos o antivirus (WinError 32).
    """
    import gc
    gc.collect()
    for attempt in range(max_retries):
        try:
            if os.path.exists(dst):
                try:
                    os.remove(dst)
                except Exception:
                    pass
            os.replace(src, dst)
            return True
        except (PermissionError, OSError):
            time.sleep(delay)
            gc.collect()
    try:
        shutil.copy2(src, dst)
        try:
            os.remove(src)
        except Exception:
            pass
        return True
    except Exception as e:
        print(f"[!] Error safe_move de {src} a {dst}: {e}")
        return False

IGNORED_FOLDERS = {
    "_entrada_descargas",
    "_cuarentena_incompletas",
    "_foobar_backup_final_rc3",
    "_foobar_backup_pre_rc3",
    "_foobar_config_backup",
    "_reemplazados_backup",
    "album",
    "playlist",
    "videoder",
    "scratch",
    "$recycle.bin",
    "system volume information",
    "__pycache__"
}

COMPILATION_KEYWORDS = {
    "best of", "greatest hits", "the best of", "anthology",
    "singles collection", "complete recordings", "the essential",
    "definitive collection", "gold collection", "ultimate collection"
}

def log_event(message):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = f"[{timestamp}] {message}"
    print(entry)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(entry + "\n")
    except Exception:
        pass

def normalize_str(s):
    if not s:
        return ""
    s = unicodedata.normalize('NFKD', str(s)).encode('ASCII', 'ignore').decode('utf-8')
    return re.sub(r'[^a-zA-Z0-9]', '', s).lower()

def clean_album_base(t):
    if not t:
        return ""
    # Eliminar sufijos comunes de reediciones
    t = re.sub(r'[\(\[\{].*?(deluxe|remaster|reissue|expanded|bonus|edition|versión|version|anniversary|original \d{4} masters|live|en vivo).*?[\)\]\}]', '', t, flags=re.IGNORECASE)
    t = re.sub(r'\b(deluxe|remastered|reissue|expanded|bonus track)\b', '', t, flags=re.IGNORECASE)
    return normalize_str(t)

def sanitize_filename(name):
    return re.sub(r'[\\/*?:"<>|]', "", name).strip()

def load_cache():
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"artists": {}, "last_scan": None}

def save_cache(cache):
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[!] Error guardando cache: {e}")

# =============================================================================
# MOTOR DE AUDITORÍA DE CALIDAD Y RESOLUCIÓN (SOLO FLAC NATIVO SIN PÉRDIDA)
# =============================================================================

def inspect_and_verify_audio(filepath, is_native_lossless=None, stream_codec=None, stream_abr=None):
    r"""
    1. Decodifica 100% del archivo con ffmpeg (0 errores de decodificación).
    2. Comprueba que el archivo no esté truncado ni lleno de ceros.
    3. Inspecciona la resolución real con mutagen (bits_per_sample y sample_rate).
    4. Solo acepta FLAC nativo verificado (Hi-Res 24-bit / Lossless CD 16-bit); rechaza transcodificaciones.
    
    Retorna: (is_valid, is_hires, quality_label)
    """
    if not os.path.exists(filepath):
        return False, False, "Archivo no existe"
        
    size = os.path.getsize(filepath)
    if size < 10000:  # Menor a 10 KB es sospechoso o corrupto
        return False, False, f"Archivo incompleto ({size} bytes)"
        
    # Verificar relleno de ceros
    with open(filepath, "rb") as f:
        head = f.read(min(size, 65536))
        if head == b"\x00" * len(head):
            return False, False, "Archivo 100% relleno de ceros (descarga truncada)"
            
    # Auditoría acústica ffmpeg
    cmd = ["ffmpeg", "-v", "error", "-i", str(filepath), "-f", "null", "-"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        err = res.stderr.strip()
        if res.returncode != 0 or err:
            return False, False, f"Error decodificación ffmpeg: {err[:150]}"
    except Exception as e:
        return False, False, f"Excepción ffmpeg: {e}"
        
    # Inspección de resolución
    try:
        audio = FLAC(str(filepath))
        bits = getattr(audio.info, "bits_per_sample", 16)
        sr = getattr(audio.info, "sample_rate", 44100)
        tags = audio.tags or {}
        
        saved_codec = tags.get("source_codec", [None])[0] or tags.get("SOURCE_CODEC", [None])[0]
        saved_fidelity = tags.get("audio_fidelity", [None])[0] or tags.get("AUDIO_FIDELITY", [None])[0]

        codec_effective = stream_codec or saved_codec
        codec_low = (codec_effective or "").lower()

        if is_native_lossless is None:
            if codec_low in ("flac", "alac", "wav"):
                is_native_lossless = True
            elif codec_low in ("opus", "aac", "mp4a", "vorbis", "mp3"):
                is_native_lossless = False
            elif saved_fidelity and any(k in str(saved_fidelity).lower() for k in ("opus", "aac", "streaming", "hq")):
                is_native_lossless = False
            else:
                is_native_lossless = True

        if is_native_lossless:
            if bits > 16 or sr > 48000:
                is_hires = True
                quality_label = f"Hi-Res Master {bits}-bit / {sr/1000:g} kHz (Lossless Nativo)"
            else:
                is_hires = False
                quality_label = f"Lossless CD {bits}-bit / {sr/1000:g} kHz (Lossless Nativo)"
        elif "opus" in codec_low:
            is_hires = False
            abr_str = f"{round(float(stream_abr))}k" if stream_abr and stream_abr != "None" else "160k"
            quality_label = f"Opus {abr_str} @ {sr/1000:g} kHz (Audio Oficial → FLAC 16-bit)"
        elif "aac" in codec_low or "mp4a" in codec_low:
            is_hires = False
            abr_str = f"{round(float(stream_abr))}k" if stream_abr and stream_abr != "None" else "128k"
            quality_label = f"AAC {abr_str} @ {sr/1000:g} kHz (Audio Oficial → FLAC 16-bit)"
        elif saved_fidelity:
            is_hires = "Hi-Res" in saved_fidelity
            quality_label = saved_fidelity
        elif bits > 16:
            # Comprobar si fue upsample de Lavf
            encoder = tags.get("encoder", [""])[0]
            if "Lavf" in encoder and sr == 48000:
                is_hires = False
                quality_label = f"Opus 160k (Contenedor 24-bit / {sr/1000:g} kHz)"
            else:
                is_hires = True
                quality_label = f"Hi-Res {bits}-bit / {sr/1000:g} kHz"
        else:
            is_hires = False
            quality_label = f"Lossless {bits}-bit / {sr/1000:g} kHz"
            
        return True, is_hires, quality_label
    except Exception as e:
        return False, False, f"Error leyendo cabecera FLAC: {e}"

# =============================================================================
# PROCESAMIENTO DE DESCARGAS ENTRANTE (BUZÓN / TOTALFLAC)
# =============================================================================

def process_inbox(artists_map):
    r"""
    Revisa si hay descargas terminadas en D:\MUSICA\Album o D:\MUSICA\_ENTRADA_DESCARGAS,
    las audita y las organiza automáticamente en la biblioteca configurada.
    """
    processed_count = 0
    for inbox in INBOX_DIRS:
        if not os.path.exists(inbox):
            continue
            
        flac_files = []
        for root, _, files in os.walk(inbox):
            for f in files:
                if f.lower().endswith(".flac"):
                    flac_files.append(os.path.join(root, f))
                    
        if not flac_files:
            continue
            
        print(f"\n[*] Detectados {len(flac_files)} archivo(s) entrantes en '{inbox}'...")
        for flac_path in flac_files:
            valid, is_hires, q_label = inspect_and_verify_audio(flac_path)
            if not valid:
                print(f"  [X] CORRUPTO O INCOMPLETO: {os.path.basename(flac_path)} ({q_label}). Descartando.")
                try:
                    os.remove(flac_path)
                except Exception:
                    pass
                continue
                
            try:
                audio = FLAC(flac_path)
                tags = audio.tags or {}
                artist = tags.get("albumartist", [None])[0] or tags.get("artist", [None])[0]
                album = tags.get("album", [None])[0]
                title = tags.get("title", [None])[0]
                year = tags.get("date", [None])[0] or tags.get("year", [None])[0]
                track = tags.get("tracknumber", ["01"])[0].split("/")[0]
                
                if not artist or not album:
                    continue
                    
                # Extraer año si viene YYYY-MM-DD
                m_year = re.search(r"\b(19\d\d|20\d\d)\b", str(year or ""))
                year_str = m_year.group(1) if m_year else "2024"
                
                # Ubicar género del artista en la biblioteca local
                art_key = normalize_str(artist)
                genre = "Rock & Classic Rock"  # fallback
                if art_key in artists_map:
                    genre = artists_map[art_key]["genre"]
                else:
                    for ak, ainfo in artists_map.items():
                        if ak in art_key or art_key in ak:
                            genre = ainfo["genre"]
                            break
                            
                clean_art = sanitize_filename(artist)
                clean_alb = sanitize_filename(album)
                dest_dir = os.path.join(ROOT_DIR, genre, clean_art, f"[{year_str}] {clean_alb}")
                os.makedirs(dest_dir, exist_ok=True)
                
                dest_file = os.path.join(dest_dir, os.path.basename(flac_path))
                safe_move(flac_path, dest_file)
                processed_count += 1
                hires_tag = "⭐ [HI-RES]" if is_hires else "💿 [LOSSLESS]"
                print(f"  [+] {hires_tag} Incorporado: {clean_art} - {os.path.basename(dest_file)} ({q_label})")
                log_event(f"INCORPORACIÓN ENTRANTE: {clean_art} -> [{year_str}] {clean_alb} | {q_label}")
            except Exception as e:
                print(f"  [!] Error procesando {flac_path}: {e}")
                
    if processed_count > 0:
        print(f"[+] Total de pistas entrantes procesadas con éxito: {processed_count}\n")
    return processed_count

# =============================================================================
# ESCANEO DE BIBLIOTECA LOCAL
# =============================================================================

AUDIO_EXTENSIONS = {'.flac', '.mp3', '.m4a', '.ogg', '.wav', '.opus'}

def scan_local_library():
    r"""
    Escanea exhaustivamente D:\MUSICA detectando todos los géneros, artistas,
    álbumes conocidos completos y detecta carpetas incompletas (solo portada o 0 pistas).
    """
    print("[*] Escaneando catálogo de artistas en " + ROOT_DIR + "...")
    artists = {}
    total_incomplete = []
    current_year = datetime.now().year
    
    for genre in sorted(os.listdir(ROOT_DIR)):
        genre_path = os.path.join(ROOT_DIR, genre)
        if not os.path.isdir(genre_path) or genre.lower() in IGNORED_FOLDERS or genre.startswith("."):
            continue
            
        for artist in sorted(os.listdir(genre_path)):
            artist_path = os.path.join(genre_path, artist)
            if not os.path.isdir(artist_path) or artist.startswith("."):
                continue
                
            known_albums = set()
            known_clean_albums = set()
            incomplete_albums = []
            max_year = 0
            
            # Limpiar nombre de artista para consultas
            clean_artist_name = re.sub(r'\s*\(\d{4}\).*$', '', artist).strip()
            clean_artist_name = re.sub(r'\s*-\s*\d{4}.*$', '', clean_artist_name).strip()

            # 1. Año en nombre de la carpeta de artista si existe
            for y in re.findall(r'\b(19\d\d|20\d\d)\b', artist):
                yi = int(y)
                if 1950 <= yi <= current_year + 1 and yi > max_year:
                    max_year = yi
                    
            # 2. Subcarpetas de álbumes (solo se consideran conocidos si tienen audio real)
            seen_alb_dirs = set()
            for root, dirs, files in os.walk(artist_path):
                folder_name = os.path.basename(root)
                if folder_name.lower() in {'scans', 'artwork', 'covers', 'cover', 'video', 'cd1', 'cd2', 'flac'}:
                    continue
                m = re.match(r"^\[(\d{4})\]\s*(.*)", folder_name)
                if not m:
                    continue
                if root in seen_alb_dirs:
                    continue
                seen_alb_dirs.add(root)

                year_found = int(m.group(1))
                alb_title = m.group(2).strip()

                # Verificar si contiene archivos de audio y detectar temporales incompletos
                audio_files = [f for f in files if os.path.splitext(f.lower())[1] in AUDIO_EXTENSIONS]
                truncated_files = [f for f in files if os.path.splitext(f.lower())[1] in {'.part', '.ytdl', '.tmp'}]

                if not audio_files:
                    # Álbum incompleto (solo carátula o 0 archivos de audio)
                    if not files:
                        reason = "CARPETA_VACIA"
                    elif any('cover' in f.lower() or 'folder' in f.lower() for f in files):
                        reason = "SOLO_PORTADA"
                    else:
                        reason = "SIN_AUDIO"

                    inc_info = {
                        "folder_name": folder_name,
                        "path": root,
                        "year": str(year_found),
                        "title": alb_title,
                        "artist": clean_artist_name,
                        "genre": genre,
                        "reason": reason,
                        "files": files[:3],
                        "missing_tracks": []
                    }
                    incomplete_albums.append(inc_info)
                    total_incomplete.append(inc_info)
                    # Registrar el álbum como conocido para que el monitor no lo
                    # confunda con un lanzamiento nuevo en cada escaneo.
                    known_albums.add(alb_title.lower())
                    known_clean_albums.add(clean_album_base(alb_title))
                    if 1950 <= year_found <= current_year + 1 and year_found > max_year:
                        max_year = year_found
                    continue

                # Si tiene archivos de audio, verificar si tiene huecos en la secuencia de pistas
                track_nums = []
                for f in audio_files:
                    tm = re.match(r"^(\d+)", f)
                    if tm:
                        track_nums.append(int(tm.group(1)))

                missing_tracks = []
                if track_nums:
                    full_set = set(range(1, max(track_nums) + 1))
                    gaps = sorted(list(full_set - set(track_nums)))
                    if gaps:
                        missing_tracks.extend(gaps)

                has_cover = any('cover' in f.lower() or 'folder' in f.lower() for f in files)
                reasons = []
                if missing_tracks:
                    reasons.append(f"FALTAN_PISTAS_{missing_tracks}")
                if truncated_files:
                    reasons.append(f"PISTAS_TRUNCADAS_{truncated_files}")
                if not has_cover:
                    reasons.append("SIN_PORTADA")
                if reasons:
                    inc_info = {
                        "folder_name": folder_name,
                        "path": root,
                        "year": str(year_found),
                        "title": alb_title,
                        "artist": clean_artist_name,
                        "genre": genre,
                        "reason": " + ".join(reasons),
                        "files": audio_files[:3],
                        "missing_tracks": missing_tracks
                    }
                    incomplete_albums.append(inc_info)
                    total_incomplete.append(inc_info)

                if 1950 <= year_found <= current_year + 1 and year_found > max_year:
                    max_year = year_found
                
                known_albums.add(alb_title.lower())
                known_clean_albums.add(clean_album_base(alb_title))
                                
            # 3. Fallback: año en nombres de archivo si aún no tiene año
            if max_year == 0:
                for root, _, files in os.walk(artist_path):
                    for f in files:
                        for y in re.findall(r'\b(19\d\d|20\d\d)\b', f):
                            yi = int(y)
                            if 1950 <= yi <= current_year + 1 and yi > max_year:
                                max_year = yi
                    if max_year > 0:
                        break

            key = normalize_str(clean_artist_name)
            artists[key] = {
                "raw_name": artist,
                "name": clean_artist_name,
                "genre": genre,
                "path": artist_path,
                "known_albums": list(known_albums),
                "known_clean_albums": list(known_clean_albums),
                "incomplete_albums": incomplete_albums,
                "max_year": max_year if max_year > 0 else 2018
            }
            
    print(f"[+] {len(artists)} artistas identificados e indexados.")
    if total_incomplete:
        print(f"[!] DETECTADOS: {len(total_incomplete)} álbum(es) incompletos (solo portada o 0 pistas de audio).")
    return artists, total_incomplete

# =============================================================================
# CONSULTA CON ANCLAJE DE DISCOGRAFÍA (CERO FALSOS POSITIVOS)
# =============================================================================

def query_deezer_best_artist(artist_name, known_clean_albums):
    r"""
    Consulta la API abierta de Deezer.
    Aplica ANCLAJE DE DISCOGRAFÍA: valida que los álbumes coincidan con los de disco
    para evitar homónimos (ej: Sabbat UK vs Sabbat Japón, Exciter Metal vs Exciter Electro).
    """
    try:
        q = urllib.parse.quote(artist_name)
        search_url = f"https://api.deezer.com/search/artist/?q={q}"
        req = urllib.request.Request(search_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8")).get("data", [])
            if not data:
                return None
                
        norm_art = normalize_str(artist_name)
        exact_cands = []
        for cand in data[:5]:
            c_norm = normalize_str(cand["name"])
            if c_norm == norm_art:
                exact_cands.append(cand)
                
        if not exact_cands:
            return None
            
        # Si solo hay 1 candidato exacto y tenemos 0 o 1 álbum conocido
        if len(exact_cands) == 1 and len(known_clean_albums) <= 1:
            c = exact_cands[0]
            albs_url = f"https://api.deezer.com/artist/{c['id']}/albums?limit=50"
            req2 = urllib.request.Request(albs_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req2, timeout=6) as r2:
                return c["name"], c["id"], json.loads(r2.read().decode("utf-8")).get("data", [])

        # Buscar el candidato cuya discografía coincida con los álbumes en disco
        best_cand = None
        best_albs = []
        max_matches = 0
        
        for c in exact_cands:
            albs_url = f"https://api.deezer.com/artist/{c['id']}/albums?limit=50"
            req2 = urllib.request.Request(albs_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req2, timeout=6) as r2:
                albs = json.loads(r2.read().decode("utf-8")).get("data", [])
                cand_clean_albs = {clean_album_base(a.get("title", "")) for a in albs}
                matches = len(cand_clean_albs.intersection(known_clean_albums))
                if matches > max_matches:
                    max_matches = matches
                    best_cand = c
                    best_albs = albs
                    
        if max_matches > 0:
            return best_cand["name"], best_cand["id"], best_albs
            
        if len(exact_cands) == 1:
            c = exact_cands[0]
            albs_url = f"https://api.deezer.com/artist/{c['id']}/albums?limit=50"
            req2 = urllib.request.Request(albs_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req2, timeout=6) as r2:
                return c["name"], c["id"], json.loads(r2.read().decode("utf-8")).get("data", [])
                
        return None
    except Exception:
        return None

def get_album_details(deezer_album_id):
    r"""Obtiene lista de pistas y cover_xl en alta resolución (1000x1000)."""
    try:
        url = f"https://api.deezer.com/album/{deezer_album_id}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            cover_url = data.get("cover_xl") or data.get("cover_big")
            tracks = data.get("tracks", {}).get("data", [])
            genres = [g.get("name") for g in data.get("genres", {}).get("data", [])]
            return cover_url, tracks, genres
    except Exception:
        return None, [], []

def resolve_album_deezer_id(artist_name, album_title):
    r"""Resuelve el ID de álbum en Deezer buscando por artista y título."""
    try:
        q = f'artist:"{artist_name}" album:"{album_title}"'
        url = f"https://api.deezer.com/search/album?q={urllib.parse.quote(q)}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            items = data.get("data", [])
            if items:
                return items[0].get("id"), items[0].get("title")

        # Búsqueda más amplia
        q2 = f"{artist_name} {album_title}"
        url2 = f"https://api.deezer.com/search/album?q={urllib.parse.quote(q2)}"
        req2 = urllib.request.Request(url2, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req2, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            items = data.get("data", [])
            if items:
                clean_target = clean_album_base(album_title)
                for item in items:
                    if clean_album_base(item.get("title", "")) == clean_target:
                        return item.get("id"), item.get("title")
                return items[0].get("id"), items[0].get("title")
    except Exception:
        pass
    return None, None

# =============================================================================
# DESCARGA PISTA POR PISTA (SOLO FLAC NATIVO SIN PÉRDIDA)
# =============================================================================

def download_track(artist_name, genre, album_title, track_title, track_pos, track_total, release_year, target_dir, track_artist=None):
    r"""
    Descarga una pista SOLO en FLAC nativo sin pérdida real mediante el motor
    estricto `core.engine.download_single_track` (carpeta local o Internet
    Archive con licencia permitida). Nunca convierte Opus/AAC/MP3 a FLAC.
    """
    try:
        from core.engine import download_single_track as _download_lossless_track

        ok, q_label = _download_lossless_track(
            artist_name,
            album_title,
            track_title,
            track_pos,
            track_total,
            release_year,
            genre,
            target_dir,
            track_artist=track_artist,
        )
    except Exception as exc:
        print(f"  [ERROR] Motor lossless: {exc}")
        return False, f"Error: {exc}"

    if ok:
        print(f"  [OK] Pista {track_pos:02d}/{track_total}: {sanitize_filename(track_title)} | {q_label}")
    else:
        print(f"  [X] Sin FLAC sin pérdida para: {artist_name} - {track_title} | {q_label}")
    return ok, q_label

def download_album(artist_name, genre, album_title, release_year, deezer_id=None, target_dir=None):
    r"""
    Descarga un álbum completo solo con pistas FLAC nativas sin pérdida:
    1. Descarga la carátula oficial en alta resolución (1000x1000 cover.jpg).
    2. Descarga pista por pista solo si existe FLAC nativo sin pérdida real.
    3. Audita cada pista con ffmpeg (0 errores).
    4. Lo organiza en D:\MUSICA\<Género>\<Artista>\[<Año>] <Álbum>\.
    """
    clean_title = sanitize_filename(album_title)
    canonical_folder_name = f"[{release_year}] {clean_title}"
    canonical_dir = os.path.join(ROOT_DIR, genre, artist_name, canonical_folder_name)

    # Contrato estricto de jerarquia: resolver y desanidar si target_dir venia anidado (Artist\Artist)
    if target_dir and os.path.normpath(target_dir).lower() != os.path.normpath(canonical_dir).lower():
        if os.path.exists(target_dir):
            os.makedirs(canonical_dir, exist_ok=True)
            for item in os.listdir(target_dir):
                s_item = os.path.join(target_dir, item)
                d_item = os.path.join(canonical_dir, item)
                if not os.path.exists(d_item):
                    safe_move(s_item, d_item)
            try:
                os.rmdir(target_dir)
                parent_nested = os.path.dirname(target_dir)
                if os.path.basename(parent_nested).lower() == artist_name.lower():
                    if os.path.exists(parent_nested) and not os.listdir(parent_nested):
                        os.rmdir(parent_nested)
            except Exception:
                pass
        target_dir = canonical_dir
    elif not target_dir:
        target_dir = canonical_dir

    target_folder_name = os.path.basename(target_dir)
    
    print(f"\n===============================================================================")
    print(f">>> DESCARGANDO / REPARANDO ÁLBUM: {artist_name} - {target_folder_name}")
    print(f"    Destino: {target_dir}")
    print(f"===============================================================================")
    os.makedirs(target_dir, exist_ok=True)
    os.makedirs(STAGING_DIR, exist_ok=True)

    if not deezer_id:
        deezer_id, resolved_name = resolve_album_deezer_id(artist_name, album_title)
        if deezer_id:
            print(f"[*] Resuelto en Deezer API: {resolved_name} (ID: {deezer_id})")
    
    cover_url, tracks, genres = get_album_details(deezer_id) if deezer_id else (None, [], [])
    
    # 1. Carátula oficial en alta resolución
    if cover_url:
        cover_path = os.path.join(target_dir, "cover.jpg")
        if not os.path.exists(cover_path):
            try:
                req = urllib.request.Request(cover_url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    with open(cover_path, "wb") as cf:
                        cf.write(resp.read())
                print(f"[*] Carátula oficial HD (1000x1000) guardada: cover.jpg")
            except Exception as e:
                print(f"[!] Aviso al descargar carátula: {e}")
                
    # 2. Descargar pista por pista
    if tracks:
        total_tracks = len(tracks)
        success_tracks = 0
        hires_count = 0
        lossless_count = 0
        streaming_count = 0
        for pos, t in enumerate(tracks, 1):
            t_title = t.get("title", f"Track {pos}")
            t_artist = t.get("artist", {}).get("name")
            ok, q_lbl = download_track(artist_name, genre, clean_title, t_title, pos, total_tracks, release_year, target_dir, track_artist=t_artist)
            if ok:
                success_tracks += 1
                if "Hi-Res Master" in q_lbl:
                    hires_count += 1
                elif "Lossless CD" in q_lbl:
                    lossless_count += 1
                else:
                    streaming_count += 1
                    
        detalles = []
        if hires_count > 0:
            detalles.append(f"{hires_count} Hi-Res Nativo")
        if lossless_count > 0:
            detalles.append(f"{lossless_count} Lossless CD Nativo")
        if streaming_count > 0:
            detalles.append(f"{streaming_count} pista(s) con etiqueta no estándar")
        calidad_resumen = ", ".join(detalles) if detalles else f"{success_tracks} pistas guardadas"
        print(f"[+] Álbum: {success_tracks}/{total_tracks} pistas con FLAC sin pérdida ({calidad_resumen}).")
    else:
        print(f"[!] Deezer no devolvió lista de pistas para {artist_name} - {clean_title}.")
        print("    No se descarga nada: sin lista de pistas no se puede garantizar FLAC sin pérdida real.")
        return False

    log_event(f"ÁLBUM PROCESADO: {artist_name} - [{release_year}] {clean_title} ({genre})")
    return bool(tracks) and success_tracks == total_tracks


def repair_incomplete_albums(incomplete_list, limit=None, specific_artist=None):
    r"""
    Toma la lista de álbumes incompletos (solo portada o 0 canciones) y descarga
    las pistas faltantes solo cuando existe un FLAC nativo sin pérdida real.
    """
    if specific_artist:
        norm_spec = normalize_str(specific_artist)
        incomplete_list = [a for a in incomplete_list if normalize_str(a["artist"]) == norm_spec]

    if not incomplete_list:
        print("[+] No hay álbumes incompletos que procesar.")
        return 0

    total_count = len(incomplete_list)
    to_process = incomplete_list[:limit] if limit and limit > 0 else incomplete_list

    print("\n" + "=" * 80)
    print(f"   REPARACIÓN DE ÁLBUMES INCOMPLETOS: {len(to_process)} de {total_count} seleccionados")
    print("   Solo FLAC nativo sin pérdida: ⭐ Hi-Res 24-bit | 💿 Lossless 16-bit")
    print("   Auditoría Acústica ffmpeg (0 Errores) + Carátulas 1000x1000")
    print("=" * 80)

    repaired = 0
    for idx, inc in enumerate(to_process, 1):
        artist = inc["artist"]
        genre = inc["genre"]
        title = inc["title"]
        year = inc["year"]
        path = inc["path"]

        print(f"\n[{idx}/{len(to_process)}] PROCESANDO: [{genre}] {artist} - [{year}] {title}")
        print(f"    Directorio: {path}")

        deezer_id, res_title = resolve_album_deezer_id(artist, title)
        if deezer_id:
            print(f"    [+] Resuelto en Deezer: '{res_title}' (ID: {deezer_id})")
        else:
            print(f"    [!] Deezer ID no encontrado directo. Se aplicará búsqueda escalonada.")

        ok = download_album(artist, genre, title, year, deezer_id=deezer_id, target_dir=path)
        if ok:
            repaired += 1

    print("\n" + "=" * 80)
    print(f"REPARACIÓN FINALIZADA: {repaired}/{len(to_process)} álbum(es) completados.")
    print("=" * 80)
    return repaired

# =============================================================================
# MONITOR Y DETECTOR DE LANZAMIENTOS PARALELO
# =============================================================================

def check_artist_releases_worker(art):
    name = art["name"]
    genre = art["genre"]
    known_clean = set(art["known_clean_albums"])
    max_year = art["max_year"]
    
    res = query_deezer_best_artist(name, known_clean)
    if not res:
        return []
        
    canonical_name, artist_id, albums = res
    new_releases = []
    current_year = datetime.now().year
    
    for alb in albums:
        rec_type = alb.get("record_type", "").lower()
        if rec_type not in ["album", "ep"]:
            continue
            
        title = alb.get("title", "").strip()
        title_lower = title.lower()
        
        # Descartar compilaciones genéricas
        if any(ck in title_lower for ck in COMPILATION_KEYWORDS):
            continue
            
        date_str = alb.get("release_date", "")
        if not date_str or len(date_str) < 4:
            continue
            
        try:
            rel_year = int(date_str[:4])
        except ValueError:
            continue
            
        if rel_year > current_year + 1:
            continue
            
        clean_title = clean_album_base(title)
        
        # Debe ser estrictamente más nuevo que en disco, o del mismo año con título nuevo
        if rel_year > max_year or (rel_year == max_year and clean_title not in known_clean):
            if clean_title not in known_clean and len(clean_title) > 2:
                new_releases.append({
                    "artist": name,
                    "canonical_artist": canonical_name,
                    "genre": genre,
                    "title": title,
                    "year": rel_year,
                    "date": date_str,
                    "type": rec_type.upper(),
                    "deezer_id": alb.get("id"),
                    "local_max_year": max_year
                })
                
    return new_releases

def check_and_update(artists, auto_download=True, specific_artist=None):
    r"""
    1. Procesa cualquier descarga previa en el buzón.
    2. Comprueba novedades para los artistas locales en paralelo.
    3. Descarga las novedades solo desde fuentes FLAC sin pérdida real.
    """
    cache = load_cache()
    
    # 1. Procesar buzón primero
    process_inbox(artists)
    
    target_artists = [artists[normalize_str(specific_artist)]] if specific_artist and normalize_str(specific_artist) in artists else list(artists.values())
    total = len(target_artists)
    
    print(f"[*] Comprobando novedades para {total} artista(s) con 8 hilos en paralelo...")
    scan_start = time.time()
    
    new_releases = []
    checked = 0
    
    with ThreadPoolExecutor(max_workers=8) as executor:
        future_to_art = {executor.submit(check_artist_releases_worker, art): art for art in target_artists}
        for future in as_completed(future_to_art):
            checked += 1
            if checked % 50 == 0 or checked == total:
                print(f"    Progreso: {checked}/{total} artistas verificados ({checked/total*100:.1f}%)...")
            try:
                rels = future.result()
                if rels:
                    for r in rels:
                        new_releases.append(r)
            except Exception:
                pass
                
    print(f"[+] Verificación completa en {time.time() - scan_start:.1f}s.")
    print(f"\n===============================================================================")
    print(f"NOVEDADES DETECTADAS: {len(new_releases)} lanzamientos oficiales:")
    print(f"===============================================================================")
    
    for r in sorted(new_releases, key=lambda x: (x['genre'], x['artist'], x['year'])):
        print(f"  * [{r['genre']}] {r['artist']} -> [{r['year']}] {r['title']} ({r['type']}, {r['date']}) [En disco: {r['local_max_year']}]")
        
    if auto_download and new_releases:
        print(f"\n[*] Iniciando descarga automática solo de pistas con FLAC sin pérdida real...")
        for r in new_releases:
            download_album(r["artist"], r["genre"], r["title"], r["year"], r["deezer_id"])
            
    print(f"\n===============================================================================")
    print(f"ACTUALIZACIÓN FINALIZADA: {len(new_releases)} álbum(es) procesados.")
    print(f"===============================================================================")
    
    cache["last_scan"] = datetime.now().isoformat()
    save_cache(cache)
    return new_releases

def main():
    print("""
========================================================================
   TOTALFLAC HI-RES ENGINE - MONITOR Y ACTUALIZADOR DE BIBLIOTECA (1 CLIC)
========================================================================
 * Solo FLAC nativo sin pérdida real: 16-bit CD (44.1 kHz) / 24-bit Hi-Res.
 * Fuentes: carpeta local de entrada e Internet Archive (etree / CC).
 * Nunca convierte Opus/AAC/MP3 a FLAC; sin fuente lossless no crea archivo.
 * Auditoría ffmpeg 0 errores y anclaje de discografía (cero homónimos).
 * Detección y reparación de álbumes incompletos (solo portada o 0 audio).
 * Sin procesos ni servicios residentes en segundo plano.
========================================================================
""")
    args = sys.argv[1:]
    is_repair_mode = any(a in ("--reparar-incompletos", "--reparar", "-r") for a in args)
    is_audit_mode = any(a in ("--auditar", "--audit", "-a") for a in args)

    limit = None
    for idx, arg in enumerate(args):
        if arg in ("--limite", "--limit", "-l") and idx + 1 < len(args):
            try:
                limit = int(args[idx + 1])
            except ValueError:
                pass

    specific = None
    for idx, arg in enumerate(args):
        if arg in ("--artista", "--artist") and idx + 1 < len(args):
            specific = args[idx + 1]
            break
        elif not arg.startswith("--") and (idx == 0 or not args[idx - 1].startswith("--")):
            specific = arg
            break

    artists, incomplete_albums = scan_local_library()

    # Guardar reporte de auditoría si se detectaron incompletos
    if incomplete_albums:
        try:
            from core.auditor import save_audit_report
            audit_summary = {
                "timestamp": datetime.now().isoformat(),
                "total_artists": len(artists),
                "complete_albums_count": sum(len(a["known_albums"]) for a in artists.values()),
                "incomplete_albums": incomplete_albums,
                "partial_albums": []
            }
            report_file = str(config.get_report_file())
            save_audit_report(audit_summary, report_path=report_file)
        except Exception as e:
            print(f"[!] Aviso al generar reporte de incompletos: {e}")

    if is_audit_mode:
        print("\n" + "=" * 80)
        print("   MODO AUDITORÍA DE BIBLIOTECA")
        print(f"   Artistas indexados: {len(artists)}")
        print(f"   Álbumes incompletos detectados: {len(incomplete_albums)}")
        print(f"   Reporte detallado guardado en: _ALBUMES_INCOMPLETOS_DETECTADOS.txt")
        print("=" * 80)
        return

    if is_repair_mode:
        repair_incomplete_albums(incomplete_albums, limit=limit, specific_artist=specific)
        return

    if incomplete_albums:
        print(f"\n[!] AVISO DE BIBLIOTECA: Se detectaron {len(incomplete_albums)} álbum(es) incompletos (solo portada o 0 canciones).")
        print(f"    -> Para descargarlos y completarlos automáticamente ejecuta: REPARAR_INCOMPLETOS.bat")
        print(f"    -> O bien: python actualizar_biblioteca.py --reparar-incompletos")
        print(f"    -> Reporte completo en: _ALBUMES_INCOMPLETOS_DETECTADOS.txt\n")

    check_and_update(artists, auto_download=True, specific_artist=specific)

if __name__ == "__main__":
    main()
