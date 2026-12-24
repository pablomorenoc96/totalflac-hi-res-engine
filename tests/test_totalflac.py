"""Pruebas automáticas de TotalFLAC Hi-Res Engine.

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


def make_lowpass_fake_flac(path, seconds=2.0, cutoff_hz=16000, sample_rate=44100):
    """FLAC sintético que simula una conversión con pérdida (corte espectral)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i",
            f"anoisesrc=color=pink:duration={seconds}:sample_rate={sample_rate}",
            "-af", f"lowpass=f={cutoff_hz}:poles=2",
            "-c:a", "flac", "-sample_fmt", "s16", str(path),
        ],
        check=True, capture_output=True,
    )
    return path


def make_fake_hires_flac(path, seconds=2.0):
    """Simula 44.1 kHz con corte en 19 kHz reemuestreado como falso Hi-Res 24/96."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i",
            f"anoisesrc=color=pink:duration={seconds}:sample_rate=44100",
            "-af", "lowpass=f=19000:poles=2,aresample=96000",
            "-c:a", "flac", "-sample_fmt", "s32", str(path),
        ],
        check=True, capture_output=True,
    )
    return path


def make_padded_24_flac(path, seconds=2.0):
    """Simula un FLAC 24-bit que en realidad es un FLAC 16-bit rellenado."""
    path = Path(path)
    src = make_flac(path.parent / (path.stem + "_src16.flac"), seconds=seconds, bits=16)
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y", "-i", str(src),
            "-c:a", "flac", "-sample_fmt", "s32", str(path),
        ],
        check=True, capture_output=True,
    )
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
        self.tmp = Path(tempfile.mkdtemp(prefix="totalflac-test-"))
        self.lib = self.tmp / "MUSICA"
        self.lib.mkdir()
        self.cfg_file = self.tmp / "config.json"
        self.cache_file = self.tmp / "stats.json"
        self.inbox = self.tmp / "inbox"
        self.inbox.mkdir()
        self.env_patch = mock.patch.dict(
            os.environ,
            {
                "TOTALFLAC_LIBRARY": str(self.lib),
                "TOTALFLAC_CONFIG": str(self.cfg_file),
                "TOTALFLAC_STATS_CACHE": str(self.cache_file),
                "TOTALFLAC_LOSSLESS_INBOX": str(self.inbox),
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

    def test_buzon_lossless_configurable_por_entorno(self):
        custom = self.tmp / "entrada-lossless"
        custom.mkdir()
        with mock.patch.dict(os.environ, {"TOTALFLAC_LOSSLESS_INBOX": str(custom)}):
            self.assertEqual(config.get_lossless_inbox_dirs(), [custom])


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

    def test_detecta_flac_falso_con_etiqueta_de_origen_opus(self):
        import core.auditor as auditor
        from mutagen.flac import FLAC

        fake = self.tmp / "etiquetado_opus.flac"
        make_flac(fake, seconds=2.0, bits=16)
        tags = FLAC(fake)
        tags["SOURCE_CODEC"] = ["OPUS"]
        tags["AUDIO_FIDELITY"] = ["🎧 Opus 133k @ 48.0 kHz (Audio Oficial → FLAC 16-bit)"]
        tags.save()

        res = auditor.detect_fake_flac(fake, deep=False)
        self.assertTrue(res["is_fake"], res)
        self.assertEqual(res["verdict"], "falso")
        self.assertTrue(any("TAG_ORIGEN" in r or "TAG_FIDELIDAD" in r for r in res["reasons"]), res["reasons"])

    def test_detecta_flac_falso_sin_etiqueta_por_corte_espectral(self):
        import core.auditor as auditor

        fake = make_lowpass_fake_flac(self.tmp / "sin_etiqueta_lossy.flac", seconds=2.0, cutoff_hz=16000)
        res = auditor.detect_fake_flac(fake, deep=True)
        self.assertTrue(res["is_fake"], res)
        self.assertIn("CORTE_ESPECTRAL_LOSSY", " ".join(res["reasons"]))

    def test_detecta_hires_falso_remuestreado_y_24bit_rellenado(self):
        import core.auditor as auditor

        fake_hires = make_fake_hires_flac(self.tmp / "falso_hires.flac", seconds=2.0)
        res_h = auditor.detect_fake_flac(fake_hires, deep=True)
        self.assertTrue(res_h["is_fake"], res_h)
        self.assertIn("HIRES_FALSO", " ".join(res_h["reasons"]))

        padded = make_padded_24_flac(self.tmp / "falso_24bit.flac", seconds=2.0)
        res_p = auditor.detect_fake_flac(padded, deep=False)
        self.assertTrue(res_p["is_fake"], res_p)
        self.assertIn("24BIT_RELLENADO", " ".join(res_p["reasons"]))

    def test_analisis_espectral_funciona_sin_numpy(self):
        import core.auditor as auditor

        fake = make_lowpass_fake_flac(self.tmp / "fallback_sin_numpy.flac", seconds=2.0, cutoff_hz=16000)
        with mock.patch.dict(sys.modules, {"numpy": None}):
            res = auditor.detect_fake_flac(fake, deep=True)
        self.assertTrue(res["is_fake"], res)
        self.assertIn("CORTE_ESPECTRAL_LOSSY", " ".join(res["reasons"]))

    def test_flac_nativo_real_no_se_marca_falso(self):
        import core.auditor as auditor

        real16 = make_flac(self.tmp / "nativo_ok16.flac", seconds=2.0, bits=16, sample_rate=44100)
        real24 = make_flac(self.tmp / "nativo_ok24.flac", seconds=1.0, bits=24, sample_rate=96000)
        self.assertFalse(auditor.detect_fake_flac(real16, deep=True)["is_fake"])
        self.assertFalse(auditor.detect_fake_flac(real24, deep=True)["is_fake"])

    def test_auditoria_flac_falsos_genera_informe_y_no_borra_nada(self):
        import core.auditor as auditor
        from mutagen.flac import FLAC

        scan_dir = self.tmp / "scan-flac"
        scan_dir.mkdir()
        real = make_flac(scan_dir / "real.flac", seconds=2.0, bits=16)
        fake = make_flac(scan_dir / "falso.flac", seconds=2.0, bits=16)
        tags = FLAC(fake)
        tags["SOURCE_CODEC"] = ["AAC"]
        tags["AUDIO_FIDELITY"] = ["AAC 128k Streaming HQ → FLAC 16-bit"]
        tags.save()

        result = auditor.audit_fake_flacs(scan_dir, deep=False)
        self.assertEqual(result["total_flac"], 2)
        self.assertEqual(result["ok_count"], 1)
        self.assertEqual(result["fake_count"], 1)
        self.assertEqual(os.path.basename(result["fake_flacs"][0]["path"]), "falso.flac")
        self.assertTrue(real.exists() and fake.exists(), "La auditoría no debe borrar archivos")

        report = auditor.save_fake_flac_report(result, scan_dir / "informe.txt")
        self.assertTrue(Path(report).is_file())
        text = Path(report).read_text(encoding="utf-8")
        self.assertIn("FLAC falsos: 1", text)
        self.assertIn("falso.flac", text)

    def test_cli_auditar_flac_falsos_detecta_y_devuelve_codigo_1(self):
        import core.auditor as auditor  # noqa: F401
        from mutagen.flac import FLAC

        scan_dir = self.tmp / "cli-fake"
        scan_dir.mkdir()
        fake = make_flac(scan_dir / "fake_cli.flac", seconds=2.0, bits=16)
        tags = FLAC(fake)
        tags["SOURCE_CODEC"] = ["OPUS"]
        tags.save()

        proc = subprocess.run(
            [
                sys.executable, str(ROOT / "auditar_flac_falsos.py"),
                "--ruta", str(scan_dir), "--rapido", "--json", "--sin-informe",
            ],
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(proc.returncode, 1, proc.stderr + proc.stdout)
        data = json.loads(proc.stdout)
        self.assertEqual(data["fake_count"], 1)
        self.assertEqual(data["total_flac"], 1)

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

        self.assertTrue(hasattr(app, "TotalFLACBridge"))
        info = app.TotalFLACBridge().get_runtime_info()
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
        stats = app.TotalFLACBridge().get_library_stats()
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
        bridge = app.TotalFLACBridge()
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
        self.assertIn("res.total != null && res.completed != null", app_js)
        self.assertIn("if (successCount === totalAlbums)", app_js)
        self.assertIn("const saved = downloadResult && downloadResult.completed", app_js)
        discografia = (ROOT / "descargar_discografia.py").read_text(encoding="utf-8")
        self.assertNotIn("DISCOGRAFÍA PROCESADA EXITOSAMENTE", discografia)
        self.assertIn("RESUMEN DE LA DISCOGRAFÍA", discografia)

    def test_album_solo_es_exito_si_todas_las_pistas_quedan_en_flac_real(self):
        import app

        alb = {
            "artist": "Artista",
            "title": "Álbum",
            "year": "2024",
            "genre": "Rock",
            "tracks": [
                {"track_position": 1, "title": "Uno", "artist": {"name": "Artista"}},
                {"track_position": 2, "title": "Dos", "artist": {"name": "Artista"}},
            ],
        }
        bridge = app.TotalFLACBridge()
        emitted = []
        bridge._emit_js = lambda script: emitted.append(script)

        def last_payload():
            raw = emitted[-1].split("window.onDownloadComplete(", 1)[1].rsplit(");", 1)[0]
            return json.loads(raw)

        with mock.patch.object(app, "download_single_track", return_value=(False, "Sin fuente FLAC sin pérdida")):
            bridge._download_album_worker(alb)
        payload = last_payload()
        self.assertFalse(payload["success"])
        self.assertEqual((payload["completed"], payload["failed"], payload["total"]), (0, 2, 2))
        self.assertIn("Sin fuente FLAC sin pérdida", payload["error"])

        emitted.clear()
        with mock.patch.object(
            app, "download_single_track",
            side_effect=[(True, "Lossless CD 16-bit / 44.1 kHz"), (False, "Sin fuente FLAC sin pérdida")],
        ):
            bridge._download_album_worker(alb)
        partial = last_payload()
        self.assertFalse(partial["success"])
        self.assertEqual((partial["completed"], partial["failed"], partial["total"]), (1, 1, 2))
        self.assertIn("Parcial", partial["error"])

        emitted.clear()
        with mock.patch.object(app, "download_single_track", return_value=(True, "Lossless CD 16-bit / 44.1 kHz")):
            bridge._download_album_worker(alb)
        full = last_payload()
        self.assertTrue(full["success"])
        self.assertEqual((full["completed"], full["failed"], full["total"]), (2, 0, 2))

    def test_html_carga_puente_qt_y_no_tiene_ruta_windows_fija(self):
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn('src="qt_bridge.js"', html)
        self.assertNotIn(r"D:\MUSICA", html)
        self.assertNotIn("630+", html)
        self.assertNotIn("74.4", html)

    def test_version_3_0_0_coherente_en_codigo_ui_docs(self):
        from core import __version__
        self.assertEqual(__version__, "3.0.0")
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn("TotalFLAC Hi-Res Engine", html)
        self.assertIn("v3.0.0", html)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("3.0.0", readme)
        self.assertIn("Flacora", readme)
        self.assertIn("PyQt6", readme)
        self.assertIn("instalar_linux.sh", readme)
        self.assertIn("lossless_inbox", readme)
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("3.0.0", changelog)

    def test_flacora_sin_binario_no_falla(self):
        from core import flacora

        with mock.patch.object(flacora, "FLACORA_BIN", self.tmp / "no-existe"), \
                mock.patch.object(flacora, "RPC_SOCK", self.tmp / "no.sock"):
            self.assertFalse(flacora.launch())

    def test_iconos_existen_con_tamanos_reales(self):
        import struct

        icons_dir = ROOT / "assets" / "icons"
        for size in (16, 24, 32, 48, 64, 128, 256, 512):
            png = icons_dir / f"totalflac-hi-res-engine-{size}.png"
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

        desktop = (ROOT / "assets" / "totalflac-hi-res-engine.desktop").read_text(encoding="utf-8")
        self.assertIn("[Desktop Entry]", desktop)
        self.assertIn("Exec=__APP_DIR__/INICIAR_APP.sh", desktop)
        self.assertIn("Icon=totalflac-hi-res-engine", desktop)

    def test_instalador_linux_en_home_sintetico(self):
        fake_home = self.tmp / "home-falso"
        fake_home.mkdir()
        data_home = fake_home / ".local" / "share"
        env = dict(os.environ)
        env["HOME"] = str(fake_home)
        env["XDG_DATA_HOME"] = str(data_home)
        env["XDG_DESKTOP_DIR"] = str(fake_home / "Escritorio")
        (fake_home / "Escritorio").mkdir()

        proc = subprocess.run(
            ["bash", str(ROOT / "instalar_linux.sh")],
            capture_output=True,
            text=True,
            env=env,
            cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        desktop_file = data_home / "applications" / "totalflac-hi-res-engine.desktop"
        self.assertTrue(desktop_file.is_file())
        content = desktop_file.read_text(encoding="utf-8")
        self.assertNotIn("__APP_DIR__", content)
        self.assertIn(f"Exec={ROOT}/INICIAR_APP.sh", content)
        for size in (16, 24, 32, 48, 64, 128, 256, 512):
            icon = data_home / "icons" / "hicolor" / f"{size}x{size}" / "apps" / "totalflac-hi-res-engine.png"
            self.assertTrue(icon.is_file(), f"No se instaló icono {size}")
        shortcut = fake_home / "Escritorio" / "TotalFLAC-Hi-Res-Engine.desktop"
        self.assertTrue(shortcut.is_file(), "No se creó el acceso directo del escritorio")
        self.assertTrue(os.access(shortcut, os.X_OK))

        proc = subprocess.run(
            ["bash", str(ROOT / "instalar_linux.sh"), "--desinstalar"],
            capture_output=True,
            text=True,
            env=env,
            cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertFalse(desktop_file.exists())
        self.assertFalse(shortcut.exists())
        self.assertFalse(
            (data_home / "icons" / "hicolor" / "256x256" / "apps" / "totalflac-hi-res-engine.png").exists()
        )

    def test_ytdlp_en_linux_ignora_config_de_windows(self):
        args = config.get_ytdlp_base_args()
        self.assertIn("--ignore-config", args)
        self.assertNotIn("C:\\", " ".join(args))
        self.assertNotIn("node.exe", " ".join(args).lower())

    def test_ytdlp_detecta_codec_lossy_y_no_lo_disfraza_de_hires(self):
        # Un FLAC 16-bit convertido desde Opus debe etiquetarse como conversión.
        from core.auditor import inspect_audio

        sample = make_flac(self.tmp / "probe.flac", seconds=1.0, bits=16)
        valid, label, bits, sr = inspect_audio(
            sample,
            is_native_lossless=False,
            stream_codec="opus",
            stream_abr="133.4",
        )
        self.assertTrue(valid)
        self.assertEqual(bits, 16)
        self.assertIn("Opus", label)
        self.assertIn("FLAC 16-bit", label)
        self.assertNotIn("Hi-Res", label)


class TestLosslessReal(TempEnvMixin, unittest.TestCase):
    def test_motor_no_convierte_ni_inventa_flac_sin_fuente_lossless(self):
        import core.engine as engine

        target = self.lib / "Rock & Classic Rock" / "Artista" / "[2024] Album"
        with mock.patch.object(engine, "find_local_candidates", return_value=[]), \
             mock.patch.object(engine, "find_archive_candidates", return_value=[]), \
             mock.patch.object(engine.subprocess, "run", side_effect=AssertionError("No debe invocar yt-dlp/ffmpeg")):
            ok, label = engine.download_single_track(
                "Artista", "Album", "Tema", 1, 1, "2024", "Rock & Classic Rock",
                str(target), staging_dir=str(self.tmp / "staging"),
            )
        self.assertFalse(ok)
        self.assertEqual(label, engine.NO_LOSSLESS_LABEL)
        self.assertFalse(list(target.glob("*.flac")))

    def test_motor_importa_flac_nativo_local_y_conserva_calidad_real(self):
        import core.engine as engine
        from mutagen.flac import FLAC

        src = make_flac(self.inbox / "Artista - Tema.flac", seconds=2.0, bits=16, sample_rate=44100)
        f = FLAC(src)
        f["artist"] = ["Artista"]
        f["title"] = ["Tema"]
        f.save()

        target = self.lib / "Rock & Classic Rock" / "Artista" / "[2024] Album"
        ok, label = engine.download_single_track(
            "Artista", "Album", "Tema", 1, 1, "2024", "Rock & Classic Rock",
            str(target), staging_dir=str(self.tmp / "staging"),
        )
        self.assertTrue(ok, label)
        self.assertIn("Lossless Nativo", label)
        final = target / "01 - Artista - Tema.flac"
        self.assertTrue(final.is_file())
        self.assertTrue(src.is_file(), "El original del usuario no debe borrarse")
        tags = FLAC(final)
        self.assertEqual(tags.get("SOURCE_CODEC"), ["FLAC"])
        self.assertEqual(tags.get("LOSSLESS_SOURCE"), ["Carpeta local"])
        self.assertEqual(tags.get("TITLE"), ["Tema"])

    def test_motor_detecta_hires_24bit_real_sin_recodificar(self):
        import core.engine as engine
        from mutagen.flac import FLAC

        src = make_flac(self.inbox / "Artista - Tema HiRes.flac", seconds=1.0, bits=24, sample_rate=96000)
        f = FLAC(src)
        f["artist"] = ["Artista"]
        f["title"] = ["Tema HiRes"]
        f.save()
        target = self.lib / "Electronic & Synthwave" / "Artista" / "[2025] Album HiRes"
        ok, label = engine.download_single_track(
            "Artista", "Album HiRes", "Tema HiRes", 1, 1, "2025", "Electronic & Synthwave",
            str(target), staging_dir=str(self.tmp / "staging"),
        )
        self.assertTrue(ok, label)
        self.assertIn("Hi-Res Master", label)
        final = FLAC(target / "01 - Artista - Tema HiRes.flac")
        self.assertEqual(final.info.bits_per_sample, 24)
        self.assertEqual(final.info.sample_rate, 96000)

    def test_motor_rechaza_flac_transcodificado_desde_opus(self):
        import core.engine as engine
        from mutagen.flac import FLAC

        fake = self.inbox / "Artista - Tema Falso.flac"
        make_flac(fake, seconds=2.0, bits=16)
        f = FLAC(fake)
        f["artist"] = ["Artista"]
        f["title"] = ["Tema Falso"]
        f["SOURCE_CODEC"] = ["OPUS"]
        f["AUDIO_FIDELITY"] = ["🎧 Opus 133k @ 48.0 kHz (Audio Oficial → FLAC 16-bit)"]
        f.save()

        target = self.lib / "Rock & Classic Rock" / "Artista" / "[2024] Album"
        with mock.patch.object(engine, "find_archive_candidates", return_value=[]):
            ok, label = engine.download_single_track(
                "Artista", "Album", "Tema Falso", 1, 1, "2024", "Rock & Classic Rock",
                str(target), staging_dir=str(self.tmp / "staging"),
            )
        self.assertFalse(ok)
        self.assertEqual(label, engine.NO_LOSSLESS_LABEL)
        self.assertFalse((target / "01 - Artista - Tema Falso.flac").exists())

    def test_archivo_existente_transcodificado_no_se_da_por_bueno_ni_se_borra(self):
        import core.engine as engine
        from mutagen.flac import FLAC

        target = self.lib / "Rock & Classic Rock" / "Artista" / "[2024] Album"
        target.mkdir(parents=True)
        final = target / "01 - Artista - Tema.flac"
        make_flac(final, seconds=2.0, bits=16)
        f = FLAC(final)
        f["SOURCE_CODEC"] = ["OPUS"]
        f["AUDIO_FIDELITY"] = ["🎧 Opus 133k @ 48.0 kHz (Audio Oficial → FLAC 16-bit)"]
        f.save()
        before = final.read_bytes()
        with mock.patch.object(engine, "find_local_candidates", return_value=[]), \
             mock.patch.object(engine, "find_archive_candidates", return_value=[]):
            ok, label = engine.download_single_track(
                "Artista", "Album", "Tema", 1, 1, "2024", "Rock & Classic Rock",
                str(target), staging_dir=str(self.tmp / "staging"),
            )
        self.assertFalse(ok)
        self.assertEqual(label, engine.NO_LOSSLESS_LABEL)
        self.assertTrue(final.is_file())
        self.assertEqual(final.read_bytes(), before)

    def test_motor_rechaza_flac_local_falso_sin_etiqueta_por_espectro(self):
        import core.engine as engine
        from mutagen.flac import FLAC

        src = make_lowpass_fake_flac(self.inbox / "Artista - Tema Sospechoso.flac", seconds=2.0, cutoff_hz=16000)
        tags = FLAC(src)
        tags["artist"] = ["Artista"]
        tags["title"] = ["Tema Sospechoso"]
        tags.save()
        target = self.lib / "Rock & Classic Rock" / "Artista" / "[2024] Album"
        with mock.patch.object(engine, "find_archive_candidates", return_value=[]):
            ok, label = engine.download_single_track(
                "Artista", "Album", "Tema Sospechoso", 1, 1, "2024", "Rock & Classic Rock",
                str(target), staging_dir=str(self.tmp / "staging"),
            )
        self.assertFalse(ok)
        self.assertEqual(label, engine.NO_LOSSLESS_LABEL)
        self.assertFalse((target / "01 - Artista - Tema Sospechoso.flac").exists())
        self.assertTrue(src.exists(), "El original del usuario no debe borrarse")

    def test_archive_filtra_licencia_artista_y_prioriza_flac_nativo(self):
        import core.lossless_sources as ls

        ls.clear_caches()
        metadata = {
            "bien": {
                "metadata": {
                    "title": "Artista - Album",
                    "creator": "Artista",
                    "collection": ["opensource_audio"],
                    "licenseurl": "https://creativecommons.org/licenses/by/4.0/",
                },
                "files": [
                    {"name": "Artista - Tema.mp3", "format": "VBR MP3", "title": "Tema", "artist": "Artista", "size": "1000"},
                    {"name": "Artista - Tema.flac", "format": "24bit Flac", "title": "Tema", "artist": "Artista", "size": "20000"},
                ],
            },
            "sin_licencia": {
                "metadata": {"title": "Tema", "creator": "Artista", "collection": ["opensource_audio"]},
                "files": [
                    {"name": "Tema.flac", "format": "Flac", "title": "Tema", "artist": "Artista", "size": "20000"},
                ],
            },
            "otro_artista": {
                "metadata": {
                    "title": "Tema",
                    "creator": "Otro Artista",
                    "licenseurl": "https://creativecommons.org/licenses/by/4.0/",
                },
                "files": [
                    {"name": "Tema.flac", "format": "Flac", "title": "Tema", "artist": "Otro Artista", "size": "20000"},
                ],
            },
        }
        docs = [{"identifier": key} for key in metadata]
        fake_search = lambda query, rows=8: docs
        fake_meta = lambda ident: metadata[ident]
        with mock.patch.object(ls, "search_archive_items", side_effect=fake_search), \
             mock.patch.object(ls, "fetch_archive_metadata", side_effect=fake_meta):
            candidates = ls.find_archive_candidates("Artista", "Album", "Tema")
        self.assertEqual(len(candidates), 1, candidates)
        cand = candidates[0]
        self.assertEqual(cand["identifier"], "bien")
        self.assertEqual(cand["filename"], "Artista - Tema.flac")
        self.assertEqual(cand["bits"], 24)
        self.assertEqual(cand["provider"], "Internet Archive")
        self.assertIn("Artista%20-%20Tema.flac", cand["url"])

        url = ls.archive_download_url("id con espacio", "Carpeta/Espresso Brown (Lluvia).flac")
        self.assertIn("id%20con%20espacio", url)
        self.assertIn("Espresso%20Brown%20%28Lluvia%29.flac", url)

    def test_engine_sin_ytdlp_en_codigo_de_descarga(self):
        engine_src = (ROOT / "core" / "engine.py").read_text(encoding="utf-8")
        self.assertNotIn("yt-dlp", engine_src)
        self.assertNotIn("--audio-format", engine_src)
        self.assertIn("find_archive_candidates", engine_src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
