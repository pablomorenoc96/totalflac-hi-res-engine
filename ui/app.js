/**
 * TotalFLAC Hi-Res Engine — Audiophile Frontend Controller
 * Communicates with PyQt6 QWebChannel Python Bridge
 */

let currentAlbumData = null;
let currentDiscographyData = null;
let isDownloading = false;
let isRepairing = false;
let runtimeInfo = null;

function escapeHtml(value) {
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function getApi() {
  return (window.pywebview && window.pywebview.api) ? window.pywebview.api : null;
}

// ================================================================
// Modal system (replaces alert / confirm)
// ================================================================

function showModal({ title, message, buttons }) {
  return new Promise(resolve => {
    const overlay = document.getElementById('modalOverlay');
    const titleEl = document.getElementById('modalTitle');
    const msgEl = document.getElementById('modalMessage');
    const btnsEl = document.getElementById('modalButtons');

    titleEl.innerText = title || '';
    msgEl.innerText = message || '';
    btnsEl.innerHTML = '';

    (buttons || [{ label: 'Aceptar', value: true, primary: true }]).forEach(b => {
      const btn = document.createElement('button');
      btn.className = b.primary ? 'btn btn--primary btn--sm' : 'btn btn--ghost btn--sm';
      if (b.danger) btn.className = 'btn btn--danger btn--sm';
      btn.textContent = b.label;
      btn.onclick = () => { hideModal(); resolve(b.value); };
      btnsEl.appendChild(btn);
    });

    overlay.classList.remove('hidden');
    requestAnimationFrame(() => overlay.classList.add('visible'));
  });
}

function showAlert(message, title) {
  return showModal({
    title: title || 'TotalFLAC',
    message,
    buttons: [{ label: 'Aceptar', value: true, primary: true }]
  });
}

function showConfirm(message, title) {
  return showModal({
    title: title || 'Confirmar',
    message,
    buttons: [
      { label: 'Cancelar', value: false },
      { label: 'Confirmar', value: true, primary: true }
    ]
  });
}

function hideModal() {
  const overlay = document.getElementById('modalOverlay');
  overlay.classList.remove('visible');
  setTimeout(() => overlay.classList.add('hidden'), 200);
}

// ================================================================
// 1. Tab Navigation
// ================================================================

function switchTab(tabId) {
  const tabs = ['download', 'library', 'audit', 'settings'];
  tabs.forEach(tab => {
    const el = document.getElementById(`tab-${tab}`);
    if (el) el.classList.remove('active');
  });

  const activeContent = document.getElementById(`tab-${tabId}`);
  if (activeContent) activeContent.classList.add('active');

  const navItems = document.querySelectorAll('.nav-menu .nav-item');
  navItems.forEach(item => {
    item.classList.remove('active');
    const text = item.innerText.toLowerCase();
    if (
      (tabId === 'download' && text.includes('descargar')) ||
      (tabId === 'library' && text.includes('biblioteca')) ||
      (tabId === 'audit' && text.includes('auditor')) ||
      (tabId === 'settings' && text.includes('configurac'))
    ) {
      item.classList.add('active');
    }
  });
}

// ================================================================
// 2. Format Duration (seconds to MM:SS)
// ================================================================

function formatDuration(sec) {
  if (!sec || isNaN(sec)) return "--:--";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s < 10 ? '0' : ''}${s}`;
}

// ================================================================
// 3. Search Full Artist Discography
// ================================================================

async function searchDiscography() {
  const query = document.getElementById('searchInput').value.trim();
  if (!query) return;

  const btnDisco = document.querySelector('.btn-elegir');
  const origText = btnDisco ? btnDisco.innerText : 'Elegir';
  if (btnDisco) { btnDisco.innerText = "..."; btnDisco.disabled = true; }

  try {
    const api = getApi();
    if (!api) {
      await showAlert("La API de TotalFLAC Hi-Res Engine no está conectada.");
      return;
    }

    const data = await api.get_artist_discography(query);
    if (!data || !data.success) {
      await showAlert(data && data.error ? data.error : "No se encontró discografía para este artista.");
      return;
    }

    currentDiscographyData = data;
    renderDiscographyView(data);
  } catch (err) {
    console.error("Error al buscar discografía:", err);
    await showAlert("Error al buscar discografía: " + err);
  } finally {
    if (btnDisco) { btnDisco.innerText = origText; btnDisco.disabled = false; }
  }
}

function renderDiscographyView(data) {
  switchTab('download');
  document.getElementById('emptySearchState').classList.add('hidden');
  document.getElementById('albumHero').classList.add('hidden');
  document.getElementById('tracklistSection').classList.add('hidden');
  document.getElementById('discographySection').classList.remove('hidden');

  document.getElementById('discoArtistTitle').innerText = `${data.artist} — Discografía (${data.genre})`;
  document.getElementById('discoArtistSub').innerText = `${data.albums.length} lanzamientos oficiales detectados. Selecciona los álbumes que deseas descargar o marca todos.`;

  const grid = document.getElementById('discoAlbumsGrid');
  grid.innerHTML = '';

  data.albums.forEach((alb, idx) => {
    const card = document.createElement('div');
    const isComp = !!alb.already_downloaded;
    const isChecked = !isComp;
    card.id = `disco-card-${alb.id}`;
    card.className = `disco-album-card ${isChecked ? 'selected' : ''}`;
    card.style.animationDelay = `${idx * 30}ms`;

    const badgeStatus = isComp
      ? `<span class="badge" style="background: rgba(34,197,94,0.08); color: #22C55E; font-size: 11px;">${icon('check-circle', 12)} En Biblioteca (${escapeHtml(alb.local_tracks)} pistas)</span>`
      : `<span class="badge" style="background: rgba(200,169,96,0.1); color: #C8A960; font-size: 11px;">${icon('clock', 12)} Pendiente</span>`;

    const coverUrl = /^https?:\/\//i.test(String(alb.cover || '')) ? alb.cover : '';
    card.innerHTML = `
      <div class="disco-card-top-row">
        <input type="checkbox" id="disco-chk-${escapeHtml(alb.id)}" class="disco-checkbox" ${isChecked ? 'checked' : ''} />
      </div>
      <img class="disco-album-cover" src="${escapeHtml(coverUrl)}" alt="${escapeHtml(alb.title)}" />
      <div class="disco-album-title" title="${escapeHtml(alb.title)}">${escapeHtml(alb.title)}</div>
      <div class="disco-album-year">[${escapeHtml(alb.year)}] &bull; ${escapeHtml(alb.type)}</div>
      <div style="margin-bottom: 10px;">${badgeStatus}</div>
    `;

    const chk = card.querySelector('.disco-checkbox');
    if (chk) chk.addEventListener('change', () => onAlbumCheckboxChange(chk.checked, alb.id));

    const actionBtn = document.createElement('button');
    actionBtn.type = 'button';
    actionBtn.className = isComp ? 'btn btn--ghost btn--sm' : 'btn btn--primary btn--sm';
    actionBtn.style.marginTop = 'auto';
    actionBtn.innerHTML = isComp
      ? `${icon('disc', 14)} Ver Pistas`
      : `${icon('download', 14)} Descargar Solo Este`;
    actionBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      document.getElementById('searchInput').value = `${data.artist} - ${alb.title}`;
      searchAlbum();
    });
    card.appendChild(actionBtn);

    card.onclick = (e) => {
      if (e.target.tagName.toLowerCase() === 'button' || e.target.classList.contains('disco-checkbox')) return;
      if (chk) {
        chk.checked = !chk.checked;
        onAlbumCheckboxChange(chk.checked, alb.id);
      }
    };
    grid.appendChild(card);
  });

  updateSelectedCount();
}

function onAlbumCheckboxChange(checked, albId) {
  const card = document.getElementById(`disco-card-${albId}`);
  if (card) {
    if (checked) card.classList.add('selected');
    else card.classList.remove('selected');
  }
  updateSelectedCount();
}

function toggleSelectAllDisco(check) {
  if (!currentDiscographyData || !currentDiscographyData.albums) return;
  currentDiscographyData.albums.forEach(alb => {
    const chk = document.getElementById(`disco-chk-${alb.id}`);
    const card = document.getElementById(`disco-card-${alb.id}`);
    if (chk) chk.checked = check;
    if (card) {
      if (check) card.classList.add('selected');
      else card.classList.remove('selected');
    }
  });
  updateSelectedCount();
}

function updateSelectedCount() {
  const checkboxes = document.querySelectorAll('.disco-checkbox');
  let selected = 0;
  checkboxes.forEach(c => { if (c.checked) selected++; });
  const btn = document.getElementById('btnDownloadSelectedDisco');
  if (btn) {
    btn.innerHTML = `${icon('zap', 16)} Descargar Seleccionados (${selected}) solo FLAC real`;
    btn.disabled = (selected === 0);
  }
}

// ================================================================
// Download Only Selected Albums in Discography
// ================================================================

async function downloadSelectedDiscography() {
  if (!currentDiscographyData || !currentDiscographyData.albums) return;

  const selectedAlbums = currentDiscographyData.albums.filter(alb => {
    const chk = document.getElementById(`disco-chk-${alb.id}`);
    return chk && chk.checked;
  });

  if (selectedAlbums.length === 0) {
    await showAlert("Por favor, selecciona al menos un álbum marcando la casilla.");
    return;
  }

  const confirmDownload = await showConfirm(`Se descargarán ${selectedAlbums.length} álbum(es) seleccionados de ${currentDiscographyData.artist}. ¿Deseas descargar solo pistas con FLAC sin pérdida real disponible?`);
  if (!confirmDownload) return;

  const btnSelected = document.getElementById('btnDownloadSelectedDisco');
  btnSelected.disabled = true;
  let successCount = 0;
  let partialCount = 0;

  for (let i = 0; i < selectedAlbums.length; i++) {
    const alb = selectedAlbums[i];
    btnSelected.innerText = `Descargando (${i + 1}/${selectedAlbums.length}): ${alb.title}...`;

    const card = document.getElementById(`disco-card-${alb.id}`);
    if (card) {
      const badge = card.querySelector('.badge');
      if (badge) {
        badge.style.background = 'rgba(200,169,96,0.1)';
        badge.style.color = '#C8A960';
        badge.innerHTML = `${icon('download', 12)} Descargando...`;
      }
    }

    document.getElementById('searchInput').value = `${currentDiscographyData.artist} - ${alb.title}`;
    await searchAlbum();
    const downloadResult = await startDownload();

    const cardBadge = card ? card.querySelector('.badge') : null;
    const saved = downloadResult && downloadResult.completed != null ? downloadResult.completed : 0;
    const totalTracks = downloadResult && downloadResult.total != null ? downloadResult.total : 0;
    if (downloadResult && downloadResult.success) {
      successCount++;
      if (cardBadge) {
        cardBadge.style.background = 'rgba(34,197,94,0.08)';
        cardBadge.style.color = '#22C55E';
        cardBadge.innerHTML = `${icon('check-circle', 12)} En Biblioteca`;
      }
    } else if (downloadResult && saved > 0) {
      partialCount++;
      if (cardBadge) {
        cardBadge.style.background = 'rgba(245,158,11,0.1)';
        cardBadge.style.color = '#FBBF24';
        cardBadge.innerHTML = `${icon('alert-triangle', 12)} Parcial (${saved}/${totalTracks})`;
      }
    } else if (cardBadge) {
      cardBadge.style.background = 'rgba(239,68,68,0.1)';
      cardBadge.style.color = '#F87171';
      cardBadge.innerHTML = `${icon('x-circle', 12)} Sin fuente lossless`;
    }
  }

  btnSelected.disabled = false;
  btnSelected.innerHTML = `${icon('zap', 16)} Descargar Seleccionados solo FLAC real`;
  const totalAlbums = selectedAlbums.length;
  if (successCount === totalAlbums) {
    await showAlert(`Descarga finalizada: ${successCount} de ${totalAlbums} álbumes quedaron con todas sus pistas en FLAC sin pérdida real.`, 'Descarga completa');
  } else {
    const failedAlbums = totalAlbums - successCount;
    const emptyAlbums = failedAlbums - partialCount;
    let resumen = `Descarga finalizada: ${successCount} de ${totalAlbums} álbumes completos en FLAC sin pérdida real.`;
    if (partialCount > 0) resumen += ` ${partialCount} quedaron parciales.`;
    if (emptyAlbums > 0) resumen += ` ${emptyAlbums} no tenían fuente FLAC sin pérdida.`;
    resumen += ' No se guardó ni convirtió audio con pérdida.';
    await showAlert(resumen, 'Resultado de descarga');
  }
  searchDiscography();
}

// ================================================================
// 3b. Search Album / Spotify URL / Deezer URL
// ================================================================

async function searchAlbum() {
  const query = document.getElementById('searchInput').value.trim();
  if (!query) return;

  const btnSearch = document.querySelector('.btn-elegir');
  const originalText = btnSearch ? btnSearch.innerText : 'Elegir';
  if (btnSearch) { btnSearch.innerText = "..."; btnSearch.disabled = true; }

  try {
    const api = getApi();
    if (!api) {
      await showAlert("La API de TotalFLAC Hi-Res Engine no está conectada.");
      return;
    }

    const data = await api.search(query);

    if (!data || !data.success) {
      await showAlert(data && data.error ? data.error : "No se encontró el álbum o metadata en Deezer/Spotify.");
      return;
    }

    currentAlbumData = data.album;
    renderAlbumHero(currentAlbumData);
    renderTracklist(currentAlbumData.tracks);

    switchTab('download');
    document.getElementById('emptySearchState').classList.add('hidden');
    document.getElementById('albumHero').classList.remove('hidden');
    document.getElementById('tracklistSection').classList.remove('hidden');

  } catch (err) {
    console.error("Error al buscar:", err);
    await showAlert("Error interno al buscar: " + err);
  } finally {
    if (btnSearch) { btnSearch.innerText = originalText; btnSearch.disabled = false; }
  }
}

// ================================================================
// 4. Render Album Details
// ================================================================

function renderAlbumHero(alb) {
  document.getElementById('albumTitleText').innerText = alb.title;
  document.getElementById('albumArtistText').innerText = alb.artist;
  document.getElementById('albumYearText').innerText = alb.year || "N/A";
  document.getElementById('albumGenreText').innerText = alb.genre || "Desconocido";
  document.getElementById('albumTracksCount').innerText = alb.tracks ? alb.tracks.length : 0;

  const coverEl = document.getElementById('albumCoverImg');
  if (alb.cover_xl) {
    coverEl.src = alb.cover_xl;
  } else if (alb.cover_medium) {
    coverEl.src = alb.cover_medium;
  } else {
    coverEl.src = "";
  }

  const btnDownload = document.getElementById('btnStartDownload');
  btnDownload.disabled = false;
  btnDownload.innerHTML = `${icon('download', 16)} Descargar Álbum Completo`;
}

// ================================================================
// 5. Render Tracklist
// ================================================================

function renderTracklist(tracks) {
  const tbody = document.getElementById('tracklistTbody');
  tbody.innerHTML = '';

  tracks.forEach((t, idx) => {
    const row = document.createElement('tr');
    row.id = `track-row-${idx}`;
    row.innerHTML = `
      <td class="track-pos">${escapeHtml(t.track_position || (idx + 1))}</td>
      <td class="track-title-col">${escapeHtml(t.title)}</td>
      <td>${formatDuration(t.duration)}</td>
      <td><span id="track-status-${idx}" class="track-status-badge status-waiting">${icon('clock', 12)} Pendiente</span></td>
    `;
    tbody.appendChild(row);
  });
}

// ================================================================
// 6. Start Download Process
// ================================================================

let downloadCompletionResolver = null;

function finishDownloadUI(res) {
  isDownloading = false;
  const btnDownload = document.getElementById('btnStartDownload');
  const count = res && res.completed != null ? res.completed : 0;
  const failed = res && res.failed != null ? res.failed : 0;
  const total = res && res.total != null ? res.total : count + failed;
  const progressText = document.getElementById('progressText');
  const pFill = document.getElementById('progressBarFill');
  if (pFill) pFill.classList.remove('pulsing');

  if (count === 0 && failed > 0) {
    progressText.innerText = `Sin fuente FLAC sin pérdida real: ${count}/${total} pistas guardadas (${failed} sin fuente). No se convirtió audio con pérdida.`;
  } else if (failed > 0) {
    progressText.innerText = `Parcial: ${count}/${total} pistas en FLAC sin pérdida (${failed} sin fuente lossless).`;
  } else {
    progressText.innerText = `Completado: ${count}/${total} pistas FLAC sin pérdida verificadas.`;
  }
  document.getElementById('progressBarFill').style.width = '100%';
  document.getElementById('progressPercent').innerText = '100%';
  if (btnDownload) {
    btnDownload.disabled = false;
    btnDownload.innerHTML = failed > 0
      ? `${icon('refresh-cw', 16)} Reintentar Descarga`
      : `${icon('check-circle', 16)} Álbum Descargado`;
  }
  if (downloadCompletionResolver) {
    const resolve = downloadCompletionResolver;
    downloadCompletionResolver = null;
    resolve(res);
  }
}

function failDownloadUI(message) {
  isDownloading = false;
  const btnDownload = document.getElementById('btnStartDownload');
  const pFill = document.getElementById('progressBarFill');
  if (pFill) pFill.classList.remove('pulsing');
  document.getElementById('progressText').innerText = `Proceso finalizado con advertencias: ${message || ''}`;
  if (btnDownload) {
    btnDownload.disabled = false;
    btnDownload.innerHTML = `${icon('refresh-cw', 16)} Reintentar Descarga`;
  }
  if (downloadCompletionResolver) {
    const resolve = downloadCompletionResolver;
    downloadCompletionResolver = null;
    resolve({ success: false, error: message || 'Error en la descarga' });
  }
}

async function startDownload() {
  if (isDownloading) return { success: false, error: 'Ya hay una descarga en curso.' };
  if (!currentAlbumData || !currentAlbumData.tracks || currentAlbumData.tracks.length === 0) {
    await showAlert("No hay álbum seleccionado para descargar.");
    return { success: false, error: 'No hay álbum seleccionado.' };
  }
  const api = getApi();
  if (!api) {
    await showAlert("La API de TotalFLAC Hi-Res Engine no está conectada.");
    return { success: false, error: 'API no conectada.' };
  }

  isDownloading = true;
  const btnDownload = document.getElementById('btnStartDownload');
  btnDownload.disabled = true;
  btnDownload.innerHTML = `${icon('clock', 16)} Descargando...`;

  const progressCard = document.getElementById('overallProgressCard');
  progressCard.style.display = 'block';
  progressCard.classList.add('active');
  const pFill = document.getElementById('progressBarFill');
  pFill.style.width = '0%';
  pFill.classList.add('pulsing');
  document.getElementById('progressPercent').innerText = '0%';
  document.getElementById('progressText').innerText = 'Iniciando búsqueda de FLAC sin pérdida real y auditoría...';

  let resolveCompletion;
  const completion = new Promise(resolve => { resolveCompletion = resolve; });
  downloadCompletionResolver = resolveCompletion;

  try {
    const res = await api.download_current_album();
    if (res && res.started) {
      return await completion;
    }
    if (res && res.success) {
      finishDownloadUI(res);
      return res;
    }
    const message = res && res.error ? res.error : 'Error desconocido';
    failDownloadUI(message);
    return { success: false, error: message };
  } catch (err) {
    console.error("Error al descargar:", err);
    failDownloadUI(String(err));
    return { success: false, error: String(err) };
  } finally {
    if (downloadCompletionResolver === resolveCompletion) {
      downloadCompletionResolver = null;
    }
  }
}

window.onDownloadComplete = function(res) {
  if (res && res.total != null && res.completed != null) {
    finishDownloadUI(res);
  } else if (res && res.success) {
    finishDownloadUI(res);
  } else {
    failDownloadUI(res && res.error ? res.error : 'Error en la descarga');
  }
};

// ================================================================
// 7. Realtime Callback from Python Bridge
// ================================================================

window.onTrackProgress = function(idx, total, status, label, percent) {
  const badge = document.getElementById(`track-status-${idx}`);
  if (badge) {
    if (status === 'downloading') {
      badge.className = 'track-status-badge status-downloading';
      badge.innerHTML = `${icon('download', 12)} Descargando...`;
    } else if (status === 'auditing') {
      badge.className = 'track-status-badge status-auditing';
      badge.innerHTML = `${icon('shield', 12)} Auditando ffmpeg...`;
    } else if (status === 'completed') {
      badge.className = 'track-status-badge status-completed';
      badge.innerHTML = `${icon('disc', 12)} ${label || 'FLAC sin pérdida'}`;
    } else if (status === 'failed') {
      badge.className = 'track-status-badge';
      badge.style.backgroundColor = '#ef4444';
      badge.style.color = '#ffffff';
      badge.innerHTML = label ? `${icon('x-circle', 12)} ${label}` : `${icon('x-circle', 12)} Sin fuente lossless`;
      badge.title = label || 'No hay FLAC sin pérdida real disponible para esta pista';
    }
  }

  const pBar = document.getElementById('progressBarFill');
  const pPct = document.getElementById('progressPercent');
  const pTxt = document.getElementById('progressText');

  if (pBar) pBar.style.width = `${percent}%`;
  if (pPct) pPct.innerText = `${percent}%`;
  if (pTxt) pTxt.innerText = `Procesando pista ${idx + 1} de ${total}: ${currentAlbumData ? currentAlbumData.tracks[idx].title : ''}`;
};

// ================================================================
// 8. Close App
// ================================================================

async function closeApp() {
  const api = getApi();
  if (api && api.close_app) {
    try {
      await api.close_app();
      return;
    } catch (e) {
      console.error("Error cerrando la aplicación:", e);
    }
  }
  window.close();
}

// ================================================================
// 9. Scan Library / Monitor
// ================================================================

async function scanLibrary() {
  switchTab('audit');
  appendAuditLog('[INFO] Iniciando escaneo del monitor de biblioteca...', 'info');

  try {
    const api = getApi();
    if (api) {
      const res = await api.scan_library();
      if (res && res.success) {
        appendAuditLog(`[SUCCESS] Escaneo completado. ${res.message || 'Biblioteca al día.'}`, 'success');
      } else {
        appendAuditLog(`[WARN] Escaneo finalizado: ${res ? res.error : ''}`, 'warn');
      }
    }
  } catch (e) {
    appendAuditLog(`[ERROR] Fallo al actualizar biblioteca: ${e}`, 'error');
  }
}

// ================================================================
// 10. Run Full Integrity Audit
// ================================================================

async function runIntegrityAudit() {
  switchTab('audit');
  const path = getAuditPath();
  const rootLabel = path || (runtimeInfo && runtimeInfo.library_root ? runtimeInfo.library_root : 'la biblioteca');
  appendAuditLog(`[INFO] Iniciando auditoría de integridad en ${rootLabel}...`, 'info');

  try {
    const api = getApi();
    if (api) {
      const res = await api.run_audit(path);
      if (res && res.started) {
        appendAuditLog('[INFO] Auditoría iniciada en segundo plano...', 'info');
      } else if (res && res.error) {
        appendAuditLog(`[ERROR] ${res.error}`, 'error');
      }
    }
  } catch (e) {
    appendAuditLog(`[ERROR] Fallo en auditoría: ${e}`, 'error');
  }
}

window.onIntegrityResult = function(res) {
  if (!res || !res.success) {
    appendAuditLog(`[ERROR] Error en auditoría: ${res ? res.error : ''}`, 'error');
    return;
  }
  appendAuditLog(`[SUCCESS] Auditoría completada: ${res.total_artists} artistas, ${res.total_albums} álbumes.`, 'success');
  appendAuditLog(`[OK] Álbumes con audio verificado: ${res.complete_albums}.`, 'success');
  if (res.incomplete_count > 0) {
    appendAuditLog(`[ALERTA] Detectados ${res.incomplete_count} álbumes incompletos.`, 'error');
    if (res.sample_incompletes && res.sample_incompletes.length > 0) {
      res.sample_incompletes.slice(0, 8).forEach(a => {
        appendAuditLog(`   -> [${a.genre}] ${a.artist} - [${a.year}] ${a.title} (${a.reason})`, 'error');
      });
      if (res.sample_incompletes.length > 8) {
        appendAuditLog(`   ... y ${res.incomplete_count - 8} más.`, 'info');
      }
    }
  } else {
    appendAuditLog('[PERFECTO] Todos los álbumes cuentan con pistas de audio válidas.', 'success');
  }
};

// ================================================================
// Audit folder picker
// ================================================================

let auditFolder = '';

async function pickAuditFolder() {
  const api = getApi();
  if (!api) return;
  try {
    const res = await api.pick_folder();
    if (res && res.success && res.path) {
      auditFolder = res.path;
      const el = document.getElementById('auditFolderPath');
      if (el) el.value = res.path;
      appendAuditLog(`[INFO] Carpeta seleccionada: ${res.path}`, 'info');
    }
  } catch (e) {
    appendAuditLog(`[ERROR] No se pudo elegir carpeta: ${e}`, 'error');
  }
}

function getAuditPath() {
  return auditFolder || '';
}

// ================================================================
// 10a. Audit Fake FLACs
// ================================================================

async function runFakeFlacAudit() {
  switchTab('audit');
  const path = getAuditPath();
  appendAuditLog(`[INFO] Auditando FLAC falsos en ${path || 'toda la biblioteca'}...`, 'info');

  try {
    const api = getApi();
    if (!api) {
      appendAuditLog('[ERROR] La API no está conectada.', 'error');
      return;
    }
    const res = await api.audit_fake_flacs(path);
    if (res && res.started) {
      appendAuditLog('[INFO] Auditoría iniciada en segundo plano...', 'info');
    } else if (res && res.error) {
      appendAuditLog(`[ERROR] ${res.error}`, 'error');
    }
  } catch (e) {
    appendAuditLog(`[ERROR] Fallo: ${e}`, 'error');
  }
}

window.onAuditProgress = function(msg) {
  appendAuditLog(`[INFO] ${msg}`, 'info');
};

window.onFakeFlacResult = function(res) {
  if (!res || !res.success) {
    appendAuditLog(`[ERROR] Fallo en auditoría: ${res ? res.error : ''}`, 'error');
    return;
  }
  appendAuditLog(`[INFO] FLAC revisados: ${res.total_flac} | correctos: ${res.ok_count} | falsos: ${res.fake_count} | sospechosos: ${res.suspicious_count}`, res.fake_count > 0 ? 'error' : 'success');
  if (res.fake_count > 0 || res.suspicious_count > 0) {
    const flagged = (res.sample_fakes || []).concat(res.sample_suspicious || []);
    flagged.slice(0, 12).forEach(item => {
      appendAuditLog(`   -> ${item.path} :: ${item.message || (item.reasons || []).join('; ')}`, 'error');
    });
    appendAuditLog(`[ALERTA] Hay ${res.fake_count} FLAC falsos. Usa "Reparar FLAC Falsos" para reemplazarlos con FLAC real.`, 'error');
  } else {
    appendAuditLog('[PERFECTO] No se detectaron FLAC falsos.', 'success');
  }
  if (res.report_path) {
    appendAuditLog(`[INFO] Informe: ${res.report_path}`, 'info');
  }
};

// ================================================================
// 10b. Repair Fake FLACs
// ================================================================

async function repairFakeFlacs() {
  switchTab('audit');
  const path = getAuditPath();

  const api = getApi();
  if (!api) { appendAuditLog('[ERROR] La API no está conectada.', 'error'); return; }

  isRepairing = true;
  appendAuditLog(`[INFO] Iniciando reparación de FLAC falsos en ${path || 'toda la biblioteca'}...`, 'info');
  appendAuditLog('[INFO] Buscando reporte previo o auditoría en memoria...', 'info');

  try {
    const result = await api.repair_fake_flacs(path);
    if (!result || !result.started) {
      appendAuditLog(`[ERROR] ${(result && result.error) || 'Error al iniciar.'}`, 'error');
    }
  } catch (err) {
    appendAuditLog(`[ERROR] ${err}`, 'error');
  }
}

// ================================================================
// 10c. Run Repair on Incomplete Albums
// ================================================================

async function repairIncomplete(limit = 10) {
  switchTab('audit');
  const limText = limit > 0 ? `lote de ${limit} álbumes` : 'todos los álbumes incompletos';
  appendAuditLog(`[INFO] Solicitando reparación de ${limText}...`, 'info');

  try {
    const api = getApi();
    if (api) {
      const res = await api.repair_incomplete_albums(limit);
      if (res && res.success) {
        appendAuditLog(`[SUCCESS] ${res.message}`, 'success');
        appendAuditLog(`[INFO] Las canciones faltantes se descargarán directamente en sus carpetas oficiales.`, 'info');
      } else {
        appendAuditLog(`[ERROR] Error al iniciar reparación: ${res ? res.error : ''}`, 'error');
      }
    }
  } catch (e) {
    appendAuditLog(`[ERROR] Fallo al reparar: ${e}`, 'error');
  }
}

// ================================================================
// 11. Append Log Line to Audit Box
// ================================================================

function appendAuditLog(text, level = 'info') {
  const box = document.getElementById('auditLogBox');
  if (!box) return;
  const line = document.createElement('div');
  line.className = `log-line-${level}`;
  line.innerText = text;
  box.appendChild(line);
  box.scrollTop = box.scrollHeight;
}

// ================================================================
// 12. Load Known Artists & Live Stats on Startup
// ================================================================

function updateRuntimeInfoUI(info) {
  runtimeInfo = info || {};
  const rootInput = document.getElementById('settingsLibraryPath');
  if (rootInput && info && info.library_root) rootInput.value = info.library_root;
  const playerInput = document.getElementById('settingsPlayerPath');
  if (playerInput && info && info.player) playerInput.value = info.player;
  const versionLabel = document.getElementById('appVersionLabel');
  if (versionLabel && info && info.version) {
    versionLabel.innerText = `v${info.version}`;
  }
}

function updateHiresStatus(state, text) {
  const dot = document.getElementById('hiresStatusDot');
  const label = document.getElementById('hiresStatusText');
  if (dot) { dot.className = 'status-dot status-dot-' + state; }
  if (label) { label.innerText = text; }
  const btn = document.querySelector('.btn-completo');
  if (btn) { btn.disabled = (state !== 'ok'); }
}

async function pollHiresStatus() {
  const api = getApi();
  if (!api || !api.hires_status) return;
  try {
    const res = await api.hires_status();
    if (res && res.ok) {
      updateHiresStatus('ok', 'Hi-Res: listo');
    } else {
      updateHiresStatus('error', (res && res.detail) || 'Hi-Res: no disponible');
    }
  } catch (e) {
    updateHiresStatus('error', 'Hi-Res: no disponible');
  }
}

window.addEventListener('pywebviewready', async () => {
  hydrateIcons();
  appendAuditLog('[INFO] Interfaz inicializada. Motor TotalFLAC Hi-Res listo.', 'info');

  try {
    const api = getApi();
    if (api) {
      if (api.get_runtime_info) {
        const info = await api.get_runtime_info();
        updateRuntimeInfoUI(info);
        const auditEl = document.getElementById('auditFolderPath');
        if (auditEl && info && info.library_root) {
          auditEl.value = info.library_root;
        }
      }
      const artists = await api.get_known_artists();
      renderKnownArtists(artists);

      const stats = await api.get_library_stats();
      if (stats) { updateStatsUI(stats); }

      pollHiresStatus();
    }
  } catch (e) {
    console.error("Error al cargar datos iniciales:", e);
  }
});

window.onLibraryStats = function(stats) {
  if (stats) updateStatsUI(stats);
};

function renderKnownArtists(artistsMap) {
  const container = document.getElementById('knownArtistsGrid');
  if (!container || !artistsMap) return;
  container.innerHTML = '';

  Object.entries(artistsMap).forEach(([name, data]) => {
    const info = (data && typeof data === 'object') ? data : {};
    const card = document.createElement('div');
    card.className = 'stat-card';
    card.style.cursor = 'pointer';
    card.style.transition = 'all 0.2s ease';
    card.onmouseover = () => { card.style.borderColor = 'var(--accent-gold)'; };
    card.onmouseout = () => { card.style.borderColor = 'var(--border-subtle)'; };
    card.onclick = () => {
      document.getElementById('searchInput').value = name;
      searchDiscography();
    };

    card.innerHTML = `
      <span class="stat-title">${escapeHtml(info.genre || 'Metal')}</span>
      <span class="stat-number" style="font-size: 17px; margin-bottom: 4px;">${escapeHtml(name)}</span>
      <span class="stat-sub" style="color: var(--text-muted); font-size: 11px; line-height: 1.3;">
        ${escapeHtml(info.disambiguation || 'Artista verificado')}
      </span>
    `;
    container.appendChild(card);
  });
}

function updateStatsUI(stats) {
  const statNumbers = document.querySelectorAll('.stat-cards-grid .stat-number');
  if (statNumbers.length >= 4) {
    if (stats.artists != null) statNumbers[0].innerText = stats.artists;
    if (stats.albums != null) statNumbers[1].innerText = stats.albums;
    if (stats.tracks != null) statNumbers[2].innerText = stats.tracks;
    if (stats.hires_pct != null) statNumbers[3].innerText = `${stats.hires_pct}%`;
  }

  const genresSub = document.getElementById('statGenresSub');
  if (genresSub && stats.genres != null) genresSub.innerText = `${stats.genres} géneros ordenados`;

  const coversSub = document.getElementById('statCoversSub');
  if (coversSub && stats.covers_pct != null) coversSub.innerText = `${stats.covers_pct}% con carátula`;

  const tracksSub = document.getElementById('statTracksSub');
  if (tracksSub && stats.flac_tracks != null) tracksSub.innerText = `${stats.flac_tracks} FLAC \u2022 ${stats.hires_tracks || 0} Hi-Res`;

  const hiresSub = document.getElementById('statHiresSub');
  if (hiresSub && stats.hires_pct != null) {
    const pct = parseFloat(stats.hires_pct);
    const rest = Number.isFinite(pct) ? (100 - pct).toFixed(1) : '0.0';
    hiresSub.innerText = `${rest}% Lossless 16-bit`;
  }
}

// ================================================================
// Hi-Res Engine — descarga nativa multi-proveedor
// ================================================================

const hEl = {
  get section()  { return document.getElementById('hiresSection'); },
  get title()    { return document.getElementById('hiresTitle'); },
  get status()   { return document.getElementById('hiresStatusMsg'); },
  get log()      { return document.getElementById('hiresLog'); },
  get spinner()  { return document.getElementById('hiresSpinner'); },
  get btn()      { return document.querySelector('.btn-completo'); },
};

async function hiresDownload() {
  const query = document.getElementById('searchInput').value.trim();
  if (!query) {
    await showAlert("Escribe el nombre del artista para descargar en Hi-Res.");
    return;
  }

  const api = getApi();
  if (!api) { await showAlert("La API no está conectada."); return; }

  if (hEl.btn) { hEl.btn.disabled = true; hEl.btn.innerText = '...'; }
  isRepairing = false;

  switchTab('download');
  document.getElementById('emptySearchState').classList.add('hidden');
  document.getElementById('albumHero').classList.add('hidden');
  document.getElementById('tracklistSection').classList.add('hidden');
  document.getElementById('discographySection').classList.add('hidden');
  hEl.section.classList.remove('hidden');

  hEl.title.innerText = `Descargando «${query}» en Hi-Res`;
  hEl.status.innerText = 'Buscando artista en Deezer y preparando Apollo...';
  hEl.log.innerText = '';
  hEl.spinner.style.display = 'inline-block';

  try {
    const result = await api.hires_download(query);
    if (!result || !result.success) {
      if (!result || !result.started) {
        hEl.status.innerText = (result && result.error) || 'Error al iniciar.';
        hEl.spinner.style.display = 'none';
      }
    }
  } catch (err) {
    hEl.status.innerText = 'Error: ' + err;
    hEl.spinner.style.display = 'none';
  }
}

window.onHiresProgress = function(msg) {
  if (hEl.status) hEl.status.innerText = msg;
  if (hEl.log) {
    hEl.log.innerText += msg + '\n';
    hEl.log.scrollTop = hEl.log.scrollHeight;
  }
  if (isRepairing) {
    appendAuditLog(`[INFO] ${msg}`, 'info');
  }
};

window.onHiresComplete = function(result) {
  if (hEl.spinner) hEl.spinner.style.display = 'none';
  if (hEl.btn) { hEl.btn.disabled = false; hEl.btn.innerText = 'Completo'; }
  result = result || {};
  isRepairing = false;

  const isRepair = result.artist === 'Reparación FLAC';

  if (result.success) {
    const failed = result.tracks_failed || 0;
    let msg;
    if (isRepair) {
      msg = `Reparación: ${result.repaired}/${result.total} archivos reparados.`;
      if (failed > 0) msg += ` ${failed} no se pudieron reparar.`;
      if (result.remaining != null) msg += ` Quedan ${result.remaining} por resolver.`;
      appendAuditLog(`[SUCCESS] ${msg}`, 'success');
      if (result.remaining > 0) {
        appendAuditLog(`[INFO] Se generó un nuevo reporte _FLAC_FALSOS_DETECTADOS.txt con los que faltan.`, 'info');
      }
    } else {
      if (failed > 0) {
        msg = `Parcial: ${result.tracks_ok}/${result.tracks_total} tracks de «${result.artist}» descargados (${failed} fallidos, ${result.albums_total} álbumes).`;
      } else {
        msg = `Listo: ${result.tracks_ok}/${result.tracks_total} tracks de «${result.artist}» descargados (${result.albums_total} álbumes).`;
      }
    }
    if (hEl.status) hEl.status.innerText = msg;
    if (hEl.log) hEl.log.innerText += '\n' + msg + '\n';
  } else {
    const msg = result.error || 'Descarga fallida.';
    if (isRepair) {
      appendAuditLog(`[ERROR] ${msg}`, 'error');
    }
    if (hEl.status) {
      hEl.status.innerText = result.deezer_blocked
        ? msg
        : 'Error: ' + msg;
    }
    if (hEl.log) hEl.log.innerText += '\n' + msg + '\n';
  }
};
