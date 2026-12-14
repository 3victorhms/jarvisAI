import sys, types, unittest
sys.modules.setdefault("PySide6", types.ModuleType("PySide6"))
qtcore = types.ModuleType("PySide6.QtCore"); qtcore.QObject = object; qtcore.Signal = lambda *a: None
sys.modules.setdefault("PySide6.QtCore", qtcore)
import json, pathlib
from jarvis.voice import DetectorAtivacao

cfg = json.loads((pathlib.Path(__file__).parent.parent / "config.json").read_text(encoding="utf-8"))["voz"]
D = DetectorAtivacao(cfg["frases_saudacao"], cfg["apelidos_do_nome"], cfg["aceitar_so_o_nome"])

class T(unittest.TestCase):
    def test_ativa(self):
        for f in ["ei jarvis", "bom dia jarvis", "Boa noite, Jarvis!", "oi jarbas", "e jarvis", "olá javis", "hey jarvis"]:
            self.assertTrue(D.verificar(f)[0], f)
    def test_transcricoes_reais_do_vosk(self):
        # o que o Vosk realmente ouviu quando o usuário disse "Ei Jarvis" / "Bom dia Jarvis"
        for f in ["em jardins", "e jardins", "bom dia já", "é já"]:
            self.assertTrue(D.verificar(f)[0], f)
    def test_resto(self):
        self.assertEqual(D.verificar("ei jarvis que horas são")[1], "que horas sao")
    def test_nao_ativa(self):
        for f in ["jarvis", "o filme do homem de ferro", "bom dia pessoal", "sei la", "chaves"]:
            self.assertFalse(D.verificar(f)[0], f)

if __name__ == "__main__":
    unittest.main()
