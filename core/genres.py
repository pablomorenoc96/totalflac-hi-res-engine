"""
Genre detection for TotalFLAC.

Resolution order:
1. known_artists.json — manually curated, authoritative.
2. Existing library folder — artist already placed (scans genre/subgenre/artist).
3. MusicBrainz tags — community-sourced, precise for metal subgenres.
   Requires musicbrainz_contact in config.json.
4. Deezer album genres — mapped to local folder names.
   For broad genres ("Metal", "Electro"), uses related-artist heuristic
   against ALL library folders to resolve subgenres.
5. Fallback: None (caller decides).

The tag engine uses weighted voting: each tag votes individually with
decreasing weight by position (first tag = most relevant). This handles
multi-genre artists and rare projects better than first-match-wins.
"""

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

from core import config

_HEADERS = {"User-Agent": "TotalFLAC/3.0"}
DEEZER_API = "https://api.deezer.com"
MB_API = "https://musicbrainz.org/ws/2"

DEEZER_TO_LOCAL = {
    "Metal":             None,
    "Rock":              "Rock & Classic Rock",
    "Pop":               "Rock & Classic Rock",
    "Alternativo":       None,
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

SUBGENRE_FOLDERS = frozenset({
    "Atmospheric & Post-Black", "DSBM", "Symphonic", "War & Bestial",
    "Pagan & Folk", "Raw & Second Wave",
    "Old School", "Brutal & Slam", "Technical & Progressive", "Melodic Death",
    "Synthwave", "EBM & Industrial", "EDM & Dance", "Darkwave",
    "Heavy Metal", "Power Metal", "Symphonic Metal",
    "Classic Thrash", "Speed & Crossover",
    "Doom Metal", "Stoner & Sludge",
})

# ── Tag-to-subgenre engine ──────────────────────────────────────────────
# Each rule: (compiled_regex, local_folder_path, specificity)
# specificity: 3 = exact subgenre, 2 = broad subgenre, 1 = genre-level fallback.
# Higher specificity wins in voting ties.
_TAG_RULES = [
    # ── Black Metal subgenres ──
    (r"depressive.*black|suicidal.*black|dsbm", "Black Metal/DSBM", 3),
    (r"atmospheric.*black|post.black|ambient.*black|cascadian", "Black Metal/Atmospheric & Post-Black", 3),
    (r"symphonic.*black", "Black Metal/Symphonic", 3),
    (r"war.metal|bestial.*black|bestial.metal", "Black Metal/War & Bestial", 3),
    (r"pagan.*(?:metal|black)|viking.*(?:metal|black)|folk.*black|black.*folk", "Black Metal/Pagan & Folk", 3),
    (r"raw.*black|second.*wave|norwegian.*black|orthodox.*black|true.*norwegian", "Black Metal/Raw & Second Wave", 3),

    # ── Death Metal subgenres ──
    (r"melodic.*death|melodeath|gothenburg", "Death Metal/Melodic Death", 3),
    (r"technical.*death|progressive.*death|prog.*death", "Death Metal/Technical & Progressive", 3),
    (r"brutal.*death|slam.*death|slam\b", "Death Metal/Brutal & Slam", 3),
    (r"goregrind|grindcore|grind\b|deathgrind", "Death Metal/Brutal & Slam", 3),
    (r"old.school.*death|osdm|florida.*death|swedish.*death", "Death Metal/Old School", 3),

    # ── Thrash subgenres ──
    (r"crossover.*thrash|crossover\b", "Thrash Metal/Speed & Crossover", 3),
    (r"speed.*metal", "Thrash Metal/Speed & Crossover", 2),
    (r"thrash", "Thrash Metal/Classic Thrash", 2),

    # ── Doom subgenres ──
    (r"stoner|sludge|desert.*rock", "Doom & Stoner Metal/Stoner & Sludge", 3),
    (r"funeral.*doom", "Doom & Stoner Metal/Doom Metal", 3),
    (r"doom", "Doom & Stoner Metal/Doom Metal", 2),
    (r"drone.*metal|drone.*doom", "Doom & Stoner Metal/Doom Metal", 3),

    # ── Heavy/Power subgenres ──
    (r"symphonic.*metal(?!.*black)", "Heavy & Power Metal/Symphonic Metal", 3),
    (r"power.metal|european.*(?:power|metal)", "Heavy & Power Metal/Power Metal", 3),
    (r"nwobhm|heavy.metal|traditional.*metal|true.*metal|classic.*metal", "Heavy & Power Metal/Heavy Metal", 2),

    # ── Electronic subgenres ──
    (r"synthwave|retrowave|outrun|darksynth|italo.disco", "Electronic & Synthwave/Synthwave", 3),
    (r"ebm|industrial.*electr|aggrotech|futurepop|electronic.body", "Electronic & Synthwave/EBM & Industrial", 3),
    (r"darkwave|cold.?wave|minimal.wave|witch.house|ethereal.wave", "Electronic & Synthwave/Darkwave", 3),
    (r"breakcore|idm|glitch|plunderphonics", "Vaporwave, Ambient & Experimental", 3),
    (r"edm|house\b|techno|trance\b|dubstep|drum.and.bass|breakbeat|garage|uk.bass",
     "Electronic & Synthwave/EDM & Dance", 2),
    (r"electropop|synth.?pop|nu.?disco|disco", "Electronic & Synthwave/EDM & Dance", 2),
    (r"chiptune|chip.?music|8.?bit|16.?bit", "Electronic & Synthwave/Synthwave", 3),
    (r"lo.?fi.*hip|chillhop|trip.?hop|downtempo", "Hip Hop & Phonk", 2),

    # ── Rare/experimental project types ──
    (r"dungeon.synth|medieval.*synth|fantasy.*synth", "Black Metal/Atmospheric & Post-Black", 2),
    (r"dark.ambient|ritual.ambient|isolationism", "Vaporwave, Ambient & Experimental", 3),
    (r"power.electronics|harsh.noise|noise.wall|hnw|death.industrial", "Vaporwave, Ambient & Experimental", 3),
    (r"martial.*industrial|neo.?classical.*dark|apocalyptic.*folk", "Gothic, Darkwave & Industrial", 3),
    (r"neo.?folk|dark.folk|world.*fusion|pagan.*folk(?!.*metal)", "Clásica, Folk & Bandas Sonoras", 3),
    (r"drone\b(?!.*metal)|ambient.*drone|minimalism", "Vaporwave, Ambient & Experimental", 3),
    (r"musique.concrete|tape.*music|field.recording", "Vaporwave, Ambient & Experimental", 3),
    (r"new.?age|meditation|healing.*sound", "Clásica, Folk & Bandas Sonoras", 2),
    (r"vaporwave|mallsoft|future.?funk|barber.?beats", "Vaporwave, Ambient & Experimental", 3),
    (r"post.?punk|deathrock|batcave|goth.rock", "Gothic, Darkwave & Industrial", 3),

    # ── Genre-level fallbacks (specificity 1) ──
    (r"black.metal", "Black Metal", 1),
    (r"death.metal|blackened.*death", "Death Metal", 1),
    (r"gothic|industrial(?!.*electr)|neue.deutsche|ndh", "Gothic, Darkwave & Industrial", 1),
    (r"punk|hardcore|crust|oi\b|ska.punk|d.?beat|anarcho", "Punk & Hardcore", 1),
    (r"hip.hop|rap\b|trap\b|phonk|grime|boom.?bap", "Hip Hop & Phonk", 1),
    (r"ambient|experimental|noise|avant.garde|electroacoustic",
     "Vaporwave, Ambient & Experimental", 1),
    (r"salsa|cumbia|reggaeton|latin|tropical|bachata|merengue|bolero|son\b|vallenato",
     "Salsa & Música Latina", 1),
    (r"folk\b|celtic|acoustic.*folk|singer.songwriter.*folk", "Clásica, Folk & Bandas Sonoras", 1),
    (r"classical|baroque|orchestral|opera|chamber|soundtrack|score|film.music",
     "Clásica, Folk & Bandas Sonoras", 1),
    (r"electr|synth(?!wave)", "Electronic & Synthwave", 1),
    (r"rock|grunge|alternative|shoegaze|psychedelic|prog.*rock|post.?rock|math.?rock",
     "Rock & Classic Rock", 1),
    (r"metal", "Heavy & Power Metal/Heavy Metal", 1),
]

_TAG_RULES_COMPILED = [(re.compile(pat, re.IGNORECASE), path, spec) for pat, path, spec in _TAG_RULES]


def tags_to_genre(tags):
    """Map a list of genre tags to the best local folder path using weighted voting.

    Each tag votes individually. Weight decreases by position (tag 0 = weight 10,
    tag 1 = weight 8, etc.). Specificity breaks ties: a subgenre rule (3) beats
    a genre fallback (1). Returns folder path or None.
    """
    if not tags:
        return None

    votes = Counter()
    max_spec = {}
    weights = [10, 8, 6, 5, 4, 3, 2, 1]

    for i, tag in enumerate(tags[:8]):
        tag_lower = tag.lower()
        w = weights[i] if i < len(weights) else 1
        for regex, folder, spec in _TAG_RULES_COMPILED:
            if regex.search(tag_lower):
                votes[folder] += w * spec
                max_spec[folder] = max(max_spec.get(folder, 0), spec)
                break

    if not votes:
        return None

    top_score = max(votes.values())
    candidates = [f for f, s in votes.items() if s == top_score]
    if len(candidates) == 1:
        return candidates[0]
    # Tie-break: prefer highest specificity, then path with subgenre
    candidates.sort(key=lambda f: (-max_spec.get(f, 0), "/" not in f))
    return candidates[0]


def _is_subgenre_dir(name):
    return name in SUBGENRE_FOLDERS


# ── MusicBrainz ─────────────────────────────────────────────────────────

def _mb_get(path, timeout=10):
    contact = config.load_config().get("musicbrainz_contact", "")
    if not contact:
        return None
    ua = f"TotalFLAC/3.0 ({contact})"
    url = f"{MB_API}/{path}"
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except (urllib.error.URLError, OSError):
        return None


def _musicbrainz_genre(artist_name):
    """Query MusicBrainz for artist tags and map to local folder.
    Returns folder path or None. Requires musicbrainz_contact in config."""
    if not config.load_config().get("musicbrainz_contact"):
        return None
    q = urllib.parse.quote(artist_name)
    data = _mb_get(f"artist/?query=artist:{q}&fmt=json&limit=1")
    if not data or not data.get("artists"):
        return None
    artist = data["artists"][0]
    if artist.get("name", "").lower() != artist_name.lower():
        return None
    mbid = artist["id"]
    time.sleep(1.1)
    detail = _mb_get(f"artist/{mbid}?inc=tags&fmt=json")
    if not detail:
        return None
    raw_tags = detail.get("tags", [])
    sorted_tags = sorted(raw_tags, key=lambda t: -t.get("count", 0))
    tag_names = [t["name"] for t in sorted_tags if t.get("count", 0) > 0]
    return tags_to_genre(tag_names)


# ── Deezer ───────────────────────────────────────────────────────────────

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
    """Check related artists in Deezer, vote by which library folder
    (genre or genre/subgenre) they appear in most.
    Scans ALL genre folders — not just metal."""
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
            if os.path.exists(os.path.join(folder_path, rname)):
                folder_votes[folder] += 1
                continue
            for sub in os.listdir(folder_path):
                sub_path = os.path.join(folder_path, sub)
                if os.path.isdir(sub_path) and _is_subgenre_dir(sub):
                    if os.path.exists(os.path.join(sub_path, rname)):
                        folder_votes[f"{folder}/{sub}"] += 1
                        break

    if folder_votes:
        return folder_votes.most_common(1)[0][0]
    return None


# ── Library scan ─────────────────────────────────────────────────────────

def _scan_library_folder(artist_name, library_root):
    """Check if artist exists in a genre folder or genre/subgenre folder.
    Returns the relative path (e.g. 'Black Metal/DSBM' or 'Rock & Classic Rock')."""
    try:
        entries = sorted(os.listdir(library_root))
    except OSError:
        return None
    for item in entries:
        genre_path = os.path.join(library_root, item)
        if not os.path.isdir(genre_path) or item.startswith(("_", ".")):
            continue
        # Check genre root
        if os.path.exists(os.path.join(genre_path, artist_name)):
            return item
        # Check subgenre folders
        for sub in os.listdir(genre_path):
            sub_path = os.path.join(genre_path, sub)
            if os.path.isdir(sub_path) and _is_subgenre_dir(sub):
                if os.path.exists(os.path.join(sub_path, artist_name)):
                    return f"{item}/{sub}"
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


# ── Main detection ───────────────────────────────────────────────────────

_BROAD_DEEZER = {"Metal", "Rock", "Alternativo", "Pop", "Electro", "Dance"}


def detect_genre(artist_name, use_deezer=True):
    """Resolve the local genre folder for an artist.

    Returns (genre_path, source) where genre_path may include a subgenre
    (e.g. 'Black Metal/DSBM') and source is one of:
    'known', 'library', 'musicbrainz', 'deezer', 'related', None.
    """
    library_root = str(config.get_library_root())

    # 1. Known artists (curated)
    genre = _check_known_artists(artist_name)
    if genre:
        return genre, "known"

    # 2. Already in library (scans genre and genre/subgenre levels)
    genre = _scan_library_folder(artist_name, library_root)
    if genre:
        return genre, "library"

    if not use_deezer:
        return None, None

    # 3. MusicBrainz tags (precise subgenres from community data)
    genre = _musicbrainz_genre(artist_name)
    if genre:
        return genre, "musicbrainz"

    # 4. Deezer lookup
    deezer_genres, artist_id = _deezer_artist_genres(artist_name)
    if not deezer_genres:
        return None, None

    mapped = set()
    for dg in deezer_genres:
        local = DEEZER_TO_LOCAL.get(dg)
        if local:
            mapped.add(local)

    is_broad = deezer_genres <= _BROAD_DEEZER
    clear = {m for m in mapped if m not in ("Rock & Classic Rock",)}

    # Non-ambiguous and non-broad → accept Deezer's answer directly
    if clear and not is_broad:
        return clear.pop(), "deezer"

    # Broad/ambiguous Deezer result → use related-artist heuristic for subgenre
    genre = _related_artist_genre(artist_id, library_root)
    if genre:
        return genre, "related"

    # Fallback to whatever Deezer mapped
    if clear:
        return clear.pop(), "deezer"
    if mapped:
        return mapped.pop(), "deezer"

    return None, None
