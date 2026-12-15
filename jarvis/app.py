"""Janela do Jarvis: pílula no topo da tela (estilo Dynamic Island) que expande para o painel completo."""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

from PySide6.QtCore import (QEasingCurve, QObject, QPropertyAnimation, QRect, Qt, QTimer, QUrl, Signal, Slot)
from PySide6.QtGui import QAction, QColor, QGuiApplication, QIcon, QPainter, QPixmap, QRadialGradient
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import brain
from .tts import Voz
from .voice import VoiceEngine

BASE = Path(__file__).resolve().parent.parent
UI = Path(__file__).resolve().parent / "ui" / "index.html"

PILULA = (420, 76)
EXPANDIDO = (560, 660)


class Bridge(QObject):
    """Objeto exposto ao JavaScript via QWebChannel."""
    recebido = Signal(str)

    @Slot(str)
    def command(self, cmd: str):
        self.recebido.emit(cmd)


class JarvisWindow(QWebEngineView):
    texto_digitado = Signal(str)
    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg
        self.modo = "hidden"
        self.pronto = False
        self._pendentes: list[str] = []

        self.setWindowTitle("Jarvis")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.page().setBackgroundColor(Qt.transparent)
        s = self.settings()
        s.setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, False)
        s.setAttribute(QWebEngineSettings.ShowScrollBars, False)
        self.setContextMenuPolicy(Qt.NoContextMenu)

        self.bridge = Bridge()
        self.bridge.recebido.connect(self._comando_js)
        canal = QWebChannel(self.page())
        canal.registerObject("bridge", self.bridge)
        self.page().setWebChannel(canal)
        self.load(QUrl.fromLocalFile(str(UI)))

        self.anim = QPropertyAnimation(self, b"geometry")
        self.anim.setDuration(320)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)

        self.timer_ocultar = QTimer(self, singleShot=True)
        self.timer_ocultar.timeout.connect(lambda: self.set_modo("hidden"))

        self.setGeometry(self._geo(PILULA))

    # ---------- utilidades ----------
    def _geo(self, tamanho) -> QRect:
        tela = QGuiApplication.primaryScreen().availableGeometry()
        w, h = tamanho
        return QRect(tela.x() + (tela.width() - w) // 2, tela.y() + 4, w, h)

    def js(self, fn: str, *args):
        code = f"window.jarvis && jarvis.{fn}({', '.join(json.dumps(a, ensure_ascii=False) for a in args)})"
        if self.pronto:
            self.page().runJavaScript(code)
        else:
            self._pendentes.append(code)

    # ---------- modos ----------
    def set_modo(self, modo: str):
        self.modo = modo
        self.js("setMode", modo)
        if modo == "hidden":
            QTimer.singleShot(300, lambda: self.modo == "hidden" and self.hide())
            return
        alvo = self._geo(EXPANDIDO if modo == "expanded" else PILULA)
        if not self.isVisible():
            self.setGeometry(alvo)
            self.show()
        else:
            self.anim.stop()
            self.anim.setStartValue(self.geometry())
            self.anim.setEndValue(alvo)
            self.anim.start()

    def agendar_ocultar(self):
        if self.modo == "pill" and not getattr(self, "sem_mic", False):
            self.timer_ocultar.start(int(self.cfg["janela"].get("esconder_apos_s", 6) * 1000))

    @Slot(str)
    def _comando_js(self, cmd: str):
        if cmd == "ready":
            self.pronto = True
            for c in self._pendentes:
                self.page().runJavaScript(c)
            self._pendentes.clear()
        elif cmd == "expand":
            self.timer_ocultar.stop()
            self.set_modo("expanded")
        elif cmd == "collapse":
            self.set_modo("pill")
            self.agendar_ocultar()
        elif cmd == "close":
            self.set_modo("hidden")
        elif cmd.startswith("texto:"):
            self.texto_digitado.emit(cmd[6:])
        elif cmd == "drag" and self.windowHandle():
            self.windowHandle().startSystemMove()


class _Resposta(QObject):
    pronta = Signal(str)
    aviso = Signal(str)  # timers: fala mesmo com a janela escondida


class JarvisApp:
    def __init__(self):
        self.cfg = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
        self.qt = QApplication(sys.argv)
        self.qt.setQuitOnLastWindowClosed(False)
        self.win = JarvisWindow(self.cfg)
        self.win.js("setTheme", self.cfg["tema"])

        self.voz = Voz(self.cfg["fala"], BASE)
        self.voz.terminou.connect(self._terminou_de_falar, Qt.QueuedConnection)
        self.voz.nivel.connect(lambda v: self.win.js("setLevel", v), Qt.QueuedConnection)

        self.motor = VoiceEngine(self.cfg["voz"], BASE)
        self.motor.ativou.connect(self.ao_ativar, Qt.QueuedConnection)
        self.motor.parcial.connect(lambda t: self.win.js("setTranscript", t, "voce", True), Qt.QueuedConnection)
        self.motor.comando.connect(self.ao_comando, Qt.QueuedConnection)
        self.motor.sem_comando.connect(self.ao_silencio, Qt.QueuedConnection)
        self.motor.nivel.connect(lambda v: self.win.js("setLevel", v), Qt.QueuedConnection)
        self.motor.erro.connect(self.ao_erro, Qt.QueuedConnection)
        self.motor.sem_microfone.connect(self.ao_sem_microfone, Qt.QueuedConnection)
        self.win.texto_digitado.connect(self.ao_comando)
        self.motor.pronto.connect(lambda: print("[jarvis] Ouvindo. Diga 'Ei Jarvis' ou 'Bom dia Jarvis'."), Qt.QueuedConnection)

        self.cerebro = brain.Cerebro(self.cfg.get("cerebro"))
        self._resposta = _Resposta()
        self._resposta.pronta.connect(self._falar, Qt.QueuedConnection)
        self._resposta.aviso.connect(self._avisar, Qt.QueuedConnection)
        self.cerebro.timers.ao_avisar = self._resposta.aviso.emit
        threading.Thread(target=lambda: (self.cerebro.iniciar_servidor(), self.cerebro.aquecer()), daemon=True).start()

        self._criar_bandeja()
        self.motor.iniciar()

    # ---------- bandeja do Windows ----------
    def _icone(self) -> QIcon:
        pm = QPixmap(64, 64)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        g = QRadialGradient(32, 32, 30)
        g.setColorAt(0, QColor("#e6f4ff"))
        g.setColorAt(0.35, QColor("#38A0FF"))
        g.setColorAt(1, QColor(56, 160, 255, 0))
        p.setBrush(g)
        p.setPen(Qt.NoPen)
        p.drawEllipse(2, 2, 60, 60)
        p.end()
        return QIcon(pm)

    def _criar_bandeja(self):
        self.tray = QSystemTrayIcon(self._icone(), self.qt)
        self.tray.setToolTip("Jarvis — diga “Ei Jarvis”")
        menu = QMenu()
        acoes = [
            ("Abrir painel", lambda: self.win.set_modo("expanded")),
            ("Falar com o Jarvis agora", self.ativar_manual),
            (None, None),
            ("Tema: azul fixo", lambda: self._tema("fixo")),
            ("Tema: dinâmico (hora do dia)", lambda: self._tema("dinamico")),
            (None, None),
            ("Sair", self.sair),
        ]
        for nome, fn in acoes:
            if nome is None:
                menu.addSeparator()
                continue
            a = QAction(nome, menu)
            a.triggered.connect(fn)
            menu.addAction(a)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda r: r == QSystemTrayIcon.Trigger and self.ativar_manual())
        self.tray.show()
        self._menu = menu

    def _tema(self, modo: str):
        self.cfg["tema"]["modo"] = modo
        self.win.js("setTheme", {"modo": modo})
        (BASE / "config.json").write_text(json.dumps(self.cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------- fluxo de conversa ----------
    def ativar_manual(self):
        if getattr(self.win, "sem_mic", False):
            self.win.set_modo("expanded")
            return
        self.ao_ativar("")
        self.motor.ouvir_comando_agora()

    def ao_ativar(self, frase: str):
        self.win.timer_ocultar.stop()
        if self.win.modo == "hidden":
            self.win.set_modo("pill")
        self.win.js("setStatus", "ouvindo")
        self.win.js("setTranscript", frase or "Pode falar…", "voce")
        resposta = self.cfg["fala"].get("resposta_ativacao")
        if resposta and "bom dia" in frase.lower():
            resposta = f"{brain.saudacao_por_horario()}! {resposta}"
        if resposta:
            self._falar(resposta, esperar_comando=True)

    def ao_comando(self, texto: str):
        self.win.timer_ocultar.stop()
        if self.win.modo == "hidden":
            self.win.set_modo("pill")
        self.win.js("setTranscript", texto, "voce")
        self.win.js("setStatus", "processando")
        threading.Thread(target=lambda: self._resposta.pronta.emit(self.cerebro.responder(texto)), daemon=True).start()

    def ao_silencio(self):
        self.win.js("setStatus", "aguardando")
        self.win.agendar_ocultar()

    def _avisar(self, texto: str):
        self.win.timer_ocultar.stop()
        if self.win.modo == "hidden":
            self.win.set_modo("pill")
        self._falar(texto)

    def _falar(self, texto: str, esperar_comando: bool = False):
        self._esperando_comando = esperar_comando
        self.motor.mudo.set()
        self.win.js("setStatus", "falando")
        self.win.js("setTranscript", texto, "jarvis")
        self.voz.falar(texto)

    def _terminou_de_falar(self):
        self.motor.mudo.clear()
        self.win.js("setStatus", "ouvindo" if getattr(self, "_esperando_comando", False) else "aguardando")
        self.win.agendar_ocultar()

    def ao_sem_microfone(self, sem: bool):
        self.win.js("setNoMic", sem)
        self.win.sem_mic = sem
        if sem:
            self.tray.showMessage("Jarvis", "Nenhum microfone encontrado. Você pode digitar para o Jarvis "
                                  "clicando na barra de texto. Ele volta a ouvir quando um microfone for conectado.",
                                  QSystemTrayIcon.Information, 8000)
            self.win.set_modo("pill")
        else:
            self.tray.showMessage("Jarvis", "Microfone conectado. Pode dizer “Ei Jarvis”.", QSystemTrayIcon.Information, 4000)

    def ao_erro(self, msg: str):
        print("[jarvis] ERRO:", msg)
        self.tray.showMessage("Jarvis", msg, QSystemTrayIcon.Warning, 8000)
        self.win.set_modo("pill")
        self.win.js("setStatus", "aguardando")
        self.win.js("setTranscript", msg, "jarvis")

    def sair(self):
        self.motor.parar()
        self.tray.hide()
        self.qt.quit()

    def rodar(self) -> int:
        print("[jarvis] Iniciando… (ícone na bandeja do Windows)")
        return self.qt.exec()


def main():
    sys.exit(JarvisApp().rodar())
