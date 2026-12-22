r"""
SpotiFLAC Hi-Res Engine - Descargador de Discografías Completas
==============================================================
Descarga e integra automáticamente la discografía completa de un artista:
* Resuelve todos los álbumes oficiales en Deezer Open API con anclaje de homónimos.
* Compara contra D:\MUSICA para omitir lo que ya tienes completo (incluso si difiere el año de reedición).
* Solo FLAC nativo sin pérdida: ⭐ Hi-Res 24-bit / 💿 Lossless 16-bit (CD Quality).
* Fuentes: Internet Archive (etree / CC) y carpeta local de FLAC propio.
* Nunca convierte Opus/AAC/MP3 a FLAC; sin fuente real no crea archivo falso.
* Auditoría acústica estricta con ffmpeg (0 errores requeridos).
* Carátula oficial HD 1000x1000 cover.jpg y tags Vorbis limpios.
* Cero procesos en segundo plano.
"""

import os
import sys
import re
import json
import time
import urllib.request
import urllib.parse
from core import config
from core.engine import (
    fetch_deezer_metadata,
    download_cover,
    download_single_track,
    sanitize_filename
)
from core.auditor import inspect_audio

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT_DIR = str(config.get_library_root())
KNOWN_ARTISTS_FILE = str(config.get_known_artists_file())
COVER_NAMES = {"cover.jpg", "cover.jpeg", "cover.png", "folder.jpg", "folder.jpeg", "folder.png"}

def detect_genre_for_artist(artist_name):
    r"""
    Detects master genre folder for an artist in the configured library root.
    """
    if os.path.exists(KNOWN_ARTISTS_FILE):
        try:
            with open(KNOWN_ARTISTS_FILE, "r", encoding="utf-8") as f:
                known = json.load(f)
                for k, v in known.items():
                    if k.lower() == artist_name.lower():
                        return v.get("genre", "Doom & Stoner Metal")
        except Exception:
            pass

    try:
        entries = sorted(os.listdir(ROOT_DIR))
    except OSError:
        entries = []
    for item in entries:
        genre_path = os.path.join(ROOT_DIR, item)
        if os.path.isdir(genre_path) and not item.startswith("_") and not item.startswith("."):
            if os.path.exists(os.path.join(genre_path, artist_name)):
                return item

    return "Doom & Stoner Metal"


def resolve_artist_id(query):
    """
    Resolves artist name and Deezer artist ID from:
    1. Spotify artist URL
    2. Deezer artist URL / ID
    3. Plain artist name (with known_artists anchoring)
    """
    query = query.strip()

    # Deezer artist URL
    m = re.search(r'deezer\.com/(?:[a-zA-Z-]+/)?artist/(\d+)', query)
    if m:
        art_id = m.group(1)
        url = f"https://api.deezer.com/artist/{art_id}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as r:
                d = json.loads(r.read().decode())
                return d.get("name", query), art_id
        except Exception:
            pass

    # Spotify artist URL
    if "spotify.com" in query and "artist" in query:
        try:
            req = urllib.request.Request(query, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
            with urllib.request.urlopen(req, timeout=8) as r:
                html = r.read().decode("utf-8", errors="ignore")
                m_title = re.search(r'<meta property="og:title" content="([^"]+)"', html)
                if m_title:
                    artist_name = m_title.group(1).replace("&amp;", "&").strip()
                    return resolve_artist_id(artist_name)
        except Exception as e:
            print(f"[!] Error leyendo enlace Spotify: {e}")

    # Check known_artists.json
    if os.path.exists(KNOWN_ARTISTS_FILE):
        try:
            with open(KNOWN_ARTISTS_FILE, "r", encoding="utf-8") as f:
                known = json.load(f)
                for k, v in known.items():
                    if k.lower() == query.lower():
                        return k, str(v.get("deezer_id"))
        except Exception:
            pass

    # Search on Deezer API
    try:
        q = urllib.parse.quote(query)
        url = f"https://api.deezer.com/search/artist?q={q}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            items = json.loads(r.read().decode()).get("data", [])
            if items:
                # Prioritize exact name match
                for cand in items:
                    if cand.get("name", "").strip().lower() == query.lower():
                        return cand["name"], str(cand["id"])
                # Fallback to top result
                return items[0]["name"], str(items[0]["id"])
    except Exception as e:
        print(f"[!] Error buscando artista en Deezer: {e}")

    return query, None


def _album_title_key(title):
    """Clave de comparación que conserva (Part 1), (Vol. 2), etc."""
    return re.sub(r'[^a-z0-9]', '', str(title).lower())


def get_artist_albums(artist_id):
    """
    Fetches official studio albums and EPs from Deezer.
    Los sencillos y recopilaciones no se mezclan con los álbumes de estudio.
    """
    url = f"https://api.deezer.com/artist/{artist_id}/albums?limit=100"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode()).get("data", [])
            valid_albums = []
            seen_titles = set()
            for a in data:
                record_type = str(a.get("record_type", "album")).lower()
                if record_type not in ("album", "ep"):
                    continue
                title = a.get("title", "").strip()
                # Deduplicar solo títulos realmente iguales; nunca borrar
                # "Part 1" / "Part 2" ni otras variantes con paréntesis.
                clean_title = _album_title_key(title)
                if clean_title and clean_title not in seen_titles:
                    seen_titles.add(clean_title)
                    valid_albums.append(a)

            valid_albums.sort(key=lambda x: x.get("release_date", "9999"))
            return valid_albums
    except Exception as e:
        print(f"[!] Error obteniendo álbumes: {e}")
        return []


def find_existing_album_folder(artist_dir, album_title):
    """
    Busca la carpeta local del álbum ignorando únicamente el prefijo [YYYY],
    para no confundir reediciones ni secuelas "Part 1"/"Part 2".
    """
    if not os.path.exists(artist_dir):
        return None
    target_key = _album_title_key(album_title)
    if not target_key:
        return None

    for item in sorted(os.listdir(artist_dir)):
        folder_path = os.path.join(artist_dir, item)
        if os.path.isdir(folder_path):
            folder_base = re.sub(r'^\[\d{4}\]\s*', '', item)
            if _album_title_key(folder_base) == target_key:
                return folder_path
    return None


def is_album_complete(album_dir, expected_tracks_count=None):
    """
    Comprueba carpeta local, carátula, secuencia sin huecos, tamaños y
    decodificación ffmpeg de una pista de muestra.
    """
    if not os.path.exists(album_dir):
        return False, 0

    try:
        entries = os.listdir(album_dir)
    except OSError:
        return False, 0
    flacs = sorted(f for f in entries if f.lower().endswith(".flac"))
    if not flacs:
        return False, 0

    if expected_tracks_count and len(flacs) < expected_tracks_count:
        return False, len(flacs)

    if not any(f.lower() in COVER_NAMES for f in entries):
        return False, len(flacs)

    track_nums = []
    for f in flacs:
        m = re.match(r"^(\d+)", f)
        if m:
            track_nums.append(int(m.group(1)))
        try:
            if os.path.getsize(os.path.join(album_dir, f)) < 100000:
                return False, len(flacs)
        except OSError:
            return False, len(flacs)
    if track_nums and len(track_nums) == len(flacs):
        full = set(range(1, max(track_nums) + 1))
        if full - set(track_nums):
            return False, len(flacs)

    valid, _, _, _ = inspect_audio(os.path.join(album_dir, flacs[0]))
    return valid, len(flacs)


def download_full_discography(artist_query):
    print("=" * 80)
    print("   SPOTIFLAC HI-RES ENGINE - DESCARGADOR DE DISCOGRAFÍAS COMPLETAS")
    print("   Solo FLAC nativo: ⭐ Hi-Res 24-bit | 💿 Lossless 16-bit (CD Quality)")
    print("   Auditoría Acústica ffmpeg (0 Errores) + Carátulas 1000x1000 HD")
    print("=" * 80)

    artist_name, artist_id = resolve_artist_id(artist_query)
    if not artist_id:
        print(f"\n[X] No se pudo encontrar ID oficial para '{artist_query}'. Verifica el nombre o enlace.")
        return

    genre = detect_genre_for_artist(artist_name)
    clean_art = sanitize_filename(artist_name)
    artist_dir = os.path.join(ROOT_DIR, genre, clean_art)

    print(f"\n[*] Artista Oficial: {artist_name} (Deezer ID: {artist_id})")
    print(f"[*] Género asignado en biblioteca: {genre}")
    print(f"[*] Directorio: {artist_dir}")
    print(f"[*] Consultando discografía completa oficial...")

    albums = get_artist_albums(artist_id)
    if not albums:
        print(f"[!] No se encontraron lanzamientos para {artist_name}.")
        return

    print(f"\nSe encontraron {len(albums)} lanzamientos oficiales:")
    print("-" * 80)
    queue = []
    for idx, a in enumerate(albums, 1):
        year = a.get("release_date", "????")[:4]
        title = a.get("title", "Desconocido")
        rec_type = a.get("record_type", "album").upper()

        existing_folder = find_existing_album_folder(artist_dir, title)
        if existing_folder:
            target_dir = existing_folder
            m_year = re.match(r'^\[(\d{4})\]', os.path.basename(existing_folder))
            if m_year:
                year = m_year.group(1)
        else:
            clean_alb = sanitize_filename(title)
            target_dir = os.path.join(artist_dir, f"[{year}] {clean_alb}")

        complete, track_count = is_album_complete(target_dir)
        if complete:
            status = f"✅ Ya en biblioteca ({track_count} pistas)"
        else:
            status = f"⏳ Pendiente para descargar"
            queue.append((a, target_dir, year, title))

        print(f"  {idx:02d}. [{year}] {title} ({rec_type}) -> {status}")

    print("-" * 80)
    print(f"Total en cola para descargar: {len(queue)} álbum(es)\n")

    if not queue:
        print("🎉 ¡Toda la discografía ya está completa y auditada en tu biblioteca!")
        return

    # Process download queue
    total_downloaded_tracks = 0
    total_downloaded_albums = 0
    total_partial_albums = 0
    total_empty_albums = 0

    for item_idx, (alb, target_dir, year, album_title) in enumerate(queue, 1):
        alb_id = alb.get("id")
        print(f"\n" + "=" * 80)
        print(f"[{item_idx}/{len(queue)}] Procesando: {artist_name} - [{year}] {album_title}")
        print("=" * 80)

        # Fetch album details & tracklist
        raw_album = fetch_deezer_metadata(alb_id, is_album_id=True)
        if not raw_album:
            print(f"[!] Error obteniendo detalles del álbum ID {alb_id}. Saltando...")
            continue

        os.makedirs(target_dir, exist_ok=True)

        # Download HD cover
        cover_url = raw_album.get("cover_xl") or raw_album.get("cover_big")
        if cover_url:
            cover_path = os.path.join(target_dir, "cover.jpg")
            if not os.path.exists(cover_path):
                print("  [*] Descargando carátula oficial HD (1000x1000)...")
                download_cover(cover_url, cover_path)

        tracks = raw_album.get("tracks", {}).get("data", [])
        total_tracks = len(tracks)
        print(f"  [*] Total pistas: {total_tracks}")

        album_success = 0
        for t_idx, t in enumerate(tracks, 1):
            pos = t.get("track_position", t_idx)
            t_title = t.get("title", f"Pista {t_idx}")
            t_artist = t.get("artist", {}).get("name")
            print(f"  -> [{pos:02d}/{total_tracks:02d}] {t_title}...", end="", flush=True)

            success, label = download_single_track(
                artist_name, album_title, t_title, pos, total_tracks, year, genre, target_dir, track_artist=t_artist
            )

            if success:
                album_success += 1
                total_downloaded_tracks += 1
                print(f" [{label}] ✅")
            else:
                print(f" [FALLO] ❌")

        if total_tracks > 0 and album_success == total_tracks:
            total_downloaded_albums += 1
            print(f"  ✅ Álbum completado: {album_success}/{total_tracks} pistas guardadas en {target_dir}")
        elif album_success > 0:
            total_partial_albums += 1
            print(f"  ⚠️ Álbum parcial: {album_success}/{total_tracks} pistas en FLAC sin pérdida en {target_dir}")
        else:
            total_empty_albums += 1
            print("  ❌ Sin fuente FLAC sin pérdida real para este álbum. No se guardó ni convirtió audio con pérdida.")

    print("\n" + "=" * 80)
    print("   RESUMEN DE LA DISCOGRAFÍA")
    print(f"   Álbumes completos (todas las pistas en FLAC sin pérdida): {total_downloaded_albums}/{len(queue)}")
    if total_partial_albums > 0:
        print(f"   Álbumes parciales (faltan pistas sin fuente lossless): {total_partial_albums}")
    if total_empty_albums > 0:
        print(f"   Álbumes sin ninguna fuente FLAC sin pérdida: {total_empty_albums}")
    print(f"   Total de pistas añadidas: {total_downloaded_tracks}")
    print("   Auditoría Acústica ffmpeg: 0 errores en los archivos guardados")
    print("   No se convirtió ni guardó audio con pérdida.")
    print("=" * 80 + "\n")


def main():
    if len(sys.argv) > 1:
        query = " ".join(sys.argv[1:])
    else:
        query = input("\nIntroduce nombre del Artista o URL de Spotify/Deezer: ").strip()

    if not query:
        print("[!] No se introdujo artista. Saliendo...")
        return

    download_full_discography(query)


if __name__ == "__main__":
    main()
