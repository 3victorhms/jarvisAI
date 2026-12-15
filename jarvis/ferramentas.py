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


# ---------- contas (sem eval: só números e + - * / ^ %) ----------
import ast as _ast
import datetime as _dt
import operator as _op

_OPS = {_ast.Add: _op.add, _ast.Sub: _op.sub, _ast.Mult: _op.mul, _ast.Div: _op.truediv,
        _ast.Pow: _op.pow, _ast.Mod: _op.mod, _ast.USub: _op.neg, _ast.UAdd: _op.pos}
_PALAVRAS_CONTA = [(r"\bmultiplicado por\b|\bvezes\b|\bx\b", "*"), (r"\bdividido por\b|\bsobre\b", "/"),
                   (r"\bmais\b", "+"), (r"\bmenos\b", "-"), (r"\belevado a\b|\belevado ao\b|\bna potencia\b", "**"),
                   (r"\bao quadrado\b", "**2"), (r"\bao cubo\b", "**3")]


def _calc(no):
    if isinstance(no, _ast.Expression):
        return _calc(no.body)
    if isinstance(no, _ast.Constant) and isinstance(no.value, (int, float)):
        return no.value
    if isinstance(no, _ast.BinOp) and type(no.op) in _OPS:
        a, b = _calc(no.left), _calc(no.right)
        if isinstance(no.op, _ast.Pow) and abs(b) > 100:
            raise ValueError("expoente grande demais")
        return _OPS[type(no.op)](a, b)
    if isinstance(no, _ast.UnaryOp) and type(no.op) in _OPS:
        return _OPS[type(no.op)](_calc(no.operand))
    raise ValueError("expressão não suportada")


def _falar_numero(v: float) -> str:
    if abs(v - round(v)) < 1e-9:
        return f"{int(round(v)):,}".replace(",", ".")
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".").rstrip("0").rstrip(",")


def conta(expressao: str) -> str | None:
    """'15 vezes 12', '15*12', '20% de 350', 'raiz de 81'. Devolve a frase ou None."""
    e = expressao.lower().replace(",", ".").replace("×", "*").replace("÷", "/")
    m = re.search(r"([\d.]+)\s*(?:%|por cento)\s*de\s*([\d.]+)", e)
    if m:
        v = float(m.group(1)) * float(m.group(2)) / 100
        return f"{m.group(1).replace('.', ',')}% de {m.group(2).replace('.', ',')} é {_falar_numero(v)}."
    m = re.search(r"raiz(?: quadrada)? de\s*([\d.]+)", e)
    if m:
        return f"A raiz quadrada de {m.group(1).replace('.', ',')} é {_falar_numero(float(m.group(1)) ** 0.5)}."
    for padrao, simbolo in _PALAVRAS_CONTA:
        e = re.sub(padrao, simbolo, e)
    e = re.sub(r"[^\d.+\-*/%() ]", " ", e).strip()
    if not re.search(r"\d", e) or not re.search(r"[+\-*/%]", e):
        return None
    try:
        v = _calc(_ast.parse(e, mode="eval"))
    except ZeroDivisionError:
        return "Não dá para dividir por zero, senhor."
    except Exception:
        return None
    return f"Dá {_falar_numero(v)}."


# ---------- datas ----------
_MESES = ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto",
          "setembro", "outubro", "novembro", "dezembro"]
_DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
_DIAS_CHAVE = ["segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo"]
_FERIADOS = {"natal": (12, 25), "ano novo": (1, 1), "reveillon": (12, 31), "tiradentes": (4, 21),
             "dia do trabalho": (5, 1), "independencia": (9, 7), "sete de setembro": (9, 7),
             "dia das criancas": (10, 12), "finados": (11, 2), "proclamacao da republica": (11, 15),
             "dia dos namorados": (6, 12)}


def _sem_acento(t: str) -> str:
    import unicodedata
    return "".join(ch for ch in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(ch) != "Mn")


def _achar_data(t: str, hoje: _dt.date) -> _dt.date | None:
    t = _sem_acento(t)
    if "amanha" in t:
        return hoje + _dt.timedelta(days=1)
    for nome, (mes, dia) in _FERIADOS.items():
        if nome in t:
            d = _dt.date(hoje.year, mes, dia)
            return d if d >= hoje else _dt.date(hoje.year + 1, mes, dia)
    m = re.search(r"\b(\d{1,2})(?: de |/)(" + "|".join(_MESES) + r"|\d{1,2})(?:(?: de |/)(\d{4}))?", t)
    if m:
        dia = int(m.group(1))
        mes = _MESES.index(m.group(2)) + 1 if not m.group(2).isdigit() else int(m.group(2))
        ano = int(m.group(3)) if m.group(3) else hoje.year
        try:
            d = _dt.date(ano, mes, dia)
        except ValueError:
            return None
        return d if m.group(3) or d >= hoje else _dt.date(ano + 1, mes, dia)
    for i, nome in enumerate(_DIAS_CHAVE):
        if re.search(r"\b" + nome + r"\b", t):
            return hoje + _dt.timedelta(days=(i - hoje.weekday()) % 7 or 7)
    return None


def datas(pedido: str, hoje: _dt.date | None = None) -> str | None:
    """'quantos dias faltam para o natal', 'que dia da semana cai 25 de dezembro'."""
    hoje = hoje or _dt.date.today()
    d = _achar_data(pedido, hoje)
    if not d:
        return None
    dias = (d - hoje).days
    quando = f"{d.day} de {_MESES[d.month - 1].replace('marco', 'março')}" + (f" de {d.year}" if d.year != hoje.year else "")
    falta = "é amanhã" if dias == 1 else "é hoje" if dias == 0 else f"faltam {dias} dias" if dias > 0 else f"foi há {-dias} dias"
    return f"{quando[0].upper() + quando[1:]} cai numa {_DIAS[d.weekday()]}, e {falta}."
