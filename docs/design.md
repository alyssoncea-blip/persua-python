# Persua-like (Python) — Documento de Design

> Clone educacional (portfólio) de um assistente de IA em tempo real para
> entrevistas/reuniões, inspirado no Persua. Roda como app desktop no Windows.

## 1. Visão geral

O app escuta o áudio (microfone / áudio do sistema), transcreve em tempo real
com uma IA **local**, envia o texto para um modelo de linguagem e exibe uma
sugestão de resposta numa **janela flutuante (overlay)** que fica **invisível
no compartilhamento de tela**.

Diferenciais frente a um app de videochamada comum:

- **Não é um bot** — roda numa janela própria, nunca entra na call.
- **Invisível no screen share** — usa a API do Windows `SetWindowDisplayAffinity`.
- **Funciona offline** — transcrição local (`faster-whisper`) + LLM local (`Ollama`).

## 2. Stack

| Camada              | Tecnologia        | Observação                                   |
|---------------------|-------------------|----------------------------------------------|
| UI (overlay)        | PySide6 (Qt)      | Frameless, translúcido, always-on-top        |
| Áudio (mic/loopback)| `pyaudiowpatch`   | WASAPI no Windows (mic + saída do sistema)   |
| Transcrição         | `faster-whisper`  | 100% local, ótimo com português              |
| Respostas (LLM)     | `Ollama` **ou** API OpenAI-compatível | Camada `AIProvider` (3 provedores) |
| Hotkeys globais     | `pynput`          | Ctrl+D gravar, Ctrl+B esconder overlay       |
| Invisível no capture| `ctypes` (stdlib) | `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` |

## 3. Arquitetura

```
main.py                 Ponto de entrada + Controller (fios entre componentes)
config.py               Carrega/salva config.json + importa chaves do OpenCode
core/
  ai_provider.py        Interface AIProvider + fábrica get_provider()
  providers/
    api_provider.py     API OpenAI-compatível (requests)
    ollama_provider.py  Ollama nativo (localhost:11434)
    opencode_provider.py Usa a chave OpenRouter salva no auth.json do OpenCode
  transcriber.py        faster-whisper (local)
  audio_capture.py      Grava mic + loopback (sistema) via pyaudiowpatch (toggle + VAD)
  vad.py                Detecção de fala por energia (segmenta enunciados)
  screen_protection.py  Torna o overlay invisível no capture (ctypes)
  hotkeys.py            Hotkeys globais via pynput
  session.py            Histórico + prompt do assistente
  history.py            Histórico em disco (JSONL) — Fase 3
ui/
  overlay.py            Janela flutuante (arrastar p/ mover, alça p/ redimensionar, clique-palavra explica)
  tray.py               Ícone na bandeja + menu — Fase 3
  settings.py           Tela de configurações — Fase 3
  history_dialog.py     Tela de histórico — Fase 3
prompts/default.json    Assistentes (prompts de sistema)
persua.spec             Build PyInstaller (gera o .exe) — Fase 3
docs/design.md          Este documento
```

### Fluxo de dados

**Modo `manual` (Fase 1):**

```
Ctrl+D (pynput thread)
   └─> emite sinal Qt ──> Controller.on_toggle (main thread)
         ├─ start: AudioCapture.start() + status "Gravando..."
         └─ stop : AudioCapture.stop()
                   └─ thread worker:
                        Transcriber.transcribe()  -> transcript
                        Session.build_messages()  -> messages
                        AIProvider.ask()          -> resposta
                        emite sinal ──> Overlay.show_response()
```

**Modo `vad` (Fase 2, padrão):**

```
Ctrl+D ──> liga escuta contínua
  AudioCapture.start_listening(cb, vad)
    ├─ 1 thread por fonte (mic e/ou loopback) → reamostra a 16 kHz mono → _SourcePipe
    └─ thread consumidor: mixa as fontes → VAD.feed(bloco)
          └─ fala encerrada (silêncio) ──> cb(audio)
                └─ thread worker: transcreve → IA ──> Overlay.show_response()
```

Toda a lógica pesada (transcrever, chamar LLM) roda **fora da thread da UI**
para o overlay nunca travar. A comunicação entre threads usa **signals Qt**
(thread-safe).

### Captura de áudio, VAD e proteção de tela (Fase 2)

**Fontes.** `AudioCapture` abre 1 ou 2 streams de entrada conforme `audio.source`:

- `mic` — dispositivo de captura padrão;
- `system` — **loopback WASAPI**: o `pyaudiowpatch` espelha o alto-falante padrão
  (`get_loopback_device_info_generator()`), capturando a voz do entrevistador sem microfone;
- `both` — os dois, mixados.

**Pipeline por fonte → mix → VAD.** Cada fonte tem um thread de leitura que
reamostra para 16 kHz mono e empurra para um `_SourcePipe` (FIFO ring-buffer,
thread-safe). Um thread consumidor, a cada `BLOCK_MS` (50 ms), retira um bloco de
cada pipe, **soma** (mixa) e alimenta o VAD:

```
VoiceActivityDetector.feed(bloco) -> enunciado | None
```

O VAD é por **energia (RMS)** com limiar configurável e histerese de silêncio
(`min_silence_ms`): quando a fala cai por `min_silence_ms`, devolve o enunciado
completo (incluindo um pouco de silêncio inicial como contexto) → esse áudio vai
para transcrição. Vantagem do loopback: silêncio digital perto de zero, então o
limiar é muito estável.

**Proteção de tela.** No primeiro `show()` do overlay, `screen_protection.exclude_from_capture()`
chama `SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)` (0x11) via `ctypes`.
A janela continua visível no seu monitor, mas **desaparece** de Zoom/Teams/OBS/print.
Requer Windows 10 2004+. Falha de forma graciosa (janela segue visível) em versões antigas.

> O loopback do WASAPI só entrega frames enquanto existe alguma sessão de áudio
> ativa. Por isso o thread de leitura usa **polling** com `get_read_available()`
> (e não um `read()` bloqueante, que travaria com o sistema em silêncio).

### Camada de portfólio (Fase 3)

**Bandeja (`ui/tray.py`).** Um `QSystemTrayIcon` com ícone desenhado por código
(QPainter, sem asset) e menu: mostrar/ocultar overlay, ligar/desligar escuta,
Configurações, Histórico e Sair. O app usa `setQuitOnLastWindowClosed(False)` —
fechar o overlay só o esconde; o app vive na bandeja e sai pelo menu. O
`Controller` mantém o estado do menu sincronizado (overlay visível? escuta ativa?).

**Configurações (`ui/settings.py`).** Diálogo modal que espelha o `config.json`
(assiste, transcrição, áudio/VAD, overlay, provedor + opções específicas de
Ollama/API/OpenCode, mostradas/ocultas conforme o provedor). Ao salvar, grava no
disco e emite `saved(dict)` → `Controller.apply_config()` aplica ao vivo: troca
fonte/modo/assistente na hora e **re-inicializa** provedor/transcriber em thread
só se esses mudaram.

**Histórico (`core/history.py` + `ui/history_dialog.py`).** Cada troca (e cada
explicação) vira uma linha em `history.jsonl` (JSONL com timestamp). A tela de
histórico lista as entradas (mais recente primeiro) e pode limpar. Better-effort:
falha de escrita não derruba o app.

**Clique numa palavra → explica.** O corpo da resposta é um `QTextEdit` clicável
(`_BodyEdit`): ao clicar, extrai a palavra sob o cursor e emite `word_clicked`.
O `Controller.on_explain_word()` manda "explique a palavra X" para a IA (thread) e
mostra o resultado numa faixa `#explain` do overlay (sem perder a resposta
original). Também vai para o histórico.

**Caminhos congeláveis.** `config.py` separa `RESOURCE_ROOT` (recursos embutidos —
`prompts/`, vem do `sys._MEIPASS` no `.exe`) de `PROJECT_ROOT` (gravável —
`config.json`, `history.jsonl`, ao lado do executável). Assim o `.exe` do
PyInstaller acha os prompts e consegue salvar configurações.

**Mover e redimensionar o overlay.** Como a janela é `FramelessWindowHint`, o
sistema não dá moldura nem alças — o mouse é tratado à mão:

- **Mover**: `_TitleBar` (o cabeçalho) guarda o offset entre o clique e o canto
  da janela no `mousePressEvent` e re-posiciona a janela no `mouseMoveEvent`.
- **Redimensionar**: `_ResizeGrip` (alça no canto inferior direito, com cursor
  diagonal e três riscos desenhados) calcula o delta do mouse e chama
  `resize()`, respeitando um tamanho mínimo (300×160). O corpo (`QTextEdit` dentro
  de um `QScrollArea` com `widgetResizable`) se ajusta sozinho ao novo tamanho.

### Qualidade de transcrição e detecção de idioma

O `faster-whisper` em modo autodetect é instável em trechos curtos/ruidosos: no
primeiro teste, 1,5 s de ruído ambiente virou uma **alucinação em vietamita**
("Cái là đi đúng não?"). Três medidas no `core/transcriber.py` resolvem:

1. **VAD Silero** (`vad_filter=True`) — o VAD neural embutido do faster-whisper
   descarta não-fala **antes** de decodificar. É uma 2ª camada acima do nosso VAD
   de energia (que decide *quando* acionar): o Silero garante que o modelo só
   receba fala de verdade → detecção de idioma muito melhor e fim das alucinações
   em ruído.
2. **Trava de idioma** — se `language` for None (auto), o idioma detectado na
   primeira fala com confiança (≥ 0.8) e duração suficiente (≥ 1 s) é "travado"
   para as demais, evitando alternar idioma entre frases. O settings oferece
   Auto / Português / English / Español / código personalizado para **forçar**.
3. **Anti-alucinação** — `condition_on_previous_text=False` quebra o ciclo de
   repetição; `no_speech_threshold` e `compression_ratio_threshold` descartam
   trechos sem fala ou comprimidos demais (sinais de alucinação).

## 4. Camada de IA (AIProvider)

Interface única, três implementações — trocar de provedor é mudar `config.json`:

```python
class AIProvider(ABC):
    def ask(self, messages: list[dict], system: str | None) -> str: ...
```

| Provedor        | Como funciona                                             | Internet |
|-----------------|-----------------------------------------------------------|----------|
| `ollama`        | `POST localhost:11434/api/chat` (LLM local)               | Não      |
| `api`           | `POST {base_url}/chat/completions` (qualquer compatível)  | Sim      |
| `opencode`      | Lê `auth.json` do OpenCode → usa chave OpenRouter + modelo grátis | Sim (grátis) |

> **Modo OpenCode:** o OpenCode, por baixo, é apenas o **OpenRouter** com a
> chave que o usuário já tem salva. Em vez do endpoint experimental
> `/api/experimental/generate` (instável e lento), usamos a mesma
> provedora/chave/modelo **direto** pela API OpenAI-compatível do OpenRouter.
> Resultado: a mesma IA, mais rápida e confiável.

## 5. Erros tratados

- Chave/modelo ausente → mensagem clara no overlay, não trava.
- Ollama desligado → avisa "inicie o Ollama" (ollama serve).
- Sem internet (modo online) → tenta e mostra erro no overlay.
- Microfone indisponível → lista dispositivos e avisa.
- Transcrição vazia → avisa "não entendi nada".
- **Loopback indisponível** (Fase 2) → avisa "nenhum dispositivo de loopback encontrado".
- **Proteção de tela falha** (Windows < 2004) → overlay continua visível, sem quebrar.

## 6. Testes

- `_smoke.py` — imports, config, provedor OpenCode, chamada real de IA, mic, overlay (8 checks).
- `_test_phase2.py` — VAD, captura de loopback, troca de fonte, proteção de tela (6 checks).
- `_test_phase3.py` — histórico, configurações, clique-palavra-explica, `apply_config` (12 checks).
- `_launch_test.py` — integração de ponta a ponta com `main.py` (offscreen): grava → transcreve → IA → overlay + fiação do modo VAD.
- Manual (fase 2): invisibilidade no screen share, detecção de fala numa call real.
- Manual (fase 3): bandeja, configurações ao vivo, clique-palavra, `.exe` empacotado.

## 7. Roadmap (fases)

### Fase 1 — MVP ✔
Estrutura, config, áudio mic, transcrição local, LLM, overlay, hotkey Ctrl+D.

### Fase 2 — Modo entrevista ✔
Captura **loopback WASAPI** (voz do entrevistador), detecção de fala (VAD, envia ao
parar de falar), **invisível no screen share** (`SetWindowDisplayAffinity`),
toggle mic/sistema/ambos (Ctrl+M), overlay com indicador de fonte/modo.

### Fase 3 — Portfólio ✔
Bandeja com menu, tela de configurações (aplica ao vivo), histórico de sessão
(`history.jsonl`), clique-numa-palavra-explica, empacotado em `.exe` (PyInstaller,
`persua.spec`).

### Fase 3 — Portfólio
Assistentes customizados, histórico de sessões, clique-numa-palavra-explica,
ícone na bandeja + tela de configurações, empacotar `.exe` (PyInstaller),
README + vídeo/print demo.
