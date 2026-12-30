# Modo Gamer

**Entra no modo gamer e sai sem reiniciar o PC: para serviços desnecessários, fecha programas marcados e religa tudo a partir de um snapshot.**

Painel de um botão só para o Windows. Ao entrar, o app para os serviços marcados do perfil e fecha os programas marcados (sem tocar na sua keep-list); ao sair, religa os serviços e reabre os programas exatamente como estavam. Tudo reversível, sem reboot.

## Resumo rápido

| | |
|---|---|
| Versão atual | **Rust + Tauri 2** (`rust\`), janela WebView2, exe release de 4,5 MB sem console |
| Versão anterior | Python 3.11 + Tkinter (`python\`), mantida funcionando no mesmo runtime |
| Runtime compartilhado | `%LOCALAPPDATA%\ModoGamer\` (`perfis.json`, `estado.json`, `estado.bak.json`, `resultado.json`, `modo-gamer.log`) |
| Testes | Rust 26/26 (`cargo test`), Python 40/40 (`py -3.11 -B testar.py`) |
| Git | **Sem repositório git** (pasta solta no OneDrive; histórico em `design-v1.md`/`design-v2.md`) |

## Visão geral técnica

O motor é o mesmo nas duas versões: um perfil versionado (`perfis.json` schema 2), um snapshot atômico com backup casado por `txid` no log, parada de serviços em ordem de dependência lida do SCM vivo, e fechamento de programas com identidade completa (PID + caminho + sessão + criação) conferida antes de agir. A janela nunca fica elevada: serviços são parados/religados por um helper efêmero aberto com UAC (`ShellExecuteW runas` / `--helper`), que encerra em seguida.

## Highlights técnicos

- **Snapshot que sobrevive a crash**: gravação atômica + `.bak` com o mesmo `txid`; se o principal corromper, a restauração só aceita a cópia cujo `txid` está entre os últimos dois do log append-only.
- **Lista dura de nunca parar**: rede, RPC, login, áudio e segurança ficam fora mesmo se o perfil pedir - perfil que viola a lista é rejeitado inteiro.
- **Ordem por dependência**: dependentes transitivos são lidos do SCM na hora (via `QueryServiceConfigW`, não do buffer de descrição) e parados antes da base; o estado anterior de cada um vai no snapshot.
- **Religar seletivo**: só volta quem estava rodando quando o ramo começou; serviço já ativo por gatilho próprio do Windows vira nota, não erro.
- **Programas por descoberta**: o Personalizar lista todos os exes da sessão com caminho (com janela ou de bandeja), você marca, salva e o app fecha/religa só os marcados. Keep-list do dono (Hydra Neo, AutoHotkey, MSI Afterburner, RTSS, GHelper, Tailscale) e processos de sistema nunca aparecem.
- **"Forçar fechamento" (só na versão Rust)**: interruptor no Personalizar; ligado, fecha à força quem não fecha de boas **sem perguntar um por um**. Desligado, vale o padrão seguro (perguntar item a item).
- **Leve de verdade**: a janela Tkinter pesava por redesenhos e PowerShell em loop; a versão Rust (Tauri/WebView2) roda com ~28 MB e rolagem nativa da página.

## Arquitetura

```
        Janela (nunca elevada)
   +-----------------------------+
   | estado | Personalizar      |   Rust: Tauri 2 + WebView2
   | busca  | Forcar fechamento  |   Python: Tkinter (Canvas)
   +--------------+--------------+
                  | commands / fila
   +--------------v--------------+
   | Motor: perfil + snapshot    |   schema 2, txid, backup
   | parar/religar | fechar/reabrir
   +------+---------------+------+
          |               |
    SCM (servicos)   Processos (programas)
   helper elevado    EnumWindows + sysinfo/WMI
   (UAC efemero)     WM_CLOSE -> /F so com sim
```

## Estrutura do projeto

```
modo-gamer/
|-- README.md               (este arquivo)
|-- design-v1.md            desenho inicial + alternativas
|-- design-v2.md            desenho aprovado (review multi-agente) + registro das versoes
|-- rust/                   versao atual (Rust + Tauri 2)
|   |-- Cargo.toml / Cargo.lock
|   |-- build.rs            tauri_build + subsystem WINDOWS so no release
|   |-- tauri.conf.json     janela 700x920, withGlobalTauri, frontendDist ./ui
|   |-- icons/icon.ico
|   |-- perfis.json         seed schema 2 (a copia de runtime manda)
|   |-- ui/index.html       frontend unico, sem framework (tokens hedesign dark)
|   |-- src/
|   |   |-- main.rs         janela, commands, helper elevado --helper
|   |   |-- motor.rs        perfil, snapshot, transacao, programas (logica pura + traits)
|   |   |-- scm.rs          SCM real via crate windows
|   |   |-- provider.rs     processos via sysinfo + EnumWindows, vida leve, forcar
|   |   |-- ui_texto.rs     textos e decisoes puras da tela
|   |   `-- lib.rs
|   |-- tests/motor_test.rs 26 testes com fakes
|   `-- target/release/modo-gamer.exe   4,5 MB
`-- python/                 versao anterior (Python 3.11 + Tkinter)
    |-- modo_gamer.py       CLI + helper --helper + abre a janela
    |-- janela.py           janela Tkinter
    |-- motor.py            SCM ctypes, snapshot, perfil, transacao
    |-- ui_texto.py         textos puros da janela
    |-- perfis.json         seed schema 2
    |-- testar.py           suite unittest (40 testes)
    `-- modo-gamer.bat      lancador sem console (pyw)
```

## Responsabilidades por módulo

| Módulo | Responsabilidade |
|---|---|
| `motor` (Rust) / `motor.py` | perfil schema 2, snapshot atômico com txid, parar/religar serviços, capturar/fechar/reabrir programas. Sem Win32 direto: SCM e processos entram por traits/fakes injetáveis. |
| `scm` / seção SCM do `motor.py` | `OpenSCManagerW`/`ControlService`/`StartServiceW`, dependentes via `EnumDependentServicesW`, bases via `QueryServiceConfigW`. Handles de 64 bits (sem isso o ponteiro trunca - mesma armadilha do ctypes). |
| `provider` | lista de processos (sysinfo com `with_cmd` **e** `with_exe`, ou WMI no Python), mapa hwnd por PID (`EnumWindows`), vida leve por `OpenProcess`, `TerminateProcess` para forçar. |
| `ui_texto` | textos e decisões puras: selo de estado, linhas de "parados agora", texto de falha sem jargão cru (técnico vai em linha menor). |
| `main.rs` / `modo_gamer.py` | commands da janela (`estado_inicial`, `descobrir_programas`, `entrar`, `sair`, `salvar_personalizacao`), elevação do helper e espera do `resultado.json`. |
| `ui/index.html` / `janela.py` | apresentação: cartão de estado, botão único, Personalizar rolável (serviços + programas descobertos, busca, interruptor "Forçar fechamento" na Rust). |
| `perfis.json` | seed versionado: serviços dos Grupos A/B/C com `padrao` e `revisadoEm`, programas por exe. A cópia de runtime (`%LOCALAPPDATA%\ModoGamer\perfis.json`) é a que manda. |

## Tecnologias

| Camada | Rust (`rust\`) | Python (`python\`) |
|---|---|---|
| Janela | Tauri 2 (WebView2) | Tkinter (Canvas único) |
| Motor | Rust puro + `windows` 0.101 + `sysinfo` 0.40 | Python 3.11 stdlib (ctypes SCM, WMI) |
| Helper elevado | `--helper` via `ShellExecuteW runas` | `--helper` via `ShellExecuteW runas` |
| Testes | `cargo test` (26, com fakes) | `unittest` (40, com fakes) |
| Build | `cargo build --release` (LTO, strip, subsystem WINDOWS) | nenhum (interpretado) |

## Como rodar localmente

### Versão Rust (atual)

```bat
cd modo-gamer\rust
target\release\modo-gamer.exe
```

Para reconstruir: `cargo build --release` (demora ~6 min com LTO; rode em segundo plano). Em desenvolvimento: `cargo run` (debug tem console).

### Versão Python

```bat
cd modo-gamer\python
modo-gamer.bat
```

CLI (mesmo motor): `py -3.11 modo_gamer.py entrar|sair|status`.

A janela tem um botão só: **Entrar no modo gamer** / **Sair do modo gamer**. O Windows pode pedir permissão (UAC) ao entrar/sair - sem ela, nada é parado. O X minimiza; o modo continua.

## Build

- **Rust**: `cargo build --release` gera `target\release\modo-gamer.exe` (4,5 MB, sem console via subsystem WINDOWS + `/ENTRY:mainCRTStartup`, só no release para não quebrar o `cargo test`).
- **Python**: não há build; roda direto com `py -3.11` / `pyw`.

## Fluxo principal

1. **Entrar**: snapshot do estado atual (serviços + programas marcados) -> helper elevado para os serviços -> fecha os programas (gracioso primeiro; forçado só com a política permitir).
2. **Jogar**: selo mostra "Ativo" (ou "Ativo com N falha(s)", com a causa em linguagem simples no cartão).
3. **Sair**: helper religa os serviços que estavam rodando -> relança os programas fechados e confere (janela visível ou processo vivo em bandeja) -> apaga o snapshot.
4. **Crash no meio**: na próxima abertura, a janela oferece "Religar tudo" a partir do snapshot (principal ou backup casado pelo txid).

## Segurança e reversibilidade

- Nada é parado sem snapshot gravado antes; entrar duas vezes não sobrescreve o snapshot (guarda de reentrada).
- Tipo de inicialização de serviço nunca é alterado - só start/stop em runtime.
- Identidade completa do processo conferida antes de fechar; divergiu, não fecha.
- `/F` (fechamento forçado) só com sim explícito, item a item - ou com o interruptor "Forçar fechamento" ligado (versão Rust).
- A janela nunca roda elevada; só o helper efêmero abre com UAC.

## Testes

```bat
:: Rust
cd rust && cargo test

:: Python
cd python && py -3.11 -B testar.py
py -3.11 -B testar.py --smoke-real   :: para/religa o Grupo A de verdade (UAC)
```

Verificado: Rust 26/26 e Python 40/40 verdes; janela Rust conferida em uso real (estado, Personalizar e descoberta de programas abertos). O smoke real de entrar/sair com UAC na versão Rust está pendente; a versão Python já foi provada nesse caminho (Grupo A conferido com `sc query` nos dois sentidos).

## Pendências conhecidas

| Pendência | Depende de |
|---|---|
| Smoke real de entrar/sair com UAC na versão Rust | Teste manual na janela |
| `powertoys.powerocr` pode falhar com "identidade divergente" conforme o processo | Investigar na próxima saída; não bloqueia o jogo |
| Atalho na área de trabalho | Pedido do usuário |

## Decisões técnicas

- **Python primeiro, Rust depois**: a Tkinter pesava mesmo com o provider leve (redesenho + Canvas). A mesma semântica migrou para Tauri 2 + WebView2, que o dono aprovou ("bem mais leve"). O Python ficou preservado em `python\` com o mesmo runtime.
- **Runtime compartilhado**: as duas versões leem/escrevem o mesmo `%LOCALAPPDATA%\ModoGamer\` - dá para sair de um snapshot criado pela outra.
- **Programas por descoberta, não por lista fixa**: a lista fechada inicial não localizava vários programas comuns. Hoje o Personalizar lista tudo o que está aberto e a seleção salva por exe no perfil.
- **Sem travessão no texto visível**: hífen com espaço ou ponto final, inclusive em mensagens e labels.

## Licença

Uso pessoal. Sem licença pública definida.
