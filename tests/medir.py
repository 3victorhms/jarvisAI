"""Mede quantas frases de tests/perguntas.json vão para a ferramenta certa, e em quanto tempo.

Uso (na pasta do projeto):
    .venv\\Scripts\\python.exe -m tests.medir                  # regras x IA
    .venv\\Scripts\\python.exe -m tests.medir --so regras      # só as regras (não precisa de IA)
    .venv\\Scripts\\python.exe -m tests.medir --modelo qwen3.5:2b

Só mede a escolha da ferramenta: não abre apps, não consulta a internet e não fala nada.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import sys
import time
import types

# voice.py importa o PySide6; a medição não precisa da interface
sys.modules.setdefault("PySide6", types.ModuleType("PySide6"))
_qt = types.ModuleType("PySide6.QtCore"); _qt.QObject = object; _qt.Signal = lambda *a: None
sys.modules.setdefault("PySide6.QtCore", _qt)

from jarvis import roteador  # noqa: E402
from jarvis.brain import Cerebro  # noqa: E402
from jarvis.voice import normalizar  # noqa: E402

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def confere(escolha: dict, caso: dict) -> tuple[bool, str]:
    if escolha["ferramenta"] not in caso["aceitas"]:
        return False, f"esperava {'/'.join(caso['aceitas'])}"
    if escolha["ferramenta"] != caso["aceitas"][0]:
        return True, ""  # ferramenta alternativa aceita: não confere argumentos
    for chave, esperado in caso.get("checar", {}).items():
        valor = escolha.get(chave)
        if chave == "moedas" and sorted(valor or []) != sorted(esperado):
            return False, f"moedas {valor} (esperava {esperado})"
        if chave in ("valor", "minutos") and (valor is None or abs(float(valor) - esperado) > 0.01):
            return False, f"valor {valor} (esperava {esperado})"
        if chave == "acao" and valor != esperado:
            return False, f"acao '{valor}' (esperava '{esperado}')"
        if chave in ("termo", "cidade") and normalizar(esperado) not in normalizar(valor or ""):
            return False, f"{chave} '{valor}' (esperava conter '{esperado}')"
    return True, ""


def rodar(nome: str, rotear, casos: list[dict]) -> dict:
    certos, tempos, erros = 0, [], []
    for caso in casos:
        t = time.perf_counter()
        escolha = rotear(caso["frase"])
        tempos.append(time.perf_counter() - t)
        ok, motivo = confere(escolha, caso)
        certos += ok
        if not ok:
            erros.append(f"  ✗ {caso['frase']!r} -> {escolha['ferramenta']} {motivo}")
    print(f"\n== {nome}: {certos}/{len(casos)} certas ({100 * certos / len(casos):.0f}%), "
          f"tempo médio {statistics.mean(tempos):.2f} s, máximo {max(tempos):.2f} s")
    print("\n".join(erros) or "  sem erros")
    return {"certas": certos, "total": len(casos), "tempo_medio_s": round(statistics.mean(tempos), 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--so", choices=["regras", "ia"])
    ap.add_argument("--modelo", help="modelo do Ollama (padrão: cerebro.modelo do config.json)")
    args = ap.parse_args()

    casos = json.loads((RAIZ / "tests" / "perguntas.json").read_text(encoding="utf-8"))
    cfg = json.loads((RAIZ / "config.json").read_text(encoding="utf-8")).get("cerebro", {})
    if args.modelo:
        cfg["modelo"] = args.modelo

    if args.so != "ia":
        rodar("Regras (palavras-chave)", lambda f: roteador.rotear_regras(normalizar(f)), casos)
    if args.so != "regras":
        cerebro = Cerebro({**cfg, "roteador": "ia"})
        origem = {"ia": 0}

        def pela_ia(f):
            escolha, de_onde = cerebro.rotear(f)
            origem["ia"] += de_onde == "ia"
            return escolha
        print(f"\n(aquecendo {cerebro._modelo()}…)")
        cerebro.rotear("oi")  # a 1ª chamada carrega o modelo; não entra na conta
        rodar(f"IA ({cerebro._modelo()})", pela_ia, casos)
        print(f"  {origem['ia']} de {len(casos)} decididas pela IA (o resto: horas/data por regra ou falha da IA)")


if __name__ == "__main__":
    main()
