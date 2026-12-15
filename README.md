# Jarvis — assistente local para PC (protótipo)

> **Status: pausado.** O Jarvis é um sonho de dev meu, um assistente de voz no estilo do
> Jarvis do Homem de Ferro, 100% local e gratuito. Ele funciona: ativa com "Ei Jarvis", responde
> com voz, busca cotações, clima e Wikipédia, e conversa com uma IA rodando no próprio PC.
>
> **Limitações conhecidas.** Foi feito num notebook só com CPU e cerca de 10 GB de RAM. Isso
> limita a IA a modelos pequenos (2B a 4B), que às vezes erram fatos e levam de 2 a 7 s para
> responder. O reconhecimento de voz também troca palavras, e o modelo de IA maior e o Whisper
> mais preciso não cabem juntos na memória.
>
> **Hardware ideal:** 16 GB de RAM ou mais, com placa de vídeo (GPU) ou um Mac com Apple Silicon.
>
> **O que ele já faz:** cotação e conversão de moedas, clima, Wikipédia, contas, datas e
> feriados, timers, volume e mídia, abrir apps (inclusive Spotify, WhatsApp, VS Code) e
> procurar músicas ou abrir playlists salvas no Spotify.
>
> O projeto será retomado no futuro. Os próximos passos estão em [docs/PLANO.md](docs/PLANO.md).

Fica escondido ouvindo o microfone. Quando você diz **“Ei Jarvis”**, **“Bom dia Jarvis”**, “Oi Jarvis”, “Boa noite Jarvis”…
aparece uma **pílula no topo da tela** (estilo Dynamic Island). Clique nela para **expandir** o painel com a esfera de partículas.

Tudo roda **offline**: o reconhecimento de voz usa o Vosk (~31 MB) e a fala usa o **Piper**, uma voz neural masculina em pt-BR (`pt_BR-faber-medium`, ~60 MB).

## Instalar (Windows)
Precisa de Python 3.10+ instalado (com o launcher `py`).

```powershell
cd jarvisAI
powershell -ExecutionPolicy Bypass -File setup.ps1
.\jarvis.bat
```

Um ícone aparece na bandeja (perto do relógio). Clique nele para falar sem a frase de ativação; botão direito abre o menu
(painel, tema azul fixo / dinâmico, sair).

## Testar só a voz
```powershell
.\.venv\Scripts\python.exe -m jarvis.testar_voz "Às suas ordens, senhor."
```

## Experimente dizer
- “Ei Jarvis” → ele responde “Pois não?” e espera o comando por 8 s
- “Bom dia Jarvis, que horas são?” → responde direto
- “Ei Jarvis, abre a calculadora” / “abre o bloco de notas” / “abre o YouTube”
- “Ei Jarvis, que dia é hoje?” / “pesquisa receita de bolo”

## Configurar (`config.json`)
| Chave | O que faz |
|---|---|
| `tema.modo` | `"fixo"` (azul, padrão) ou `"dinamico"` (cor muda com o horário) |
| `tema.cor_fixa` | Cor do modo fixo |
| `voz.frases_saudacao` | Palavras aceitas antes do nome (“ei”, “bom dia”…) |
| `voz.apelidos_do_nome` | Variações de como o modelo pode ouvir “Jarvis” |
| `voz.aceitar_so_o_nome` | `true` ativa só com “Jarvis” (mais falsos positivos) |
| `voz.microfone` | Índice do microfone (`null` = padrão do Windows). Liste com `python -m sounddevice` |
| `fala.ativada` | Liga/desliga a voz |
| `fala.motor` | `"piper"` (padrão, neural offline) ou `"windows"` (vozes do sistema) |
| `fala.piper_lentidao` | Velocidade do Piper: 1.0 normal, 1.15 mais pausado, 0.9 mais rápido |
| `fala.piper_modelo` | Arquivo da voz; outras vozes pt-BR em huggingface.co/rhasspy/piper-voices |
| `janela.esconder_apos_s` | Tempo até a pílula sumir sozinha |

## Cores por horário (modo dinâmico)
| Período | Cor | Por quê |
|---|---|---|
| 05–08 Amanhecer | Dourado `#FFC861` | Otimismo, despertar gradual |
| 08–12 Manhã | Azul `#38A0FF` | Foco, clareza, confiança — pico de atenção |
| 12–14 Meio-dia | Verde-água `#2FE0C0` | Equilíbrio, descanso visual |
| 14–18 Tarde | Azul-cobalto `#4C7DFF` | Sustenta a concentração na queda de energia |
| 18–22 Noite | Violeta `#9B7BFF` | Desaceleração, calma, criatividade |
| 22–05 Madrugada | Âmbar `#FF9F5A` | Menos luz azul, que atrapalha a melatonina |

Além da cor, a **intensidade** (brilho do núcleo e velocidade de rotação) cai à noite e sobe de manhã. A troca é suave (mistura de 30 min).

## Estrutura
```
jarvis/app.py     janela (PySide6 + QtWebEngine), bandeja, fluxo da conversa
jarvis/voice.py   microfone + Vosk + detector da frase de ativação
jarvis/tts.py     voz (Piper offline, com fallback para as vozes do Windows)
jarvis/brain.py   respostas (regras simples — trocar por um LLM local depois)
jarvis/ui/index.html  pílula, painel, esfera de partículas e temas (abre no navegador como prévia)
```

## Próximos passos sugeridos
- Ligar `brain.responder` a um LLM local (Ollama) para conversar de verdade.
- Trocar o modelo pequeno por `vosk-model-pt-fb-v0.1.1` se quiser mais precisão (é maior).
