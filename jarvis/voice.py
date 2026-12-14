"""Escuta contínua do microfone e detecção offline da frase de ativação (Vosk).

Fluxo:
  modo "ativacao"  -> procura "Ei Jarvis", "Bom dia Jarvis", etc.
  modo "comando"   -> transcreve a frase seguinte e entrega como comando.
Se o comando vier na mesma frase ("Ei Jarvis, que horas são?"), ele é entregue direto.
"""
from __future__ import annotations

import array
import difflib
import json
import math
import queue
import re
import threading
import time
import unicodedata
from pathlib import Path

from PySide6.QtCore import QObject, Signal

SAMPLE_RATE = 16000
ESPERA_SEM_MIC_S = 3.0        # sem microfone: tenta abrir de novo a cada X segundos
CHECAR_DISPOSITIVOS_S = 3.0   # de quanto em quanto tempo vê se um fone foi conectado/removido
SEM_DADOS_S = 2.5             # microfone que para de mandar áudio por X segundos é reaberto


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFD", texto.lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9 ]+", " ", texto).strip()


class DetectorAtivacao:
    """Reconhece saudação + nome, tolerando variações de pronúncia ("jarvis", "jarbas", "javis"...)."""

    def __init__(self, saudacoes: list[str], apelidos: list[str], aceitar_so_nome: bool):
        self.saudacoes = sorted({normalizar(s) for s in saudacoes}, key=len, reverse=True)
        self.apelidos = {normalizar(a) for a in apelidos}
        self.aceitar_so_nome = aceitar_so_nome

    def _eh_nome(self, palavra: str) -> bool:
        if palavra in self.apelidos:
            return True
        return len(palavra) >= 4 and difflib.SequenceMatcher(None, palavra, "jarvis").ratio() >= 0.66

    def verificar(self, texto: str) -> tuple[bool, str]:
        """Retorna (ativou, resto_da_frase_depois_do_nome)."""
        palavras = normalizar(texto).split()
        for i, p in enumerate(palavras):
            if not self._eh_nome(p):
                continue
            antes = " ".join(palavras[max(0, i - 3):i])
            tem_saudacao = any(f" {s} " in f" {antes} " for s in self.saudacoes)
            if tem_saudacao or (self.aceitar_so_nome and i == 0):
                return True, " ".join(palavras[i + 1:])
        return False, ""


class VoiceEngine(QObject):
    ativou = Signal(str)          # frase de ativação reconhecida
    parcial = Signal(str)         # transcrição ao vivo do comando
    comando = Signal(str)         # comando final
    sem_comando = Signal()        # ativou mas ninguém falou nada depois
    nivel = Signal(float)         # volume do microfone 0..1 (para a animação)
    erro = Signal(str)
    pronto = Signal()
    sem_microfone = Signal(bool)  # True: nenhum microfone (dá para digitar); False: voltou

    def __init__(self, cfg: dict, base: Path):
        super().__init__()
        self.cfg = cfg
        self.base = base
        self.detector = DetectorAtivacao(cfg["frases_saudacao"], cfg["apelidos_do_nome"], cfg.get("aceitar_so_o_nome", False))
        self._parar = threading.Event()
        self.mudo = threading.Event()  # ignora o microfone enquanto o Jarvis fala
        self._forcar_comando = threading.Event()

    # ---------- Whisper (transcrição precisa do comando) ----------
    def _carregar_whisper(self):
        nome = self.cfg.get("whisper_modelo", "small")
        if not nome:
            return None
        try:
            from faster_whisper import WhisperModel
            t = time.time()
            pasta = (self.base / "models" / "whisper").resolve()
            local = pasta / f"faster-whisper-{nome}"
            # usa a pasta já baixada, sem consultar a internet (o Hugging Face às vezes recusa com erro 429)
            alvo = str(local) if (local / "model.bin").exists() else nome
            m = WhisperModel(alvo, device="cpu", compute_type="int8", download_root=str(pasta))
            print(f"[voz] Whisper '{nome}' pronto em {time.time() - t:.1f}s", flush=True)
            return m
        except Exception as e:
            print("[voz] Whisper indisponível, usando só o Vosk:", e, flush=True)
            return None

    def _transcrever_comando(self, texto_vosk: str, tirar_ativacao: bool = False) -> str:
        """Retranscreve a frase com o Whisper (bem mais preciso que o Vosk pequeno)."""
        audio = bytes(self._frase)
        self._limpar_frase = True
        if self._whisper is None or len(audio) < SAMPLE_RATE:  # menos de 0,5 s: fica com o Vosk
            return texto_vosk
        try:
            import numpy as np
            t = time.time()
            sinal = np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768
            segs, _ = self._whisper.transcribe(sinal, language="pt", beam_size=1, vad_filter=True,
                                               initial_prompt="Ei Jarvis, Bom dia Jarvis. Comandos para o assistente Jarvis.")
            texto = " ".join(seg.text.strip() for seg in segs).strip()
            print(f"[voz] whisper ({time.time() - t:.1f}s): {texto!r}", flush=True)
            if not texto:
                return texto_vosk
            if tirar_ativacao:
                ok, resto = self.detector.verificar(texto)
                if ok:
                    # mantém a pontuação/acentos do Whisper: corta após a palavra do nome
                    palavras = texto.split()
                    n = len(resto.split())
                    return " ".join(palavras[-n:]) if n else texto_vosk
                return texto_vosk  # Whisper não achou o nome: confia no corte do Vosk
            return texto
        except Exception as e:
            print("[voz] erro no Whisper:", e, flush=True)
            return texto_vosk

    def iniciar(self):
        threading.Thread(target=self._rodar, daemon=True, name="jarvis-voz").start()

    def parar(self):
        self._parar.set()

    def ouvir_comando_agora(self):
        """Pula a frase de ativação (usado pelo menu da bandeja / atalho)."""
        self._forcar_comando.set()

    # ------------------------------------------------------------------
    def _rodar(self):
        try:
            import sounddevice as sd
            from vosk import KaldiRecognizer, Model, SetLogLevel
        except ImportError as e:
            self.erro.emit(f"Dependência faltando: {e.name}. Rode o setup.ps1.")
            return

        caminho = (self.base / self.cfg["modelo"]).resolve()
        if not caminho.exists():
            self.erro.emit(f"Modelo de voz não encontrado em {caminho}. Rode o setup.ps1.")
            return

        self._frase = bytearray()
        self._limpar_frase = False
        self._whisper = self._carregar_whisper()
        SetLogLevel(-1)
        modelo = Model(str(caminho))
        rec = KaldiRecognizer(modelo, SAMPLE_RATE)
        fila: queue.Queue[bytes] = queue.Queue()

        def callback(indata, frames, t, status):
            fila.put(bytes(indata))

        modo = "ativacao"
        ativou_nesta_frase = False
        prazo = 0.0
        espera = float(self.cfg.get("tempo_escuta_s", 8))
        avisou_sem_mic = False
        ja_avisou_pronto = False

        # Laço externo: (re)abre o microfone. Se não houver nenhum, tenta de novo a cada poucos
        # segundos; se o fone for conectado/desconectado, reabre no novo microfone padrão.
        while not self._parar.is_set():
            if not self.mudo.is_set():  # não reinicia o PortAudio enquanto o Jarvis fala
                _recarregar_dispositivos(sd)
            try:
                stream = sd.RawInputStream(samplerate=SAMPLE_RATE, blocksize=1600, dtype="int16", channels=1,
                                           callback=callback, device=self.cfg.get("microfone"))
                stream.start()
            except Exception as e:  # nenhum microfone / sem permissão / desconectado
                if not avisou_sem_mic:
                    avisou_sem_mic = True
                    print(f"[voz] sem microfone ({e}); tentando de novo a cada {ESPERA_SEM_MIC_S:.0f}s", flush=True)
                    self.sem_microfone.emit(True)
                self._parar.wait(ESPERA_SEM_MIC_S)
                continue

            if avisou_sem_mic:
                self.sem_microfone.emit(False)
            avisou_sem_mic = False
            while not fila.empty():
                fila.get_nowait()
            rec.Reset()
            try:
                info = sd.query_devices(self.cfg.get("microfone"), "input")
                print(f"[voz] microfone: {info['name']}", flush=True)
            except Exception:
                pass
            if not ja_avisou_pronto:
                ja_avisou_pronto = True
                self.pronto.emit()

            qtd_mics = _contar_microfones()
            proxima_checagem = time.time() + CHECAR_DISPOSITIVOS_S
            sem_dados_desde = time.time()
            estado = {"modo": modo, "ativou": ativou_nesta_frase, "prazo": prazo}
            try:
                self._escutar_ate_trocar(fila, rec, espera, qtd_mics, proxima_checagem, sem_dados_desde, estado)
            finally:
                modo, ativou_nesta_frase, prazo = estado["modo"], estado["ativou"], estado["prazo"]
                try:
                    stream.close()
                except Exception:
                    pass

    def _escutar_ate_trocar(self, fila, rec, espera, qtd_mics, proxima_checagem, sem_dados_desde, estado):
        """Processa o áudio até o programa parar, o microfone sumir ou a lista de microfones mudar."""
        modo, ativou_nesta_frase, prazo = estado["modo"], estado["ativou"], estado["prazo"]
        try:
            while not self._parar.is_set():
                agora = time.time()
                if self.cfg.get("microfone") is None and agora >= proxima_checagem:
                    proxima_checagem = agora + CHECAR_DISPOSITIVOS_S
                    n = _contar_microfones()
                    if n != qtd_mics and not (self.mudo.is_set() or modo == "comando" or ativou_nesta_frase):
                        print("[voz] microfones mudaram (fone conectado/desconectado); reabrindo…", flush=True)
                        return
                try:
                    dados = fila.get(timeout=0.5)
                except queue.Empty:
                    if time.time() - sem_dados_desde > SEM_DADOS_S:
                        print("[voz] o microfone parou de mandar áudio; reabrindo…", flush=True)
                        return
                    continue
                sem_dados_desde = time.time()

                if self.mudo.is_set():
                    rec.Reset()
                    self._limpar_frase = True
                    prazo = time.time() + espera
                    self.nivel.emit(0.0)
                    continue

                amostras = array.array("h", dados)
                rms = math.sqrt(sum(x * x for x in amostras) / max(1, len(amostras))) / 32768
                self.nivel.emit(min(1.0, rms * 9))

                if self._forcar_comando.is_set():
                    self._forcar_comando.clear()
                    rec.Reset()
                    self._limpar_frase = True
                    modo, prazo = "comando", time.time() + espera
                    continue

                if getattr(self, "_limpar_frase", False):
                    self._frase = bytearray()
                    self._limpar_frase = False
                self._frase += dados  # áudio da frase atual (para o Whisper transcrever o comando)
                if len(self._frase) > SAMPLE_RATE * 2 * 20:  # no máximo 20 s
                    self._frase = self._frase[-SAMPLE_RATE * 2 * 20:]
                final = rec.AcceptWaveform(dados)
                texto = json.loads(rec.Result() if final else rec.PartialResult()).get("text" if final else "partial", "")

                if final and texto:
                    print(f"[voz] ouvi: {texto!r}", flush=True)  # ajuda a calibrar a frase de ativação
                if final:
                    self._limpar_frase = True

                if modo == "ativacao":
                    ok, resto = self.detector.verificar(texto) if texto else (False, "")
                    if ok and not ativou_nesta_frase:
                        ativou_nesta_frase = True
                        self.ativou.emit(texto)
                    if ativou_nesta_frase and resto:
                        self.parcial.emit(resto)
                    if final:
                        if ativou_nesta_frase:
                            ativou_nesta_frase = False
                            if resto:
                                self.comando.emit(self._transcrever_comando(resto, tirar_ativacao=True))
                            else:
                                modo, prazo = "comando", time.time() + espera
                        continue

                elif modo == "comando":
                    if texto:
                        prazo = time.time() + espera
                        if final:
                            self.comando.emit(self._transcrever_comando(texto))
                        else:
                            self.parcial.emit(texto)
                        if final:
                            modo = "ativacao"
                    elif time.time() > prazo:
                        modo = "ativacao"
                        self.sem_comando.emit()
        finally:
            estado.update(modo=modo, ativou=ativou_nesta_frase, prazo=prazo)


def _recarregar_dispositivos(sd) -> None:
    """O PortAudio guarda a lista de dispositivos de quando iniciou; reiniciar faz ele ver o fone recém-conectado."""
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass


def _contar_microfones() -> int:
    """Quantidade de entradas de áudio no Windows (barato; muda quando um fone USB é conectado/removido)."""
    try:
        import ctypes
        return int(ctypes.windll.winmm.waveInGetNumDevs())
    except Exception:
        return -1
