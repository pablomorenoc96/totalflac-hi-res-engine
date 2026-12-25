Most "lossless" downloads are a lie.

Compressed audio repackaged as FLAC. 24-bit files with 16 bits of silence.
Entire libraries built on transcodes no one bothered to verify. If you have
ever run a spectral analysis on a "Hi-Res" file and found a hard cutoff at
16 kHz, you know the problem.

This tool exists because that is not acceptable.

---

# TotalFLAC Hi-Res Engine

[![Quality](https://img.shields.io/badge/Quality-Strict%20FLAC%20Only-C8A960.svg)](#the-rule)
[![Audit](https://img.shields.io/badge/Audit-ffmpeg%20Full%20Decode-1C1C1C.svg)](#proving-it-is-real)
[![Version](https://img.shields.io/badge/v3.0.0-1C1C1C.svg)](CHANGELOG.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-C8A960.svg)](LICENSE)

A lossless FLAC downloader and library manager that refuses to compromise.
Seven providers. Full decode verification on every track. If no real lossless
source exists, nothing is downloaded — ever.

---

## The Rule

One principle governs every decision in this codebase:

**If it is not real FLAC, it does not exist.**

- Native FLAC only — 16-bit CD at 44.1 kHz, or 24-bit Hi-Res at 48–192 kHz.
- Lossy-to-FLAC transcoding is never performed. Not as a fallback. Not as an option.
- Every track passes a full `ffmpeg` decode and `ffprobe` codec check before it touches
  the library. Zero errors or it gets discarded.
- When no verified source exists, the track is reported honestly. No file is created.

---

## How It Works

The engine tries every avenue to find real lossless audio. It searches seven
providers in sequence, falling back through each one before giving up. When it
does give up, it tells you — it does not fill the gap with a transcode.

```
Artist / Album / URL
        │
        ▼
  Deezer metadata + 1000×1000 artwork
        │
        ▼
  7-provider fallback chain
  Apollo→Deezer  Ares→Deezer  Hades→Deezer
  odesli→Tidal/Qobuz  Apollo→Tidal/Qobuz
  Triton→Tidal  Nereus→Tidal
        │
        ├─ FLAC found ► full ffmpeg decode + ffprobe check
        │                       │
        │                  0 errors ► Vorbis tags + atomic move to library
        │
        └─ No lossless ► reported, no file created
```

Retry with exponential backoff handles rate-limited APIs. The engine does not
skip a provider because it was slow — it waits and asks again.

---

## What It Does

### Finding real audio

Download a complete discography in one click, or browse the interactive
explorer and pick individual albums. The engine compares online catalogs
against your local vault, skips what you already have, and downloads only
what is missing. Cross-referencing Deezer and Spotify IDs prevents artist
collisions — the Turkish Pentagram is not Bobby Liebling's Pentagram.

Every release gets official 1000×1000 artwork and complete Vorbis Comments.

### Proving it is real

A fake FLAC detector scans your library for lossy transcodes tagged as
lossless, bad containers, and 16-bit audio padded to 24-bit with zero bits.
It finds spectral cutoffs that betray a compressed origin and flags Hi-Res
files resampled from CD with no real content above 24 kHz.

Incomplete album repair detects ghost folders (a `cover.jpg` with no audio),
track sequence gaps, and truncated downloads. It fills the gaps from verified
sources — or reports what it could not find. It never guesses.

The audit writes `_FLAC_FALSOS_DETECTADOS.txt`. It never deletes or moves
your files.

### Keeping it organized

Every track lands in a strict hierarchy:

```
<Library>/<Genre>/<Artist>/[<Year>] <Album>/<Track>.flac
```

Configurable library root. Live collection metrics: cataloged artists,
audited albums, FLAC count, Hi-Res percentage. Zero background daemons —
the app runs when you open it and stops when you close it.

### The interface

True black OLED background. Gold accent. Inter typeface. Lucide SVG icons.
Custom modal dialogs instead of OS alerts. CSS animations. Responsive layout.

Built for dark rooms and critical listening sessions, not for screenshots.

PyQt6 + Qt WebEngine on Linux. pywebview on Windows. Same frontend, same
bridge API.

---

## Quick Start

**Requirements:** Python 3.10+, `ffmpeg` and `ffprobe` in PATH.

```bash
# Linux (Arch / CachyOS)
sudo pacman -S ffmpeg python-mutagen python-pyqt6 python-pyqt6-webengine qt6-webchannel

# Windows
pip install -r requirements.txt
```

**Configuration** — create `~/.config/totalflac-hi-res-engine/config.json`
(Linux) or `%APPDATA%\TotalFLAC Hi-Res Engine\config.json` (Windows):

```json
{
  "library_root": "/mnt/d/MUSICA",
  "quarantine_dir": "/mnt/d/_CUARENTENA_INCOMPLETAS",
  "lossless_inbox": "/mnt/d/MUSICA/_ENTRADA_DESCARGAS"
}
```

Environment variables override the file: `TOTALFLAC_LIBRARY`, `TOTALFLAC_CONFIG`,
`TOTALFLAC_STATS_CACHE`, `TOTALFLAC_LOSSLESS_INBOX`.

**Launch:**

```bash
python3 app.py
```

Or double-click `INICIAR_APP.sh` (Linux) / `INICIAR_APP.bat` (Windows).

**Desktop shortcut (Linux):**

```bash
./instalar_linux.sh
```

---

## Architecture

```
.
├── core/
│   ├── __init__.py          # version
│   ├── config.py            # cross-platform config, mtime cache
│   ├── engine.py            # download orchestrator, staging
│   ├── hires.py             # 7-provider Hi-Res engine, retry/backoff
│   ├── auditor.py           # acoustic verification, Vorbis tagging
│   └── lossless_sources.py  # Internet Archive / local inbox resolver
├── ui/
│   ├── index.html           # GUI layout
│   ├── style.css            # true black OLED + gold design system
│   ├── app.js               # frontend bridge controller
│   ├── icons.js             # 23 Lucide SVG icons
│   ├── qt_backend.py        # PyQt6 WebEngine backend
│   └── qt_bridge.js         # QWebChannel → pywebview shim
├── assets/
│   ├── icon.svg             # vinyl + gold waveform
│   ├── icon.ico             # multi-size Windows icon
│   └── icons/               # PNG set 16–512 px
├── data/
│   └── known_artists.json   # disambiguation catalog
├── tests/
│   └── test_totalflac.py    # unit tests (synthetic data)
├── _scripts_viejos/         # archived standalone scripts
├── app.py                   # entry point
├── requirements.txt
├── CHANGELOG.md
└── LICENSE                  # MIT
```

---

## License

[MIT](LICENSE)
