# 🎵 TotalFLAC Hi-Res Engine

[![Audio Quality](https://img.shields.io/badge/Quality-Strict%20FLAC%20%7C%20No%20Lossy%20Conversion-blue.svg)](#-calidad-real-y-fuentes-sin-pérdida)
[![Audited Integrity](https://img.shields.io/badge/FFmpeg%20Audit-0%20Errors%20Guaranteed-brightgreen.svg)](#-calidad-real-y-fuentes-sin-pérdida)
[![GUI](https://img.shields.io/badge/GUI-Linux%20Qt6%20%7C%20Windows%20WebView2-purple.svg)](#-modern-audiophile-desktop-gui)
[![Version](https://img.shields.io/badge/Version-3.0.0-blue.svg)](CHANGELOG.md)
[![Zero Daemons](https://img.shields.io/badge/Architecture-Zero%20Background%20Daemons-success.svg)](#zero-daemon-philosophy)
[![Player](https://img.shields.io/badge/Player-foobar2000%20Georgia--ReBORN-orange.svg)](#foobar2000-integration)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**TotalFLAC Hi-Res Engine** is an audiophile-grade library manager and **strict lossless FLAC downloader**. It only accepts native FLAC streams from legitimate sources — never Opus/AAC/MP3 transcodes — and verifies every track end-to-end with `ffmpeg` before it enters the vault. If no true lossless source exists for a track, the app reports it honestly and creates **no fake FLAC file**.

---

## 🎧 Calidad real y fuentes sin pérdida

* **Regla estricta**: solo entra audio en **FLAC nativo** (16-bit CD 44.1 kHz o 24-bit Hi-Res 48–192 kHz). Está prohibido convertir audio con pérdida a FLAC o “inflar” un archivo a 24-bit.
* **Fuentes automáticas**:
  1. **Carpeta local de entrada** (`lossless_inbox` / `TOTALFLAC_LOSSLESS_INBOX`, por defecto `<biblioteca>/_ENTRADA_DESCARGAS`): coloca ahí tus FLAC comprados (Bandcamp, Qobuz, 7digital, etc.) o copias de CD y el programa los importa, etiqueta y organiza.
  2. **Internet Archive**: solo ítems de la colección **Live Music Archive (`etree`)** o con licencia **Creative Commons / dominio público** y archivos FLAC reales.
* **Sin fuente lossless**: si la pista no está en una fuente permitida, se marca `Sin fuente FLAC sin pérdida` en la interfaz. No se descarga nada falso ni se usa YouTube como sustituto.
* **Etiquetas honestas**: cada archivo nuevo guarda `SOURCE_CODEC=FLAC`, `LOSSLESS_SOURCE` (proveedor), `SOURCE_URL` y `AUDIO_FIDELITY` con la resolución real. Los FLAC antiguos marcados con `SOURCE_CODEC=OPUS/AAC` ya no se dan por buenos y se reemplazan solo si se encuentra un FLAC nativo real.
* **Música comercial**: no existe una API gratuita y legítima que entregue FLAC/Hi-Res de todo el catálogo comercial. Para esos álbumes hay que aportar el FLAC comprado/ripeado a la carpeta de entrada.

### Motor Hi-Res opcional (Flacora)

La interfaz incluye un botón **Hi-Res** que se apoya en una instalación local opcional de **Flacora** (`~/Descargas/Flacora-1.0.9-linux-x64.AppImage`). TotalFLAC lo inicia de forma gestionada, se comunica con él por JSON-RPC sobre socket Unix y lo cierra al salir. Si el binario no está instalado, el botón queda desactivado y el resto de la aplicación sigue funcionando solo con FLAC nativo verificado. Las descargas de Flacora las gestiona esa aplicación externa con sus propias fuentes y controles de calidad, por lo que quedan fuera de la auditoría estricta del motor local.

---

## ✨ Key Features

* **Strict Real Lossless (No Transcoding)**:
  * ⭐ **Hi-Res Master (24-bit / 48–192 kHz)**: native FLAC preserved untouched.
  * 💿 **CD Lossless (16-bit / 44.1 kHz)**: native Red Book FLAC.
  * 🚫 **Zero lossy conversion**: Opus/AAC/MP3 are never encoded or relabeled as FLAC/Hi-Res.
* **Legitimate Lossless Sources**:
  * Internet Archive (`etree` live recordings authorized by artists, Creative Commons and public domain audio).
  * Local lossless inbox for user-owned FLAC purchases and CD rips.
* **Per-Track Performer & Collaborative Search**:
  * Resolves per-track guest and collaborative artists on split or multi-artist albums to guarantee 100% track retrieval rates.
* **Acoustic Integrity Gate & Automated Repair**:
  * Every audio file is audited on-the-fly with an end-to-end decode pass using `ffmpeg -v error -i <file> -f null -` and `ffprobe` (codec FLAC nativo). Files with corruption are discarded.
  * **Incomplete Album & Sequence Gap Detection**: Automatically detects albums with missing audio files, ghost cover-only folders (`cover.jpg` with 0 songs), numbering sequence gaps (e.g. tracks 1, 3, 4 present, 2 missing), and truncated/aborted downloads (`.part`, `.ytdl`, or truncated FLACs).
  * **Surgical Auto-Repair Engine**: Resolves metadata and downloads exclusively the missing songs directly into the album's folder, but only from verified native FLAC sources; if unavailable, it reports the track as `Sin fuente FLAC sin pérdida`.
* **Modern Desktop GUI (Linux Qt WebEngine & Windows Edge WebView2)**:
  * Misma interfaz en Linux (PyQt6 + Qt WebEngine) y Windows (pywebview).
  * Glassmorphism dark theme inspired by Spotify and audiophile hi-fi interfaces.
  * Interactive Discography Explorer with smart local library diffing and checkbox multi-selection.
  * Real-time download progress bar and per-track acoustic verification status badges (`💿 Lossless CD`, `⭐ Hi-Res Master`, or `❌ Sin fuente FLAC sin pérdida`).
  * 1000x1000 HD cover art previews and album metadata inspection.
  * Direct 1-click launcher for foobar2000 (Linux wine launcher or Windows exact path).
  * Real library statistics with cache; configurable library root via config file or environment variables.
  * Custom vinyl + amber wave icon (SVG, PNG 16–512 px, multi-size `.ico`).
* **Full Discography & Multi-Select Engine**:
  * Download complete discographies or select specific albums via interactive checkboxes with real-time library comparison (`✅ En Biblioteca` vs `⏳ Pendiente`).
* **Discography Anchoring & Homonym Protection**:
  * Cross-references Deezer and Spotify catalog IDs to prevent homonym collisions (e.g. Bobby Liebling's US Pentagram vs Turkish Pentagram).
* **Official HD Artwork & Vorbis Comments**:
  * Automatically fetches 1000x1000 pixel `cover.jpg` for every release.
  * Injects complete Vorbis Comments (`TITLE`, `ARTIST`, `ALBUM`, `DATE`, `TRACKNUMBER`, `TRACKTOTAL`, `GENRE`).
* **Zero Background Daemons**:
  * 100% on-demand. Al cerrar la aplicación también se detiene el subproceso gestionado de Flacora; no quedan procesos ni servicios residentes en Linux o Windows.
* **Strict Hierarchy Contract**:
  ```
  <Biblioteca>\<Género>\<Artista>\[<Año>] <Álbum>\<Pista:02d> - <Artista> - <Título>.flac
  ```
  Defaults to `D:\MUSICA` on Windows and to the configured `TOTALFLAC_LIBRARY` (or `~/MUSICA`) on Linux.

---

## 🏛️ Pipeline Architecture

```mermaid
flowchart TD
    A["Entrada: Enlace Spotify / Deezer o Texto"] --> B["Metadatos Oficiales + Carátula HD (Deezer API)"]
    B --> C["Búsqueda de FLAC nativo: Carpeta local + Internet Archive (etree / CC)"]
    C -- Sin fuente lossless --> X["No se crea archivo falso: estado 'Sin fuente FLAC sin pérdida'"]
    C -- Candidato FLAC --> D["Descarga Atómica a Staging"]
    D --> E["ffprobe: codec FLAC nativo + ffmpeg: 0 errores de decodificación"]
    E -- Errores / no FLAC --> C
    E -- 0 Errores --> F["Auditoría anti-FLAC-falso (etiquetas, 24-bit y espectro)"]
    F -- Falso / sospechoso --> C
    F -- Sin señales de pérdida --> H["Tags Vorbis + SOURCE_CODEC=FLAC + LOSSLESS_SOURCE"]
    H --> I["Movimiento Atómico a Carpeta Final de Género/Artista"]
    I --> J["Indexación Instantánea en foobar2000 Georgia-ReBORN"]
```

---

## 🖥️ Modern Audiophile Desktop GUI

Launch the desktop interface with a single double-click on **`INICIAR_APP.bat`** (Windows) or **`INICIAR_APP.sh`** (Linux), or execute `python app.py` / `python3 app.py`.

On Linux (CachyOS/KDE and other distributions) the app uses **PyQt6 + Qt WebEngine** through `QWebChannel`; on Windows it uses **pywebview**. Both backends expose the same `window.pywebview.api` bridge to the frontend.

![TotalFLAC Hi-Res Engine desktop interface](assets/ui-preview.png)

### Features:
1. **Search & Download Tab**:
   * Accepts Spotify album/track URLs, Deezer URLs, or plain text (`Artist - Album`).
   * Fetches official tracklists, release year, genre, and 1000x1000 artwork.
   * Real-time progress bar with per-track status badges (`⏳ Pendiente`, `⬇️ Descargando...`, `💿 Lossless CD 16-bit / 44.1 kHz`, `⭐ Hi-Res Master 24-bit`, or `❌ Sin fuente FLAC sin pérdida`).
   * Optional **Hi-Res** button backed by Flacora (external engine), with connection indicator and download log.
2. **Interactive Discography Explorer & Multi-Select Batch Downloader**:
   * Discover complete studio discographies with one click using the dedicated **`Discografía`** search button or by clicking any artist card in the Library Monitor.
   * **Smart Library Diffing**: Instantly compares online catalogs against your local music vault, marking existing albums as `✅ En Biblioteca` (with audited track counts) and pending releases as `⏳ Pendiente`.
   * **Interactive Checkbox Multi-Selection**: Select or deselect albums individually by clicking cards or checkboxes with real-time glow feedback.
   * **Batch Action Toolbar**: Includes `☑️ Marcar Todos` (Select All), `⬜ Desmarcar` (Clear All), and a live counter button `⚡ Descargar Seleccionados (X)` to queue and download only your chosen releases in sequence (solo pistas con FLAC sin pérdida real disponible).
   * **Per-Album Discrete Actions**: Quick-download buttons on each individual card to download single albums without leaving the discography view.
3. **Library Monitor Tab**:
   * Displays live metrics of your collection (cataloged artists, audited albums, FLAC track count, and Hi-Res percentage).
   * 1-Click Library Update button to detect new studio releases across all cataloged artists.
   * Quick-launch artist cards from the verified disambiguation catalog.
4. **Acoustic Audit Tab**:
   * Real-time verification log showing native FLAC validation and bit-depth status.
   * **`🔍 Auditar FLAC Falsos`**: detects `.flac` files that are really lossy-origin (`SOURCE_CODEC=OPUS/AAC/MP3`), bad containers, or fake 24-bit padded from 16-bit, and saves `_FLAC_FALSOS_DETECTADOS.txt` without deleting or moving any file.
5. **foobar2000 Integration**:
   * Integrated sidebar launcher for portable foobar2000 with Georgia-ReBORN theme.

---

## 🚀 Quick Start & Usage

### 1. Requirements

**Windows 10 / 11**
* Python 3.10+
* `ffmpeg` and `ffprobe` in system PATH
* Install dependencies:
  ```bash
  pip install -r requirements.txt
  ```
  (`requirements.txt` instala `mutagen` y `pywebview` en Windows; en Linux instala `PyQt6` y `PyQt6-WebEngine`. Para descargar desde Internet Archive solo hace falta conexión a internet; no se usa `yt-dlp` ni conversión de YouTube.)

**Linux (CachyOS / Arch-based, KDE Wayland tested)**
* Python 3.10+, `ffmpeg`/`ffprobe`, `mutagen`
  ```bash
  sudo pacman -S ffmpeg python-mutagen
  # PyQt6 + Qt WebEngine (solo si no están instalados)
  sudo pacman -S python-pyqt6 python-pyqt6-webengine qt6-webchannel
  ```
* Or install Python packages with pip:
  ```bash
  pip install --user -r requirements.txt
  ```
* Optional: foobar2000 via wine at `~/.local/bin/foobar2000` (overridable with `TOTALFLAC_PLAYER` or config `player`).

### 1.1 Configuration (Linux & Windows)

No hardcoded paths are required. Create `~/.config/totalflac-hi-res-engine/config.json` on Linux (or `%APPDATA%\TotalFLAC Hi-Res Engine\config.json` on Windows):

```json
{
  "library_root": "/mnt/d/MUSICA",
  "player": "/home/user/.local/bin/foobar2000",
  "quarantine_dir": "/mnt/d/_CUARENTENA_INCOMPLETAS",
  "lossless_inbox": "/mnt/d/MUSICA/_ENTRADA_DESCARGAS"
}
```

`lossless_inbox` puede ser una ruta o una lista de rutas. Si se omite, se usa `<biblioteca>/_ENTRADA_DESCARGAS`.

Environment variables override the file: `TOTALFLAC_LIBRARY`, `TOTALFLAC_CONFIG`, `TOTALFLAC_PLAYER`, `TOTALFLAC_STATS_CACHE`, `TOTALFLAC_LOSSLESS_INBOX` (varias rutas separadas por `:` en Linux o `;` en Windows).

Install desktop launchers and icons for the current user (no sudo):

```bash
./instalar_linux.sh              # instala iconos y lanzador .desktop en ~/.local/share
./instalar_linux.sh --desinstalar
```

### 2. Launch GUI (Recommended)
Double-click `INICIAR_APP.bat` or run:
```bash
python app.py
```

### 3. Complete Artist Discography Download (1-Click)
Double-click `DESCARGAR_DISCOGRAFIA.bat` or run:
```bash
python descargar_discografia.py "Acid Bath"
```
Or paste a Spotify/Deezer artist URL. Automatically resolves the entire studio discography, checks your library to skip existing albums, and downloads only tracks with verified native FLAC sources (Internet Archive or local inbox) with official 1000x1000 artwork. Tracks without a real lossless source are reported, never converted from lossy audio.

### 4. Interactive Single Release Download (1-Click)
Double-click `DESCARGAR_MUSICA.bat` or run:
```bash
python descargar_musica.py "Electric Wizard - Dopethrone"
```
Or pass a Spotify / Deezer URL. The engine handles metadata, HD artwork, downloading, auditing, tagging, and folder organization automatically.

### 5. Library Monitor & Automatic Updater (1-Click)
Double-click `ACTUALIZAR_BIBLIOTECA.bat` or run:
```bash
python actualizar_biblioteca.py
```
Scans all cataloged artist folders in parallel, discovers official new studio releases, downloads them only when a verified native FLAC lossless source exists, and logs updates.

### 6. Incomplete Album & Track Gap Repair (1-Click)
Double-click `REPARAR_INCOMPLETOS.bat` or run:
```bash
# Repair batch of 10 incomplete albums
python actualizar_biblioteca.py --reparar-incompletos --limite 10

# Repair all incomplete albums across the entire vault
python actualizar_biblioteca.py --reparar-incompletos

# Repair a specific artist
python actualizar_biblioteca.py --reparar-incompletos --artista "Accept"

# Audit only and generate _ALBUMES_INCOMPLETOS_DETECTADOS.txt
python actualizar_biblioteca.py --auditar
```
Detects ghost albums with only `cover.jpg`, sequence gaps (e.g. tracks 1, 3 present, 2 missing), and truncated downloads, and downloads only the missing tracks directly into their official library folders when a real lossless source is available.

### 7. Audit Fake FLACs (lossy transcodes / fake Hi-Res)
```bash
# Full spectral audit of the configured library (tags + spectrum + fake 24-bit)
python3 auditar_flac_falsos.py

# Fast tag/container/24-bit audit only
python3 auditar_flac_falsos.py --rapido

# Audit a specific folder and print JSON (no report file)
python3 auditar_flac_falsos.py --ruta "/ruta/a/carpeta" --json --sin-informe
```
Detects:
* FLAC files tagged with lossy origin (`SOURCE_CODEC=OPUS/AAC/MP3/...` or `AUDIO_FIDELITY` with streaming/transcode markers).
* `.flac` files that are not a real FLAC container.
* 24-bit FLAC files whose lower bits are all zero (16-bit padded to 24-bit).
* Untagged lossy transcodes with a hard spectral cutoff (e.g. ~16–20 kHz) and fake Hi-Res resampled from CD/48 kHz with no real content above 24 kHz.

The audit **never deletes or moves files**. It writes `_FLAC_FALSOS_DETECTADOS.txt` and exits with code `1` if anything is flagged. Downloaded tracks are also checked automatically with the same detector before entering the library.

### 8. Run Tests (synthetic data only)
```bash
python3 -m unittest discover -s tests -v
```
The suite builds throwaway FLAC albums in a temporary directory and never reads real music files.

---

## 📁 Repository Structure

```
.
├── core/
│   ├── __init__.py             # Version (3.0.0)
│   ├── config.py               # Cross-platform config & derived paths
│   ├── auditor.py              # Acoustic verification, integrity audit & Vorbis tagging
│   ├── lossless_sources.py     # Internet Archive / local inbox native FLAC resolver
│   ├── flacora.py              # Optional managed Flacora Hi-Res engine (JSON-RPC)
│   └── engine.py               # Strict lossless downloader & staging manager
├── data/
│   └── known_artists.json      # Disambiguation catalog for homonyms
├── ui/
│   ├── index.html              # Desktop GUI interface layout
│   ├── style.css               # Glassmorphism dark theme styling
│   ├── app.js                  # Frontend bridge controller
│   └── qt_bridge.js            # QWebChannel -> window.pywebview.api shim (Linux Qt)
├── assets/
│   ├── icon.svg                # Vinyl + amber wave icon source
│   ├── icon.ico                # Multi-size Windows icon (16–256 px)
│   ├── icon-preview.png        # Light/dark size preview sheet
│   └── icons/                  # PNG icons 16–512 px
├── tests/
│   └── test_totalflac.py       # Unit tests with synthetic libraries
├── app.py                      # Desktop GUI application (PyQt6 WebEngine / pywebview)
├── INICIAR_APP.bat / .sh       # 1-click GUI desktop launcher
├── DESCARGAR_DISCOGRAFIA.bat / .sh
├── descargar_discografia.py    # Complete discography downloader script
├── ACTUALIZAR_BIBLIOTECA.bat / .sh
├── actualizar_biblioteca.py    # Library updater & incomplete repair script
├── auditar_flac_falsos.py      # Fake FLAC audit CLI (tags + spectrum + fake 24-bit)
├── REPARAR_INCOMPLETOS.bat / .sh
├── DESCARGAR_MUSICA.bat / .sh
├── descargar_musica.py         # Interactive CLI downloader script
├── PROCESAR_DESCARGAS.bat / .sh
├── procesar_descargas.py       # Download processor & quarantine reconciliation
├── instalar_linux.sh           # User-level desktop entry + icon installer
├── requirements.txt            # Python dependencies (per platform)
├── CHANGELOG.md                # Version history
├── .gitignore                  # Audio, images, cache & local exclusion rules
└── LICENSE                     # MIT License
```

---

## 📄 License
This project is open-source under the [MIT License](LICENSE).
