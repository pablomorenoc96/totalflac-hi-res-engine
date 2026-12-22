r"""
Fuentes de audio FLAC sin pérdida real para SpotiFLAC Hi-Res Engine.

Reglas estrictas:
* Solo se aceptan streams FLAC nativos (codec FLAC real, sin recodificar).
* Nunca se convierte Opus/AAC/MP3/Vorbis a FLAC ni se etiqueta como Hi-Res.
* Fuentes automáticas legítimas:
    1. Carpeta de entrada local con archivos FLAC aportados por el usuario
       (compras en Bandcamp/Qobuz/7digital, copias de CD, etc.).
    2. Internet Archive: colección Live Music Archive (`etree`, grabaciones
       autorizadas por los artistas) o material con licencia Creative Commons
       / dominio público.
"""

import difflib
import json
import os
import re
import subprocess
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

from core import config

USER_AGENT = "SpotiFLAC-HiRes-Engine/2.1 (FLAC-lossless-only)"
ARCHIVE_SEARCH_URL = "https://archive.org/advancedsearch.php"
ARCHIVE_METADATA_URL = "https://archive.org/metadata/{identifier}"
ARCHIVE_DOWNLOAD_URL = "https://archive.org/download/{identifier}/{filename}"

ALLOWED_LICENSE_MARKERS = (
    "creativecommons.org",
    "publicdomain/mark",
    "publicdomain/zero",
    "cc0",
    "public domain",
)
LOSSY_CODECS = ("opus", "aac", "mp4a", "vorbis", "mp3")
MAX_LOCAL_FILES = 2000
MAX_ARCHIVE_ITEMS = 15

_search_cache = {}
_metadata_cache = {}


def clear_caches():
    """Limpia cachés de red (útil en pruebas)."""
    _search_cache.clear()
    _metadata_cache.clear()


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value if item is not None]
    return [str(value)]


def _norm(value):
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def _title_variants(title):
    variants = [str(title or "")]
    base = re.sub(r"\s*[\(\[].*?[\)\]]\s*", " ", str(title or "")).strip()
    base = re.sub(r"\s+", " ", base)
    if base and base.lower() != str(title or "").lower():
        variants.append(base)
    return [v for v in variants if v]


def _title_score(wanted_titles, candidate_titles):
    best = 0
    for wanted in wanted_titles:
        wn = _norm(wanted)
        if not wn:
            continue
        for candidate in candidate_titles:
            cn = _norm(candidate)
            if not cn:
                continue
            if wn == cn:
                score = 100
            elif len(wn) >= 4 and (wn in cn or cn in wn):
                score = 85
            else:
                score = int(difflib.SequenceMatcher(None, wn, cn).ratio() * 100)
            if score > best:
                best = score
    return best


def _artist_matches(wanted_artists, candidate_artists):
    """True/False si hay datos de artista; None si el candidato no trae artista."""
    wanted = [_norm(a) for a in wanted_artists if _norm(a)]
    candidates = [_norm(a) for a in candidate_artists if _norm(a)]
    if not wanted or not candidates:
        return None
    for w in wanted:
        for c in candidates:
            if w == c:
                return True
            shorter, longer = (w, c) if len(w) <= len(c) else (c, w)
            if len(shorter) >= 5 and shorter in longer and (len(shorter) / len(longer)) >= 0.6:
                return True
    return False


def _quote_lucene(value):
    text = str(value or "").replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def _license_allowed(metadata):
    collections = " ".join(
        _as_list(metadata.get("collection")) + _as_list(metadata.get("collection"))
    ).lower()
    if re.search(r"\betree\b", collections) or "live music archive" in collections:
        return True
    license_values = []
    for key in ("licenseurl", "license", "rights", "attribution"):
        license_values.extend(_as_list(metadata.get(key)))
    low = " ".join(license_values).lower()
    return any(marker in low for marker in ALLOWED_LICENSE_MARKERS)


def _http_get_json(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw)


def search_archive_items(query, rows=8):
    key = (str(query), int(rows))
    if key in _search_cache:
        return _search_cache[key]
    params = [
        ("q", str(query)),
        ("rows", str(int(rows))),
        ("page", "1"),
        ("output", "json"),
    ]
    for field in ("identifier", "title", "creator", "year"):
        params.append(("fl[]", field))
    url = ARCHIVE_SEARCH_URL + "?" + urllib.parse.urlencode(params)
    try:
        data = _http_get_json(url, timeout=12)
        docs = data.get("response", {}).get("docs", [])
        if not isinstance(docs, list):
            docs = []
    except Exception as exc:
        print(f"[!] Internet Archive búsqueda falló: {exc}")
        docs = []
    _search_cache[key] = docs
    return docs


def fetch_archive_metadata(identifier):
    ident = str(identifier or "").strip()
    if not ident:
        return {}
    if ident in _metadata_cache:
        return _metadata_cache[ident]
    url = ARCHIVE_METADATA_URL.format(identifier=urllib.parse.quote(ident, safe=""))
    try:
        data = _http_get_json(url, timeout=15)
        if not isinstance(data, dict):
            data = {}
    except Exception as exc:
        print(f"[!] Internet Archive metadata falló para {ident}: {exc}")
        data = {}
    _metadata_cache[ident] = data
    return data


def archive_download_url(identifier, filename):
    return ARCHIVE_DOWNLOAD_URL.format(
        identifier=urllib.parse.quote(str(identifier), safe=""),
        filename=urllib.parse.quote(str(filename), safe="/"),
    )


def build_archive_queries(artist, album, title, track_artist=None):
    base = (
        "mediatype:audio AND format:Flac AND "
        "(collection:etree OR licenseurl:*creativecommons*)"
    )
    artists = []
    for name in (artist, track_artist):
        if name and _norm(name) not in [_norm(x) for x in artists]:
            artists.append(name)
    queries = []
    seen = set()

    def add(q):
        key = q.lower()
        if q and key not in seen:
            seen.add(key)
            queries.append(q)

    q_title = _quote_lucene(title)
    for name in artists:
        q_artist = _quote_lucene(name)
        add(f"{base} AND title:{q_title} AND (creator:{q_artist} OR artist:{q_artist})")
    if album and _norm(album) != _norm(title):
        q_album = _quote_lucene(album)
        for name in artists:
            q_artist = _quote_lucene(name)
            add(f"{base} AND title:{q_album} AND (creator:{q_artist} OR artist:{q_artist})")
    # Búsqueda por título sin artista: el filtro de artista se valida con metadata.
    add(f"{base} AND title:{q_title}")
    return queries


def _bits_from_format(fmt):
    m = re.search(r"(\d{1,2})\s*bit", str(fmt or "").lower())
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            pass
    return 0


def _file_title_candidates(file_meta, item_meta):
    values = []
    for source in (file_meta, item_meta):
        if isinstance(source, dict):
            values.extend(_as_list(source.get("title")))
    name = str((file_meta or {}).get("name") or "")
    if name:
        stem = Path(name).stem
        values.append(stem)
        stripped = re.sub(r"^\s*\d{1,3}[\s._-]+", "", stem).strip()
        if stripped:
            values.append(stripped)
            parts = [p.strip() for p in re.split(r"\s+-\s+", stripped) if p.strip()]
            if len(parts) >= 2:
                values.append(parts[-1])
    return values


def _file_artist_candidates(file_meta, item_meta):
    values = []
    for source in (file_meta, item_meta):
        if isinstance(source, dict):
            for key in ("artist", "creator", "band", "albumartist"):
                values.extend(_as_list(source.get(key)))
    return values


def find_archive_candidates(artist, album, title, track_artist=None):
    """
    Busca pistas FLAC nativas en Internet Archive con licencia permitida.
    Devuelve candidatos ordenados por coincidencia y calidad estimada.
    """
    identifiers = []
    for query in build_archive_queries(artist, album, title, track_artist):
        for doc in search_archive_items(query, rows=8):
            ident = str(doc.get("identifier") or "").strip()
            if ident and ident not in identifiers:
                identifiers.append(ident)
        if len(identifiers) >= MAX_ARCHIVE_ITEMS:
            break

    wanted_artists = [a for a in (artist, track_artist) if a]
    wanted_titles = _title_variants(title)
    candidates = []
    seen_files = set()

    for ident in identifiers[:MAX_ARCHIVE_ITEMS]:
        payload = fetch_archive_metadata(ident)
        item_meta = payload.get("metadata") or {}
        files = payload.get("files") or []
        if not isinstance(item_meta, dict) or not isinstance(files, list):
            continue
        if not _license_allowed(item_meta):
            continue
        item_title = " ".join(_as_list(item_meta.get("title")))
        license_url = " ".join(_as_list(item_meta.get("licenseurl")))
        collections = " ".join(_as_list(item_meta.get("collection")))

        for file_meta in files:
            if not isinstance(file_meta, dict):
                continue
            name = str(file_meta.get("name") or "")
            fmt = str(file_meta.get("format") or "")
            if not name.lower().endswith(".flac"):
                continue
            if fmt and "flac" not in fmt.lower():
                continue
            if str(file_meta.get("private", "")).lower() in ("true", "1"):
                continue
            file_key = (ident, name)
            if file_key in seen_files:
                continue

            artist_candidates = _file_artist_candidates(file_meta, item_meta)
            artist_match = _artist_matches(wanted_artists, artist_candidates)
            score = _title_score(wanted_titles, _file_title_candidates(file_meta, item_meta))
            if score < 80:
                continue
            if artist_match is False:
                continue
            if artist_match is None and score < 95:
                continue

            seen_files.add(file_key)
            bits = _bits_from_format(fmt)
            try:
                size = int(file_meta.get("size") or 0)
            except (TypeError, ValueError):
                size = 0
            provider = "Internet Archive"
            if "etree" in collections.lower():
                provider = "Internet Archive (Live Music Archive)"
            candidates.append({
                "source": "internet_archive",
                "provider": provider,
                "identifier": ident,
                "filename": name,
                "title": str(file_meta.get("title") or item_title or title),
                "url": archive_download_url(ident, name),
                "bits": bits,
                "size": size,
                "license": license_url,
                "score": score,
            })

    candidates.sort(key=lambda c: (-int(c.get("score", 0)), -int(c.get("bits", 0)), int(c.get("size", 0))))
    return candidates


def is_lossless_origin(filepath):
    """
    Rechaza archivos etiquetados como conversión de un códec con pérdida.
    Los FLAC nativos sin etiqueta SOURCE_CODEC se aceptan.
    """
    try:
        from mutagen.flac import FLAC

        tags = FLAC(str(filepath)).tags or {}
    except Exception:
        return True

    source_codec = ""
    fidelity = ""
    for key, value in tags.items():
        low_key = str(key).lower()
        first = _as_list(value)[0] if _as_list(value) else ""
        if low_key == "source_codec":
            source_codec = str(first).strip().lower()
        elif low_key == "audio_fidelity":
            fidelity = str(first).strip().lower()

    if source_codec in LOSSY_CODECS:
        return False
    if any(marker in fidelity for marker in ("→ flac", "transcod", "streaming hq", "opus ", "aac ")):
        return False
    return True


def probe_native_flac(filepath):
    """
    Comprueba con ffprobe que el archivo sea un stream FLAC nativo.
    Devuelve dict con bits/sample_rate o None si no es FLAC real.
    """
    if not os.path.exists(filepath) or os.path.getsize(filepath) < 10000:
        return None
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=codec_name,sample_rate,bits_per_raw_sample,bits_per_sample",
        "-of", "json", str(filepath),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except Exception:
        return None
    if res.returncode != 0:
        return None
    try:
        data = json.loads(res.stdout or "{}")
        streams = data.get("streams") or []
        if not streams:
            return None
        stream = streams[0]
        codec = str(stream.get("codec_name") or "").strip().lower()
        if codec != "flac":
            return None
        sr_raw = stream.get("sample_rate")
        sample_rate = int(sr_raw) if str(sr_raw).isdigit() else 0
        bits_raw = stream.get("bits_per_raw_sample")
        bits = int(bits_raw) if str(bits_raw).isdigit() and int(bits_raw) > 0 else 0
        if bits <= 0:
            bits_alt = stream.get("bits_per_sample")
            bits = int(bits_alt) if str(bits_alt).isdigit() and int(bits_alt) > 0 else 16
        if sample_rate <= 0:
            return None
        return {"codec": "flac", "bits": bits, "sample_rate": sample_rate}
    except Exception:
        return None


def _local_title_candidates(filepath):
    values = []
    try:
        from mutagen.flac import FLAC

        audio = FLAC(str(filepath))
        tags = audio.tags or {}
        for key, value in tags.items():
            if str(key).lower() in ("title",):
                values.extend(_as_list(value))
    except Exception:
        pass
    name = Path(filepath).name
    stem = Path(name).stem
    values.append(stem)
    stripped = re.sub(r"^\s*\d{1,3}[\s._-]+", "", stem).strip()
    if stripped:
        values.append(stripped)
        parts = [p.strip() for p in re.split(r"\s+-\s+", stripped) if p.strip()]
        if len(parts) >= 2:
            values.append(parts[-1])
    return values


def _local_artist_candidates(filepath):
    values = []
    try:
        from mutagen.flac import FLAC

        audio = FLAC(str(filepath))
        tags = audio.tags or {}
        for key, value in tags.items():
            if str(key).lower() in ("artist", "albumartist", "creator"):
                values.extend(_as_list(value))
    except Exception:
        pass
    return values


def find_local_candidates(artist, album, title, track_artist=None):
    """
    Busca FLAC nativos aportados por el usuario en la carpeta de entrada
    (config `lossless_inbox`, `SPOTIFLAC_LOSSLESS_INBOX` o `_ENTRADA_DESCARGAS`).
    """
    wanted_artists = [a for a in (artist, track_artist) if a]
    wanted_titles = _title_variants(title)
    candidates = []
    seen = set()
    scanned = 0

    for folder in config.get_lossless_inbox_dirs():
        try:
            root = Path(folder)
            if not root.exists() or not root.is_dir():
                continue
        except Exception:
            continue
        for current_root, dirs, files in os.walk(str(root)):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for filename in files:
                if not filename.lower().endswith(".flac"):
                    continue
                scanned += 1
                if scanned > MAX_LOCAL_FILES:
                    break
                filepath = os.path.join(current_root, filename)
                try:
                    real = os.path.realpath(filepath)
                except Exception:
                    real = filepath
                if real in seen or not os.path.isfile(filepath):
                    continue
                if os.path.getsize(filepath) < 10000:
                    continue
                if not is_lossless_origin(filepath):
                    continue
                score = _title_score(wanted_titles, _local_title_candidates(filepath))
                if score < 80:
                    continue
                artist_match = _artist_matches(wanted_artists, _local_artist_candidates(filepath))
                if artist_match is False:
                    continue
                if artist_match is None and score < 95:
                    continue
                seen.add(real)
                candidates.append({
                    "source": "local",
                    "provider": "Carpeta local",
                    "path": filepath,
                    "title": Path(filename).stem,
                    "score": score,
                })
            if scanned > MAX_LOCAL_FILES:
                break
        if scanned > MAX_LOCAL_FILES:
            break

    candidates.sort(key=lambda c: (-int(c.get("score", 0)), str(c.get("path", ""))))
    return candidates


def download_to_file(url, dest_path, timeout=90):
    """Descarga una URL a dest_path de forma atómica con archivo .part."""
    dest_path = str(dest_path)
    part_path = dest_path + ".part"
    for p in (dest_path, part_path):
        if os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass
    try:
        os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    except OSError:
        pass
    req = urllib.request.Request(str(url), headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(part_path, "wb") as out:
            while True:
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                out.write(chunk)
        if not os.path.exists(part_path) or os.path.getsize(part_path) < 10000:
            try:
                os.remove(part_path)
            except OSError:
                pass
            return False
        os.replace(part_path, dest_path)
        return True
    except Exception as exc:
        print(f"[!] Error descargando audio lossless: {exc}")
        for p in (part_path, dest_path):
            try:
                if os.path.exists(p) and p == part_path:
                    os.remove(p)
            except OSError:
                pass
        return False
