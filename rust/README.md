# Modo Gamer (Rust)

Versao Rust do Modo Gamer: Tauri 2 (WebView2) + motor em Rust puro.
Mesma semantica da versao Python (`../python`): snapshot atomico com
backup e txid no log, lista dura de nunca parar, ordem por dependencia,
identidade completa de processo, helper elevado efemero via UAC.

## Novidade desta versao: "Forcar fechamento"

No Personalizar ha um interruptor **Forcar fechamento**. Ligado, programas
e servicos que nao fecham de boas sao forcados **sem perguntar um por um** -
o padrao seguro (perguntar item a item) continua valendo com ele desligado.

## Como rodar

```bat
cargo run --release
```

Em desenvolvimento: `cargo run` (abre a janela; no debug o processo tem
console). O executavel de release nao abre console (subsystem WINDOWS).

## Estrutura

| Arquivo | Papel |
|---|---|
| `src/main.rs` | janela Tauri, commands (estado/descoberta/entrar/sair/salvar), helper elevado `--helper` |
| `src/motor.rs` | perfil schema 2, snapshot, parada/religamento, captura/fechamento/reabertura (logica pura + traits) |
| `src/scm.rs` | SCM real via crate `windows` |
| `src/provider.rs` | processos via sysinfo + EnumWindows, vida leve, forcar |
| `src/ui_texto.rs` | textos e decisoes puras da tela |
| `ui/index.html` | frontend unico (sem framework, tokens do hedesign dark) |
| `tauri.conf.json` | config da janela (frontendDist = ./ui) |
| `tests/motor_test.rs` | 26 testes do motor com fakes |

Runtime compartilhado com a versao Python: `%LOCALAPPDATA%\ModoGamer\`
(`perfis.json`, `estado.json`, `estado.bak.json`, `resultado.json`, log).
O `perfis.json` desta pasta e a seed; a copia de runtime manda.

## Testes

```bat
cargo test
```

Verificado: 26 testes do motor verdes e a janela conferida no PC do dono
(estado real, Personalizar e descoberta). O smoke real de entrar/sair com
UAC nesta versao Rust esta pendente do teste do dono; a versao Python ja
foi provada nesse caminho.
