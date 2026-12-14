"""Escolhe a ferramenta certa para cada pedido.

Dois caminhos, com a mesma saída (um dict como {"ferramenta": "cotacao", "moedas": ["USD"]}):

- rotear_regras: palavras-chave e expressões regulares. Instantâneo, mas só entende frases previstas.
- prompt + ESQUEMA: a IA local lê o pedido e responde em JSON obrigatório (o "format" do Ollama
  força a saída a seguir o ESQUEMA). Entende frases variadas e erros do reconhecimento de voz.
"""
from __future__ import annotations

import json
import re

FERRAMENTAS = ["horas", "data", "abrir_app", "pesquisar_web", "pesquisar_youtube",
               "cotacao", "clima", "wikipedia", "conversa"]
MOEDAS_COD = ["USD", "EUR", "GBP", "BTC", "JPY", "ARS"]

ESQUEMA = {
    "type": "object",
    "properties": {
        "ferramenta": {"type": "string", "enum": FERRAMENTAS},
        "termo": {"type": "string"},
        "cidade": {"type": "string"},
        "moedas": {"type": "array", "items": {"type": "string", "enum": MOEDAS_COD}},
        "valor": {"type": "number"},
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
- pesquisar_youtube (termo): tocar ou procurar música ou vídeo
- cotacao (moedas, valor): preço de moeda em reais ou conversão de um valor. Códigos: USD dólar, EUR euro, GBP libra, BTC bitcoin, JPY iene, ARS peso argentino
- clima (cidade): tempo, chuva, frio, calor, temperatura. Sem cidade dita, deixe cidade vazia
- wikipedia (termo): quem é ou foi uma pessoa, o que é algo, história de um lugar. termo = só o assunto
- conversa: todo o resto (piada, conselho, opinião, conta, papo)
O texto vem do reconhecimento de voz e pode ter erros, como "dola" no lugar de "dólar".
Exemplos:
"tá quanto a libra" -> {"ferramenta":"cotacao","moedas":["GBP"]}
"converte 30 euros pra real" -> {"ferramenta":"cotacao","moedas":["EUR"],"valor":30}
"faz frio amanhã em Curitiba" -> {"ferramenta":"clima","cidade":"Curitiba"}
"abre o bloco de notas" -> {"ferramenta":"abrir_app","termo":"bloco de notas"}
"bota uma música do Queen" -> {"ferramenta":"pesquisar_youtube","termo":"Queen"}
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
    for chave in ("termo", "cidade"):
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
                  "como esta o tempo")
MOEDA_POR_PALAVRA = {"dolar": "USD", "euro": "EUR", "libra": "GBP", "bitcoin": "BTC", "iene": "JPY",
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
    r = {"termo": "", "cidade": "", "moedas": [], "valor": None}
    hd = e_hora_ou_data(c) or ("data" if c.startswith("que dia") else None)
    if hd:
        return {**r, "ferramenta": hd}
    if c.startswith(("abre ", "abra ", "abrir ", "abri ")):
        return {**r, "ferramenta": "abrir_app", "termo": re.sub(r"^\w+ (?:o |a )?", "", c)}
    if c.startswith(("pesquisa ", "pesquise ", "procura ", "procure ")) and re.search(r"\bno (google|navegador)\b", c):
        return {**r, "ferramenta": "pesquisar_web", "termo": re.sub(r"^\w+ |\bno (google|navegador)\b", "", c).strip()}
    if c.startswith(("pesquisa ", "pesquise ", "procura ", "procure ")) and "youtube" in c:
        return {**r, "ferramenta": "pesquisar_youtube", "termo": re.sub(r"^\w+ |\bno youtube\b", "", c).strip()}
    moedas = [cod for palavra, cod in MOEDA_POR_PALAVRA.items() if palavra in c]
    if moedas or "cotacao" in c:
        if moedas:
            return {**r, "ferramenta": "cotacao", "moedas": moedas}
    if any(p in c for p in PALAVRAS_CLIMA):
        m = re.search(r"\b(?:em|de|no|na)\s+([a-z ]{3,40})$", c)
        return {**r, "ferramenta": "clima", "cidade": m.group(1).strip() if m else ""}
    m = PERGUNTA_FATO.match(c)
    if m:
        return {**r, "ferramenta": "wikipedia", "termo": m.group(1)}
    return {**r, "ferramenta": "conversa"}
