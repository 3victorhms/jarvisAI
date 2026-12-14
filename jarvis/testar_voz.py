"""Teste rápido da voz: python -m jarvis.testar_voz "Olá, senhor." """
import json
import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication

from .tts import Voz

BASE = Path(__file__).resolve().parent.parent
app = QCoreApplication(sys.argv)
cfg = json.loads((BASE / "config.json").read_text(encoding="utf-8"))["fala"]
voz = Voz(cfg, BASE)
voz.terminou.connect(app.quit)
voz.falar(" ".join(sys.argv[1:]) or "Às suas ordens, senhor. Todos os sistemas operacionais.")
app.exec()
