"""
Genre detection for TotalFLAC.

Resolution order:
1. known_artists.json — manually curated, authoritative.
2. Existing library folder — artist already placed.
3. Deezer album genres — mapped to local folder names.
   For broad "Metal", uses related-artist heuristic against the library.
4. Fallback: None (caller decides).
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

from core import config

_HEADERS = {"User-Agent": "TotalFLAC/3.0"}
DEEZER_API = "https://api.deezer.com"

DEEZER_TO_LOCAL = {
    "Metal":             None,  # too broad — resolved by related-artist heuristic
    "Rock":              "Rock & Classic Rock",
    "Pop":               "Rock & Classic Rock",
    "Alternativo":       None,  # ambiguous
    "Rap/Hip Hop":       "Hip Hop & Phonk",
    "Electro":           "Electronic & Synthwave",
    "Dance":             "Electronic & Synthwave",
    "Clásica":           "Clásica, Folk & Bandas Sonoras",
    "Folk":              "Clásica, Folk & Bandas Sonoras",
    "Películas/Juegos":  "Clásica, Folk & Bandas Sonoras",
    "Jazz":              "Clásica, Folk & Bandas Sonoras",
    "Salsa":             "Salsa & Música Latina",
    "Latino":            "Salsa & Música Latina",
    "Reggaetón":         "Salsa & Música Latina",
    "Música Mexicana":   "Salsa & Música Latina",
    "Reggae":            "Salsa & Música Latina",
    "Soul & Funk":       "Rock & Classic Rock",
    "R&B":               "Hip Hop & Phonk",
    "Country":           "Rock & Classic Rock",
    "Cristiana":         "Rock & Classic Rock",
}

METAL_FOLDERS = frozenset({
    "Black Metal", "Death Metal", "Doom & Stoner Metal",
    "Heavy & Power Metal", "Thrash Metal",
    "Gothic, Darkwave & Industrial", "NSBM",
})


def _deezer_get(path, timeout=10):
    url = f"{DEEZER_API}/{path}"
    req = urllib.request.Request(url, headers=_HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except (urllib.error.URLError, OSError):
        return None


def _deezer_artist_genres(artist_name):
    """Return set of Deezer genre names from the artist's first 3 albums."""
    q = urllib.parse.quote(artist_name)
    search = _deezer_get(f"search/artist?q={q}&limit=1")
    if not search or not search.get("data"):
        return set(), None
    artist_id = search["data"][0]["id"]
    if search["data"][0]["name"].lower() != artist_name.lower():
        return set(), artist_id

    albums = _deezer_get(f"artist/{artist_id}/albums?limit=3")
    if not albums or not albums.get("data"):
        return set(), artist_id

    genres = set()
    for alb in albums["data"][:3]:
        time.sleep(0.25)
        full = _deezer_get(f"album/{alb['id']}")
        if full:
            for g in full.get("genres", {}).get("data", []):
                genres.add(g["name"])
    return genres, artist_id


def _related_artist_genre(artist_id, library_root):
    """For 'Metal' artists: check related artists in Deezer, see which local
    metal subfolder they appear in most, and return that folder."""
    if not artist_id:
        return None
    related = _deezer_get(f"artist/{artist_id}/related?limit=20")
    if not related or not related.get("data"):
        return None

    folder_votes = Counter()
    try:
        entries = os.listdir(library_root)
    except OSError:
        return None

    for rel in related["data"]:
        rname = rel["name"]
        for folder in entries:
            folder_path = os.path.join(library_root, folder)
            if not os.path.isdir(folder_path) or folder.startswith(("_", ".")):
                continue
            if folder not in METAL_FOLDERS:
                continue
            if os.path.exists(os.path.join(folder_path, rname)):
                folder_votes[folder] += 1

    if folder_votes:
        return folder_votes.most_common(1)[0][0]
    return None


def _scan_library_folder(artist_name, library_root):
    """Check if artist already exists in a genre folder."""
    try:
        entries = sorted(os.listdir(library_root))
    except OSError:
        return None
    for item in entries:
        genre_path = os.path.join(library_root, item)
        if os.path.isdir(genre_path) and not item.startswith(("_", ".")):
            if os.path.exists(os.path.join(genre_path, artist_name)):
                return item
    return None


def _check_known_artists(artist_name):
    """Check known_artists.json for a curated genre."""
    known_file = Path(config.get_known_artists_file())
    if not known_file.exists():
        return None
    try:
        with open(known_file, "r", encoding="utf-8") as f:
            known = json.load(f)
            for k, v in known.items():
                if k.lower() == artist_name.lower():
                    genre = v.get("genre") if isinstance(v, dict) else None
                    if genre:
                        return genre
    except Exception:
        pass
    return None


def detect_genre(artist_name, use_deezer=True):
    """Resolve the local genre folder for an artist.

    Returns (genre_folder, source) where source is one of:
    'known', 'library', 'deezer', 'related', None.
    """
    library_root = str(config.get_library_root())

    # 1. Known artists (curated)
    genre = _check_known_artists(artist_name)
    if genre:
        return genre, "known"

    # 2. Already in library
    genre = _scan_library_folder(artist_name, library_root)
    if genre:
        return genre, "library"

    if not use_deezer:
        return None, None

    # 3. Deezer lookup
    deezer_genres, artist_id = _deezer_artist_genres(artist_name)
    if not deezer_genres:
        return None, None

    has_metal = "Metal" in deezer_genres
    ambiguous = {"Rock", "Alternativo", "Pop"}
    is_ambiguous = deezer_genres <= ambiguous | {"Metal"}

    mapped = set()
    for dg in deezer_genres:
        local = DEEZER_TO_LOCAL.get(dg)
        if local:
            mapped.add(local)

    # Clear non-ambiguous genre (Salsa, Electronic, Hip Hop, Classical, etc.)
    clear = {m for m in mapped if m not in ("Rock & Classic Rock",)}
    if clear and not has_metal and not is_ambiguous:
        return clear.pop(), "deezer"

    # Metal or ambiguous — try related-artist heuristic first
    if has_metal or is_ambiguous:
        genre = _related_artist_genre(artist_id, library_root)
        if genre:
            return genre, "related"

    # Fallback to mapped Deezer genre if heuristic found nothing
    if clear:
        return clear.pop(), "deezer"
    if mapped:
        return mapped.pop(), "deezer"

    return None, None
