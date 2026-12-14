"""Cérebro do Jarvis.

1. Comandos rápidos locais (abrir programas, horas, data) respondem na hora, sem IA.
2. Todo o resto vai para o OpenJarvis (servidor local compatível com a API da OpenAI),
   que roda um modelo de IA no próprio PC via Ollama.
3. Se o OpenJarvis estiver desligado, o Jarvis avisa em vez de travar.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

from . import ferramentas
from .voice import normalizar

DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
         "setembro", "outubro", "novembro", "dezembro"]

APPS = {
    "bloco de notas": "notepad",
    "calculadora": "calc",
    "explorador": "explorer",
    "navegador": "https://www.google.com",
    "youtube": "https://www.youtube.com",
}

# Curta de propósito: o qwen3.5 (modelo híbrido) não reaproveita cache no Ollama e relê o prompt
# inteiro a cada pergunta (~47 tokens/s nesta CPU), então cada token aqui custa tempo de resposta.
PERSONA = (
    "Você é o Jarvis, assistente de voz elegante. Responda em português do Brasil, em 1 ou 2 frases curtas, "
    "sem markdown nem emojis, chamando o usuário de 'senhor'. Só se perguntarem preços, cotações ou notícias, "
    "diga que não tem o dado atualizado. Piadas pode contar."
)


def saudacao_por_horario() -> str:
    h = dt.datetime.now().hour
    return "Bom dia" if 5 <= h < 12 else "Boa tarde" if h < 18 else "Boa noite"


def _abrir(alvo: str):
    if alvo.startswith("http"):
        webbrowser.open(alvo)
    else:
        subprocess.Popen([alvo])  # alvo vem só da tabela APPS


def comando_rapido(comando: str) -> str | None:
    """Comandos que não precisam de IA. Retorna None se não reconhecer."""
    c = normalizar(comando)
    agora = dt.datetime.now()
    if not c:
        return "Estou aqui, senhor. Pode falar."
    if c.startswith(("que horas", "que hora e", "me diz as horas")) or c == "horas":
        return f"São {agora:%H:%M}, senhor."
    if c.startswith("que dia") or "data de hoje" in c:
        return f"Hoje é {DIAS[agora.weekday()]}, {agora.day} de {MESES[agora.month - 1]}."
    if c.startswith(("abre ", "abra ", "abrir ", "abri ")):
        for nome, alvo in APPS.items():
            if normalizar(nome) in c:
                _abrir(alvo)
                return f"Abrindo {nome}."
    if c.startswith(("pesquisa ", "pesquise ", "procura ", "procure ")) and re.search(r"\bno (google|navegador)\b", c):
        termo = re.sub(r"^\w+ |\bno (google|navegador)\b", "", c).strip()
        webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote_plus(termo))
        return f"Abrindo a pesquisa por {termo} no navegador."
    if c.startswith(("pesquisa ", "pesquise ", "procura ", "procure ")) and "youtube" in c:
        termo = re.sub(r"^\w+ |\bno youtube\b", "", c).strip()
        webbrowser.open("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(termo))
        return f"Procurando {termo} no YouTube."
    return None


PALAVRAS_CLIMA = ("clima", "previsao do tempo", "temperatura", "vai chover", "esta chovendo", "quantos graus", "como esta o tempo")
PALAVRAS_COTACAO = ("dolar", "euro", "libra", "bitcoin", "iene", "cotacao")
PERGUNTA_FATO = re.compile(r"^(?:pesquis\w*|procur\w*|me fala sobre|o que (?:e|foi|sao)|quem (?:e|foi|sao|era)|"
                           r"me (?:explica|conta) (?:o que e|quem (?:e|foi)))\s+(?:sobre\s+)?(?:o |a |os |as )?(.+)$")


def _limpar(t: str) -> str:
    """Remove raciocínio interno (<think>) e marcações que não soam bem em voz alta."""
    t = re.sub(r"<think>.*?</think>", "", t, flags=re.S)
    t = re.sub(r"[*_#`>]+", "", t)
    return re.sub(r"\s+", " ", t).strip()


class Cerebro:
    def __init__(self, cfg: dict | None):
        self.cfg = cfg or {}
        self.url = self.cfg.get("url", "http://127.0.0.1:8000").rstrip("/")
        self.modelo = self.cfg.get("modelo", "")
        self.ollama_url = self.cfg.get("ollama_url", "http://127.0.0.1:11434").rstrip("/")
        self.timeout = float(self.cfg.get("tempo_limite_s", 90))
        self.historico: list[dict] = []
        self._ultima = 0.0
        self._lock = threading.Lock()

    # ---------- servidor ----------
    def _req(self, caminho: str, corpo: dict | None = None, timeout: float = 5):
        dados = json.dumps(corpo).encode() if corpo is not None else None
        req = urllib.request.Request(self.url + caminho, data=dados, method="POST" if corpo is not None else "GET",
                                     headers={"Content-Type": "application/json"})
        if self.cfg.get("api_key"):
            req.add_header("Authorization", f"Bearer {self.cfg['api_key']}")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def online(self) -> bool:
        try:
            urllib.request.urlopen(self.url + "/health", timeout=6).read()
            return True
        except Exception:
            return False

    def iniciar_servidor(self):
        """Liga o OpenJarvis em segundo plano se estiver configurado e desligado."""
        cmd = self.cfg.get("comando_servidor")
        if not cmd or self.online():
            return
        try:
            subprocess.Popen(cmd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            print("[cerebro] iniciando OpenJarvis…")
        except Exception as e:
            print("[cerebro] não consegui iniciar o OpenJarvis:", e)

    def _modelo(self) -> str:
        if not self.modelo:
            try:
                dados = self._req("/v1/models").get("data", [])
                self.modelo = dados[0]["id"] if dados else ""
            except Exception:
                pass
        return self.modelo

    # ---------- Ollama direto (caminho principal) ----------
    def _ollama(self, msgs: list[dict], num_predict: int, timeout: float) -> str:
        """Chama o Ollama sem passar pelo OpenJarvis: prompt menor, sem raciocínio (think) e com
        keep_alive em toda chamada, para o modelo não sair da memória entre conversas."""
        corpo = {"model": self._modelo(), "messages": msgs, "stream": False, "think": False,
                 "keep_alive": f"{int(self.cfg.get('manter_ia_carregada_min', 30))}m",
                 "options": {"num_ctx": int(self.cfg.get("num_ctx", 4096)), "num_predict": num_predict,
                             "temperature": 0.5}}
        req = urllib.request.Request(self.ollama_url + "/api/chat", data=json.dumps(corpo).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))["message"].get("content") or ""

    def _openjarvis(self, msgs: list[dict]) -> str:
        """Reserva, caso o Ollama não responda direto."""
        r = self._req("/v1/chat/completions",
                      {"model": self._modelo(), "messages": msgs, "temperature": 0.5, "max_tokens": 90},
                      timeout=self.timeout)
        return r["choices"][0]["message"].get("content") or ""

    # ---------- conversa ----------
    def aquecer(self):
        """Carrega o modelo na memória logo no início, para a 1ª resposta não demorar."""
        for _ in range(30):
            try:
                # mesmo prefixo (PERSONA) das conversas, com o mesmo num_ctx: o Ollama não recarrega depois
                self._ollama([{"role": "system", "content": PERSONA}, {"role": "user", "content": "oi"}],
                             num_predict=1, timeout=180)
                print("[cerebro] IA pronta.", flush=True)
                return
            except Exception:
                if self.online():  # Ollama direto falhou, mas o OpenJarvis está de pé: aquece por ele
                    try:
                        self._openjarvis([{"role": "user", "content": "oi"}])
                        print("[cerebro] IA pronta (via OpenJarvis).", flush=True)
                        return
                    except Exception:
                        pass
            time.sleep(2)

    def responder(self, comando: str) -> str:
        rapido = comando_rapido(comando)
        if rapido:
            return rapido
        c = normalizar(comando)

        # Dados ao vivo: a IA local não tem internet, então buscamos antes
        if any(p in c for p in PALAVRAS_COTACAO):
            r = ferramentas.cotacao(c)
            if r:
                return r
        if any(p in c for p in PALAVRAS_CLIMA):
            r = ferramentas.clima(c, self.cfg.get("cidade", ""))
            if r:
                return r
        contexto = None
        m = PERGUNTA_FATO.match(c)
        if m:
            contexto = ferramentas.wikipedia(m.group(1))
            if contexto:
                # resposta direta da Wikipédia (~1 s), sem esperar a IA local resumir
                texto = re.sub(r"\s*\([^()]*\)", "", contexto)  # tira parênteses (pronúncia, datas longas)
                return " ".join(re.split(r"(?<=[.!?])\s+", texto.strip())[:2])
        return self._conversar(comando, contexto)

    def _conversar(self, comando: str, contexto: str | None = None) -> str:
        with self._lock:
            if time.time() - self._ultima > 300:  # 5 min sem falar: começa conversa nova
                self.historico = []
            self.historico.append({"role": "user", "content": comando})
            msgs = [{"role": "system", "content": PERSONA}] + self.historico[-10:]
            if contexto:
                msgs.insert(1, {"role": "system", "content": "Informação da Wikipédia para basear a resposta "
                                "(resuma em até 2 frases, sem citar a fonte):\n" + contexto[:1500]})
            try:
                try:
                    texto = _limpar(self._ollama(msgs, num_predict=90, timeout=self.timeout))
                except Exception as e:
                    print("[cerebro] Ollama direto falhou, tentando o OpenJarvis:", e, flush=True)
                    texto = _limpar(self._openjarvis(msgs))
            except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
                self.historico.pop()
                return "Meu cérebro de IA está desligado no momento, senhor. Verifique o Ollama."
            except Exception as e:
                self.historico.pop()
                print("[cerebro] erro:", e)
                return "Tive um problema ao pensar nisso, senhor."
            texto = texto or "Desculpe, senhor, não consegui formular uma resposta."
            self.historico.append({"role": "assistant", "content": texto})
            self._ultima = time.time()
            return texto


if __name__ == "__main__":  # teste rápido: python -m jarvis.brain "sua pergunta"
    import pathlib
    import sys
    cfg = json.loads((pathlib.Path(__file__).resolve().parent.parent / "config.json").read_text(encoding="utf-8"))
    c = Cerebro(cfg.get("cerebro"))
    print("online:", c.online())
    print(c.responder(" ".join(sys.argv[1:]) or "Quem é você?"))
