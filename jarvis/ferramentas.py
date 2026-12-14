"""Ferramentas com dados ao vivo (a IA local não tem internet).

Cada função devolve um texto curto pronto para ser falado, ou None se não conseguir.
Serviços gratuitos e sem chave: AwesomeAPI (cotações), Open-Meteo (clima), Wikipédia (resumos).
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request

UA = {"User-Agent": "JarvisLocal/1.0"}

MOEDAS = {
    "dolar": ("USD", "dólar"), "euro": ("EUR", "euro"), "libra": ("GBP", "libra"),
    "bitcoin": ("BTC", "bitcoin"), "iene": ("JPY", "iene"), "peso argentino": ("ARS", "peso argentino"),
}

CLIMA = {0: "céu limpo", 1: "poucas nuvens", 2: "parcialmente nublado", 3: "nublado", 45: "neblina", 48: "neblina",
         51: "garoa fraca", 53: "garoa", 55: "garoa forte", 61: "chuva fraca", 63: "chuva", 65: "chuva forte",
         80: "pancadas de chuva", 81: "pancadas de chuva", 82: "pancadas fortes de chuva", 95: "trovoadas",
         96: "trovoadas com granizo", 99: "trovoadas com granizo"}


def _get(url: str, timeout: float = 8):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _reais(v: float) -> str:
    inteiro = int(v)
    centavos = round((v - inteiro) * 100)
    if centavos == 100:
        inteiro, centavos = inteiro + 1, 0
    s = f"{inteiro:,}".replace(",", ".") + " reais"
    return s + (f" e {centavos} centavos" if centavos else "")


NOME_MOEDA = {cod: nome for cod, nome in MOEDAS.values()}
PLURAL = {"dólar": "dólares", "peso argentino": "pesos argentinos"}


def cotacao(c: str) -> str | None:
    """c = comando normalizado (sem acentos). Ex.: 'quanto esta o dolar hoje'."""
    return cotacao_codigos([cod for chave, (cod, _) in MOEDAS.items() if chave in c])


def cotacao_codigos(codigos: list[str], valor: float | None = None) -> str | None:
    """Cotação em reais das moedas pedidas (USD, EUR…). Com valor, converte: '50 dólares dão…'."""
    pedidas = [(cod, NOME_MOEDA[cod]) for cod in dict.fromkeys(codigos) if cod in NOME_MOEDA]
    if not pedidas:
        return None
    try:
        dados = _get("https://economia.awesomeapi.com.br/json/last/" + ",".join(f"{cod}-BRL" for cod, _ in pedidas))
    except Exception as e:
        print("[ferramentas] cotação falhou:", e)
        return "Não consegui consultar a cotação agora, senhor. Verifique a internet."
    partes = []
    for cod, nome in pedidas:
        d = dados.get(f"{cod}BRL")
        if not d:
            continue
        if valor:
            qtd = f"{valor:g}".replace(".", ",")
            plural = nome if valor == 1 else PLURAL.get(nome, nome + "s")
            partes.append(f"{qtd} {plural} dão {_reais(valor * float(d['bid']))}")
            continue
        valor_un, var = float(d["bid"]), float(d.get("pctChange", 0) or 0)
        tendencia = f", {'alta' if var > 0 else 'queda'} de {abs(var):.1f}% hoje".replace(".", ",") if abs(var) >= 0.05 else ""
        partes.append(f"O {nome} está em {_reais(valor_un)}{tendencia}")
    return ". ".join(partes) + "." if partes else None


def clima(c: str, cidade_padrao: str = "") -> str | None:
    m = re.search(r"\b(?:em|de|no|na)\s+([a-z ]{3,40})$", c)
    return clima_cidade((m.group(1).strip() if m else "") or cidade_padrao)


def clima_cidade(cidade: str) -> str | None:
    if not cidade:
        return "Qual é a sua cidade, senhor? Coloque em config.json, no campo cerebro.cidade, que eu passo a saber."
    try:
        g = _get("https://geocoding-api.open-meteo.com/v1/search?count=1&language=pt&name=" + urllib.parse.quote(cidade))
        lugar = (g.get("results") or [None])[0]
        if not lugar:
            return f"Não encontrei a cidade {cidade}, senhor."
        f = _get("https://api.open-meteo.com/v1/forecast?timezone=auto&forecast_days=1"
                 f"&latitude={lugar['latitude']}&longitude={lugar['longitude']}"
                 "&current=temperature_2m,weather_code"
                 "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max")
    except Exception as e:
        print("[ferramentas] clima falhou:", e)
        return "Não consegui consultar o clima agora, senhor."
    atual, dia = f["current"], f["daily"]
    desc = CLIMA.get(int(atual.get("weather_code", -1)), "tempo variável")
    chuva = dia.get("precipitation_probability_max", [None])[0]
    txt = (f"Em {lugar['name']}, agora faz {round(atual['temperature_2m'])} graus, com {desc}. "
           f"Hoje a mínima é {round(dia['temperature_2m_min'][0])} e a máxima {round(dia['temperature_2m_max'][0])} graus")
    if chuva is not None:
        txt += f", com {chuva}% de chance de chuva"
    return txt + "."


def wikipedia(termo: str) -> str | None:
    """Resumo da Wikipédia em português (texto de apoio para a IA resumir)."""
    try:
        r = _get("https://pt.wikipedia.org/w/rest.php/v1/search/page?limit=1&q=" + urllib.parse.quote(termo))
        pagina = (r.get("pages") or [None])[0]
        if not pagina:
            return None
        s = _get("https://pt.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(pagina["key"]))
        return s.get("extract")
    except Exception as e:
        print("[ferramentas] wikipédia falhou:", e)
        return None
