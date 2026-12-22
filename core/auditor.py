import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

from mutagen.flac import FLAC

from core import config

LOSSY_CODECS = ("opus", "aac", "mp4a", "vorbis", "mp3")
NATIVE_CODECS = ("flac", "alac", "wav")
AUDIO_EXTENSIONS = {'.flac', '.mp3', '.m4a', '.ogg', '.wav', '.opus'}
COVER_NAMES = {"cover.jpg", "cover.jpeg", "cover.png", "folder.jpg", "folder.jpeg", "folder.png"}
IGNORED_FOLDERS = {
    "_staging", "_quarantine", "_backups", "_catalogos",
    "$recycle.bin", "system volume information", "_foobar_backup_final_rc3",
    "_foobar_backup_pre_rc3", "_entrada_descargas", "_cuarentena_incompletas",
    "__pycache__",
}


def inspect_audio(filepath, is_native_lossless=None, stream_codec=None, stream_abr=None):
    """
    Decodes the full audio stream via ffmpeg to ensure 0 decoding errors.
    Probes real acoustic bit depth, sample rate, and audio source fidelity.
    Returns (is_valid: bool, quality_label: str, bits: int, sample_rate: int)
    """
    if not os.path.exists(filepath) or os.path.getsize(filepath) < 10000:
        return False, "CORRUPTED_OR_EMPTY", 0, 0

    chk = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", filepath, "-f", "null", "-"],
        capture_output=True,
        text=True
    )
    if chk.returncode != 0 or chk.stderr.strip():
        return False, f"DECODE_ERROR: {chk.stderr.strip()[:100]}", 0, 0

    probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=sample_rate,bits_per_raw_sample,bits_per_sample",
            "-of", "json", filepath
        ],
        capture_output=True,
        text=True
    )
    sample_rate = 44100
    bits = 16
    try:
        data = json.loads(probe.stdout or "{}")
        streams = data.get("streams") or []
        if streams:
            stream = streams[0]
            sr_raw = stream.get("sample_rate")
            if str(sr_raw).isdigit():
                sample_rate = int(sr_raw)
            bits_raw = stream.get("bits_per_raw_sample")
            if str(bits_raw).isdigit() and int(bits_raw) > 0:
                bits = int(bits_raw)
            else:
                bits_alt = stream.get("bits_per_sample")
                if str(bits_alt).isdigit() and int(bits_alt) > 0:
                    bits = int(bits_alt)
    except Exception:
        pass

    # Leer metadatos de Vorbis para identificar fidelidad y codec de origen
    saved_codec = None
    saved_fidelity = None
    try:
        f = FLAC(filepath)
        tags = f.tags or {}
        saved_codec = tags.get("source_codec", [None])[0] or tags.get("SOURCE_CODEC", [None])[0]
        saved_fidelity = tags.get("audio_fidelity", [None])[0] or tags.get("AUDIO_FIDELITY", [None])[0]
    except Exception:
        pass

    codec_effective = stream_codec or saved_codec
    codec_low = str(codec_effective or "").lower()

    if is_native_lossless is None:
        if codec_low in NATIVE_CODECS:
            is_native_lossless = True
        elif codec_low in LOSSY_CODECS:
            is_native_lossless = False
        elif saved_fidelity and any(k in str(saved_fidelity).lower() for k in ("opus", "aac", "streaming", "hq")):
            is_native_lossless = False
        else:
            # FLAC sin etiqueta de origen: se considera lossless nativo.
            is_native_lossless = True

    if is_native_lossless:
        if bits > 16 or sample_rate > 48000:
            label = f"⭐ Hi-Res Master {bits}-bit / {sample_rate/1000:.1f} kHz (Lossless Nativo)"
        else:
            label = f"💿 Lossless CD {bits}-bit / {sample_rate/1000:.1f} kHz (Lossless Nativo)"
    elif "opus" in codec_low:
        abr_str = f"{round(float(stream_abr))}k" if stream_abr and str(stream_abr) != "None" else "160k"
        label = f"🎧 Opus {abr_str} @ {sample_rate/1000:.1f} kHz (Audio Oficial → FLAC 16-bit)"
    elif "aac" in codec_low or "mp4a" in codec_low:
        abr_str = f"{round(float(stream_abr))}k" if stream_abr and str(stream_abr) != "None" else "128k"
        label = f"🎧 AAC {abr_str} @ {sample_rate/1000:.1f} kHz (Audio Oficial → FLAC 16-bit)"
    elif saved_fidelity:
        label = saved_fidelity
    elif bits > 16:
        label = f"🎧 Streaming HQ Transcoded ({bits}-bit / {sample_rate/1000:.1f} kHz)"
    else:
        label = f"💿 Lossless {bits}-bit / {sample_rate/1000:.1f} kHz"

    return True, label, bits, sample_rate


def apply_vorbis_tags(filepath, artist, album, title, track_pos, track_total, year, genre, source_codec=None, audio_fidelity=None):
    """
    Injects standardized Vorbis Comments using mutagen.flac.
    """
    try:
        f = FLAC(filepath)
        f["artist"] = [str(artist)]
        f["albumartist"] = [str(artist)]
        f["album"] = [str(album)]
        f["title"] = [str(title)]
        f["tracknumber"] = [str(track_pos)]
        if track_total:
            f["tracktotal"] = [str(track_total)]
        if year:
            f["date"] = [str(year)]
        if genre:
            f["genre"] = [str(genre)]
        if source_codec:
            f["SOURCE_CODEC"] = [str(source_codec).upper()]
        if audio_fidelity:
            f["AUDIO_FIDELITY"] = [str(audio_fidelity)]
        f.save()
        del f
        import gc
        gc.collect()
        return True
    except Exception as e:
        print(f"[!] Warning applying tags to {filepath}: {e}")
        return False


def _has_cover(files):
    return any(str(name).lower() in COVER_NAMES for name in files)


def audit_library_integrity(root_dir=None, check_audio_samples=False, progress_callback=None):
    """
    Escaneo y auditoría exhaustiva de toda la biblioteca en disco:
    - Un álbum solo se cuenta como completo si tiene audio sano, sin huecos,
      con carátula (cover.jpg/folder.jpg) y sin pistas truncadas.
    - Detecta álbumes sin audio (solo portada, carpeta vacía o solo metadatos).
    - Detecta huecos en secuencias de pistas y archivos truncados.
    - Opcionalmente realiza pruebas acústicas por muestreo con ffmpeg (0 errores).
    """
    root = str(root_dir or config.get_library_root())

    complete_albums = 0
    incomplete_albums = []
    partial_albums = []
    corrupted_tracks = []
    total_artists = 0
    genres_found = set()

    for genre in sorted(os.listdir(root)):
        genre_path = os.path.join(root, genre)
        if (not os.path.isdir(genre_path) or genre.lower() in IGNORED_FOLDERS
                or genre.startswith(('.', '_'))):
            continue

        genres_found.add(genre)

        try:
            artists_list = sorted(os.listdir(genre_path))
        except Exception:
            continue

        for artist in artists_list:
            artist_path = os.path.join(genre_path, artist)
            if not os.path.isdir(artist_path) or artist.startswith('.'):
                continue

            total_artists += 1
            seen_album_roots = set()

            for current_root, _, files in os.walk(artist_path):
                folder_name = os.path.basename(current_root)
                m = re.match(r"^\[(\d{4})\]\s*(.*)", folder_name)
                if not m or current_root in seen_album_roots:
                    continue
                seen_album_roots.add(current_root)

                year_found = m.group(1)
                alb_title = m.group(2).strip()

                audio_files = []
                flac_files = []
                all_files = []
                temp_files = []
                small_files = []
                for sub_r, _, sub_f in os.walk(current_root):
                    for f in sub_f:
                        fp = os.path.join(sub_r, f)
                        all_files.append(f)
                        ext = os.path.splitext(f.lower())[1]
                        if ext in AUDIO_EXTENSIONS:
                            audio_files.append(fp)
                            if ext == '.flac':
                                flac_files.append(fp)
                        elif ext in {'.part', '.ytdl', '.tmp'} or f.lower().endswith('.temp'):
                            temp_files.append(f)
                            corrupted_tracks.append({
                                "path": fp,
                                "error": f"ARCHIVO_TEMPORAL_INTERRUMPIDO ({f})"
                            })

                if not audio_files:
                    if not all_files:
                        reason = "CARPETA_VACIA"
                    elif any('cover' in f.lower() or 'folder' in f.lower() for f in all_files):
                        reason = "SOLO_PORTADA"
                    else:
                        reason = "SIN_AUDIO_SOLO_METADATOS"
                    incomplete_albums.append({
                        "genre": genre,
                        "artist": artist,
                        "year": year_found,
                        "title": alb_title,
                        "path": current_root,
                        "reason": reason,
                        "files": all_files[:5]
                    })
                    continue

                track_nums = []
                for af in audio_files:
                    fn = os.path.basename(af)
                    tm = re.match(r"^(\d+)", fn)
                    if tm:
                        track_nums.append(int(tm.group(1)))

                gaps = []
                if track_nums:
                    full_range = set(range(1, max(track_nums) + 1))
                    gaps = sorted(list(full_range - set(track_nums)))
                    if gaps:
                        partial_albums.append({
                            "genre": genre,
                            "artist": artist,
                            "year": year_found,
                            "title": alb_title,
                            "path": current_root,
                            "present_tracks": len(track_nums),
                            "missing_tracks": gaps
                        })

                for af in audio_files:
                    try:
                        if os.path.getsize(af) < 100000:
                            small_files.append(os.path.basename(af))
                            corrupted_tracks.append({
                                "path": af,
                                "error": f"PISTA_TRUNCADA ({os.path.getsize(af)} bytes)"
                            })
                    except Exception:
                        pass

                sample_invalid = None
                if check_audio_samples and flac_files:
                    sample_flac = flac_files[0]
                    valid, label, _, _ = inspect_audio(sample_flac)
                    if not valid:
                        sample_invalid = label
                        corrupted_tracks.append({
                            "path": sample_flac,
                            "error": label
                        })

                has_cover = _has_cover(all_files)
                reasons = []
                if gaps:
                    reasons.append(f"FALTAN_PISTAS_{gaps}")
                if temp_files:
                    reasons.append("ARCHIVOS_TEMPORALES")
                if small_files:
                    reasons.append("PISTAS_TRUNCADAS")
                if not has_cover:
                    reasons.append("SIN_PORTADA")
                if sample_invalid:
                    reasons.append("MUESTRA_INVALIDA")

                if reasons:
                    incomplete_albums.append({
                        "genre": genre,
                        "artist": artist,
                        "year": year_found,
                        "title": alb_title,
                        "path": current_root,
                        "reason": " + ".join(reasons),
                        "files": audio_files[:5],
                        "missing_tracks": gaps
                    })
                else:
                    complete_albums += 1

    result = {
        "timestamp": datetime.now().isoformat(),
        "total_genres": len(genres_found),
        "total_artists": total_artists,
        "total_albums": complete_albums + len(incomplete_albums),
        "complete_albums_count": complete_albums,
        "incomplete_albums": incomplete_albums,
        "partial_albums": partial_albums,
        "corrupted_tracks": corrupted_tracks
    }

    return result


def save_audit_report(audit_result, report_path=None):
    """
    Escribe un informe legible con todos los álbumes que requieren descarga o reparación.
    """
    if report_path is None:
        report_path = str(config.get_report_file())

    inc = audit_result.get("incomplete_albums", [])
    part = audit_result.get("partial_albums", [])

    lines = []
    lines.append("=" * 80)
    lines.append("   SPOTIFLAC HI-RES ENGINE - INFORME DE AUDITORÍA DE BIBLIOTECA")
    lines.append(f"   Fecha de análisis: {audit_result.get('timestamp')}")
    lines.append(f"   Artistas indexados: {audit_result.get('total_artists')}")
    lines.append(f"   Álbumes completos con audio y portada: {audit_result.get('complete_albums_count')}")
    lines.append(f"   Álbumes incompletos: {len(inc)}")
    lines.append(f"   Álbumes con pistas faltantes en secuencia: {len(part)}")
    lines.append("=" * 80)
    lines.append("")
    lines.append("INSTRUCCIONES DE REPARACIÓN:")
    lines.append("Para descargar automáticamente las canciones faltantes o portadas:")
    lines.append("  1. Ejecuta en terminal: python3 actualizar_biblioteca.py --reparar-incompletos")
    lines.append("  2. En Windows también: REPARAR_INCOMPLETOS.bat")
    lines.append("  3. O desde la aplicación visual: pestaña 'Auditoría' -> botón de reparar")
    lines.append("")

    if inc:
        lines.append("-" * 80)
        lines.append(f"1. ÁLBUMES INCOMPLETOS ({len(inc)} detectados):")
        lines.append("-" * 80)
        for i, a in enumerate(inc, 1):
            lines.append(f"[{i:04d}] [{a.get('genre', 'General')}] {a.get('artist', 'Artista')} - [{a.get('year', '????')}] {a.get('title', 'Álbum')}")
            lines.append(f"       Motivo: {a.get('reason', 'INCOMPLETO')} | Archivos presentes: {a.get('files', [])}")
            lines.append(f"       Ruta: {a.get('path', '')}")
            lines.append("")

    if part:
        lines.append("-" * 80)
        lines.append(f"2. ÁLBUMES CON SECUENCIA INCOMPLETA ({len(part)} detectados):")
        lines.append("-" * 80)
        for i, p in enumerate(part, 1):
            lines.append(f"[{i:03d}] [{p['genre']}] {p['artist']} - [{p['year']}] {p['title']}")
            lines.append(f"       Pistas presentes: {p['present_tracks']} | Pistas faltantes: {p['missing_tracks']}")
            lines.append(f"       Ruta: {p['path']}")
            lines.append("")

    try:
        with open(report_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return True
    except Exception as e:
        print(f"[!] Error guardando reporte de auditoría: {e}")
        return False


def _flac_is_hires(filepath):
    """Lee la cabecera STREAMINFO de un FLAC sin cargar todo el archivo."""
    try:
        with open(filepath, "rb") as fh:
            head = fh.read(42)
        if len(head) < 42 or head[:4] != b"fLaC":
            return False
        block_type = head[4] & 0x7F
        block_len = int.from_bytes(head[5:8], "big")
        if block_type != 0 or block_len < 34:
            return False
        val = int.from_bytes(head[18:26], "big")
        sample_rate = (val >> 44) & 0xFFFFF
        bits = ((val >> 36) & 0x1F) + 1
        return bits > 16 or sample_rate > 48000
    except Exception:
        return False


def compute_library_stats(root_dir=None):
    """
    Estadísticas reales de la biblioteca: artistas, álbumes, pistas y % Hi-Res.
    No usa ffmpeg: lee solo cabeceras FLAC y nombres de archivo.
    """
    root = Path(root_dir or config.get_library_root())
    genres = 0
    artists = 0
    albums = 0
    albums_with_cover = 0
    tracks = 0
    flac_tracks = 0
    hires_tracks = 0

    try:
        genre_entries = sorted(root.iterdir())
    except Exception:
        genre_entries = []

    for genre_path in genre_entries:
        if (not genre_path.is_dir() or genre_path.name.lower() in IGNORED_FOLDERS
                or genre_path.name.startswith(('.', '_'))):
            continue
        genres += 1
        try:
            artist_entries = sorted(genre_path.iterdir())
        except Exception:
            continue
        for artist_path in artist_entries:
            if not artist_path.is_dir() or artist_path.name.startswith('.'):
                continue
            artists += 1
            album_dirs = []
            for current, _, _ in os.walk(artist_path):
                base = os.path.basename(current)
                if re.match(r"^\[(\d{4})\]\s*(.*)", base):
                    album_dirs.append(current)

            for album_dir in album_dirs:
                albums += 1
                cover_found = False
                for sub_r, _, files in os.walk(album_dir):
                    if any(f.lower() in COVER_NAMES for f in files):
                        cover_found = True
                    for f in files:
                        ext = os.path.splitext(f.lower())[1]
                        if ext not in AUDIO_EXTENSIONS:
                            continue
                        tracks += 1
                        if ext == '.flac':
                            flac_tracks += 1
                            if _flac_is_hires(os.path.join(sub_r, f)):
                                hires_tracks += 1
                if cover_found:
                    albums_with_cover += 1

    hires_pct = (hires_tracks / flac_tracks * 100.0) if flac_tracks else 0.0
    covers_pct = (albums_with_cover / albums * 100.0) if albums else 0.0
    return {
        "genres": genres,
        "artists": artists,
        "albums": albums,
        "tracks": tracks,
        "flac_tracks": flac_tracks,
        "hires_tracks": hires_tracks,
        "hires_pct": f"{hires_pct:.1f}",
        "covers_pct": f"{covers_pct:.1f}",
    }
