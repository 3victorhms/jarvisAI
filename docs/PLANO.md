# Plano: Jarvis gratuito, local e esperto em PCs fracos

Objetivo: o Jarvis roda 100% no PC, sem API paga, entende os comandos e continua útil
mesmo em máquinas com 4–8 GB de RAM e sem placa de vídeo.

A ideia central: **o modelo pequeno não precisa saber tudo, só precisa escolher a
ferramenta certa e falar bonito.** Fatos, contas, datas e dados ao vivo vêm de código
e de fontes gratuitas, e o modelo só redige a resposta.

## Onde estamos (dez/2026)

| Parte | Hoje |
|---|---|
| Ativação | Vosk pequeno, detector tolerante ("Ei Jarvis") |
| Transcrição do comando | faster-whisper `base` (o `small` é mais preciso, mas não cabe junto do 4B) |
| Cérebro | Ollama direto, `qwen3.5:4b`, prompt curto, 2–7 s por resposta |
| Dados ao vivo | `ferramentas.py`: moedas (AwesomeAPI), clima (Open-Meteo), Wikipédia |
| Roteamento | palavras-chave e regex em `brain.py` |
| Voz | Piper `pt_BR-faber-medium` |

Limites que apareceram: o roteamento por palavras-chave falha em frases diferentes
("quanto tá o dólar?" e "converte 50 dólares"), o 2B inventava fatos, e o 4B usa quase
toda a RAM livre de um PC com 9,8 GB.

## Etapa 1: perfis de hardware automáticos

O Jarvis mede a RAM e os núcleos na primeira execução e escolhe um perfil. O usuário pode
trocar o perfil em `config.json`.

| Perfil | RAM | Modelo de IA (Q4) | Transcrição | Observação |
|---|---|---|---|---|
| leve | até 6 GB | 1–1,7B (ex.: qwen3 1.7b, gemma3 1b) | Vosk ou Whisper `tiny` | quase tudo por ferramentas |
| equilibrado | 6–12 GB | 3–4B (qwen3.5 4b, gemma3 4b) | Whisper `base` | é o perfil atual do PC |
| potente | 12 GB+ ou GPU | 7–8B | Whisper `small` | conversa livre melhor |

- Antes de fixar os modelos de cada perfil, testar o português e o uso de ferramentas
  com as mesmas 20 perguntas (ver Etapa 7).
- O `setup.ps1` baixa só o que o perfil usa.

## Etapa 2: o modelo escolhe a ferramenta (saída estruturada)

Trocar o roteamento por palavras-chave por uma escolha feita pelo próprio modelo, com
resposta em JSON obrigatório (o `format` com esquema JSON do Ollama, que força a saída
válida).

```json
{"ferramenta": "cotacao", "argumentos": {"moeda": "USD", "valor": 50}}
```

- O esquema lista só as ferramentas que existem, então o modelo não inventa nomes.
- O prompt leva de 6 a 10 exemplos curtos em português (few-shot), com frases do dia
  a dia ("tá quanto o dólar", "vai chover amanhã em Santos", "abre o YouTube").
- Os comandos óbvios (horas, abrir app) continuam por regras, sem chamar a IA. É
  instantâneo e não gasta memória.
- Se o JSON vier vazio ou com baixa confiança, o Jarvis pergunta: "O senhor quer a
  cotação ou a conversão?".

## Etapa 3: mais ferramentas determinísticas

Tudo o que tem resposta exata sai de código, nunca do modelo:

- Contas e conversões de unidades: avaliador de expressões seguro (sem `eval`).
- Datas: "que dia cai o Natal", "quantos dias até sexta".
- Moedas com valor ("50 dólares em reais"), usando a AwesomeAPI que já usamos.
- Clima de amanhã e da semana (Open-Meteo já devolve).
- Timer, alarme e lembretes locais.
- Abrir apps e sites, volume e mídia do Windows.

O modelo só transforma o resultado numa frase curta. Assim até o perfil leve acerta.

## Etapa 4: busca na web gratuita para perguntas abertas

Para "quem ganhou o jogo ontem" ou "o que aconteceu com X":

1. Buscar de graça: DuckDuckGo (biblioteca `ddgs`) ou um SearXNG próprio, se o usuário
   quiser montar.
2. Pegar os 3 primeiros resultados e os trechos.
3. Mandar só os trechos para o modelo, com a ordem "responda só com base nisto".
4. Falar a resposta e dizer a fonte em uma palavra ("segundo o g1…").

Antes de implementar, confirmar os limites de uso da busca gratuita e ter um plano B
(Wikipédia) quando ela bloquear.

## Etapa 5: memória leve

- Um arquivo local (`memoria.json`) com fatos que o usuário pediu para lembrar ("meu
  aniversário é…", "minha cidade é…").
- A cada pergunta, entram no prompt só os 3 fatos mais parecidos com ela (busca por
  palavras, ou por embeddings pequenos, se couber no perfil).
- O usuário pode pedir "esqueça isso".

## Etapa 6: cache e velocidade

- Guardar as respostas de perguntas repetidas que não mudam ("quem foi Santos Dumont").
- As cotações ficam em cache por 1 minuto e o clima por 15 minutos.
- Manter o prompt fixo e curto, porque o qwen3.5 relê o prompt inteiro a cada pergunta.
- Falar enquanto a IA ainda gera a resposta (streaming): o Piper começa pela primeira
  frase pronta, e a espera percebida cai pela metade.

## Etapa 7: medir antes e depois

Um arquivo `tests/perguntas.json` com umas 40 frases reais (incluindo erros de
transcrição) e a resposta esperada de cada uma. Um script roda tudo e mostra:

- quantas foram para a ferramenta certa;
- quantas respostas estavam corretas;
- o tempo médio por perfil.

Toda mudança de modelo ou de prompt só entra se não piorar esses números.

## Andamento (pausado em dez/2026)

- **Etapa 7 (medir): feita.** `tests/perguntas.json` tem 40 frases e `python -m tests.medir`
  compara regras e IA. Linha de base das regras: 31 de 40 certas (78%). Falham em frases como
  "quanto está o dola", "converte 50 dólares para reais", "tá fazendo frio lá fora" e
  "toca uma música do Legião Urbana".
- **Etapa 2 (IA escolhe a ferramenta): código pronto, ainda não medido no PC.** Está em
  `jarvis/roteador.py` (prompt com exemplos, esquema JSON e leitura validada) e em
  `Cerebro.rotear`/`executar`. Vem **desligada**: para ligar, coloque `"roteador": "ia"`
  em `cerebro` no `config.json`. Se a IA falhar, o Jarvis volta para as regras sozinho.
  Ao retomar: rodar `python -m tests.medir` e ver o placar e o tempo. O qwen3.5 relê o
  prompt inteiro a cada pergunta, então talvez valha um modelo que reaproveite o cache
  (qwen3, gemma3) só para rotear.
- Conversão de valores ("50 dólares dão…") já existe em `ferramentas.cotacao_codigos`.

## Ordem sugerida

1. Etapa 7 (medir), para ter a base de comparação.
2. Etapas 2 e 3 (ferramenta escolhida pelo modelo, mais ferramentas). Dão o maior ganho
   de acerto.
3. Etapa 6 (streaming e cache). É o maior ganho de velocidade.
4. Etapa 1 (perfis), testando num PC mais fraco ou limitando a RAM.
5. Etapas 4 e 5 (busca e memória).

## Fora do plano

- APIs pagas ou que exigem cartão.
- Modelos acima de 8B (não rodam bem sem GPU).
- Clonar a voz de pessoas reais.
