r"""
TotalFLAC Hi-Res Engine - Audiophile Desktop GUI
================================================
Interfaz de escritorio multiplataforma:
* Linux (CachyOS/KDE y otras): PyQt6 + Qt WebEngine (QtWebChannel).
* Windows: pywebview (Edge WebView2) si está disponible.
* Restricción estricta: cero demonios; al cerrar la ventana termina todo.
"""

import json
import os
import re
import sys
import threading
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path

# Salida UTF-8 en consola Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from core import __version__, config
from core.engine import (
    fetch_deezer_metadata,
    download_cover,
    download_single_track,
    sanitize_filename,
)
from core.auditor import compute_library_stats
from core import hires

try:
    import webview  # pywebview (Windows / opcional)
except ImportError:
    webview = None

try:
    from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal, pyqtSlot
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWebChannel import QWebChannel
    from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineScript, QWebEngineSettings
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    from PyQt6.QtWidgets import QApplication
    HAS_QT = True
except ImportError:
    HAS_QT = False

    class QObject:  # type: ignore
        def __init__(self, *args, **kwargs):
            pass

    def pyqtSlot(*args, **kwargs):  # type: ignore
        def decorator(fn):
            return fn
        return decorator

    class _FallbackSignal:
        def __init__(self):
            self._callbacks = []

        def connect(self, callback):
            self._callbacks.append(callback)

        def emit(self, *args):
            for callback in list(self._callbacks):
                callback(*args)

    def pyqtSignal(*args, **kwargs):  # type: ignore
        return _FallbackSignal()


def detect_genre_for_artist(artist_name):
    r"""
    Resuelve la carpeta de género para un artista usando:
    1. data/known_artists.json (o .memory/known_artists.json).
    2. Carpetas existentes de la biblioteca.
    3. Respaldo: Doom & Stoner Metal.
    """
    known_file = Path(config.get_known_artists_file())
    if known_file.exists():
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

    root = str(config.get_library_root())
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        entries = []
    for item in entries:
        genre_path = os.path.join(root, item)
        if os.path.isdir(genre_path) and not item.startswith(("_", ".")):
            if os.path.exists(os.path.join(genre_path, artist_name)):
                return item

    return "Doom & Stoner Metal"


class TotalFLACBridge(QObject):
    js_message = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self._window = None
        self._qt_backend = False
        self._current_album = None
        self._deezer_downloading = False
        self._hires_downloading = False
        if HAS_QT:
            self.js_message.connect(self._eval_js)

    def set_window(self, window):
        self._window = window

    # ------------------------------------------------------------------
    # Comunicación con JavaScript
    # ------------------------------------------------------------------
    @pyqtSlot(str)
    def _eval_js(self, script):
        if self._window is None:
            return
        try:
            self._window.evaluate_js(script)
        except Exception as exc:
            print(f"[!] No se pudo ejecutar JS en la ventana: {exc}", file=sys.stderr)

    def _emit_js(self, script):
        """Emite JS de forma segura desde cualquier hilo."""
        if self._qt_backend and HAS_QT:
            self.js_message.emit(script)
        elif self._window is not None:
            try:
                self._window.evaluate_js(script)
            except Exception as exc:
                print(f"[!] No se pudo emitir JS: {exc}", file=sys.stderr)

    # ------------------------------------------------------------------
    # Búsqueda y descarga
    # ------------------------------------------------------------------
    @pyqtSlot(str, result="QVariant")
    def search(self, query):
        """Resuelve metadatos desde Deezer API o URL de Spotify."""
        query = str(query).strip()
        if not query:
            return {"success": False, "error": "Búsqueda vacía."}

        deezer_id_match = re.search(r'deezer\.com/(?:[a-zA-Z-]+/)?album/(\d+)', query)
        if deezer_id_match:
            raw = fetch_deezer_metadata(deezer_id_match.group(1), is_album_id=True)
        elif query.isdigit():
            raw = fetch_deezer_metadata(query, is_album_id=True)
        elif "spotify.com" in query:
            try:
                req = urllib.request.Request(
                    query,
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
                )
                with urllib.request.urlopen(req, timeout=8) as resp:
                    html = resp.read().decode("utf-8", errors="ignore")
                    m = re.search(r'<meta property="og:title" content="([^"]+)"', html)
                    artist_m = re.search(
                        r'<meta property="music:musician_description" content="([^"]+)"',
                        html,
                    )
                    if m:
                        title_clean = m.group(1).replace("&amp;", "&")
                        artist_clean = artist_m.group(1) if artist_m else ""
                        search_term = f"{artist_clean} {title_clean}".strip()
                        raw = fetch_deezer_metadata(search_term)
                    else:
                        raw = None
            except Exception as e:
                print(f"[!] Error resolviendo Spotify: {e}")
                raw = None
        else:
            raw = fetch_deezer_metadata(query)

        if not raw:
            return {"success": False, "error": f"No se encontró álbum para '{query}'"}

        artist = raw.get("artist", {}).get("name", "Artista Desconocido")
        title = raw.get("title", "Álbum Desconocido")
        year = raw.get("release_date", "2026")[:4] if raw.get("release_date") else "2026"
        cover_xl = raw.get("cover_xl") or raw.get("cover_big") or raw.get("cover_medium") or ""
        genre = detect_genre_for_artist(artist)

        raw_tracks = raw.get("tracks", {}).get("data", [])
        tracks = []
        for i, t in enumerate(raw_tracks):
            t_artist = t.get("artist", {})
            tracks.append({
                "track_position": t.get("track_position", i + 1),
                "title": t.get("title", f"Pista {i + 1}"),
                "duration": t.get("duration", 0),
                "artist": t_artist if isinstance(t_artist, dict) else {},
                "deezer_id": t.get("id"),
            })

        self._current_album = {
            "artist": artist,
            "title": title,
            "year": year,
            "genre": genre,
            "cover_xl": cover_xl,
            "tracks": tracks,
        }
        return {"success": True, "album": self._current_album}

    @pyqtSlot(result="QVariant")
    def download_current_album(self):
        """
        Inicia la descarga del álbum actual en un hilo aparte para no congelar
        la interfaz. El resultado final se notifica con window.onDownloadComplete.
        """
        if self._deezer_downloading:
            return {"success": False, "error": "Ya hay una descarga Deezer en curso."}
        if not self._current_album or not self._current_album.get("tracks"):
            return {"success": False, "error": "No hay álbum seleccionado."}

        album_snapshot = dict(self._current_album)
        self._deezer_downloading = True
        threading.Thread(
            target=self._download_album_worker,
            args=(album_snapshot,),
            daemon=True,
        ).start()
        return {"success": True, "started": True}

    def _download_album_worker(self, alb):
        result = {"success": False, "error": "Descarga sin finalizar."}
        try:
            artist = alb["artist"]
            album_title = alb["title"]
            year = alb["year"]
            genre = alb["genre"]
            tracks = alb["tracks"]
            total = len(tracks)

            clean_alb = sanitize_filename(album_title)
            clean_art = sanitize_filename(artist)
            target_dir = os.path.join(
                str(config.get_library_root()), genre, clean_art,
                f"[{year}] {clean_alb}"
            )
            os.makedirs(target_dir, exist_ok=True)

            cover_url = alb.get("cover_xl")
            if cover_url:
                cover_path = os.path.join(target_dir, "cover.jpg")
                if not os.path.exists(cover_path):
                    download_cover(cover_url, cover_path)

            completed = 0
            failed = 0
            for idx, t in enumerate(tracks):
                t_title = t.get("title", "")
                deezer_id = t.get("deezer_id")
                pct = int((idx / total) * 100)

                self._emit_js(
                    "window.onTrackProgress("
                    f"{idx}, {total}, 'downloading', '', {pct});"
                )

                if deezer_id and hires.is_available():
                    track_url = f"https://www.deezer.com/track/{deezer_id}"
                    try:
                        res = hires.download_track(track_url, target_dir)
                        success = res["success"]
                        label = res.get("quality", "") if success else res.get("error", "")[:80]
                    except Exception as e:
                        success = False
                        label = str(e)[:80]
                else:
                    pos = t.get("track_position", idx + 1)
                    t_artist = t.get("artist", {}).get("name") if isinstance(t.get("artist"), dict) else None
                    success, label = download_single_track(
                        artist, album_title, t_title, pos, total, year, genre,
                        target_dir, track_artist=t_artist,
                    )

                end_pct = int(((idx + 1) / total) * 100)
                if success:
                    completed += 1
                    self._emit_js(
                        "window.onTrackProgress("
                        f"{idx}, {total}, 'completed', {json.dumps(str(label))}, {end_pct});"
                    )
                else:
                    failed += 1
                    self._emit_js(
                        "window.onTrackProgress("
                        f"{idx}, {total}, 'failed', {json.dumps(str(label))}, {end_pct});"
                    )

            result = {
                "success": total > 0 and completed == total and failed == 0,
                "completed": completed,
                "failed": failed,
                "total": total,
            }
            if not result["success"]:
                if completed == 0:
                    result["error"] = "Sin fuente FLAC sin pérdida real para ninguna pista"
                else:
                    result["error"] = (
                        f"Parcial: {completed}/{total} pistas en FLAC sin pérdida "
                        f"({failed} sin fuente lossless)"
                    )
        except Exception as exc:
            result = {"success": False, "error": str(exc)}
        finally:
            self._deezer_downloading = False
            self._emit_js(f"window.onDownloadComplete({json.dumps(result)});")

    # ------------------------------------------------------------------
    # Reproductor y biblioteca
    # ------------------------------------------------------------------
    @pyqtSlot(result="QVariant")
    def open_foobar(self):
        """Lanza el reproductor configurado (foobar2000 en Linux vía Wine o nativo)."""
        cmd = config.get_player_command()
        if not cmd:
            return {
                "success": False,
                "error": "No se encontró foobar2000. Configura 'player' en config.json.",
            }
        try:
            subprocess.Popen(cmd)
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": str(e)}

    @pyqtSlot(result="QVariant")
    def scan_library(self):
        """Ejecuta el monitor de biblioteca bajo demanda, en proceso separado."""
        script = Path(__file__).resolve().parent / "actualizar_biblioteca.py"
        if not script.exists():
            return {"success": False, "error": "actualizar_biblioteca.py no encontrado."}
        try:
            subprocess.Popen([sys.executable, str(script)])
            return {
                "success": True,
                "message": "Monitor de biblioteca ejecutándose en proceso separado.",
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    @pyqtSlot(str, result="QVariant")
    def get_artist_discography(self, query):
        """Descubre la discografía del artista en Deezer y compara con la biblioteca local."""
        from descargar_discografia import (
            resolve_artist_id,
            get_artist_albums,
            find_existing_album_folder,
            is_album_complete,
        )

        artist_name, artist_id = resolve_artist_id(str(query))
        if not artist_id:
            return {"success": False, "error": f"No se encontró artista oficial para '{query}'"}

        genre = detect_genre_for_artist(artist_name)
        clean_art = sanitize_filename(artist_name)
        artist_dir = os.path.join(str(config.get_library_root()), genre, clean_art)
        raw_albums = get_artist_albums(artist_id)

        albums_res = []
        for a in raw_albums:
            title = a.get("title", "Desconocido")
            year = a.get("release_date", "2026")[:4]
            existing = find_existing_album_folder(artist_dir, title)
            complete, track_count = is_album_complete(existing) if existing else (False, 0)
            albums_res.append({
                "id": a.get("id"),
                "title": title,
                "year": year,
                "type": a.get("record_type", "album").upper(),
                "cover": a.get("cover_xl") or a.get("cover_big") or a.get("cover_medium") or "",
                "already_downloaded": complete,
                "local_tracks": track_count,
            })

        return {
            "success": True,
            "artist": artist_name,
            "artist_id": artist_id,
            "genre": genre,
            "albums": albums_res,
        }

    @pyqtSlot(result="QVariant")
    def pick_folder(self):
        """Abre un diálogo nativo para elegir carpeta."""
        if HAS_QT:
            from PyQt6.QtWidgets import QFileDialog
            folder = QFileDialog.getExistingDirectory(
                None, "Elegir carpeta para auditar",
                str(config.get_library_root()),
            )
            return {"success": bool(folder), "path": folder or ""}
        return {"success": False, "error": "Solo disponible con Qt."}

    @pyqtSlot(str, result="QVariant")
    def run_audit(self, audit_path=""):
        """Ejecuta la auditoría de integridad — corre en hilo aparte."""
        root = str(audit_path).strip() if audit_path else str(config.get_library_root())
        threading.Thread(target=self._integrity_audit_worker, args=(root,), daemon=True).start()
        return {"success": True, "started": True}

    def _integrity_audit_worker(self, root):
        try:
            from core.auditor import audit_library_integrity, save_audit_report
            self._emit_js(f"window.onAuditProgress({json.dumps(f'Auditando integridad de {root}...')});")
            res = audit_library_integrity(root, check_audio_samples=False)
            save_audit_report(res)
            self._update_stats_cache()
            payload = {
                "success": True,
                "total_artists": res["total_artists"],
                "total_albums": res["total_albums"],
                "complete_albums": res["complete_albums_count"],
                "incomplete_count": len(res["incomplete_albums"]),
                "partial_count": len(res["partial_albums"]),
                "corrupted_count": len(res["corrupted_tracks"]),
                "sample_incompletes": res["incomplete_albums"][:30],
            }
            self._emit_js(f"window.onIntegrityResult({json.dumps(payload)});")
        except Exception as e:
            self._emit_js(f"window.onIntegrityResult({json.dumps({'success': False, 'error': str(e)})});")


    @pyqtSlot(str, result="QVariant")
    def audit_fake_flacs(self, audit_path=""):
        """Auditoría rápida de FLAC falsos — corre en hilo aparte."""
        root = str(audit_path).strip() if audit_path else str(config.get_library_root())
        threading.Thread(target=self._audit_fakes_worker, args=(root,), daemon=True).start()
        return {"success": True, "started": True}

    def _audit_fakes_worker(self, root):
        try:
            from core.auditor import audit_fake_flacs, save_fake_flac_report

            def on_progress(count):
                self._emit_js(
                    f"window.onAuditProgress({json.dumps(f'Revisando... {count} FLACs')});"
                )

            self._emit_js(f"window.onAuditProgress({json.dumps(f'Auditando {root}...')});")
            res = audit_fake_flacs(root, deep=False, progress_callback=on_progress)
            report_path = save_fake_flac_report(res)
            payload = {
                "success": True,
                "total_flac": res["total_flac"],
                "ok_count": res["ok_count"],
                "fake_count": res["fake_count"],
                "suspicious_count": res["suspicious_count"],
                "error_count": res["error_count"],
                "report_path": report_path or "",
                "sample_fakes": res["fake_flacs"][:20],
                "sample_suspicious": res["suspicious_flacs"][:20],
            }
            self._emit_js(f"window.onFakeFlacResult({json.dumps(payload)});")
        except Exception as e:
            self._emit_js(f"window.onFakeFlacResult({json.dumps({'success': False, 'error': str(e)})});")


    @pyqtSlot(int, result="QVariant")
    def repair_incomplete_albums(self, limit=10):
        """Inicia la reparación bajo demanda de álbumes incompletos."""
        script = Path(__file__).resolve().parent / "actualizar_biblioteca.py"
        if not script.exists():
            return {"success": False, "error": "actualizar_biblioteca.py no encontrado."}
        try:
            cmd = [sys.executable, str(script), "--reparar-incompletos"]
            if limit and int(limit) > 0:
                cmd.extend(["--limite", str(int(limit))])
            subprocess.Popen(cmd)
            lim_text = f"lote de {limit}" if limit and int(limit) > 0 else "todos los"
            return {
                "success": True,
                "message": f"Reparación iniciada para {lim_text} álbumes incompletos en proceso separado.",
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    # ------------------------------------------------------------------
    # Catálogo y estadísticas reales
    # ------------------------------------------------------------------
    @pyqtSlot(result="QVariant")
    def get_known_artists(self):
        """Devuelve el catálogo de artistas conocidos."""
        known_file = Path(config.get_known_artists_file())
        if known_file.exists():
            try:
                with open(known_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    return data if isinstance(data, dict) else {}
            except Exception:
                return {}
        return {}

    @staticmethod
    def _format_stats(stats):
        return {
            "artists": str(stats.get("artists", 0)),
            "albums": str(stats.get("albums", 0)),
            "tracks": str(stats.get("tracks", 0)),
            "flac_tracks": str(stats.get("flac_tracks", 0)),
            "hires_tracks": str(stats.get("hires_tracks", 0)),
            "hires_pct": str(stats.get("hires_pct", "0.0")),
            "genres": str(stats.get("genres", 0)),
            "covers_pct": str(stats.get("covers_pct", "0.0")),
        }

    @staticmethod
    def _read_stats_cache(root):
        cache_file = Path(config.get_stats_cache_file())
        try:
            if cache_file.exists():
                with open(cache_file, "r", encoding="utf-8") as f:
                    cached = json.load(f)
                if cached.get("root") == root and isinstance(cached.get("stats"), dict):
                    return cached["stats"]
        except Exception:
            pass
        return None

    @staticmethod
    def _write_stats_cache(root, stats):
        cache_file = Path(config.get_stats_cache_file())
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump({"root": root, "stats": stats}, f, ensure_ascii=False)
        except Exception as exc:
            print(f"[!] No se pudo guardar la caché de estadísticas: {exc}", file=sys.stderr)

    def _update_stats_cache(self):
        root = str(config.get_library_root())
        stats = compute_library_stats(root)
        self._write_stats_cache(root, stats)
        return stats

    def _refresh_stats_worker(self):
        try:
            stats = self._update_stats_cache()
            payload = self._format_stats(stats)
            self._emit_js(f"window.onLibraryStats({json.dumps(payload)});")
        except Exception as exc:
            print(f"[!] Error calculando estadísticas: {exc}", file=sys.stderr)

    @pyqtSlot(result="QVariant")
    def get_library_stats(self):
        """
        Devuelve estadísticas reales. Si existe caché válida la usa al instante;
        si no, calcula en segundo plano y avisa con window.onLibraryStats.
        """
        root = str(config.get_library_root())
        cached = self._read_stats_cache(root)
        if cached is not None:
            return self._format_stats(cached)
        threading.Thread(target=self._refresh_stats_worker, daemon=True).start()
        return {
            "pending": True,
            "artists": "…",
            "albums": "…",
            "tracks": "…",
            "flac_tracks": "…",
            "hires_tracks": "…",
            "hires_pct": "…",
            "genres": "…",
            "covers_pct": "…",
        }

    @pyqtSlot(result="QVariant")
    def get_runtime_info(self):
        player_cmd = config.get_player_command()
        return {
            "version": __version__,
            "library_root": str(config.get_library_root()),
            "player": " ".join(player_cmd) if player_cmd else "No encontrado",
            "backend": "qt" if self._qt_backend else "pywebview",
            "platform": sys.platform,
        }

    # ------------------------------------------------------------------
    # Motor Hi-Res nativo (multi-proveedor: Deezer, Tidal, Qobuz)
    # ------------------------------------------------------------------
    @pyqtSlot(result="QVariant")
    def hires_status(self):
        return hires.apollo_status()

    @pyqtSlot(str, result="QVariant")
    def hires_search(self, artist_name):
        artist_name = str(artist_name).strip()
        if not artist_name:
            return {"success": False, "error": "Nombre de artista vacío."}
        try:
            artists = hires.search_artist(artist_name)
            if not artists:
                return {"success": False, "error": f"No se encontró «{artist_name}» en Deezer."}
            artist = artists[0]
            albums = hires.get_discography(artist["id"])
            return {
                "success": True,
                "artist": artist,
                "albums": albums,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    @pyqtSlot(str, result="QVariant")
    def hires_download(self, artist_name):
        if self._hires_downloading:
            return {"success": False, "error": "Ya hay una descarga Hi-Res en curso."}
        artist_name = str(artist_name).strip()
        if not artist_name:
            return {"success": False, "error": "Nombre de artista vacío."}

        genre = detect_genre_for_artist(artist_name)
        output_dir = os.path.join(
            str(config.get_library_root()),
            genre,
            sanitize_filename(artist_name),
        )
        self._hires_downloading = True
        threading.Thread(
            target=self._hires_download_worker,
            args=(artist_name, output_dir),
            daemon=True,
        ).start()
        return {"success": True, "started": True}

    def _hires_download_worker(self, artist_name, output_dir):
        result = {"success": False, "error": "Descarga sin finalizar."}
        try:
            def on_progress(msg):
                self._emit_js(f"window.onHiresProgress({json.dumps(msg)});")
            res = hires.download_artist_discography(
                artist_name, output_dir, on_progress=on_progress,
            )
            deezer_404s = res.get("deezer_404_count", 0)
            result = {
                "success": res["tracks_ok"] > 0,
                "artist": res["artist"],
                "albums_total": res["albums_total"],
                "tracks_total": res["tracks_total"],
                "tracks_ok": res["tracks_ok"],
                "tracks_failed": res["tracks_failed"],
                "deezer_blocked": deezer_404s > res["tracks_total"] * 0.8,
            }
            if res["tracks_ok"] == 0:
                if deezer_404s > 0:
                    result["error"] = (
                        f"«{artist_name}» no disponible en Deezer ({deezer_404s} tracks con restricción regional). "
                        "Usa un enlace directo de Tidal o Qobuz."
                    )
                else:
                    result["error"] = res.get("error", f"No se pudo descargar nada de «{artist_name}».")
        except Exception as exc:
            result = {"success": False, "error": str(exc)}
        finally:
            self._hires_downloading = False
            self._emit_js(f"window.onHiresComplete({json.dumps(result)});")

    @pyqtSlot(str, result="QVariant")
    def repair_fake_flacs(self, audit_path=""):
        """Audita FLACs falsos y reemplaza con FLAC real vía Hi-Res."""
        if self._hires_downloading:
            return {"success": False, "error": "Ya hay una descarga Hi-Res en curso."}
        self._hires_downloading = True
        root = str(audit_path).strip() if audit_path else str(config.get_library_root())
        threading.Thread(target=self._repair_fakes_worker, args=(root,), daemon=True).start()
        return {"success": True, "started": True}

    def _repair_fakes_worker(self, root):
        result = {"success": False, "error": "Reparación sin finalizar."}
        try:
            from core.auditor import audit_fake_flacs

            def audit_progress(count):
                self._emit_js(f"window.onHiresProgress({json.dumps(f'Auditando... {count} FLACs revisados')});")

            self._emit_js(f"window.onHiresProgress({json.dumps(f'Auditando {root} para detectar FLAC falsos...')});")
            audit_res = audit_fake_flacs(
                root, deep=False, progress_callback=audit_progress,
            )
            fakes = audit_res.get("fake_flacs", [])
            suspicious = audit_res.get("suspicious_flacs", [])
            all_bad = fakes + suspicious

            if not all_bad:
                result = {
                    "success": True,
                    "total": 0, "repaired": 0, "failed": 0,
                    "message": f"No se encontraron FLAC falsos ({audit_res['total_flac']} revisados).",
                }
                self._emit_js(f"window.onHiresProgress({json.dumps(result['message'])});")
            else:
                self._emit_js(f"window.onHiresProgress({json.dumps(f'Encontrados {len(fakes)} falsos y {len(suspicious)} sospechosos. Reparando...')});")

                def on_progress(msg):
                    self._emit_js(f"window.onHiresProgress({json.dumps(msg)});")

                repair_res = hires.repair_fake_flacs(all_bad, on_progress=on_progress)
                result = {
                    "success": repair_res["repaired"] > 0,
                    "total": repair_res["total"],
                    "repaired": repair_res["repaired"],
                    "failed": repair_res["failed"],
                    "tracks_ok": repair_res["repaired"],
                    "tracks_failed": repair_res["failed"],
                    "tracks_total": repair_res["total"],
                    "artist": "Reparación FLAC",
                    "albums_total": 0,
                }
        except Exception as exc:
            result = {"success": False, "error": str(exc)}
        finally:
            self._hires_downloading = False
            self._emit_js(f"window.onHiresComplete({json.dumps(result)});")

    @pyqtSlot(result="QVariant")
    def close_app(self):
        try:
            if self._window is not None:
                if hasattr(self._window, "destroy"):
                    self._window.destroy()
                elif hasattr(self._window, "close"):
                    self._window.close()
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": str(e)}


# ----------------------------------------------------------------------
# Backend PyQt6 + Qt WebEngine (Linux)
# ----------------------------------------------------------------------
if HAS_QT:
    class _ConsolePage(QWebEnginePage):
        def javaScriptConsoleMessage(self, level, message, lineNumber, sourceID):
            print(f"[JS:{level.name}] {message} ({sourceID}:{lineNumber})", file=sys.stderr)

    class QtWindow:
        def __init__(self, bridge, title, html_path, width=1180, height=780):
            self._bridge = bridge
            self._app = QApplication.instance() or QApplication(sys.argv[:1])
            self._app.setApplicationName("TotalFLAC Hi-Res Engine")
            self._app.setApplicationVersion(__version__)
            app_icon = (
                Path(__file__).resolve().parent
                / "assets"
                / "icons"
                / "totalflac-hi-res-engine-256.png"
            )
            if app_icon.exists():
                icon = QIcon(str(app_icon))
                self._app.setWindowIcon(icon)
            else:
                icon = None
            self._view = QWebEngineView()
            if icon is not None:
                self._view.setWindowIcon(icon)
            self._view.setWindowTitle(title)
            self._view.resize(width, height)
            self._view.setMinimumSize(960, 640)

            self._page = _ConsolePage(self._view)
            self._view.setPage(self._page)
            settings = self._page.settings()
            settings.setAttribute(
                QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True
            )
            settings.setAttribute(
                QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True
            )
            settings.setAttribute(
                QWebEngineSettings.WebAttribute.JavascriptEnabled, True
            )

            self._channel = QWebChannel(self._page)
            self._channel.registerObject("api", bridge)
            self._page.setWebChannel(self._channel)

            qwc_source = self._load_qwebchannel_js()
            if qwc_source is None:
                raise RuntimeError(
                    "No se encontró qwebchannel.js de Qt6. "
                    "En CachyOS instala qt6-webchannel o usa pywebview."
                )
            script = QWebEngineScript()
            script.setSourceCode(qwc_source)
            script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            script.setRunsOnSubFrames(False)
            self._page.scripts().insert(script)

            bridge._qt_backend = True
            bridge.set_window(self)
            self._page.load(QUrl.fromLocalFile(os.path.abspath(html_path)))

        @staticmethod
        def _load_qwebchannel_js():
            candidates = [
                os.environ.get("QTWEBCHANNEL_JS"),
                "/usr/share/qt6/webchannel/qwebchannel.js",
                "/usr/lib/qt6/webchannel/qwebchannel.js",
                "/usr/share/qt5/webchannel/qwebchannel.js",
                "/usr/lib/qt5/webchannel/qwebchannel.js",
            ]
            for candidate in candidates:
                if candidate and os.path.exists(candidate):
                    try:
                        with open(candidate, "r", encoding="utf-8") as f:
                            return f.read()
                    except Exception:
                        continue
            return None

        def evaluate_js(self, script):
            self._page.runJavaScript(script)

        def start(self):
            self._view.show()
            self._app.exec()

        def close(self):
            QTimer.singleShot(0, self._view.window().close)
            self._app.quit()


def _use_qt_backend():
    if os.environ.get("TOTALFLAC_UI") == "webview":
        return False
    if os.environ.get("TOTALFLAC_UI") == "qt":
        return HAS_QT
    if sys.platform != "win32" and HAS_QT:
        return True
    if webview is None and HAS_QT:
        return True
    return False


def main():
    bridge = TotalFLACBridge()
    html_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui", "index.html")
    title = "TotalFLAC Hi-Res Engine - Audiophile Lossless Curator"

    if _use_qt_backend():
        try:
            window = QtWindow(bridge, title, html_path)
        except Exception as exc:
            print(f"[ERROR] No se pudo iniciar la interfaz Qt: {exc}", file=sys.stderr)
            sys.exit(1)
        window.start()
        sys.exit(0)

    if webview is None:
        print(
            "[ERROR] No hay backend de interfaz disponible.\n"
            "        En Linux (CachyOS): instala PyQt6 y PyQt6-WebEngine.\n"
            "        En Windows: instala pywebview.",
            file=sys.stderr,
        )
        sys.exit(1)

    window = webview.create_window(
        title=title,
        url=html_path,
        js_api=bridge,
        width=1180,
        height=780,
        min_size=(960, 640),
        background_color="#0d0f12",
    )
    bridge.set_window(window)
    webview.start(debug=False)
    sys.exit(0)


if __name__ == "__main__":
    main()
