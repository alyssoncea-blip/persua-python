# Persua-like · Python 🎙️

Assistente de IA em tempo real para **entrevistas e reuniões**, inspirado no
[Persua](https://perssua.com). Roda como app desktop no Windows: escuta o
áudio, transcreve com uma IA **local**, sugere uma resposta e mostra tudo numa
**janela flutuante invisível no compartilhamento de tela**.

> Projeto de estudo / portfólio. Não é um bot que entra na call — é uma
> janela sua, do seu lado.

## O que já funciona

### Fase 1 — MVP
- 🎤 **Grave com um atalho** — `Ctrl+D` começa a gravar, `Ctrl+D` de novo para e processa.
- 🧠 **Transcrição 100% local** com `faster-whisper` (nada sai do seu PC). Usa o
  **VAD Silero** para filtrar ruído. O idioma pode ser fixo, detectado uma vez
  ou detectado novamente a cada trecho.
- 💬 **Respostas por IA** com provedores intercambiáveis
  - `localai` — Qwen4, Inkling 2 Mini ou Gemma 4 do painel Modelos locais.
  - `opencode-go` — catálogo do OpenCode Go.
  - `opencode` — usa a chave OpenRouter que você já tem no OpenCode (modelo grátis);
  - `ollama` — LLM rodando local, **app inteiro offline**;
  - `api` — qualquer API compatível com a OpenAI (OpenRouter, Groq, DeepSeek…);
  - `custom` — **Custom server**: qualquer servidor OpenAI-compatível (LocalAI,
    vLLM, text-generation-webui…) por **Endereço + Modelo**, com **API key opcional**.
- 🪟 **Overlay flutuante** — sem moldura, translúcido, sempre no topo. **Arraste
  pelo cabeçalho para mover** e use a **alça do canto inferior direito para
  redimensionar** (maior/menor) com o mouse.

### Fase 2 — Modo entrevista
- 🔊 **Captura o SYSTEMA (loopback WASAPI)** — a voz do entrevistador que chega
  pelos seus alto-falantes/fones, sem precisar de bot.
- 🗣️ **Detecção de fala (VAD)** — em modo contínuo, envia assim que você (ou o
  entrevistador) para de falar. Sem apertar nada.
- 🫥 **Invisível no screen share** — o overlay **some** de qualquer compartilhamento
  de tela, gravação ou print (`SetWindowDisplayAffinity`, Windows 10 2004+).
- 🔁 **Fonte de áudio alternável** — microfone / sistema / ambos, no atalho.

### Fase 3 — Portfólio
- 🗂️ **Bandeja (system tray)** — ícone com menu: mostrar/ocultar overlay, ligar
  escuta, Configurações, Histórico e **Sair** de verdade (o app vive na bandeja).
- ⚙️ **Tela de configurações** — provedor, modelo de transcrição, fonte, modo,
  VAD, assistente e opções de API/Ollama, salvando em `config.json` e aplicando ao vivo.
- 📜 **Histórico de sessão** — cada pergunta/sugestão e explicação gravada em
  `history.jsonl`, com tela para consultar e limpar.
- 💬 **Clique numa palavra → explica** — clique em qualquer palavra da sugestão e
  a IA explica o conceito ali no overlay.
- 📦 **Empacotado em `.exe`** — roda em outra máquina Windows sem Python (PyInstaller).
- 🧩 **Assistentes** — troque o modo em `prompts/default.json` (entrevista, técnica, vendas).

## Como rodar

```bash
cd D:\Projetos\persua-python

# 1. criar ambiente virtual COM O PYTHON STANDALONE (não o Anaconda!)
py -3.12 -m venv .venv
.venv\Scripts\activate

# 2. instalar dependências
pip install -r requirements.txt

# 3. rodar
python main.py
```

Ou simplesmente dê um **duplo clique em `run.bat`** (usa o `.venv` do projeto).

> ⚠️ **Importante — não use o Python do Anaconda.** As DLLs do Anaconda
> conflitam com o Qt e dão erro `DLL load failed ... procedure could not be
> found` ao importar o PySide6. Use o Python standalone (python.org) via o
> launcher `py -3.12`. É exatamente o que este projeto faz.

> O modo LocalAI usa apenas modelos de transcrição já instalados. Em uma
> máquina nova, baixe o modelo uma vez antes de ficar offline com
> `python -c "from faster_whisper import download_model; download_model('base')"`.

### Atalhos

| Tecla     | Ação                                              |
|-----------|---------------------------------------------------|
| `Ctrl+D`  | Ligar/desligar a escuta (contínua) — ou gravar/parar no modo manual |
| `Ctrl+M`  | Alternar a fonte: microfone → sistema → ambos     |
| `Ctrl+B`  | Esconder / mostrar o overlay                      |
| `Ctrl+C`  | Sair (no terminal)                                |

> No modo `vad` (padrão), o `Ctrl+D` liga/desliga a **escuta contínua**: o app
> detecta cada fala e responde sozinho. No modo `manual`, ele volta ao
> gravar/parar da Fase 1.

## Configuração (config.json)

A primeira execução usa os padrões. Edite `config.json` (gerado ao lado de
`main.py`) para mudar o provedor, o modelo, o assistente, etc.

### Modo entrevista (Fase 2)

```json
"audio": {
  "source": "system",   // "mic" | "system" (loopback) | "both"
  "mode": "vad"         // "vad" (contínuo) | "manual" (Ctrl+D grava um trecho)
},
"vad": {
  "threshold": 0.02,     // RMS mínimo de fala (suba se travar em ruído)
  "min_silence_ms": 700, // silêncio que encerra uma fala
  "min_speech_ms": 250   // fala mínima para valer
},
"overlay": {
  "exclude_capture": true // deixa o overlay invisível no screen share
}
```

Para ouvir o entrevistador, deixe `"source": "system"` e `"mode": "vad"` — o app
captura o áudio que sai pelos seus fones e responde a cada pergunta. Se o VAD
"travar" em ruído de fundo, suba `vad.threshold` (ex.: `0.05`).

### LocalAI offline com o painel Modelos locais

1. Abra a engrenagem do Persua e selecione **Configurações → Provedor de IA → LocalAI (offline)**.
2. Para acompanhar a IA do painel, escolha **Automático**. Use **Abrir painel**
   para ativar um modelo e **Verificar modelo** para conferir o estado.
   O Persua confere o modelo a cada pergunta.
3. Para fixar uma IA, escolha **Qwen4**, **Inkling 2 Mini** ou **Gemma 4**.
   **Carregar modelo** pede a troca ao painel imediatamente. Se você apenas
   salvar, o Persua pede a troca na primeira pergunta. A troca libera o modelo
   anterior da GPU e descarta seu contexto em memória.
4. Em **Transcrição**, selecione **base**, **cpu**, **int8** e **Auto por trecho**
   para alternar entre português e inglês. Mantenha o filtro de fala ativado.
5. Em **Assistente → Idioma da resposta**, escolha **Português (Brasil)**,
   **English** ou **Mesmo idioma da fala**. Essa opção também controla as
   explicações de palavras. Salve e use **Ctrl+D** para iniciar a escuta.

O estilo **Entrevista** gera respostas curtas em primeira pessoa e pode inventar
experiências e resultados para completar informações ausentes. Confira os dados
antes de usar uma sugestão. O histórico recente é mantido ao mudar só o idioma
da resposta.

O painel instalado em `E:\LocalAI\multimodel\Painel.exe` usa Basalt em
`127.0.0.1`, nas portas 8080, 8091 e 8092. O áudio é transcrito na CPU
com a configuração acima. O Persua envia ao servidor local apenas texto,
incluindo o histórico recente e o perfil e a vaga, se preenchidos. O modo
LocalAI dispensa chaves e não recorre a provedores externos se falhar.

O texto aparece durante a geração. Passe o mouse sobre o status da resposta
para conferir a transcrição. Para ouvir apenas o interlocutor, escolha a
fonte **Sistema**. **Ambos** mistura as duas vozes sem identificar quem falou.
Pausas longas podem dividir uma pergunta. Aumente **Silêncio que encerra**
ou use o modo manual para escolher onde a fala termina.

O executável lê `config.json` ao lado de `Persua.exe`. O script lê o arquivo
ao lado de `main.py`. O exemplo abaixo mostra as opções do modo offline.

```json
{
  "provider": "localai",
  "response_language": "pt",
  "localai": {"model": "auto"},
  "transcriber": {"model_size": "base", "device": "cpu", "compute_type": "int8", "language": "multi", "vad_filter": true}
}
```

### Usar a IA do OpenCode (padrão sem config.json)

Basta `provider: "opencode"`. O app lê sua chave **OpenRouter** do
`auth.json` do OpenCode e usa o modelo grátis — mesma IA que o OpenCode usa,
mas chamada direto (rápida e sem precisar do OpenCode aberto).

### Usar 100% offline (Ollama)

1. Instale em <https://ollama.com> e rode `ollama serve`.
2. Baixe um modelo, ex.: `ollama pull llama3.2`.
3. Em `config.json`: `"provider": "ollama"`.

### Usar outra API

Em `config.json`:

```json
"provider": "api",
"api": {
  "base_url": "https://openrouter.ai/api/v1",
  "api_key": "sk-...",
  "model": "meta-llama/llama-3.1-8b-instruct"
}
```

## Arquitetura

```
main.py              Controller + wiring (signals Qt entre threads)
config.py            config.json + importação das chaves do OpenCode
core/
  ai_provider.py     Interface AIProvider + fábrica
  providers/         localai · api · custom · ollama · opencode · opencode-go
  transcriber.py     faster-whisper (local)
  audio_capture.py   mic + loopback (sistema) via WASAPI (pyaudiowpatch)
  vad.py             detecção de fala (VAD por energia)
  screen_protection.py  invisível no screen share (SetWindowDisplayAffinity)
  hotkeys.py         atalhos globais (pynput)
  session.py         histórico + prompt do assistente
  history.py         histórico em disco (JSONL) — Fase 3
ui/
  overlay.py         janela flutuante (clique numa palavra → explica)
  tray.py            ícone na bandeja com menu — Fase 3
  settings.py        tela de configurações — Fase 3
  history_dialog.py  tela de histórico — Fase 3
prompts/             assistentes (prompts)
persua.spec          build do PyInstaller (gera o .exe) — Fase 3
docs/design.md       documento de design completo
```

**Fluxo (modo `vad`):** áudio do sistema/mic → VAD detecta o fim da fala →
`faster-whisper` transcreve → `AIProvider` gera a sugestão → overlay mostra (invisível
no screen share). No modo `manual`, o `Ctrl+D` delimita o trecho. Tudo pesado roda
fora da UI (threads + signals Qt).

## Roadmap

- [x] **Fase 1 — MVP**: mic → transcrição local → IA → overlay → hotkeys.
- [x] **Fase 2 — Modo entrevista:** loopback WASAPI (voz do entrevistador), detecção
      de fala (VAD), invisível no screen share (`SetWindowDisplayAffinity`), troca de fonte.
- [x] **Fase 3 — Portfólio:** bandeja, tela de configurações, histórico, clique-palavra-explica,
      empacotar `.exe` (PyInstaller).

## Gerar o `.exe` (empacotar)

```bash
# usa o .venv do projeto; gera dist\Persua\Persua.exe (sem terminal)
build.bat
# ou manualmente:
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m PyInstaller --noconfirm persua.spec
```

O resultado fica em `dist\Persua\` (~320 MB, inclui a pilha nativa do
faster-whisper). Roda em qualquer Windows 10+ **sem Python instalado**. O modelo
de transcrição fica no cache do usuário. No modo LocalAI, ele precisa estar
disponível antes de iniciar a escuta.

## Validação (testes)

- `python _test_localai.py` — simula os três servidores, troca de modelo, resposta
  progressiva, falas sobrepostas e detecção por trecho, sem usar a GPU.
- `python _smoke.py` — imports, config, provedor configurado, uma chamada
  real de IA, o microfone e o overlay (8 verificações).
- `python _test_phase2.py` — Fase 2: VAD detecta fala, captura do sistema (loopback),
  troca de fonte e proteção de tela (6 verificações).
- `python _test_phase3.py` — Fase 3: histórico, configurações, clique-palavra-explica,
  overlay (mover/redimensionar) e `apply_config` (14 verificações).
- `python _test_whisper_lang.py` — VAD Silero / anti-alucinação / trava de idioma (4 verificações).
- `python _launch_test.py` — integração: grava, transcreve e gera resposta com
  o `main.py` real (offscreen, sem abrir janela) + a fiação do modo VAD.

## Requisitos

- Windows 10+ (o overlay invisível no screen share usa API do Windows).
- Python 3.11+ **standalone** (python.org) — evite o Anaconda (ver aviso acima).
- Microfone.
