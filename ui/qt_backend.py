"""
Backend PyQt6 + Qt WebEngine para TotalFLAC Hi-Res Engine (Linux).
"""

import os
import sys
from pathlib import Path

from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtGui import QIcon
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineScript, QWebEngineSettings
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QApplication

from core import __version__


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
            Path(__file__).resolve().parent.parent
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
