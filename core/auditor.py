import array
import json
import math
import os
import sys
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


# Marcadores de origen con pérdida en etiquetas Vorbis de un FLAC.
TAG_FIDELITY_MARKERS = (
    "opus", "aac", "mp4a", "vorbis", "mp3",
    "streaming hq", "audio oficial", "→ flac", "-> flac",
    "transcod", "youtube",
)


def _probe_audio_basic(filepath):
    """Devuelve (codec, sample_rate, bits, duration) con ffprobe."""
    try:
        probe = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "a:0",
                "-show_entries",
                "stream=codec_name,sample_rate,bits_per_raw_sample,bits_per_sample:format=duration",
                "-of", "json", str(filepath),
            ],
            capture_output=True, text=True, timeout=30,
        )
        data = json.loads(probe.stdout or "{}")
        streams = data.get("streams") or []
        if not streams:
            return "", 0, 0, 0.0
        stream = streams[0]
        codec = str(stream.get("codec_name") or "").strip().lower()
        sr_raw = stream.get("sample_rate")
        sample_rate = int(sr_raw) if str(sr_raw).isdigit() else 0
        bits = 0
        for key in ("bits_per_raw_sample", "bits_per_sample"):
            raw = stream.get(key)
            if str(raw).isdigit() and int(raw) > 0:
                bits = int(raw)
                break
        dur_raw = (data.get("format") or {}).get("duration")
        try:
            duration = float(dur_raw) if dur_raw not in (None, "N/A", "") else 0.0
        except (TypeError, ValueError):
            duration = 0.0
        return codec, sample_rate, bits, duration
    except Exception:
        return "", 0, 0, 0.0


def _read_lossy_tags(filepath):
    """
    Devuelve (source_codec, fidelity, marcador) si las etiquetas delatan
    origen con pérdida. marcador es None si las etiquetas están limpias.
    """
    source_codec = ""
    fidelity = ""
    try:
        f = FLAC(str(filepath))
        tags = f.tags or {}
    except Exception:
        return source_codec, fidelity, None

    for key, value in tags.items():
        low_key = str(key).lower()
        text = " ".join(str(v) for v in (value if isinstance(value, (list, tuple)) else [value]))
        if low_key == "source_codec":
            source_codec = text.strip()
        elif low_key == "audio_fidelity":
            fidelity = text.strip()

    codec_low = source_codec.lower()
    for token in LOSSY_CODECS:
        if token in codec_low:
            return source_codec, fidelity, f"TAG_ORIGEN_{token.upper()}"
    fid_low = fidelity.lower()
    for marker in TAG_FIDELITY_MARKERS:
        if marker in fid_low:
            return source_codec, fidelity, f"TAG_FIDELIDAD_STREAMING"
    return source_codec, fidelity, None


def _has_zero_low_bits_24(filepath):
    """
    Detecta un FLAC de 24 bits cuyo byte bajo es siempre cero (relleno de
    16 bits a 24 bits sin información real). Devuelve True si es relleno.
    """
    try:
        pcm = subprocess.run(
            [
                "ffmpeg", "-v", "error", "-i", str(filepath), "-t", "2",
                "-ac", "1", "-f", "s32le", "-",
            ],
            capture_output=True, timeout=30,
        ).stdout
        if len(pcm) < 4096:
            return False
        # Muestras 24-bit alineadas a la izquierda en s32: el byte de bits
        # reales menos significativos es ((x >> 8) & 0xff).
        count = len(pcm) // 4
        low_nonzero = 0
        checked = 0
        for i in range(0, min(count, 96000)):
            sample = int.from_bytes(pcm[i * 4:i * 4 + 4], "little", signed=True)
            if sample == 0:
                continue
            checked += 1
            if ((sample >> 8) & 0xff) != 0:
                low_nonzero += 1
                # Si ya hay muestras con bits bajos reales, no es relleno.
                if low_nonzero > max(5, checked * 0.001):
                    return False
        if checked < 100:
            return False
        return low_nonzero == 0
    except Exception:
        return False


def _segment_window(duration):
    start = 0.0
    seg_seconds = 20.0
    if duration and duration > 90:
        start = min(max(duration * 0.3, 0.0), duration - 20.0)
    elif duration and duration > 30:
        start = 5.0
    return start, seg_seconds


def _decode_mono_segment(filepath, sample_rate, duration):
    """Decodifica un segmento mono float32 con ffmpeg; devuelve bytes o None."""
    start, seg_seconds = _segment_window(duration)
    cmd = ["ffmpeg", "-v", "error"]
    if start > 0:
        cmd += ["-ss", f"{start:.2f}"]
    cmd += [
        "-i", str(filepath), "-t", f"{seg_seconds:.2f}",
        "-ac", "1", "-ar", str(sample_rate), "-f", "f32le", "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=60)
        if proc.returncode != 0 or len(proc.stdout) < max(4096 * 4, sample_rate * 4):
            return None
        return proc.stdout
    except Exception:
        return None


def _spectral_profile_numpy(raw, sample_rate):
    import numpy as np

    samples = np.frombuffer(raw, dtype="<f4").astype(np.float32)
    if samples.size < 4096:
        return None
    rms = float(np.sqrt(np.mean(np.square(samples)) + 1e-20))
    if rms < 1e-5:
        return {"rms": rms, "silent": True}
    n = 4096 if sample_rate <= 48000 else 8192
    if samples.size < n:
        return None
    win = np.hanning(n).astype(np.float32)
    psd = np.zeros(n // 2 + 1, dtype=np.float64)
    frames = 0
    step = n // 2
    for pos in range(0, samples.size - n + 1, step):
        seg = samples[pos:pos + n]
        if float(np.sqrt(np.mean(np.square(seg)) + 1e-20)) < 1e-5:
            continue
        psd += np.abs(np.fft.rfft(seg * win)) ** 2
        frames += 1
    if frames == 0:
        return {"rms": rms, "silent": True}
    psd /= frames
    freqs = np.fft.rfftfreq(n, 1.0 / sample_rate)
    return {"rms": rms, "silent": False, "freqs": freqs, "psd": psd}


def _fft_in_place(re, im):
    """FFT radix-2 iterativa en Python puro (fallback sin numpy)."""
    n = len(re)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j ^= bit
        if i < j:
            re[i], re[j] = re[j], re[i]
            im[i], im[j] = im[j], im[i]
    length = 2
    while length <= n:
        angle = -2.0 * math.pi / length
        wlen_re = math.cos(angle)
        wlen_im = math.sin(angle)
        half = length >> 1
        for base in range(0, n, length):
            wr, wi = 1.0, 0.0
            for jj in range(base, base + half):
                k = jj + half
                ur, ui = re[jj], im[jj]
                vr = re[k] * wr - im[k] * wi
                vi = re[k] * wi + im[k] * wr
                re[jj], im[jj] = ur + vr, ui + vi
                re[k], im[k] = ur - vr, ui - vi
                wr, wi = wr * wlen_re - wi * wlen_im, wr * wlen_im + wi * wlen_re
        length <<= 1


def _spectral_profile_python(raw, sample_rate):
    """Perfil espectral con FFT en Python puro (sin numpy)."""
    count = len(raw) // 4
    if count < 4096:
        return None
    samples = array.array("f")
    samples.frombytes(raw[: count * 4])
    if sys.byteorder != "little":
        samples.byteswap()
    # RMS aproximado sobre la muestra completa
    step_rms = max(1, count // 200000)
    acc = 0.0
    used = 0
    for i in range(0, count, step_rms):
        v = samples[i]
        acc += v * v
        used += 1
    rms = math.sqrt(acc / max(used, 1) + 1e-20)
    if rms < 1e-5:
        return {"rms": rms, "silent": True}

    n = 4096
    if count < n:
        return None
    win = [0.5 - 0.5 * math.cos(2.0 * math.pi * i / (n - 1)) for i in range(n)]
    max_frames = 16
    max_start = count - n
    frames_pos = [0] if max_start <= 0 else [
        int(round(max_start * idx / max(max_frames - 1, 1))) for idx in range(max_frames)
    ]
    psd = [0.0] * (n // 2 + 1)
    frames_ok = 0
    for pos in frames_pos:
        seg = samples[pos:pos + n]
        if not seg:
            continue
        re = [float(seg[i]) * win[i] for i in range(n)]
        # omitir silencios
        frame_rms = math.sqrt(sum(v * v for v in re) / n + 1e-20)
        if frame_rms < 1e-5:
            continue
        im = [0.0] * n
        _fft_in_place(re, im)
        for k in range(n // 2 + 1):
            psd[k] += re[k] * re[k] + im[k] * im[k]
        frames_ok += 1
    if frames_ok == 0:
        return {"rms": rms, "silent": True}
    psd = [v / frames_ok for v in psd]
    freqs = [k * sample_rate / n for k in range(n // 2 + 1)]
    return {"rms": rms, "silent": False, "freqs": freqs, "psd": psd}


def _spectral_profile(filepath, sample_rate, duration):
    """
    Decodifica un segmento con ffmpeg y calcula la densidad espectral media.
    Usa numpy si está instalado; si no, FFT en Python puro (sin dependencias).
    """
    raw = _decode_mono_segment(filepath, sample_rate, duration)
    if raw is None:
        return None
    try:
        import numpy  # noqa: F401
        return _spectral_profile_numpy(raw, sample_rate)
    except Exception:
        return _spectral_profile_python(raw, sample_rate)


def _band_density(profile, lo, hi):
    freqs = profile["freqs"]
    psd = profile["psd"]
    if hi <= lo:
        return 0.0
    total = 0.0
    found = False
    for f, p in zip(freqs, psd):
        if lo <= f < hi:
            total += float(p)
            found = True
    if not found:
        return 0.0
    return total / max(hi - lo, 1.0)


def _estimate_cutoff_khz(profile, nyquist):
    """Frecuencia aproximada donde la energía espectral cae a un acantilado."""
    freqs = profile["freqs"]
    psd = profile["psd"]
    mid_vals = [
        float(p) for f, p in zip(freqs, psd)
        if 14000 <= f < min(18000, nyquist)
    ]
    if not mid_vals:
        return 0.0
    mid_vals.sort()
    mid_level = mid_vals[len(mid_vals) // 2]
    if mid_level <= 0:
        return 0.0
    threshold = mid_level * 0.02
    band = 500.0
    highest = 0.0
    f = 8000.0
    while f + band < nyquist * 0.99:
        vals = [
            float(p) for ff, p in zip(freqs, psd)
            if f <= ff < f + band
        ]
        if vals and (sum(vals) / len(vals)) >= threshold:
            highest = f + band / 2.0
        f += band
    return highest / 1000.0


def detect_fake_flac(filepath, deep=True):
    """
    Audita si un archivo .flac es falso (no es FLAC, viene de códec con
    pérdida, es 24-bit rellenado desde 16-bit o tiene corte espectral de
    transcodificación / Hi-Res remuestreado).

    Con deep=True realiza análisis espectral (ffmpeg + numpy si está, o FFT
    en Python puro). Con deep=False solo revisa contenedor/codec y etiquetas
    Vorbis (rápido).
    """
    path = str(filepath)
    result = {
        "path": path,
        "name": os.path.basename(path),
        "is_fake": False,
        "is_suspicious": False,
        "verdict": "ok",
        "reasons": [],
        "message": "",
        "codec": "",
        "sample_rate": 0,
        "bits": 0,
        "cutoff_khz": None,
        "high_band_ratio": None,
    }

    if not os.path.isfile(path) or os.path.getsize(path) < 10000:
        result.update(verdict="error", message="Archivo ausente, vacío o truncado")
        return result

    codec, sample_rate, bits, duration = _probe_audio_basic(path)
    result.update(codec=codec, sample_rate=sample_rate, bits=bits)
    if codec != "flac":
        result["is_fake"] = True
        result["reasons"].append(f"NO_ES_FLAC_REAL (codec={codec or 'desconocido'})")
    else:
        try:
            with open(path, "rb") as fh:
                magic = fh.read(4)
            if magic != b"fLaC":
                result["is_fake"] = True
                result["reasons"].append("CABECERA_FLAC_INVALIDA")
        except Exception:
            pass

    source_codec, fidelity, tag_marker = _read_lossy_tags(path)
    if tag_marker:
        result["is_fake"] = True
        detail = f"SOURCE_CODEC={source_codec}" if source_codec else "AUDIO_FIDELITY"
        if fidelity and not source_codec:
            detail = "AUDIO_FIDELITY"
        result["reasons"].append(f"{tag_marker} ({detail})")

    if not result["is_fake"] and bits == 24 and _has_zero_low_bits_24(path):
        result["is_fake"] = True
        result["reasons"].append("24BIT_RELLENADO_DESDE_16BIT (bits bajos siempre 0)")

    if deep and not result["is_fake"] and codec == "flac" and sample_rate > 0:
        nyq = sample_rate / 2.0
        cutoff = None
        high_ratio = None
        kind = "hires" if sample_rate >= 88200 else "cd"
        profile = _spectral_profile(path, sample_rate, duration)
        analysis_ok = False
        if profile is None:
            result["is_suspicious"] = True
            result["reasons"].append("ESPECTRO_NO_ANALIZABLE")
        elif profile.get("silent"):
            result["is_suspicious"] = True
            result["reasons"].append("SEGMENTO_SILENCIOSO_NO_VERIFICABLE")
        else:
            cutoff = _estimate_cutoff_khz(profile, nyq)
            result["cutoff_khz"] = round(cutoff, 2)
            if sample_rate >= 88200:
                hi_lo = 24000.0
                hi_hi = min(42000.0, nyq * 0.9)
                high_ratio = _band_density(profile, hi_lo, hi_hi) / max(
                    _band_density(profile, 17000.0, min(19000.0, nyq * 0.8)), 1e-20
                )
            else:
                if sample_rate <= 44100:
                    mid_lo, mid_hi = 17000.0, 19500.0
                    top_lo, top_hi = 20000.0, min(21800.0, nyq * 0.99)
                else:
                    mid_lo, mid_hi = 17000.0, 20000.0
                    top_lo, top_hi = 21500.0, min(23800.0, nyq * 0.99)
                high_ratio = _band_density(profile, top_lo, top_hi) / max(
                    _band_density(profile, mid_lo, mid_hi), 1e-20
                )
            analysis_ok = True

        if analysis_ok and high_ratio is not None:
            result["high_band_ratio"] = round(high_ratio, 4)
            cut_text = f", corte ~{cutoff:.1f} kHz" if cutoff is not None else ""
            if kind == "hires":
                if high_ratio < 0.01 or (cutoff is not None and cutoff < 24.0):
                    result["is_fake"] = True
                    result["reasons"].append(
                        f"HIRES_FALSO_O_REMUESTREADO (sin contenido real sobre 24 kHz{cut_text})"
                    )
                elif high_ratio < 0.02 or (cutoff is not None and cutoff < 30.0):
                    result["is_suspicious"] = True
                    result["reasons"].append(
                        f"HIRES_SOSPECHOSO (poco contenido sobre 24 kHz, ratio {high_ratio:.3f}{cut_text})"
                    )
            else:
                if high_ratio < 0.03 or (cutoff is not None and cutoff < 19.5):
                    result["is_fake"] = True
                    result["reasons"].append(
                        f"CORTE_ESPECTRAL_LOSSY (ratio agudos {high_ratio:.3f}{cut_text})"
                    )
                elif high_ratio < 0.08 or (cutoff is not None and cutoff < 20.5):
                    result["is_suspicious"] = True
                    result["reasons"].append(
                        f"AGUDOS_LIMITADOS_SOSPECHOSO (ratio {high_ratio:.3f}{cut_text})"
                    )
        elif not result["is_suspicious"]:
            result["is_suspicious"] = True
            result["reasons"].append("ESPECTRO_NO_ANALIZABLE")

    if result["is_fake"]:
        result["verdict"] = "falso"
        result["message"] = "FLAC falso: " + "; ".join(result["reasons"])
    elif result["is_suspicious"]:
        result["verdict"] = "sospechoso"
        result["message"] = "FLAC sospechoso: " + "; ".join(result["reasons"])
    else:
        result["verdict"] = "ok"
        result["message"] = "FLAC nativo sin señales de pérdida detectadas"
    return result


def apply_vorbis_tags(filepath, artist, album, title, track_pos, track_total, year, genre, source_codec=None, audio_fidelity=None, source_provider=None, source_url=None):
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
        if source_provider:
            f["LOSSLESS_SOURCE"] = [str(source_provider)]
        if source_url:
            f["SOURCE_URL"] = [str(source_url)]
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


def audit_fake_flacs(root_dir=None, deep=False, progress_callback=None):
    """
    Audita todos los .flac de la biblioteca buscando FLAC falsos:
    * Etiquetas que delatan origen con pérdida (SOURCE_CODEC/AUDIO_FIDELITY).
    * Extensión .flac que no es contenedor FLAC real.
    * 24-bit rellenado desde 16-bit (byte bajo siempre cero).
    * Con deep=True: corte espectral de transcodificación / Hi-Res falso.
    """
    root = str(root_dir or config.get_library_root())
    fakes = []
    suspicious = []
    errors = []
    total = 0
    ok = 0

    if not os.path.isdir(root):
        return {
            "timestamp": datetime.now().isoformat(),
            "root": root,
            "deep": bool(deep),
            "total_flac": 0,
            "ok_count": 0,
            "fake_count": 0,
            "suspicious_count": 0,
            "error_count": 1,
            "fake_flacs": [],
            "suspicious_flacs": [],
            "errors": [{"path": root, "message": "La carpeta no existe"}],
        }

    for current_root, dirs, files in os.walk(root):
        dirs[:] = sorted(
            d for d in dirs
            if not d.startswith((".", "_")) and d.lower() not in IGNORED_FOLDERS
        )
        for name in sorted(files):
            if not name.lower().endswith(".flac"):
                continue
            filepath = os.path.join(current_root, name)
            total += 1
            try:
                res = detect_fake_flac(filepath, deep=deep)
            except Exception as exc:
                res = {
                    "path": filepath,
                    "name": name,
                    "verdict": "error",
                    "is_fake": False,
                    "is_suspicious": False,
                    "reasons": [f"EXCEPCION_AUDITORIA: {exc}"],
                    "message": f"Error auditando: {exc}",
                }
            if res.get("is_fake"):
                fakes.append(res)
            elif res.get("is_suspicious"):
                suspicious.append(res)
            elif res.get("verdict") == "error":
                errors.append(res)
            else:
                ok += 1
            if progress_callback and total % 100 == 0:
                try:
                    progress_callback(total)
                except Exception:
                    pass

    return {
        "timestamp": datetime.now().isoformat(),
        "root": root,
        "deep": bool(deep),
        "total_flac": total,
        "ok_count": ok,
        "fake_count": len(fakes),
        "suspicious_count": len(suspicious),
        "error_count": len(errors),
        "fake_flacs": fakes,
        "suspicious_flacs": suspicious,
        "errors": errors,
    }


def save_fake_flac_report(result, report_path=None):
    """Escribe el informe legible de FLAC falsos/sospechosos detectados."""
    if report_path is None:
        report_path = os.path.join(str(result.get("root") or config.get_library_root()), "_FLAC_FALSOS_DETECTADOS.txt")
    lines = [
        "=" * 80,
        "   TOTALFLAC HI-RES ENGINE - INFORME DE AUDITORÍA DE FLAC FALSOS",
        f"   Fecha: {result.get('timestamp')}",
        f"   Carpeta auditada: {result.get('root')}",
        f"   Modo: {'PROFUNDO (etiquetas + espectro)' if result.get('deep') else 'RÁPIDO (etiquetas / contenedor / 24-bit)'}",
        f"   FLAC revisados: {result.get('total_flac', 0)}",
        f"   FLAC falsos: {result.get('fake_count', 0)}",
        f"   FLAC sospechosos: {result.get('suspicious_count', 0)}",
        f"   Errores de lectura: {result.get('error_count', 0)}",
        "=" * 80,
        "",
    ]
    for group_title, key in (
        ("FLAC FALSOS DETECTADOS", "fake_flacs"),
        ("FLAC SOSPECHOSOS (revisar)", "suspicious_flacs"),
        ("ERRORES DE LECTURA", "errors"),
    ):
        group = result.get(key) or []
        if not group:
            continue
        lines.append("-" * 80)
        lines.append(f"{group_title} ({len(group)}):")
        lines.append("-" * 80)
        for i, item in enumerate(group, 1):
            lines.append(f"[{i:04d}] {item.get('path', '')}")
            lines.append(f"       {item.get('message') or '; '.join(item.get('reasons') or [])}")
            if item.get("cutoff_khz") is not None:
                lines.append(
                    f"       sample_rate={item.get('sample_rate')} bits={item.get('bits')} "
                    f"corte≈{item.get('cutoff_khz')} kHz ratio_agudos={item.get('high_band_ratio')}"
                )
            lines.append("")
    try:
        os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)
        with open(report_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))
        return report_path
    except Exception as exc:
        print(f"[!] No se pudo guardar informe de FLAC falsos: {exc}")
        return None


def parse_fake_flac_report(report_path):
    """Lee un TXT de reporte y extrae las rutas de FLAC falsos y sospechosos."""
    entries = []
    current_section = None
    with open(report_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if "FLAC FALSOS DETECTADOS" in line:
                current_section = "fake"
            elif "FLAC SOSPECHOSOS" in line:
                current_section = "suspicious"
            elif "ERRORES DE LECTURA" in line:
                current_section = None
            elif current_section and line.startswith("[") and "] " in line:
                path = line.split("] ", 1)[1].strip()
                if path and os.path.isfile(path):
                    entries.append({"path": path, "section": current_section})
    return entries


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
    lines.append("   TOTALFLAC HI-RES ENGINE - INFORME DE AUDITORÍA DE BIBLIOTECA")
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
