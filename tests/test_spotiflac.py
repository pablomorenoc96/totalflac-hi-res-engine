"""Pruebas automáticas de SpotiFLAC Hi-Res Engine.

Todas usan bibliotecas sintéticas en carpetas temporales: nunca tocan la
biblioteca real de música ni archivos personales.
"""

import contextlib
import importlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import config


def make_flac(path, seconds=2.0, sample_rate=44100, bits=16, freq=660):
    """Genera un FLAC sintético válido y con tamaño suficiente para auditoría."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if bits > 16:
        cmd = [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i",
            f"anoisesrc=color=pink:duration={seconds}:sample_rate={sample_rate}",
            "-c:a", "flac", "-sample_fmt", "s32",
            str(path),
        ]
    else:
        cmd = [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i",
            f"anoisesrc=color=pink:duration={seconds}:sample_rate={sample_rate}",
            "-c:a", "flac", "-sample_fmt", "s16",
            str(path),
        ]
    subprocess.run(cmd, check=True, capture_output=True)
    return path


def touch_cover(album_dir, name="cover.jpg"):
    album_dir = Path(album_dir)
    album_dir.mkdir(parents=True, exist_ok=True)
    (album_dir / name).write_bytes(b"\xff\xd8\xff\xd9")


def load_module(name):
    """Recarga un módulo para que lea las variables de entorno actuales."""
    if name in sys.modules:
        return importlib.reload(sys.modules[name])
    return importlib.import_module(name)


class TempEnvMixin:
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="spotiflac-test-"))
        self.lib = self.tmp / "MUSICA"
        self.lib.mkdir()
        self.cfg_file = self.tmp / "config.json"
        self.cache_file = self.tmp / "stats.json"
        self.env_patch = mock.patch.dict(
            os.environ,
            {
                "SPOTIFLAC_LIBRARY": str(self.lib),
                "SPOTIFLAC_CONFIG": str(self.cfg_file),
                "SPOTIFLAC_STATS_CACHE": str(self.cache_file),
            },
            clear=False,
        )
        self.env_patch.start()

    def tearDown(self):
        self.env_patch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestConfig(TempEnvMixin, unittest.TestCase):
    def test_rutas_derivadas_de_la_biblioteca_configurada(self):
        self.assertEqual(config.get_library_root(), self.lib)
        self.assertEqual(config.get_staging_dir(), self.lib / "_staging")
        self.assertEqual(config.get_entrada_dir(), self.lib / "_ENTRADA_DESCARGAS")
        self.assertEqual(config.get_quarantine_dir(), self.lib / "_CUARENTENA_INCOMPLETAS")
        self.assertEqual(config.get_quarantine_resolved_dir(), self.lib / "_CUARENTENA_RESUELTA")
        self.assertEqual(config.get_cache_file(), self.lib / "_MONITOR_LANZAMIENTOS.json")
        self.assertEqual(config.get_log_file(), self.lib / "HISTORIAL_ACTUALIZACIONES.txt")
        self.assertEqual(config.get_report_file(), self.lib / "_ALBUMES_INCOMPLETOS_DETECTADOS.txt")

    def test_archivo_config_json_personaliza_rutas_y_reproductor(self):
        custom_lib = self.tmp / "OtraBiblioteca"
        custom_lib.mkdir()
        player = self.tmp / "player.sh"
        player.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.cfg_file.write_text(
            json.dumps({
                "library_root": str(custom_lib),
                "player": str(player),
                "quarantine_dir": str(self.tmp / "cuarentena"),
            }),
            encoding="utf-8",
        )
        self.assertEqual(config.get_library_root(), custom_lib)
        self.assertEqual(config.get_quarantine_dir(), self.tmp / "cuarentena")
        self.assertEqual(config.get_player_command(), [str(player)])

    def test_config_corrupta_no_rompe_la_aplicacion(self):
        self.cfg_file.write_text("{esto no es json", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(config.get_library_root(), self.lib)


class TestAuditoria(TempEnvMixin, unittest.TestCase):
    def _crear_biblioteca(self):
        genre = self.lib / "Rock & Classic Rock"
        artist = genre / "Banda Prueba"

        complete = artist / "[2020] Album Completo"
        touch_cover(complete)
        make_flac(complete / "01 - Banda Prueba - Uno.flac")
        make_flac(complete / "02 - Banda Prueba - Dos.flac")

        gap = artist / "[2021] Album Con Hueco"
        touch_cover(gap)
        make_flac(gap / "01 - Banda Prueba - Uno.flac")
        make_flac(gap / "03 - Banda Prueba - Tres.flac")

        truncated = artist / "[2022] Album Truncado"
        touch_cover(truncated)
        # 1 segundo de ruido rosado queda por debajo de 100 KB
        make_flac(truncated / "01 - Banda Prueba - Corta.flac", seconds=1.0)

        ghost = artist / "[2023] Album Fantasma"
        touch_cover(ghost)

        no_cover = artist / "[2024] Album Sin Portada"
        make_flac(no_cover / "01 - Banda Prueba - Uno.flac")

        return complete, gap, truncated, ghost, no_cover

    def test_audit_library_integrity_solo_cuenta_completos_reales(self):
        import core.auditor as auditor

        self._crear_biblioteca()
        result = auditor.audit_library_integrity(str(self.lib), check_audio_samples=False)

        self.assertEqual(result["total_albums"], 5)
        self.assertEqual(result["complete_albums_count"], 1)
        reasons = {Path(a["path"]).name: a["reason"] for a in result["incomplete_albums"]}
        self.assertIn("FALTAN_PISTAS_[2]", reasons["[2021] Album Con Hueco"])
        self.assertIn("PISTAS_TRUNCADAS", reasons["[2022] Album Truncado"])
        self.assertEqual(reasons["[2023] Album Fantasma"], "SOLO_PORTADA")
        self.assertIn("SIN_PORTADA", reasons["[2024] Album Sin Portada"])
        self.assertEqual(
            len(result["partial_albums"]), 1,
            "El álbum con hueco debe aparecer en partial_albums",
        )

    def test_inspect_audio_no_marca_como_streaming_un_flac_nativo_sin_tag(self):
        import core.auditor as auditor

        f16 = make_flac(self.tmp / "nativo16.flac", seconds=2.0, bits=16)
        f24 = make_flac(self.tmp / "nativo24.flac", seconds=1.0, bits=24, sample_rate=96000)
        valid16, label16, bits16, sr16 = auditor.inspect_audio(f16)
        valid24, label24, bits24, sr24 = auditor.inspect_audio(f24)
        self.assertTrue(valid16, label16)
        self.assertTrue(valid24, label24)
        self.assertIn("Lossless Nativo", label16)
        self.assertIn("Lossless Nativo", label24)
        self.assertEqual((bits16, sr16), (16, 44100))
        self.assertEqual((bits24, sr24), (24, 96000))

    def test_compute_library_stats_cuenta_hires_real(self):
        import core.auditor as auditor

        album = self.lib / "Electronic & Synthwave" / "Artista Stats" / "[2024] Album Stats"
        touch_cover(album)
        make_flac(album / "01 - Artista Stats - CD.flac", seconds=2.0, bits=16)
        make_flac(album / "02 - Artista Stats - HiRes.flac", seconds=1.0, bits=24, sample_rate=96000)

        stats = auditor.compute_library_stats(self.lib)
        self.assertEqual(stats["genres"], 1)
        self.assertEqual(stats["artists"], 1)
        self.assertEqual(stats["albums"], 1)
        self.assertEqual(stats["tracks"], 2)
        self.assertEqual(stats["flac_tracks"], 2)
        self.assertEqual(stats["hires_tracks"], 1)
        self.assertEqual(stats["hires_pct"], "50.0")
        self.assertEqual(stats["covers_pct"], "100.0")


class TestMonitor(TempEnvMixin, unittest.TestCase):
    def test_album_fantasma_queda_registrado_como_conocido(self):
        album = self.lib / "Doom & Stoner Metal" / "Banda Fantasma" / "[2020] Ghost Album"
        touch_cover(album)

        ab = load_module("actualizar_biblioteca")
        artists, incomplete = ab.scan_local_library()

        self.assertEqual(len(incomplete), 1)
        self.assertEqual(incomplete[0]["reason"], "SOLO_PORTADA")
        artist = next(iter(artists.values()))
        self.assertIn("ghost album", artist["known_albums"])
        self.assertTrue(artist["known_clean_albums"])
        self.assertEqual(artist["max_year"], 2020)

    def test_no_instala_mutagen_automaticamente(self):
        sys.modules.pop("actualizar_biblioteca", None)
        with mock.patch.dict(sys.modules, {"mutagen": None, "mutagen.flac": None}):
            with mock.patch("subprocess.run", side_effect=AssertionError("No debe ejecutar pip")):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    with self.assertRaises(SystemExit):
                        importlib.import_module("actualizar_biblioteca")
        self.assertIn("Falta la librería mutagen", out.getvalue())
        load_module("actualizar_biblioteca")


class TestDiscografia(TempEnvMixin, unittest.TestCase):
    def test_get_artist_albums_conserva_partes_y_filtra_sencillos(self):
        dd = load_module("descargar_discografia")

        fake = {
            "data": [
                {"id": 1, "title": "Album (Part 1)", "release_date": "2020-01-01", "record_type": "album"},
                {"id": 2, "title": "Album (Part 2)", "release_date": "2021-01-01", "record_type": "album"},
                {"id": 3, "title": "Solo Single", "release_date": "2022-01-01", "record_type": "single"},
                {"id": 4, "title": "Album (Part 1)", "release_date": "2020-01-01", "record_type": "album"},
                {"id": 5, "title": "Album (Part 1)", "release_date": "2020-01-01", "record_type": "ep"},
            ]
        }

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(req, timeout=0):
            return Resp(json.dumps(fake).encode("utf-8"))

        with mock.patch.object(dd.urllib.request, "urlopen", side_effect=fake_urlopen):
            albums = dd.get_artist_albums(999)
        titles = [a["title"] for a in albums]
        self.assertIn("Album (Part 1)", titles)
        self.assertIn("Album (Part 2)", titles)
        self.assertNotIn("Solo Single", titles)
        self.assertEqual(titles.count("Album (Part 1)"), 1)

    def test_busqueda_de_carpeta_no_confunde_part1_con_part2_ni_subcadenas(self):
        dd = load_module("descargar_discografia")
        artist_dir = self.lib / "Rock & Classic Rock" / "Artista"
        (artist_dir / "[2020] Album (Part 1)").mkdir(parents=True)
        (artist_dir / "[2021] Album (Part 2)").mkdir(parents=True)
        self.assertEqual(
            dd.find_existing_album_folder(str(artist_dir), "Album (Part 1)"),
            str(artist_dir / "[2020] Album (Part 1)"),
        )
        self.assertEqual(
            dd.find_existing_album_folder(str(artist_dir), "Album (Part 2)"),
            str(artist_dir / "[2021] Album (Part 2)"),
        )
        self.assertIsNone(dd.find_existing_album_folder(str(artist_dir), "Album"))

    def test_is_album_complete_rechaza_huecos_y_falta_de_portada(self):
        dd = load_module("descargar_discografia")
        album = self.lib / "Rock & Classic Rock" / "Artista" / "[2020] Album"
        touch_cover(album)
        make_flac(album / "01 - Artista - Uno.flac")
        make_flac(album / "03 - Artista - Tres.flac")
        ok, _ = dd.is_album_complete(str(album))
        self.assertFalse(ok, "Un hueco en la numeración no puede contar como completo")

        album2 = self.lib / "Rock & Classic Rock" / "Artista" / "[2021] Album Sano"
        make_flac(album2 / "01 - Artista - Uno.flac")
        make_flac(album2 / "02 - Artista - Dos.flac")
        ok, _ = dd.is_album_complete(str(album2))
        self.assertFalse(ok, "Sin carátula no está completo")
        touch_cover(album2)
        ok, count = dd.is_album_complete(str(album2))
        self.assertTrue(ok)
        self.assertEqual(count, 2)


class TestCuarentena(TempEnvMixin, unittest.TestCase):
    def test_reconcile_quarantine_mueve_a_respaldo_y_no_borra(self):
        pd = load_module("procesar_descargas")
        qdir = self.lib / "_CUARENTENA_INCOMPLETAS" / "Artista"
        qdir.mkdir(parents=True)
        broken = qdir / "01 - Artista - Tema Roto.flac"
        broken.write_bytes(b"archivo danado")
        (self.lib / "_CUARENTENA_INCOMPLETAS" / "INCOMPLETAS_LOG.txt").write_text("log\n", encoding="utf-8")

        with contextlib.redirect_stdout(io.StringIO()):
            pd.reconcile_quarantine("Tema Roto", "Artista")

        self.assertFalse(broken.exists())
        backup = self.lib / "_CUARENTENA_RESUELTA" / "Artista" / "01 - Artista - Tema Roto.flac"
        self.assertTrue(backup.exists())
        self.assertEqual(backup.read_bytes(), b"archivo danado")
        log = (self.lib / "_CUARENTENA_INCOMPLETAS" / "INCOMPLETAS_LOG.txt").read_text(encoding="utf-8")
        self.assertIn("movido a", log)


class TestInterfaz(TempEnvMixin, unittest.TestCase):
    def test_app_sin_webview_usa_qt_o_falla_con_mensaje_claro(self):
        import app

        self.assertTrue(hasattr(app, "SpotiFLACBridge"))
        info = app.SpotiFLACBridge().get_runtime_info()
        self.assertEqual(info["library_root"], str(self.lib))
        self.assertIn("version", info)

    def test_estadisticas_en_cache_se_devuelven_sin_valores_fijos(self):
        import app

        self.lib.mkdir(exist_ok=True)
        self.cache_file.write_text(
            json.dumps({
                "root": str(self.lib),
                "stats": {
                    "genres": 2, "artists": 7, "albums": 9, "tracks": 42,
                    "flac_tracks": 40, "hires_tracks": 10, "hires_pct": "25.0",
                    "covers_pct": "77.8",
                },
            }),
            encoding="utf-8",
        )
        stats = app.SpotiFLACBridge().get_library_stats()
        self.assertEqual(stats["artists"], "7")
        self.assertEqual(stats["albums"], "9")
        self.assertEqual(stats["tracks"], "42")
        self.assertEqual(stats["hires_pct"], "25.0")
        self.assertNotEqual(stats["artists"], "630+")

    def test_search_conserva_artista_por_pista(self):
        import app

        raw = {
            "artist": {"name": "Banda"},
            "title": "Disco",
            "release_date": "2024-05-01",
            "cover_xl": "https://example.test/cover.jpg",
            "tracks": {
                "data": [
                    {"track_position": 1, "title": "Don't Look Back", "duration": 120,
                     "artist": {"name": "Invitado"}},
                ]
            },
        }
        bridge = app.SpotiFLACBridge()
        with mock.patch.object(app, "fetch_deezer_metadata", return_value=raw):
            result = bridge.search("Banda - Disco")
        self.assertTrue(result["success"])
        track = result["album"]["tracks"][0]
        self.assertEqual(track["title"], "Don't Look Back")
        self.assertEqual(track["artist"]["name"], "Invitado")

    def test_botones_de_discografia_no_interpolan_titulos_en_onclick(self):
        app_js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn("actionBtn.addEventListener('click'", app_js)
        self.assertNotIn("onclick=\"document.getElementById('searchInput').value='${data.artist}", app_js)
        self.assertIn("window.onDownloadComplete", app_js)
        self.assertIn("function getApi()", app_js)

    def test_html_carga_puente_qt_y_no_tiene_ruta_windows_fija(self):
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn('src="qt_bridge.js"', html)
        self.assertNotIn(r"D:\MUSICA", html)
        self.assertNotIn("630+", html)
        self.assertNotIn("74.4", html)

    def test_version_2_0_0_coherente_en_codigo_ui_docs(self):
        from core import __version__
        self.assertEqual(__version__, "2.0.0")
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn("v2.0.0", html)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("2.0.0", readme)
        self.assertIn("PyQt6", readme)
        self.assertIn("instalar_linux.sh", readme)
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("2.0.0", changelog)

    def test_iconos_existen_con_tamanos_reales(self):
        import struct

        icons_dir = ROOT / "assets" / "icons"
        for size in (16, 24, 32, 48, 64, 128, 256, 512):
            png = icons_dir / f"spotiflac-hi-res-engine-{size}.png"
            self.assertTrue(png.is_file(), f"Falta {png}")
            header = png.read_bytes()[:24]
            self.assertEqual(header[:8], b"\x89PNG\r\n\x1a\n")
            width, height = struct.unpack(">II", header[16:24])
            self.assertEqual((width, height), (size, size))

        ico = ROOT / "assets" / "icon.ico"
        self.assertTrue(ico.is_file())
        data = ico.read_bytes()
        self.assertEqual(data[:4], b"\x00\x00\x01\x00")
        count = struct.unpack("<H", data[4:6])[0]
        self.assertGreaterEqual(count, 5)
        self.assertTrue((ROOT / "assets" / "icon.svg").is_file())
        self.assertTrue((ROOT / "assets" / "icon-preview.png").is_file())

    def test_lanzadores_linux_y_escritorio(self):
        import stat

        launchers = [
            "INICIAR_APP.sh",
            "ACTUALIZAR_BIBLIOTECA.sh",
            "DESCARGAR_DISCOGRAFIA.sh",
            "DESCARGAR_MUSICA.sh",
            "REPARAR_INCOMPLETOS.sh",
            "PROCESAR_DESCARGAS.sh",
            "instalar_linux.sh",
        ]
        for name in launchers:
            path = ROOT / name
            self.assertTrue(path.is_file(), f"Falta {name}")
            self.assertTrue(os.stat(path).st_mode & stat.S_IXUSR, f"{name} sin permiso de ejecución")
            proc = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)

        desktop = (ROOT / "assets" / "spotiflac-hi-res-engine.desktop").read_text(encoding="utf-8")
        self.assertIn("[Desktop Entry]", desktop)
        self.assertIn("Exec=__APP_DIR__/INICIAR_APP.sh", desktop)
        self.assertIn("Icon=spotiflac-hi-res-engine", desktop)

    def test_instalador_linux_en_home_sintetico(self):
        fake_home = self.tmp / "home-falso"
        fake_home.mkdir()
        data_home = fake_home / ".local" / "share"
        env = dict(os.environ)
        env["HOME"] = str(fake_home)
        env["XDG_DATA_HOME"] = str(data_home)

        proc = subprocess.run(
            ["bash", str(ROOT / "instalar_linux.sh")],
            capture_output=True,
            text=True,
            env=env,
            cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        desktop_file = data_home / "applications" / "spotiflac-hi-res-engine.desktop"
        self.assertTrue(desktop_file.is_file())
        content = desktop_file.read_text(encoding="utf-8")
        self.assertNotIn("__APP_DIR__", content)
        self.assertIn(f"Exec={ROOT}/INICIAR_APP.sh", content)
        for size in (16, 24, 32, 48, 64, 128, 256, 512):
            icon = data_home / "icons" / "hicolor" / f"{size}x{size}" / "apps" / "spotiflac-hi-res-engine.png"
            self.assertTrue(icon.is_file(), f"No se instaló icono {size}")

        proc = subprocess.run(
            ["bash", str(ROOT / "instalar_linux.sh"), "--desinstalar"],
            capture_output=True,
            text=True,
            env=env,
            cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertFalse(desktop_file.exists())
        self.assertFalse(
            (data_home / "icons" / "hicolor" / "256x256" / "apps" / "spotiflac-hi-res-engine.png").exists()
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
