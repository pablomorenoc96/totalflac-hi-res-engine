# Changelog

## 3.0.0 — 2026-12-23

Rebranding a **TotalFLAC Hi-Res Engine** e integración del motor Hi-Res opcional Flacora.

### Añadido
- **Integración Flacora** (`core/flacora.py` + puente `TotalFLACBridge` en `app.py` + sección de progreso en la interfaz):
  - Botón **Hi-Res** en la barra de búsqueda, indicador de conexión y registro de progreso.
  - Lanzamiento gestionado del binario local de Flacora (`~/Descargas/Flacora-1.0.9-linux-x64.AppImage`) con bloqueo para evitar arranques duplicados y cierre ordenado al salir de la aplicación.
  - Comunicación JSON-RPC por socket Unix; si Flacora no está instalado, el botón queda desactivado sin afectar al motor lossless local.
- **Rebranding TotalFLAC**: clase `TotalFLACBridge`, variables de entorno `TOTALFLAC_*`, configuración en `~/.config/totalflac-hi-res-engine/config.json`, iconos, lanzadores, instalador y accesos de escritorio renombrados.

### Cambiado
- `core/lossless_sources.py` usa el User-Agent de TotalFLAC 3.0.
- Documentación, README y pruebas renombradas/actualizadas a `tests/test_totalflac.py` y versión 3.0.0.

### Corregido
- La prueba de coherencia de versión y las referencias a la versión anterior quedaron alineadas con 3.0.0.
- La interfaz tolera respuestas nulas del puente Flacora sin lanzar errores.
- `core/flacora.py` comprueba que el binario exista antes de lanzarlo y evita procesos huérfanos o duplicados.

## 2.1.0 — 2026-12-22

Descarga estricta de FLAC sin pérdida real, sin conversiones de fuentes con pérdida.

### Añadido
- **Motor lossless real** (`core/lossless_sources.py` + `core/engine.py`):
  - Búsqueda y descarga de FLAC nativo desde **Internet Archive** (colección `etree` / Live Music Archive o licencias Creative Commons / dominio público), con validación de artista, título, licencia y calidad.
  - Importación de **FLAC propio** desde carpeta local de entrada (`lossless_inbox`, `SPOTIFLAC_LOSSLESS_INBOX` o `_ENTRADA_DESCARGAS`).
  - Verificación con `ffprobe` (codec FLAC nativo) y decodificación completa con `ffmpeg` (0 errores) antes de aceptar el archivo.
  - Etiquetas de trazabilidad: `SOURCE_CODEC=FLAC`, `LOSSLESS_SOURCE` y `SOURCE_URL`; `AUDIO_FIDELITY` indica la resolución real (16-bit CD o 24-bit Hi-Res).
- **Editor de configuración**: `get_lossless_inbox_dirs()` y variable `SPOTIFLAC_LOSSLESS_INBOX`.
- **Auditoría anti-FLAC-falso** (`core/auditor.py`, `auditar_flac_falsos.py` y botón `🔍 Auditar FLAC Falsos`):
  - Detecta etiquetas de origen con pérdida (`SOURCE_CODEC=OPUS/AAC/MP3/...`, `AUDIO_FIDELITY` de streaming/transcodificación), extensiones `.flac` que no son FLAC real y 24-bit rellenado desde 16-bit.
  - Análisis espectral (numpy si está; FFT en Python puro como respaldo) para detectar transcodificaciones sin etiqueta con corte de agudos (~16–20 kHz) y Hi-Res falso remuestreado sin contenido real sobre 24 kHz.
  - Informe `_FLAC_FALSOS_DETECTADOS.txt`; nunca borra ni mueve archivos.
  - El motor aplica esta auditoría automáticamente a cada pista antes de aceptarla; si es falsa o sospechosa la descarta y devuelve `Sin fuente FLAC sin pérdida`.
- Pruebas automáticas del motor lossless: 39 pruebas en total (rechazo de transcodificados etiquetados y sin etiqueta, detección de Hi-Res falso y 24-bit rellenado, importación local 16-bit y 24-bit/96 kHz, filtro de licencia/artista en Internet Archive, CLI de auditoría, ausencia total de `yt-dlp` en la descarga).
- **Corrección de resumen de descarga (v2.1.0):** un álbum solo cuenta como completado si todas sus pistas se guardaron en FLAC sin pérdida real. Si no hay fuente lossless, la interfaz y la CLI lo indican claramente (0/N, sin fuente) y ya no muestran un falso «3 de 3 álbumes completos». 40 pruebas en total.

### Cambiado
- **Sin conversión con pérdida**: el motor ya no usa YouTube/`yt-dlp` para bajar audio ni convierte Opus/AAC/MP3 a FLAC. Si no hay FLAC nativo real, devuelve `Sin fuente FLAC sin pérdida` y no crea ningún archivo falso.
- **Interfaz y scripts**: mensajes y estados honestos (`💿 Lossless CD`, `⭐ Hi-Res Master`, `❌ Sin fuente FLAC sin pérdida`); resumen de descarga con pistas completadas y pendientes sin fuente; scripts heredados de conversión de YouTube deshabilitados.
- `actualizar_biblioteca.py` delega la descarga en el motor estricto y `download_album` ya no descarga álbumes completos desde YouTube.
- `requirements.txt` sin `yt-dlp` para la aplicación principal.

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
