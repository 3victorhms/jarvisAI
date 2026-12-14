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

PERSONA = (
    "Você é o Jarvis, assistente pessoal por voz no PC do usuário, inspirado no Jarvis do Homem de Ferro. "
    "Responda sempre em português do Brasil, de forma educada, direta e com um toque de elegância britânica. "
    "Suas respostas serão faladas em voz alta: use no máximo 2 ou 3 frases curtas, sem listas, sem markdown, "
    "sem emojis e sem links. Trate o usuário por 'senhor'. "
    "Seu nome é apenas Jarvis: nunca se chame de OpenJarvis nem de outro nome. "
    "Você não tem acesso à internet: se perguntarem algo que muda com o tempo (preços, notícias, resultados), "
    "diga que não tem essa informação atualizada em vez de inventar. Não diga que consegue controlar o PC "
    "ou gerenciar tarefas. Se pedirem algo assim, diga que ainda está aprendendo isso. "
    "Se pedirem uma piada, conte uma piada curta e simples em português."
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

    def _manter_carregado(self):
        """O Ollama descarrega o modelo após 5 min parado, e recarregar do disco leva 10–25 s.
        Pede ao Ollama para manter o modelo na memória por mais tempo (cada resposta do OpenJarvis
        volta o prazo para 5 min, por isso isto roda depois de cada conversa)."""
        minutos = self.cfg.get("manter_ia_carregada_min", 30)
        if not minutos or not self._modelo():
            return

        def pedir():
            try:
                base = self.cfg.get("ollama_url", "http://127.0.0.1:11434").rstrip("/")
                with urllib.request.urlopen(base + "/api/ps", timeout=5) as r:
                    carregados = json.loads(r.read().decode("utf-8")).get("models", [])
                atual = next((m for m in carregados if m.get("name") == self._modelo()), None)
                if not atual:
                    return  # não está carregado: não força carga (o OpenJarvis carrega no próximo pedido)
                # mesmo tamanho de contexto do modelo carregado; outro valor faria o Ollama recarregá-lo
                corpo = json.dumps({"model": self._modelo(), "keep_alive": f"{int(minutos)}m",
                                    "options": {"num_ctx": atual.get("context_length", 4096)}}).encode()
                req = urllib.request.Request(base + "/api/generate", data=corpo,
                                             headers={"Content-Type": "application/json"})
                urllib.request.urlopen(req, timeout=120).read()
            except Exception as e:
                print("[cerebro] não consegui manter a IA carregada:", e, flush=True)
        threading.Thread(target=pedir, daemon=True).start()

    # ---------- conversa ----------
    def aquecer(self):
        """Carrega o modelo na memória logo no início, para a 1ª resposta não demorar."""
        for _ in range(30):
            if self.online():
                try:
                    self._req("/v1/chat/completions", {"model": self._modelo(), "max_tokens": 1,
                                                       "messages": [{"role": "user", "content": "oi"}]}, timeout=120)
                    print("[cerebro] IA pronta.", flush=True)
                except Exception:
                    pass
                self._manter_carregado()
                return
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
                r = self._req("/v1/chat/completions",
                              {"model": self._modelo(), "messages": msgs, "temperature": 0.5, "max_tokens": 90},
                              timeout=self.timeout)
                texto = _limpar(r["choices"][0]["message"].get("content") or "")
            except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
                self.historico.pop()
                return "Meu cérebro de IA está desligado no momento, senhor. Verifique o OpenJarvis."
            except Exception as e:
                self.historico.pop()
                print("[cerebro] erro:", e)
                return "Tive um problema ao pensar nisso, senhor."
            texto = texto or "Desculpe, senhor, não consegui formular uma resposta."
            self.historico.append({"role": "assistant", "content": texto})
            self._ultima = time.time()
            self._manter_carregado()
            return texto


if __name__ == "__main__":  # teste rápido: python -m jarvis.brain "sua pergunta"
    import pathlib
    import sys
    cfg = json.loads((pathlib.Path(__file__).resolve().parent.parent / "config.json").read_text(encoding="utf-8"))
    c = Cerebro(cfg.get("cerebro"))
    print("online:", c.online())
    print(c.responder(" ".join(sys.argv[1:]) or "Quem é você?"))
