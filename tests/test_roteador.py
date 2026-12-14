import sys, types, unittest
sys.modules.setdefault("PySide6", types.ModuleType("PySide6"))
qtcore = types.ModuleType("PySide6.QtCore"); qtcore.QObject = object; qtcore.Signal = lambda *a: None
sys.modules.setdefault("PySide6.QtCore", qtcore)
from jarvis import roteador
from jarvis.voice import normalizar


class T(unittest.TestCase):
    def test_ler_json_valido(self):
        d = roteador.ler_json('{"ferramenta":"cotacao","moedas":["USD","XYZ"],"valor":"50"}')
        self.assertEqual(d["moedas"], ["USD"])
        self.assertEqual(d["valor"], 50.0)

    def test_ler_json_invalido(self):
        self.assertIsNone(roteador.ler_json("não sei"))
        self.assertIsNone(roteador.ler_json('{"ferramenta":"inventada"}'))
        self.assertIsNone(roteador.ler_json('{"ferramenta":"cotacao","moedas":[]}'))

    def test_ler_json_com_texto_em_volta(self):
        d = roteador.ler_json('Claro: {"ferramenta":"clima","cidade":"Santos"} pronto')
        self.assertEqual((d["ferramenta"], d["cidade"]), ("clima", "Santos"))

    def test_regras(self):
        r = lambda f: roteador.rotear_regras(normalizar(f))
        self.assertEqual(r("que horas são")["ferramenta"], "horas")
        self.assertEqual(r("qual o valor do dólar hoje")["moedas"], ["USD"])
        self.assertEqual(r("vai chover em santos")["cidade"], "santos")
        self.assertEqual(r("abre a calculadora")["termo"], "calculadora")
        self.assertEqual(r("quem foi Santos Dumont")["termo"], "santos dumont")
        self.assertEqual(r("me conta uma piada")["ferramenta"], "conversa")

    def test_esquema_cobre_ferramentas(self):
        self.assertEqual(roteador.ESQUEMA["properties"]["ferramenta"]["enum"], roteador.FERRAMENTAS)


if __name__ == "__main__":
    unittest.main()
