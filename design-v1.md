# Modo Gamer - Design v1

> **Status:** v1 para review multi-agente (Skeptic / Constraint Guardian / User Advocate / Arbiter).
> **Versoes:** `design-v1.md` (este arquivo, historico) e `design-v2.md` (APPROVED).
> **Objetivo em uma frase:** um painel que, ao entrar no modo gamer, para serviços e programas desnecessarios e, ao sair, religa tudo sem reiniciar o PC.

## 0. Princípios (inegociáveis)

1. **Nada de travessão** em texto visivel ao Douglas (U+2014/U+2013 proibidos). Hífen simples ou ponto final.
2. **Tudo reversível sem reboot.** Parar e religar pelo mesmo painel. Nada de `taskkill /f` em massa sem snapshot prévio.
3. **Lista fechada, não heurística.** O app só toca no que está em `perfis.json` (versionado). Serviço fora da lista nunca é parado.
4. **Snapshot antes de agir.** Antes de entrar/sair, grava `estado.json` com o que foi tocado (nome, estado anterior, sucesso/falha, hora). A restauração lê esse snapshot, nunca um estado assumido.
5. **Elevação explícita.** Parar serviço e matar processo de sistema exigem admin. O app relança elevado (UAC) e aborta sem UAC concedido, com mensagem clara.

## 1. Ambiente de referencia (medicoes que motivaram o desenho)

Medido num PC de referencia com Windows 11 via `Win32_Service` / `Get-Process`:

- Centenas de servicos instalados, mais de uma centena rodando; centenas de processos vivos, poucos com janela (o resto e servico, helper e bandeja).
- Sincronizadores e browsers podem consumir centenas de MB cada (browsers como conjunto de processos).
- Antimalware em disco pode estar desligado numa instalacao enxuta, com apenas servicos de UI/reporting rodando - eles ficam fora da lista de parada por padrao (ver secao 5).

## 2. O que entra / o que fica (perfil gamer)

### 2.1 Manter vivo (keep-list, nunca tocado)
- Hydra Neo (executável `Hydra Neo.exe`)
- AutoHotkey (`AutoHotkey.exe`)
- MSI Afterburner (`MSIAfterburner.exe`) e RTSS (`RTSS.exe`)
- GHelper (`GHelper.exe`)
- Tailscale (serviço + `tailscale-ipn.exe`)
- O próprio painel Modo Gamer
- Todo serviço/programa não listado em parar/suspender

### 2.2 Parar serviços (stop + retorno ao estado anterior na saída)
Candidatos medidos rodando agora (a confirmar um a um na implementação, todos reversíveis):
`DiagTrack` (telemetria), `SysMain` (Superfetch), `WSearch` (indexação), `DoSvc` (otimização de entrega), `DusmSvc` (uso de dados), `InventorySvc`, `PcaSvc`, `lfsvc` (geolocalização), `ClickToRunSvc` (Office), `AnyDesk`, `Windhawk`, `WSLService` + `hns`/`vmcompute`/`vmms` (stack Hyper-V/WSL - só param se nenhum container/VM estiver ativo, checagem prévia), `W3SVC`+`FileSyncHelper` (IIS), `Spooler` (impressão - só com opt-in, ver §5), `UsoSvc` (orquestrador de update).

**Nunca parar:** RpcSs, DcomLaunch, PlugPlay, Power, LSM, EventLog, BFE, mpssvc, Dhcp, Dnscache, Wcmsvc, nsi, Schedule, ProfSvc, UserManager, Audiosrv/AudioEndpointBuilder, Winmgmt, SamSs, gpsvc, CryptSvc, CoreMessagingRegistrar, BrokerInfrastructure, Appinfo, FontCache, Themes, StateRepository, camsvc, CDPSvc, InstallService, VaultSvc, TrkWks, hidserv, ShellHWDetection. Segurança (`SecurityHealthService`, `wscsvc`, `MDCoreSvc`) fora por padrão (§5).

### 2.3 Encerrar programas de usuário (só com snapshot + confirmação)
`chrome.exe`, `firefox.exe`, `Discord.exe`, `OneDrive.exe`, `Docker Desktop.exe`, `EpicGamesLauncher.exe`, `RobloxPlayerBeta.exe`, `MuMuNxMain.exe`, `IDMan.exe` - **somente os que o usuário marcar** na tela. Encerrar gracioso primeiro (`CloseMainWindow` / WM_CLOSE via `taskkill` sem `/F`), aguardar 3 s, e só então `taskkill /F` se o processo persistir. Na saída, **reabrir exatamente os que estavam abertos** (exe + argumentos capturados via `Win32_Process.CommandLine`) - exceto os que dependem de sessão interativa sensível (ver §5: browsers voltam para a tela de sessão anterior quando possível).

### 2.4 Suspender em vez de matar (opcional, v2)
Processos pesados que não se quer perder (ex.: Chrome com abas) podem ser **suspendidos** (`NtSuspendProcess`) em vez de encerrados: congela CPU/RAM sem perder estado. Requer admin e é reversível com `NtResumeProcess`. Fica como fase 2 porque suspender o OneDrive a meio de um sync pode corromper estado de sincronização - regra: suspender só processos sem escrita em disco ativa no momento.

## 3. Fluxo da interface

Uma janela, tema escuro (padrão visual do Douglas: fundo #0a0a0a, cards #171717, acento roxo #8251ee - skill `frontend-ui-dark-ts`, scrollbar 1px).

```
[ Modo Gamer ]        status: NORMAL / GAMER ATIVO há 02:14:33
[ ENTRAR NO MODO GAMER ]   [ SAIR DO MODO GAMER ]
Preparando... parando 6 serviços, encerrando 4 programas
  ✓ DiagTrack parado        ✓ OneDrive encerrado
  ✗ WSearch - acesso negado (ver log)
Resumo: liberados ~X MB de RAM, Y processos parados
```

1. **Antes (NORMAL):** botão grande "Entrar no Modo Gamer". Lista prévia do que será parado/encerrado (checkboxes persistidos em `perfis.json`). Medição ao vivo: RAM livre, nº de processos.
2. **Entrar:** eleva (UAC) → snapshot `estado.json` → para serviços → encerra programas marcados → aplica plano de energia Alto desempenho (já ativo; se outro estiver ativo, troca e registra para restaurar) → status GAMER ATIVO com cronômetro.
3. **Durante:** painel continua aberto (minimizável para bandeja). Botão "Sair do Modo Gamer" sempre visível.
4. **Sair:** religa serviços que estavam rodando, reabre programas que estavam abertos, restaura plano de energia anterior, apaga snapshot (mantém log append-only `modo-gamer.log`).

## 4. Stack - proposta e comparação medida

Requisito real: parar serviço do Windows e matar processo de outro usuário/sessão **exige admin**; a UI precisa abrir rápido e ficar em bandeja sem pesar. Não é um app web: é ferramenta de sistema local.

| Critério | Python + Tkinter/PySide6 | Python stdlib apenas (tkinter incluso) | AutoHotkey v2 (script) | C# (.NET 10 WinForms/WPF) | Rust (Tauri/eval) |
|---|---|---|---|---|---|
| Parar serviço (SCM) | via `ctypes`/`sc.exe`/`powershell` | igual | `Run` com `*RunAs` | `ServiceController` nativo | crate `windows-service` |
| UI | PySide6 (Qt) pesada p/ abrir; tkinter simples e instantânea | tkinter = zero dependência | sem UI real (ListView crua) | WinForms instantânea; WPF rica | Tauri = WebView2 + frontend |
| Instalar neste PC | `python` 3.14.9 e `py` 3.11.9 já presentes | sim, tkinter incluso no instalador | AHK já instalado (v1 no perfil; v2 separado) | **SDK .NET 10.0.401 presente** (medido) | **rustc/cargo 1.98.1 presente** (medido) |
| Distribuir/rodar | `python modo_gamer.py` ou PyInstaller (~30-50 MB) | idem | `.ahk` direto, zero build | `dotnet build`/`publish` single-file ~10-15 MB | build longo, binário final leve |
| Curva para Douglas manter | baixa (Python é a stack dele) | baixa | média (dialeto próprio; perfil usa AHK v1) | média (ele já tem GHelper/C# em casa) | alta (nova linguagem, borrow checker) |
| Risco principal | elevação/UAC sempre | tkinter feio se mal feito | sem tray decente, sem snapshot estruturado | WinForms datado; WPF curva maior | tempo de aprendizado maior para um utilitário de uma máquina |

**Recomendação v1:** **Python 3.11/3.14 stdlib + Tkinter** para a v1 (zero dependência nova, `ctypes` para `OpenSCManager`/`ControlService` nativos - sem depender de PowerShell na hora de parar por causa de política de execução), com o motor de ações isolado atrás de funções puras testáveis (`svc_stop`, `svc_start`, `proc_close_graceful`, `snapshot_save/load`). Se a UI em Tkinter ficar pobre, a v2 troca só a camada de apresentação por PySide6 ou Tauri mantendo o mesmo `perfis.json`/`estado.json` - o contrato é o JSON, não a toolkit. Rust/Tauri é tecnicamente viável mas adiciona toolchain e a curva de uma linguagem nova para um utilitário de uma máquina só; fica registrado como alternativa descartada com esse custo aceito, não como "superior em abstrato".

> Nota de ambiente: neste PC o interpretador `python` do PATH é o venv do Hermes (3.14.9); o `py` launcher aponta 3.11.9. O app deve ser lançado com um atalho que usa `pyw` (sem console) ou PyInstaller frozen, nunca o venv do agente.

## 5. Riscos e decisões de segurança

| # | Risco | Mitigação no desenho |
|---|---|---|
| R1 | Parar serviço errado quebra rede/login/áudio na hora | keep-list dura (§2.1/§2.2 "nunca parar") + lista fechada versionada; snapshot com PID/estado |
| R2 | Matar processo sem salvar perde documento/aba | encerramento gracioso primeiro (WM_CLOSE), espera 3 s, `/F` só no resíduo; programas marcados um a um pelo usuário |
| R3 | Sem admin, parar serviço falha em silêncio | app relança elevado; cada ação registra sucesso/falha no log e na tela |
| R4 | Sair do modo sem religar tudo (snapshot perdido/crash) | `estado.json` gravado antes de qualquer parada; na abertura, se houver snapshot órfão, oferece "restaurar" antes de qualquer outra ação |
| R5 | Parar `UsoSvc`/update adia patch de segurança | `UsoSvc` para só durante a sessão gamer; registrado no log; nunca vira Disabled |
| R6 | `Spooler`, `DiagTrack` etc. com dependência cruzada | parar um a um com captura de erro; falha de um não aborta os demais; dependentes listados no log |
| R7 | Defender desligado (LTSC) - parar `SecurityHealthService` removeria o resto da proteção | fora da lista por padrão; só entra se Douglas editar `perfis.json` ciente |
| R8 | Reabrir browser pós-jogo restaura sessão errada (múltiplas janelas) | reabrir só o exe da janela principal com os argumentos capturados; sessão de abas é do próprio browser (restaure sessao do Chrome) |

## 6. Estrutura de arquivos (proposta)

```
modo-gamer/
  modo_gamer.py        # entrypoint: janela + bandeja + elevação
  motor.py             # svc_stop/start, proc_close, snapshot (testável sem UI)
  perfis.json          # listas versionadas: manter, pararServicos, fecharProgramas, suspender(v2)
  estado.json          # snapshot runtime (gerado, nao versionar)
  modo-gamer.log       # log append-only
  testar.py            # testes do motor com mocks (sem tocar no sistema)
  README.md
```

## 7. Fases

1. **Fase 0 - Sonda (antes de codar):** confirmar `rustc`/`dotnet --list-sdks` (não muda a recomendação, fecha o registro), e validar que `ctypes` abre o SCM elevado.
2. **Fase 1 - Motor + CLI:** `python modo_gamer.py entrar|sair|status` com snapshot e log. Sem UI ainda. Testa parar/religar 3 serviços inofensivos (ex.: `DiagTrack`, `SysMain`, `WSearch`) e reabrir OneDrive.
3. **Fase 2 - UI Tkinter:** janela escura, checkboxes dos perfis, cronômetro, bandeja.
4. **Fase 3 - Encerrar programas:** gracioso + snapshot de linha de comando + reabertura.
5. **Fase 4 (opcional):** suspensão de processos e atalho na área de trabalho / autoelevação via tarefa agendada.

## 8. Decision Log

| # | Decisão | Alternativas | Por quê |
|---|---|---|---|
| D1 | Lista fechada em `perfis.json`, zero heurística em runtime | heurística "para tudo que não for sistema" | reversibilidade e auditoria; heurística já quebrou PC alheio em utilitários públicos |
| D2 | Python stdlib + Tkinter na v1 | Rust/Tauri, C#, AHK, PySide6 | zero dependência nova; Python já instalado e é a stack do Douglas; troca de UI depois não toca o motor |
| D3 | Serviço só para durante a sessão, nunca Disabled | mexer no StartType | volta ao estado anterior sem reboot e sem deixar rastro permanente |
| D4 | Programas: gracioso primeiro, `/F` só no resíduo | `taskkill /F` direto | não perder documento/aba |
| D5 | Segurança (SecurityHealthService/wscsvc/MDCoreSvc) fora por padrão | parar tudo de terceiros | Defender em disco já está Disabled no LTSC; tirar o resto é expor a máquina durante o jogo online |
| D6 | Snapshot antes de agir; restauração lê snapshot | "religar tudo que está na lista" | estado real anterior manda, não o assumido; protege contra crash no meio |

## 9. Critérios de aceite (teste real, não promessa)

1. Entrar → os serviços da lista estão `Stopped`; sair → voltam ao estado anterior. Conferência via `sc query` antes/depois, colada no relatório.
2. OneDrive marcado → fecha gracioso e reabre ao sair; aba do Chrome aberta não some sem o app pedir confirmação do `/F`.
3. Sem UAC concedido o app não finge que parou: mostra erro por item.
4. Crash simulado (matar o painel com o modo ativo) → reabrir oferece restaurar e restaura.
5. `estado.json` ausente → sair é no-op seguro com aviso, nunca tentativa de "religar tudo".

## 10. Perguntas em aberto para o Douglas (não bloqueiam o review)

- Q1: além dos 6 da keep-list, quer mais algum programa vivo no jogo (ex.: Discord para voz com amigos)?
- Q2: fechar Chrome de verdade ou suspender? (suspender não libera a RAM, só a CPU)
- Q3: atalho na área de trabalho "Modo Gamer" e ícone na bandeja, ou só o painel aberto?
- Q4: plano de energia - manter Alto desempenho fixo ou restaurar o anterior ao sair?
