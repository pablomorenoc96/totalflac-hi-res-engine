/**
 * Puente entre la interfaz y el backend PyQt6/QWebChannel.
 * Expone window.pywebview.api con Promises para que app.js sea el mismo
 * en Linux (Qt WebEngine) y en Windows (pywebview).
 */
(function () {
  if (!window.qt || !window.qt.webChannelTransport) return;
  if (typeof QWebChannel === "undefined") {
    console.error("QWebChannel no está disponible; ¿falta qwebchannel.js?");
    return;
  }

  new QWebChannel(qt.webChannelTransport, function (channel) {
    const rawApi = channel.objects.api;
    if (!rawApi) {
      console.error("El objeto 'api' no está registrado en QWebChannel.");
      return;
    }

    const methodNames = [
      "search",
      "get_artist_discography",
      "download_current_album",
      "open_foobar",
      "scan_library",
      "run_audit",
      "audit_fake_flacs",
      "repair_incomplete_albums",
      "get_known_artists",
      "get_library_stats",
      "get_runtime_info",
      "close_app",
      "hires_status",
      "hires_search",
      "hires_download",
      "repair_fake_flacs",
      "pick_folder",
    ];

    const api = {};
    methodNames.forEach(function (name) {
      api[name] = function () {
        const args = Array.prototype.slice.call(arguments);
        return new Promise(function (resolve, reject) {
          try {
            rawApi[name].apply(rawApi, args.concat([resolve]));
          } catch (err) {
            reject(err);
          }
        });
      };
    });

    window.pywebview = { api: api };

    const fireReady = function () {
      window.dispatchEvent(new Event("pywebviewready"));
    };
    if (document.readyState === "complete") {
      setTimeout(fireReady, 0);
    } else {
      window.addEventListener("load", function () {
        setTimeout(fireReady, 0);
      });
    }
  });
})();
