"""Ações no Windows: abrir apps, Spotify, volume e mídia, timers.

Só abre o que está na lista APPS (o texto vem da voz, então nada de executar nomes livres).
O volume e a mídia usam as teclas de mídia do teclado, sem bibliotecas extras.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
import webbrowser

# nome falado -> alvo. "uri:" abre por protocolo do Windows, "url:" no navegador, "exe:" pelo nome do programa.
APPS = {
    "bloco de notas": "exe:notepad",
    "calculadora": "exe:calc",
    "explorador de arquivos": "exe:explorer",
    "explorador": "exe:explorer",
    "gerenciador de tarefas": "exe:taskmgr",
    "configuracoes": "uri:ms-settings:",
    "paint": "exe:mspaint",
    "prompt de comando": "exe:cmd",
    "terminal": "exe:wt",
    "chrome": "exe:chrome",
    "edge": "exe:msedge",
    "navegador": "url:https://www.google.com",
    "vs code": "exe:code",
    "visual studio code": "exe:code",
    "word": "exe:winword",
    "excel": "exe:excel",
    "powerpoint": "exe:powerpnt",
    "spotify": "uri:spotify:",
    "whatsapp": "uri:whatsapp:",
    "discord": "uri:discord:",
    "steam": "uri:steam:",
    "youtube": "url:https://www.youtube.com",
    "gmail": "url:https://mail.google.com",
    "netflix": "url:https://www.netflix.com",
    "chatgpt": "url:https://chatgpt.com",
}
APELIDOS = {"vscode": "vs code", "zap": "whatsapp", "zapzap": "whatsapp", "google chrome": "chrome",
            "microsoft edge": "edge", "configuracao": "configuracoes", "ajustes": "configuracoes",
            "arquivos": "explorador de arquivos", "pastas": "explorador de arquivos", "cmd": "prompt de comando"}


def _norm(t: str) -> str:
    t = "".join(ch for ch in unicodedata.normalize("NFD", (t or "").lower()) if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", t)).strip()


def achar_app(termo: str) -> str | None:
    """Nome do app na lista (o mais longo que aparece no termo), ou None."""
    t = _norm(termo)
    for apelido, nome in APELIDOS.items():
        if re.search(r"\b" + apelido + r"\b", t):
            return nome
    achados = [nome for nome in APPS if re.search(r"\b" + nome + r"\b", t)]
    return max(achados, key=len) if achados else None


def _abrir_alvo(alvo: str):
    tipo, valor = alvo.split(":", 1)
    if tipo == "url":
        webbrowser.open(valor)
    elif sys.platform == "win32":
        if tipo == "uri":
            os.startfile(valor)  # protocolo registrado (spotify:, ms-settings:…)
        else:  # exe: deixa o Windows achar pelo "App Paths" (chrome, winword…)
            subprocess.Popen(["cmd", "/c", "start", "", valor], creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        print("[acoes] abrir", alvo, "(só no Windows)")


def abrir_app(termo: str) -> str:
    nome = achar_app(termo)
    if not nome:
        return f"Ainda não sei abrir {termo or 'isso'}, senhor."
    try:
        _abrir_alvo(APPS[nome])
    except OSError:
        return f"Não encontrei o {nome} instalado neste PC, senhor."
    return f"Abrindo {nome}."


# ---------- Spotify ----------
def spotify(termo: str, playlists: dict | None = None) -> str:
    """Abre uma playlist salva no config (nome -> link) ou a busca no app do Spotify.
    Tocar automaticamente exige a API do Spotify com login; aqui ele abre e o senhor dá o play."""
    t = _norm(termo)
    for nome, link in (playlists or {}).items():
        if _norm(nome) in t:
            uri = link
            m = re.search(r"open\.spotify\.com/(playlist|album|artist|track)/(\w+)", link)
            if m:
                uri = f"spotify:{m.group(1)}:{m.group(2)}"
            try:
                _abrir_alvo("uri:" + uri)
            except OSError:
                webbrowser.open(link)
            return f"Abrindo a playlist {nome} no Spotify."
    if not t:
        return abrir_app("spotify")
    try:
        _abrir_alvo("uri:spotify:search:" + urllib.parse.quote(termo))
    except OSError:
        webbrowser.open("https://open.spotify.com/search/" + urllib.parse.quote(termo))
    return f"Procurando {termo} no Spotify."


# ---------- volume e mídia (teclas de mídia) ----------
_TECLAS = {"aumentar": 0xAF, "diminuir": 0xAE, "mudo": 0xAD, "pausar": 0xB3, "tocar": 0xB3,
           "proxima": 0xB0, "anterior": 0xB1}


def _tecla(vk: int, vezes: int = 1):
    if sys.platform != "win32":
        print(f"[acoes] tecla {vk:#x} x{vezes} (só no Windows)")
        return
    import ctypes
    for _ in range(vezes):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)  # 2 = soltar
        time.sleep(0.01)


def midia(acao: str, valor: float | None = None) -> str:
    """Cada toque nas teclas de volume muda 2%. 'definir' zera e sobe até o valor pedido."""
    if acao == "definir" and valor is not None:
        alvo = max(0, min(100, int(valor)))
        _tecla(_TECLAS["diminuir"], 50)
        _tecla(_TECLAS["aumentar"], round(alvo / 2))
        return f"Volume em {alvo}%."
    if acao in ("aumentar", "diminuir"):
        passos = max(1, round((valor or 10) / 2))
        _tecla(_TECLAS[acao], passos)
        return "Volume aumentado." if acao == "aumentar" else "Volume diminuído."
    if acao in _TECLAS:
        _tecla(_TECLAS[acao])
        return {"mudo": "Som mudo ou de volta, senhor.", "pausar": "Pausado.", "tocar": "Tocando.",
                "proxima": "Próxima faixa.", "anterior": "Faixa anterior."}[acao]
    return "Não entendi o que fazer com o som, senhor."


# ---------- timers ----------
class Timers:
    def __init__(self):
        self.ao_avisar = None  # função(texto) que fala o aviso; o app define
        self._lista: list[threading.Timer] = []

    def criar(self, minutos: float, assunto: str = "") -> str:
        if not minutos or minutos <= 0 or minutos > 24 * 60:
            return "Não entendi quanto tempo, senhor."
        assunto = assunto.strip()
        aviso = f"Senhor, deu o tempo{': ' + assunto if assunto else ''}."

        def disparar():
            if self.ao_avisar:
                self.ao_avisar(aviso)
            else:
                print("[timer]", aviso, flush=True)
        t = threading.Timer(minutos * 60, disparar)
        t.daemon = True
        t.start()
        self._lista = [x for x in self._lista if x.is_alive()] + [t]
        return f"Certo, aviso em {_duracao(minutos)}."

    def cancelar(self) -> str:
        vivos = [x for x in self._lista if x.is_alive()]
        for x in vivos:
            x.cancel()
        self._lista = []
        return "Timers cancelados." if vivos else "Não há timer ativo, senhor."


def _duracao(minutos: float) -> str:
    seg = round(minutos * 60)
    h, resto = divmod(seg, 3600)
    m, s = divmod(resto, 60)
    partes = [f"{h} hora{'s' if h > 1 else ''}" if h else "", f"{m} minuto{'s' if m > 1 else ''}" if m else "",
              f"{s} segundo{'s' if s > 1 else ''}" if s else ""]
    partes = [p for p in partes if p]
    return " e ".join(partes) if partes else "instantes"


def minutos_no_texto(t: str) -> float | None:
    """'10 minutos', 'meia hora', '1 hora e 30', '30 segundos'."""
    t = _norm(t)
    total, achou = 0.0, False
    if "meia hora" in t:
        total, achou = 30, True
    for num, unidade in re.findall(r"(\d+(?:[.,]\d+)?)\s*(hora|minuto|min|segundo|seg)", t):
        v = float(num.replace(",", "."))
        total += v * 60 if unidade == "hora" else v / 60 if unidade.startswith("seg") else v
        achou = True
    return total if achou else None
