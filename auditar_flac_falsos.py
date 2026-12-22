#!/usr/bin/env python3
"""
SpotiFLAC Hi-Res Engine - Auditor de FLAC falsos.

Revisa una carpeta (por defecto la biblioteca configurada) buscando:
  * Etiquetas SOURCE_CODEC/AUDIO_FIDELITY que delaten Opus/AAC/MP3/streaming.
  * Archivos .flac que en realidad no son contenedor FLAC.
  * FLAC de 24 bits rellenados desde 16 bits (byte bajo siempre cero).
  * Con analisis profundo (por defecto): corte espectral de transcodificacion
    con perdida o Hi-Res falso remuestreado desde 44.1/48 kHz.

No borra ni mueve archivos: solo informa y genera
_FLAC_FALSOS_DETECTADOS.txt en la carpeta auditada.
"""

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import config
from core.auditor import audit_fake_flacs, save_fake_flac_report


def main():
    parser = argparse.ArgumentParser(
        description="Audita FLAC falsos (conversion con perdida, Hi-Res falso, relleno 24-bit)."
    )
    parser.add_argument(
        "--ruta",
        default=None,
        help="Carpeta a auditar (por defecto la biblioteca configurada).",
    )
    parser.add_argument(
        "--rapido",
        action="store_true",
        help="Solo etiquetas/contenedor/24-bit (sin analisis espectral, mucho mas rapido).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Muestra el resultado completo en JSON en lugar de texto.",
    )
    parser.add_argument(
        "--sin-informe",
        action="store_true",
        help="No escribe _FLAC_FALSOS_DETECTADOS.txt.",
    )
    args = parser.parse_args()

    root = args.ruta or str(config.get_library_root())
    deep = not args.rapido
    result = audit_fake_flacs(root, deep=deep)
    report_path = None
    if not args.sin_informe:
        report_path = save_fake_flac_report(result)
        result["report_path"] = report_path

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("=" * 78)
        print(" AUDITORIA DE FLAC FALSOS - SpotiFLAC Hi-Res Engine")
        print(f" Carpeta: {root}")
        print(f" Modo: {'PROFUNDO (etiquetas + espectro)' if deep else 'RAPIDO (etiquetas/contenedor/24-bit)'}")
        print("=" * 78)
        print(f" FLAC revisados : {result['total_flac']}")
        print(f" FLAC correctos : {result['ok_count']}")
        print(f" FLAC falsos    : {result['fake_count']}")
        print(f" Sospechosos    : {result['suspicious_count']}")
        print(f" Errores lectura: {result['error_count']}")

        for title, key in (
            ("FLAC FALSOS DETECTADOS", "fake_flacs"),
            ("FLAC SOSPECHOSOS", "suspicious_flacs"),
            ("ERRORES DE LECTURA", "errors"),
        ):
            items = result.get(key) or []
            if not items:
                continue
            print(f"\n--- {title} ({len(items)}) ---")
            for item in items[:80]:
                print(f"  [X] {item.get('path')}")
                print(f"      {item.get('message') or '; '.join(item.get('reasons') or [])}")
            if len(items) > 80:
                print(f"  ... y {len(items) - 80} mas (ver informe completo)")
        if report_path:
            print(f"\nInforme guardado en: {report_path}")
        print("\nNo se borro ni movio ningun archivo.")

    return 1 if (result["fake_count"] or result["suspicious_count"]) else 0


if __name__ == "__main__":
    sys.exit(main())
