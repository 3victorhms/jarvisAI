"""Voz do Jarvis.

Motor principal: Piper (voz neural offline). Se o Piper ou o modelo não estiverem disponíveis,
cai para as vozes do Windows (pyttsx3).
"""
from __future__ import annotations

import array
import math
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal


class Voz(QObject):
    terminou = Signal()
    nivel = Signal(float)   # volume da fala 0..1, para a esfera pulsar junto
    erro = Signal(str)

    def __init__(self, cfg: dict, base: Path):
        super().__init__()
        self.cfg = cfg
        self.base = base
        self.ativa = cfg.get("ativada", True)
        self._piper = None
        self._lock = threading.Lock()
        if self.ativa and cfg.get("motor", "piper") == "piper":
            threading.Thread(target=self._carregar_piper, daemon=True).start()  # carrega já, para a 1ª fala ser rápida

    # ------------------------------------------------------------------
    def _carregar_piper(self):
        with self._lock:
            if self._piper is not None:
                return self._piper
            try:
                try:
                    from piper_tts import PiperVoice, SynthesisConfig
                except ImportError:  # versões antigas do pacote
                    from piper import PiperVoice, SynthesisConfig
                modelo = (self.base / self.cfg["piper_modelo"]).resolve()
                if not modelo.exists():
                    raise FileNotFoundError(f"modelo do Piper não encontrado em {modelo}")
                voz = PiperVoice.load(str(modelo))
                conf = SynthesisConfig(length_scale=float(self.cfg.get("piper_lentidao", 1.0)),
                                       volume=float(self.cfg.get("volume", 1.0)))
                self._piper = (voz, conf)
            except Exception as e:
                print("[voz] Piper indisponível, usando vozes do Windows:", e)
                self._piper = False
            return self._piper

    def falar(self, texto: str):
        if not self.ativa:
            QTimer.singleShot(1200 + 40 * len(texto), self.terminou.emit)
            return
        threading.Thread(target=self._falar, args=(texto,), daemon=True).start()

    def _falar(self, texto: str):
        try:
            piper = self._carregar_piper() if self.cfg.get("motor", "piper") == "piper" else False
            if piper:
                self._falar_piper(texto, *piper)
            else:
                self._falar_windows(texto)
        except Exception as e:
            print("[voz] erro ao falar:", e)
        finally:
            self.nivel.emit(0.0)
            self.terminou.emit()

    def _falar_piper(self, texto: str, voz, conf):
        import sounddevice as sd

        stream = None
        try:
            for chunk in voz.synthesize(texto, syn_config=conf):
                if stream is None:
                    stream = sd.RawOutputStream(samplerate=chunk.sample_rate, channels=1, dtype="int16",
                                                device=self.cfg.get("saida_audio"))
                    stream.start()
                    passo = int(chunk.sample_rate * 0.05) * 2  # blocos de 50 ms (bytes)
                dados = chunk.audio_int16_bytes
                for i in range(0, len(dados), passo):
                    bloco = dados[i:i + passo]
                    amostras = array.array("h", bloco)
                    rms = math.sqrt(sum(x * x for x in amostras) / max(1, len(amostras))) / 32768
                    self.nivel.emit(min(1.0, rms * 5))
                    stream.write(bloco)  # bloqueia no ritmo da reprodução
                # pequena pausa entre frases
                stream.write(b"\x00\x00" * int(chunk.sample_rate * 0.12))
        finally:
            if stream is not None:
                stream.stop()
                stream.close()

    def _falar_windows(self, texto: str):
        import pyttsx3

        eng = pyttsx3.init()
        eng.setProperty("rate", self.cfg.get("velocidade", 185))
        for v in eng.getProperty("voices"):
            nome = (v.id + v.name).lower()
            if "pt" in nome or "brazil" in nome or "maria" in nome or "daniel" in nome:
                eng.setProperty("voice", v.id)
                break
        eng.say(texto)
        eng.runAndWait()
        eng.stop()
