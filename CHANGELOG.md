# Changelog

## 3.0.0 — 2026-12-24

Native multi-provider Hi-Res engine, consolidated backend, and professional redesign.

### Added
- **Native Hi-Res engine** (`core/hires.py`): 7-provider fallback chain (Apollo, Ares, Hades via Deezer; odesli, Apollo via Tidal/Qobuz; Triton, Nereus via Tidal). Retry with exponential backoff for rate-limited APIs. No external processes.
- **Frontend redesign**: true black OLED theme (`#000000`) with gold accent (`#C8A960`), Inter typeface, 23 Lucide SVG icons replacing all emoji iconography, custom modal dialogs replacing native `alert()`/`confirm()`, CSS animations, responsive layout.
- **Qt backend extraction**: `ui/qt_backend.py` (ConsolePage, QtWindow) separated from `app.py`.
- **Icon redesign**: vinyl disc with gold waveform bars on true black background. SVG source, PNG set 16-512 px, multi-size `.ico`.
- **Config caching**: `core/config.py` caches parsed config with mtime invalidation.

### Changed
- **Backend consolidated**: `core/flacora.py` removed. All download logic lives in `core/engine.py` and `core/hires.py`. The download worker always uses `hires.download_track()`.
- **Scripts archived**: `descargar_discografia.py`, `descargar_musica.py`, `auditar_flac_falsos.py`, `procesar_descargas.py`, and others moved to `_scripts_viejos/`. The GUI handles all operations.
- **41 inline styles** moved to named CSS classes. Five button variants consolidated into `.btn` base with `--primary`, `--secondary`, `--danger`, `--ghost` modifiers.
- **Fidelity labels** no longer use emoji. `Hi-Res Master 24-bit / 96.0 kHz` instead of emoji-prefixed strings.
- `app.py` reduced from 928 to 828 lines.
- Rebranded from SpotiFLAC to TotalFLAC: environment variables (`TOTALFLAC_*`), config path, desktop entries, User-Agent.

### Removed
- Flacora integration (`core/flacora.py`, JSON-RPC socket, managed subprocess). Replaced by the native engine.
- foobar2000 launcher button. The app manages audio files, not playback.
- Header badges ("Solo FLAC sin perdida real", "ffmpeg 0 Errores"). The quality policy is enforced in code, not advertised in the UI.

## 2.1.0 — 2026-12-22

Strict real-lossless download engine. No lossy-to-FLAC conversion.

### Added
- **Real lossless engine** (`core/lossless_sources.py` + `core/engine.py`): downloads native FLAC from Internet Archive (`etree` / Creative Commons / public domain) and imports user-owned FLAC from local inbox. Verification with `ffprobe` (native FLAC codec) and full `ffmpeg` decode (0 errors) before acceptance.
- **Traceability tags**: `SOURCE_CODEC=FLAC`, `LOSSLESS_SOURCE`, `SOURCE_URL`, `AUDIO_FIDELITY` with real resolution (16-bit CD or 24-bit Hi-Res).
- **Fake FLAC audit** (`core/auditor.py`, `auditar_flac_falsos.py`, GUI button): detects lossy-origin tags, non-FLAC containers, 16-bit padded to 24-bit, spectral cutoffs from untagged transcodes, and fake Hi-Res resampled without real content above 24 kHz. Writes `_FLAC_FALSOS_DETECTADOS.txt`. Never deletes or moves files.
- 40 automated tests covering rejection of tagged and untagged transcodes, fake Hi-Res detection, local import, Internet Archive filtering, audit CLI.

### Changed
- The engine no longer uses YouTube/`yt-dlp` or converts Opus/AAC/MP3 to FLAC. If no native FLAC exists, the track is reported as unavailable — no file is created.
- Honest download summaries: an album counts as complete only when all tracks are verified lossless. Interface and CLI show `0/N` when no source exists.
- `requirements.txt` without `yt-dlp`.

## 2.0.0 — 2026-12-22

First cross-platform release (Linux + Windows). Zero background daemons.

### Added
- **Native Linux interface**: PyQt6 + Qt WebEngine (`QWebChannel`) with `ui/qt_bridge.js` bridge. Windows keeps `pywebview`.
- **Cross-platform config** (`core/config.py`): JSON file at `~/.config/totalflac-hi-res-engine/config.json` (Linux) or `%APPDATA%\TotalFLAC Hi-Res Engine\config.json` (Windows). Environment variables: `TOTALFLAC_LIBRARY`, `TOTALFLAC_CONFIG`, `TOTALFLAC_PLAYER`, `TOTALFLAC_STATS_CACHE`. All paths derived from configured library root.
- **Custom icon**: vinyl with amber wave. SVG, PNG 16-512 px, multi-size `.ico`.
- Linux shell launchers and `instalar_linux.sh` desktop entry installer.
- Automated tests with synthetic libraries (no real music files).
- Threaded album downloads with `onTrackProgress` / `onDownloadComplete` events.
- Library statistics with cache.

### Fixed
- Audit accuracy: mandatory cover art, sequence gap detection, truncated track detection, ghost album detection, correct handling of untagged native FLAC.
- Library monitor: incomplete albums registered as known (no longer reappear as new releases).
- Discography: `record_type` filter (albums/EPs only), deduplication preserving `(Part 1)` / `(Part 2)`, safe local folder matching.
- Quarantine: `reconcile_quarantine` moves files to `_CUARENTENA_RESUELTA` instead of deleting.
- Interface: apostrophes and quotes in titles no longer break buttons. Dynamic paths and statistics. Clean shutdown.

## 1.0.0

Initial Windows release: Hi-Res/Lossless download, ffmpeg audit, Vorbis tagging, PyWebView GUI, library monitor, incomplete album repair.
