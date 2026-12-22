# Changelog

## 2.0.0 — 2026-12-22

Primera versión multiplataforma (Linux + Windows) con base sólida y sin procesos residentes.

### Añadido
- **Interfaz nativa en Linux** con PyQt6 + Qt WebEngine (`QWebChannel`) y puente `ui/qt_bridge.js`; en Windows se conserva `pywebview`.
- **Configuración central multiplataforma** en `core/config.py`:
  - Archivo JSON opcional en `~/.config/spotiflac-hi-res-engine/config.json` (Linux) o `%APPDATA%\SpotiFLAC Hi-Res Engine\config.json` (Windows).
  - Variables de entorno: `SPOTIFLAC_LIBRARY`, `SPOTIFLAC_CONFIG`, `SPOTIFLAC_PLAYER`, `SPOTIFLAC_STATS_CACHE`.
  - Rutas derivadas de la biblioteca configurada (sin rutas fijas `D:\MUSICA` en el código).
- **Icono propio** de vinilo con onda ámbar y etiqueta azul: SVG, PNG de 16 a 512 px, `.ico` multirresolución y vista previa en `assets/`.
- **Lanzadores Linux** (`INICIAR_APP.sh`, `ACTUALIZAR_BIBLIOTECA.sh`, `DESCARGAR_DISCOGRAFIA.sh`, `DESCARGAR_MUSICA.sh`, `REPARAR_INCOMPLETOS.sh`, `PROCESAR_DESCARGAS.sh`) e instalador de accesos e iconos `instalar_linux.sh` (con `--desinstalar`).
- **Pruebas automáticas** en `tests/test_spotiflac.py` con bibliotecas sintéticas (nunca tocan música real).
- Descarga de álbum en hilo separado con eventos `onTrackProgress` / `onDownloadComplete` para no congelar la interfaz.
- Estadísticas reales de la biblioteca con caché (`SPOTIFLAC_STATS_CACHE`), calculadas con `core.auditor.compute_library_stats`.

### Corregido
- **Auditoría real**: portada obligatoria, detección de huecos de numeración, pistas truncadas, álbumes fantasma (solo portada) y FLAC nativo sin etiqueta `SOURCE_CODEC` (ya no se marca como streaming).
- **Monitor**: los álbumes incompletos (solo portada/vacío) se registran como conocidos y dejan de aparecer como lanzamientos nuevos cada vez; el año máximo ya no se queda congelado en 2018.
- **Discografía**: filtro por `record_type` (`album`/`ep`, sin sencillos), deduplicación que conserva `(Part 1)` / `(Part 2)` y búsqueda de carpeta local sin coincidencias destructivas por subcadena.
- **Cuarentena**: `reconcile_quarantine` ya no borra archivos; los mueve a `_CUARENTENA_RESUELTA` y lo registra en el log.
- **Sin instalación automática de dependencias**: la app ya no ejecuta `pip install`; si falta `mutagen`, muestra instrucciones y termina.
- **Interfaz**: títulos con apóstrofos o comillas ya no rompen los botones (listeners reales y escape HTML), rutas y estadísticas dinámicas, cierre seguro de la app.
- **`safe_move`**: no borra el destino antes de reemplazarlo.
- `requirements.txt` limpio: sin `requests` sin usar; dependencias por plataforma.
- `_ALBUMES_INCOMPLETOS_DETECTADOS.txt`, `_CUARENTENA_INCOMPLETAS/`, `_CUARENTENA_RESUELTA/` y `_REEMPLAZADOS_BACKUP/` fuera del control de git.

## 1.0.0
- Versión inicial para Windows: descarga Hi-Res/Lossless, auditoría ffmpeg, etiquetado Vorbis, GUI PyWebView, monitor de biblioteca y reparación de álbumes incompletos.
