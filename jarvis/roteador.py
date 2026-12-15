"""Escolhe a ferramenta certa para cada pedido.

Dois caminhos, com a mesma saída (um dict como {"ferramenta": "cotacao", "moedas": ["USD"]}):

- rotear_regras: palavras-chave e expressões regulares. Instantâneo, mas só entende frases previstas.
- prompt + ESQUEMA: a IA local lê o pedido e responde em JSON obrigatório (o "format" do Ollama
  força a saída a seguir o ESQUEMA). Entende frases variadas e erros do reconhecimento de voz.
"""
from __future__ import annotations

import json
import re

FERRAMENTAS = ["horas", "data", "abrir_app", "pesquisar_web", "pesquisar_youtube", "spotify",
               "cotacao", "clima", "wikipedia", "conta", "datas", "timer", "midia", "conversa"]
ACOES = ["aumentar", "diminuir", "definir", "mudo", "pausar", "tocar", "proxima", "anterior", "cancelar"]
MOEDAS_COD = ["USD", "EUR", "GBP", "BTC", "JPY", "ARS"]

ESQUEMA = {
    "type": "object",
    "properties": {
        "ferramenta": {"type": "string", "enum": FERRAMENTAS},
        "termo": {"type": "string"},
        "cidade": {"type": "string"},
        "moedas": {"type": "array", "items": {"type": "string", "enum": MOEDAS_COD}},
        "valor": {"type": "number"},
        "expressao": {"type": "string"},
        "minutos": {"type": "number"},
        "acao": {"type": "string", "enum": ACOES},
    },
    "required": ["ferramenta"],
}

# Texto fixo: os exemplos são diferentes das frases de tests/perguntas.json, para a medição ser honesta.
PROMPT = """Você classifica pedidos feitos por voz ao assistente Jarvis. Responda só com JSON.
Ferramentas:
- horas: hora atual
- data: dia de hoje
- abrir_app (termo): abrir programa ou site, como calculadora, bloco de notas, explorador, navegador, youtube
- pesquisar_web (termo): pesquisar no Google ou no navegador
- pesquisar_youtube (termo): procurar vídeo, ou música quando falar YouTube
- spotify (termo): tocar música, artista ou playlist no Spotify. termo = o que tocar
- cotacao (moedas, valor): preço de moeda em reais ou conversão de um valor. Códigos: USD dólar, EUR euro, GBP libra, BTC bitcoin, JPY iene, ARS peso argentino
- clima (cidade): tempo, chuva, frio, calor, temperatura. Sem cidade dita, deixe cidade vazia
- wikipedia (termo): quem é ou foi uma pessoa, o que é algo, história de um lugar. termo = só o assunto
- conta (expressao): cálculo com números, como "15*12", "20% de 350", "raiz de 81"
- datas (termo): dias até uma data, dia da semana de uma data, feriados
- timer (minutos, termo, acao): avisar depois de um tempo. termo = do que lembrar. acao "cancelar" para parar
- midia (acao, valor): volume (aumentar, diminuir, definir com valor 0-100, mudo) e música (pausar, tocar, proxima, anterior)
- conversa: todo o resto (piada, conselho, opinião, papo)
O texto vem do reconhecimento de voz e pode ter erros, como "dola" no lugar de "dólar".
Exemplos:
"tá quanto a libra" -> {"ferramenta":"cotacao","moedas":["GBP"]}
"converte 30 euros pra real" -> {"ferramenta":"cotacao","moedas":["EUR"],"valor":30}
"faz frio amanhã em Curitiba" -> {"ferramenta":"clima","cidade":"Curitiba"}
"abre o bloco de notas" -> {"ferramenta":"abrir_app","termo":"bloco de notas"}
"bota Queen no Spotify" -> {"ferramenta":"spotify","termo":"Queen"}
"quanto é 8 vezes 7" -> {"ferramenta":"conta","expressao":"8*7"}
"me lembra de tirar o bolo em 40 minutos" -> {"ferramenta":"timer","minutos":40,"termo":"tirar o bolo"}
"abaixa um pouco o som" -> {"ferramenta":"midia","acao":"diminuir"}
"quem foi Pelé" -> {"ferramenta":"wikipedia","termo":"Pelé"}
"me dá uma ideia de presente" -> {"ferramenta":"conversa"}"""


def ler_json(texto: str) -> dict | None:
    """Lê a resposta da IA e valida o mínimo. Devolve None se não servir."""
    try:
        m = re.search(r"\{.*\}", texto, re.S)
        d = json.loads(m.group(0) if m else texto)
    except Exception:
        return None
    if not isinstance(d, dict) or d.get("ferramenta") not in FERRAMENTAS:
        return None
    d["moedas"] = [x for x in d.get("moedas") or [] if x in MOEDAS_COD]
    d["acao"] = d.get("acao") if d.get("acao") in ACOES else ""
    try:
        d["minutos"] = float(d["minutos"]) if d.get("minutos") not in (None, "", 0) else None
    except (TypeError, ValueError):
        d["minutos"] = None
    for chave in ("termo", "cidade", "expressao"):
        d[chave] = str(d.get(chave) or "").strip()
    try:
        d["valor"] = float(d["valor"]) if d.get("valor") not in (None, "", 0) else None
    except (TypeError, ValueError):
        d["valor"] = None
    if d["ferramenta"] == "cotacao" and not d["moedas"]:
        return None
    return d


# ---------- regras (caminho rápido e reserva quando a IA não responde) ----------
PALAVRAS_CLIMA = ("clima", "previsao do tempo", "temperatura", "vai chover", "esta chovendo", "quantos graus",
                  "como esta o tempo", "frio", "calor", "guarda chuva", "guarda-chuva", "chuva", "sol hoje")
MOEDA_POR_PALAVRA = {"dolar": "USD", "dola": "USD", "euro": "EUR", "libra": "GBP", "bitcoin": "BTC", "iene": "JPY",
                     "peso argentino": "ARS"}
PERGUNTA_FATO = re.compile(r"^(?:pesquis\w*|procur\w*|me fala sobre|o que (?:e|foi|sao)|quem (?:e|foi|sao|era)|"
                           r"me (?:explica|conta) (?:o que e|quem (?:e|foi)))\s+(?:sobre\s+)?(?:o |a |os |as )?(.+)$")


def e_hora_ou_data(c: str) -> str | None:
    """Pedidos sem nenhuma ambiguidade: respondem antes de chamar a IA."""
    if c.startswith(("que horas", "que hora e", "me diz as horas")) or c == "horas":
        return "horas"
    if c.startswith(("que dia e hoje", "que dia hoje")) or "data de hoje" in c:
        return "data"
    return None


def rotear_regras(c: str) -> dict:
    """c = comando normalizado (minúsculas, sem acentos)."""
    r = {"termo": "", "cidade": "", "moedas": [], "valor": None, "expressao": "", "minutos": None, "acao": ""}
    hd = e_hora_ou_data(c) or ("data" if c.startswith("que dia") and not re.search(r"\bcai\b|\d", c) else None)
    if hd:
        return {**r, "ferramenta": hd}
    if "spotify" in c and not c.startswith(("abre ", "abra ", "abrir ", "abri ")) or (c.startswith(("toca ", "toque ", "coloca ", "bota ")) and "youtube" not in c):
        return {**r, "ferramenta": "spotify",
                "termo": re.sub(r"^(?:toca|toque|coloca|bota|poe)\s+(?:a |o |uma |um )?(?:musica |playlist )?(?:d[eoa]s? )?|\s*no spotify$", "", c).strip()}
    if re.search(r"\b(volume|som)\b", c) or re.search(r"^(pausa|pausar|pula|passa|proxima|volta)\b.*\bmusica\b|^(pausa|pausar)$", c):
        acao = ("mudo" if re.search(r"mud|silencio", c) else "aumentar" if re.search(r"aument|sobe|mais alto", c)
                else "diminuir" if re.search(r"diminu|abaix|baix", c) else "pausar" if "paus" in c
                else "proxima" if re.search(r"proxima|pula|passa", c) else "anterior" if re.search(r"anterior|volta", c)
                else "definir")
        m = re.search(r"(\d+)", c)
        return {**r, "ferramenta": "midia", "acao": acao, "valor": float(m.group(1)) if m else None}
    if re.search(r"\b(timer|me avisa|me lembra|cronometro)\b", c):
        from .acoes import minutos_no_texto
        return {**r, "ferramenta": "timer", "minutos": minutos_no_texto(c), "acao": "cancelar" if "cancel" in c else ""}
    if re.search(r"\d", c) and re.search(r"\b(vezes|mais|menos|dividido|elevado|raiz|por cento)\b|[+*/%]", c):
        return {**r, "ferramenta": "conta", "expressao": c}
    if re.search(r"\b(quantos dias|dia da semana|que dia cai|natal|ano novo|feriado)\b", c):
        return {**r, "ferramenta": "datas", "termo": c}
    m = re.match(r"^(?:(?:pode|consegue|quero|vou) )?(?:abre|abra|abrir|abri)\s+(?:o |a )?(.+)$", c)
    if m:
        return {**r, "ferramenta": "abrir_app", "termo": m.group(1)}
    if "youtube" in c and re.search(r"\b(video|coloca|bota|poe|mostra)\b", c):
        return {**r, "ferramenta": "pesquisar_youtube",
                "termo": re.sub(r"^(?:coloca|bota|poe|mostra)\s+(?:um |uma )?(?:video )?(?:de |do |da )?|\s*no youtube$", "", c).strip()}
    if c.startswith(("pesquisa ", "pesquise ", "procura ", "procure ")) and re.search(r"\bno (google|navegador)\b", c):
        return {**r, "ferramenta": "pesquisar_web", "termo": re.sub(r"^\w+ |\bno (google|navegador)\b", "", c).strip()}
    if c.startswith(("pesquisa ", "pesquise ", "procura ", "procure ")) and "youtube" in c:
        return {**r, "ferramenta": "pesquisar_youtube", "termo": re.sub(r"^\w+ |\bno youtube\b", "", c).strip()}
    moedas = list(dict.fromkeys(cod for palavra, cod in MOEDA_POR_PALAVRA.items() if palavra in c))
    if moedas or "cotacao" in c:
        if moedas:
            m = re.search(r"(\d+(?:[.,]\d+)?)", c)
            return {**r, "ferramenta": "cotacao", "moedas": moedas, "valor": float(m.group(1).replace(",", ".")) if m else None}
    if any(p in c for p in PALAVRAS_CLIMA):
        m = re.search(r"\b(?:em|de|no|na)\s+([a-z ]{3,40})$", c)
        return {**r, "ferramenta": "clima", "cidade": m.group(1).strip() if m else ""}
    m = PERGUNTA_FATO.match(c)
    if m:
        return {**r, "ferramenta": "wikipedia", "termo": m.group(1)}
    return {**r, "ferramenta": "conversa"}
