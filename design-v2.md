# Modo Gamer - Design v2

> **Status:** **APPROVED** (Arbiter: 19/19 linhas R + D3 fechados, 0 abertas). Fase 1 implementada e verificada no PC real em 29/12/2026 (entrar/sair dos 4 servicos do Grupo A via helper elevado, conferidos com `sc query` nos dois sentidos). **Fase 2 (janela) adiantada a pedido do dono na mesma data:** Tkinter escura, um botao so, Personalizar dobravel, X minimiza, Ctrl+Alt+G, tela de restauracao pos-crash; verificada por captura de tela e por dirigir os widgets. **Fase 3 + rolagem do Personalizar na mesma noite:** area rolavel contida (canvas com altura fixa), lista "Parados agora:" na tela gamer, programas com identidade completa, fechamento gracioso e /F so com sim explicito, reabertura conferida por janela; provider real sondado no PC (18 janelas mapeadas). **Revisao pos-teste do dono (mesma noite):** programas por descoberta (todos os da sessao, marcacao por exe salva no perfil schema 2, OneDrive incluso), provider com cache e vida leve, confirmacao de forca roteada por fila para a thread da janela, rodinha sobre toda a area; sondado no PC real com 53 programas descobertos. **Interface refeita (segundo feedback do dono):** um unico Canvas (2 widgets), lista unica rolavel servicos+programas, visual nos tokens dark do hedesign (trilho de seis tons, botao principal em tinta, interruptores pill); causa raiz dos fantasmas achada e medida: `delete("todos")` nao apaga itens neste Tk, limpeza passou a ser por id. **Versao Rust (pedido do dono, 30/12/2026):** a versao Python migrou para `python/` e a nova em Tauri 2 + WebView2 vive em `rust/` com a mesma semantica e o mesmo runtime; novidade: opcao "Forcar fechamento" no Personalizar (forca sem perguntar um por um). Ver README.md de cada versao.
> **Versoes:** `design-v1.md` (historico) e este v2 (APPROVED).
> **v1 preservada** como `design-v1.md` (historico citado na revisao).
> **Objetivo em uma frase:** um painel que, ao entrar no modo gamer, para servicos e programas desnecessarios e, ao sair, religa tudo sem reiniciar o PC.

## Delta v1 para v2 (o que a revisao mudou)

- Snapshot atomico com guarda de reentrada, arquivo de runtime fora do OneDrive e restauracao confirmada item a item (fecha R1). Abertura apos crash abre tela dedicada de restauracao com regra pos-reboot explicita (fecha R17, sec. 3.7).
- Identidade de processo completa (PID + caminho + sessao + criacao) e captura de arvore inteira (fecha R2).
- Parada de servico com ordem por dependencia lida na hora (EnumServicesStatusEx/QueryServiceConfig2), espera de transicao com timeout de 10 s e registro dos dependentes (fecha R3). Servicos por usuario fora da lista na v1 (fecha R4, regras do lote em 3.3). Saida rele o estado vivo antes de religar (fecha R14, sec. 3.6).
- App de bandeja sem janela principal fora do fechamento automatico na v1 (fecha R5); fechamento gracioso com `/F` so com confirmacao em tela (sec. 2.3, D4). Itens com consequencia separados no Grupo B desmarcado por padrao (fecha R18, sec. 2.2).
- Suspensao de processos removida da v1 (fecha R6).
- Helper elevado efemero: a UI nunca fica elevada e nunca relanca programa com token de admin (fecha R7).
- Protecao registrada sem vender como antimalware ativo (fecha R8): `perfis.json` de runtime e `estado.json` em `%LOCALAPPDATA%\ModoGamer\` (fora do OneDrive), ambos validados por schema antes de qualquer uso; nunca-parar hardcoded no motor ignora o perfil.
- Status de falha parcial em linguagem simples, tela unica com um botao e configuracao dobravel (fecha R9, R10). Defaults explicitos nos Grupos A/B/C e na tabela de programas (fecha R19). X minimiza para bandeja, Ctrl+Alt+G traz a frente e aviso de UAC em linguagem simples antes do clique (fecha R11).
- Metrica de RAM via GlobalMemoryStatusEx (antes/depois), sem polling durante o jogo (fecha R12).
- Lista com data de revisao por item e teste individual de cada servico na Fase 1 (fecha R13).
- Plano de energia fora da v1: ja esta em Alto desempenho medido, GHelper nao e contrariado (fecha R15).
- Runtime decidido e medido: atalho para `pyw` do `py -3.11` com Tk 8.6 (fecha R16).

## 0. Principios (inegociaveis)

1. **Nada de travessao** em texto visivel ao Douglas (U+2014/U+2013 proibidos). Hifen simples ou ponto final.
2. **Tudo reversivel sem reboot.** Parar e religar pelo mesmo painel. Nada de `taskkill /f` em massa sem snapshot previo.
3. **Lista fechada, nao heuristica.** O app so toca no que esta em `perfis.json` (versionado no repo; copia de runtime em `%LOCALAPPDATA%\ModoGamer\`). Servico fora da lista nunca e parado.
4. **Snapshot atomico antes de agir.** Escrita em arquivo temporario + substituicao atomica, com copia de seguranca (`estado.bak.json`), versao de schema e um id de transacao. Cada item nasce como `planejado` e so vira `feito`/`falhou` apos a acao. A restauracao le esse snapshot, nunca um estado assumido, e o snapshot so e apagado depois que cada item e confirmado como restaurado (ou o usuario escolhe deixar como esta). O log append-only guarda a prova apos o apagamento.
5. **Elevacao efemera e separada.** A janela roda sem admin. Para parar servico, um helper do mesmo script e relancado elevado via UAC, executa o lote, grava o resultado e encerra. Nenhum programa do usuario e relancado pelo helper: a relancada parte sempre da UI sem elevacao (token normal, sem heranca de admin). Sem UAC concedido, nada e parado e a tela diz isso em linguagem simples.
6. **Guarda de reentrada.** Se o modo ja esta ativo, o botao Entrar some; se esta normal, o botao Sair some. Um segundo Entrar nunca sobrescreve o snapshot original. Se a abertura encontra snapshot orfao (crash ou queda de energia no meio), a primeira tela e a de restauracao, nao a de Entrar.

## 1. Ambiente de referencia (medicoes que motivaram o desenho)

Medido num PC de referencia com Windows 11 via `Win32_Service` / `Get-Process`:

- Centenas de servicos instalados, mais de uma centena rodando; centenas de processos vivos, poucos com janela (o resto e servico, helper e bandeja).
- Apps de bandeja/sem janela principal (ex.: sincronizadores) nao recebem `WM_CLOSE` - o fechamento gracioso por janela nao se aplica a eles.
- Antimalware em disco pode estar desligado numa instalacao enxuta, com apenas servicos de UI/reporting rodando - a lista de parada nao conta com protecao ativa por tras.
- Python com Tk disponivel sem instalar nada; Rust e .NET presentes neste ambiente de referencia, mas a escolha de stack nao depende disso (ver secao 4).

## 2. O que entra / o que fica (perfil gamer)

### 2.1 Manter vivo (keep-list, nunca tocado)
Hydra Neo, AutoHotkey, MSI Afterburner, RTSS, GHelper, Tailscale e o proprio painel Modo Gamer. Mais tudo que nao estiver nas listas abaixo.

### 2.2 Servicos: tres grupos visiveis na tela Personalizar

**Grupo A - seguros, marcados por padrao:** `DiagTrack` (telemetria), `SysMain` (Superfetch), `WSearch` (indexacao de arquivos), `DusmSvc` (medicao de uso de dados).

**Grupo B - com consequencia, desmarcados por padrao, cada um com aviso de uma frase:**
- `UsoSvc` - "adiar atualizacoes do Windows durante a sessao".
- `Spooler` - "impressora nao funciona com ele parado".
- `ClickToRunSvc` - "recurso do Office que pode ser retomado por gatilho".

**Grupo C - so com checagem previa, desmarcados por padrao:**
- Pilha WSL/Hyper-V (`WSLService`, `hns`, `vmcompute`, `vmms`): so entra no lote se nenhum container e nenhuma VM estiverem ativos no instante do Entrar. A checagem roda dentro do helper, segundos antes da parada, e o resultado vai para o log e para a tela.
- `AnyDesk`, `Windhawk`, `W3SVC` + `FileSyncHelper` (IIS): entram com o ime da consequencia ("acesso remoto parado", "personalizacoes do Windows paradas", "servidor web local parado").

**Nunca parar (hardcoded no motor, mesmo que o perfil tente):** RpcSs, DcomLaunch, PlugPlay, Power, LSM, EventLog, BFE, mpssvc, Dhcp, Dnscache, Wcmsvc, nsi, Schedule, ProfSvc, UserManager, Audiosrv, AudioEndpointBuilder, Winmgmt, SamSs, gpsvc, CryptSvc, CoreMessagingRegistrar, BrokerInfrastructure, Appinfo, FontCache, Themes, StateRepository, camsvc, CDPSvc, InstallService, VaultSvc, hidserv, ShellHWDetection e os tres de seguranca (`SecurityHealthService`, `wscsvc`, `MDCoreSvc`).

**Servicos por usuario** (`CDPSvc_<hash>`, `WpnUserService_<hash>` e similares): fora da lista na v1. O nome no perfil e o nome-base; em runtime o motor resolve a instancia viva por prefixo, nunca guarda sufixo fixo, e servico per-user co-hospedado em svchost nao e parado porque a parada por nome-base nao casa com a instancia (fecha R4).

Cada item do perfil carrega: nome, nome amigavel em portugues, frase de consequencia, grupo e `revisadoEm` (AAAA-MM). Item com revisao vencida ha mais de 6 meses aparece na tela Personalizar com aviso amarelo.

### 2.3 Programas: so os de janela, so com confirmacao

| Programa | Padrao | Regra |
|---|---|---|
| Chrome | desmarcado | fecha pela janela principal; arvore inteira capturada; `/F` nunca automatico |
| Firefox | desmarcado | idem |
| Discord | desmarcado | idem; single-instance conferido por janela visivel apos reabertura |
| Epic Launcher, Roblox, MuMuPlayer, IDMan | desmarcados | idem |
| OneDrive | **fora do fechamento automatico na v1** | sem janela principal (medido); Douglas fecha manual se quiser; na v2 entra como suspensao |

**Identidade antes de fechar (fecha R2):** o snapshot guarda PID, caminho completo do exe, id da sessao e hora de criacao (`Win32_Process.CreationDate`) de cada processo mais a arvore inteira de PIDs filhos. Antes de qualquer fechamento, o motor rele PID, caminho, sessao e CreationDate do processo vivo e compara os quatro campos contra o snapshot: qualquer divergencia bloqueia a acao e vira `falhou` no log, nunca um kill no escuro.

**Fechamento gracioso (fecha R2, R5 e D4):** app admitido tem janela principal visivel (identidade acima conferida). Envia WM_CLOSE, espera ate 5 s com checagem de vida a cada 250 ms. Se o processo persistir ou a janela tiver sumido apos o WM_CLOSE, o app pergunta em tela: "Fechar a forca? Pode perder trabalho nao salvo." O `/F` so roda com esse sim explicito, item a item. Nunca ha `/F` automatico apos timeout. App sem janela principal nem entra no lote (R5).

**Reabertura (fecha R2):** relanca somente o processo dono da janela principal (identificado por handle de janela visivel), com os argumentos capturados desse processo. Processos auxiliares (renderizadores do Chrome) nunca sao relancados. Apos relancar, confere janela visivel em ate 10 s; se nao aparecer, registra "reabriu em segundo plano" em vez de sucesso falso.

### 2.4 Suspensao de processos: fora da v1

`NtSuspendProcess` congela um processo, nao a arvore, e a regra "sem escrita ativa em disco" nao e observavel de forma confiavel. Suspender so o Chrome principal deixaria 50 filhos vivos; suspender todos congela locks e sockets. Fica como fase futura com a arvore inteira e escopo menor, fora desta v1. Fecha R6 por remocao, nao por promessa.

## 3. Fluxo da interface (uma tela, um botao)

Tema escuro padrao visual do Douglas (fundo #0a0a0a, cards #171717, acento roxo #8251ee), scrollbar de 1px.

```
┌──────────────────────────────────────────────┐
│  MODO GAMER                                  │
│  Status: NORMAL                              │
│  RAM livre: 15,0 GB                          │
│                                              │
│        [  ENTRAR NO MODO GAMER  ]            │
│  Ao entrar: para 4 servicos. Nenhum         │
│  programa sera fechado.                      │
│  O Windows pode pedir permissao (UAC).        │
│  Sem ela, nada e parado.                     │
│                                              │
│  ▸ Personalizar (servicos e programas)       │
└──────────────────────────────────────────────┘
```

1. **Tela inicial (NORMAL):** um unico botao grande. Texto curto do que vai acontecer (contagens reais do perfil). Aviso do UAC em linguagem simples antes do clique. Medicao de RAM livre via `GlobalMemoryStatusEx`, uma vez na abertura e ao reabrir a janela; nenhum polling com a janela minimizada.
2. **Personalizar (dobravel, nao e a tela principal):** tres grupos com frases de consequencia, desmarcados seguros por padrao ja marcados no Grupo A. Aviso amarelo em item vencido. Identificador tecnico (nome do servico) aparece pequeno ao lado do nome amigavel, nunca sozinho.
3. **Entrar:** UI pede UAC uma vez para o helper. Helper executa o lote com ordem por dependencia e espera de transicao por servico (fecha R3). Snapshot atomico gravado antes da primeira parada. Regras do lote de servicos (fecha R3 e D3):
   - **Fonte e momento da leitura:** o helper le, com `EnumServicesStatusEx` e `QueryServiceConfig2` (SERVICE_CONFIG_REQUIRED_PRIVILEGES_INFO), a lista de dependentes de cada servico do lote ja filtrado, segundos antes da primeira parada. Nenhuma dependencia vem do perfil nem de leitura antiga.
   - **Ordem:** servico dependido para primeiro, base depois; mesmo padrao invertido ao religar.
   - **Espera e timeout:** apos cada STOP, consulta de estado a cada 500 ms por ate 10 s. Se o servico nao sair de PENDING, o item vira `falhou` com o ultimo estado lido e o lote segue para os proximos; base nao e parada se o dependente nao parou.
   - **Cascata:** estado de cada dependente tocado (inclusive os que o SCM parar sozinho) entra no snapshot antes do STOP daquele ramo; o religamento so religa quem estava rodando quando o ramo comecou.
   - **StartType nunca muda:** nenhum servico dos Grupos A, B ou C tem o tipo de inicializacao alterado em momento algum; a unica acao e STOP/START de sessao (fecha D3).
4. **Durante (GAMER ATIVO):** o botao vira SAIR DO MODO GAMER. O X da janela minimiza para a bandeja, nunca encerra o modo nem o app. Menu da bandeja: "Abrir painel", "Sair do Modo Gamer". Atalho global Ctrl+Alt+G traz o painel a frente mesmo com jogo em tela cheia (fecha R11). Zero medicao em segundo plano com o painel minimizado (fecha R12).
5. **Falha parcial (fecha R9):** o status vira "GAMER ATIVO COM FALHAS (N)". Abaixo, lista em portugues simples: o que nao parou, se pode ignorar e jogar assim mesmo, botoes "Tentar de novo" e "Sair do modo". Erro tecnico (`access denied - 5`) so na linha expandivel "detalhe tecnico".
6. **Sair:** rele o estado vivo de cada item antes de religar. Servico ja rodando por gatilho proprio e registrado como "ja estava ativo" (fecha R14), sem fingir que o app religou. Programa que nao reaparecer com janela e registrado como "reabriu em segundo plano". Snapshot so e apagado com todos os itens confirmados restaurados ou com o usuario escolhendo "deixar como esta".
7. **Abertura apos crash (fecha R17):** primeira tela dedicada, linguagem simples: "O Modo Gamer parou no meio da ultima vez. Religar o que tinha sido parado?" Botoes: "Religar tudo" e "Deixar como esta". Apos reboot, servicos Automaticos ja voltaram sozinhos: a restauracao so religa o que continua parado e avisa que programas nao reabrem apos reboot.
8. **Plano de energia: fora da v1** (fecha R15). Ja esta em Alto desempenho medido e o GHelper, que fica vivo, comanda perfil de desempenho. Tocar nisso disputaria com a keep-list.

## 4. Stack: decisao medida

| Critério | Python stdlib + Tkinter (v1) | C# .NET 10 | Rust + Tauri/eval |
|---|---|---|---|
| Neste PC | **medido:** `py -3.11` com Tk 8.6, `pyw.exe` presente | **medido:** SDK 10.0.401 presente | **medido:** rustc/cargo 1.98.1 presente |
| Servico SCM | `ctypes` (OpenSCManager/ControlService) no helper | `ServiceController` nativo | crate `windows-service` |
| UI | Tkinter honesto, abre instantaneo | WinForms datado / WPF curva maior | WebView2 + frontend web |
| Runner | atalho `.lnk` para `pyw` (decidido, fecha R16); PyInstaller so se Douglas quiser icone unico depois | `dotnet publish` single-file | build longo, binario leve |
| Manutencao para Douglas | baixa (stack dele) | media (ele ja tem GHelper/C#) | alta (linguagem nova) |

**Decisao:** Python stdlib + Tkinter na v1, motor isolado e testavel, contrato em JSON (`perfis.json`/`estado.json`). Tauri e C# ficam viaveis sem instalar nada: o custo deles e curva de manutencao para um utilitario de uma maquina so, nao setup. Se a UI ficar pobre, troca-se so a apresentacao mantendo o motor e os JSONs.

**Runtime fora do OneDrive (fecha R8):** `perfis.json` versionado no repo e a seed. Na primeira execucao, copia para `%LOCALAPPDATA%\ModoGamer\perfis.json` (runtime manda). Edicoes na tela gravam a copia local; botao "Exportar perfil para o repo" grava de volta num sentido so. `estado.json`, copias e log moram em `%LOCALAPPDATA%\ModoGamer\`, nunca sob o OneDrive sincronizado. O snapshot e validado por schema antes de qualquer uso. O `perfis.json` de runtime em `%LOCALAPPDATA%\ModoGamer\` tambem e validado por schema antes de ser lido - este e o arquivo que o processo elevado consome: qualquer item invalido descarta o lote e volta para a seed do repo com aviso em tela. Linha de comando capturada e tratada como dado, nunca executada sem conferir que o exe existe no caminho esperado.

## 5. Riscos e decisoes de seguranca

| ID | Risco | Mitigacao no desenho |
|---|---|---|
| RS1 | Parar servico errado quebra rede/login/audio | keep-list dura + lista fechada + nunca-parar hardcoded no motor |
| RS2 | Matar processo perde documento/aba | gracioso primeiro, `/F` so com sim explicito item a item, identidade completa conferida antes |
| RS3 | Sem admin, parada falha em silencio | helper elevado; cada item com resultado na tela em linguagem simples |
| RS4 | Crash no meio deixa estado parcial | snapshot atomico com backup, tela de restauracao na abertura, snapshot so apagado apos confirmacao |
| RS5 | Parar `UsoSvc` adia patch | Grupo B desmarcado por padrao, aviso na tela, StartType nunca alterado |
| RS6 | Dependencia derrubada na cascata nao volta | ordem dependente-para-base, estado dos dependentes no snapshot, religamento so de quem estava rodando |
| RS7 | Antivirus em disco desligado (LTSC) | fora da lista continua, mas sem vender como protecao ativa; risco registrado na secao 8 |
| RS8 | Perfil/estado editado alimenta processo elevado | runtime fora do OneDrive, schema validado, nunca-parar hardcoded ignora perfil |
| RS9 | Servico volta por gatilho durante o jogo | estado relido na saida; "ja estava ativo" registrado, nunca brigar com gatilho em tempo real |
| RS10 | Reabertura de app single-instance invisivel | conferencia de janela visivel; "reabriu em segundo plano" em vez de sucesso falso |

## 6. Estrutura de arquivos

```
modo-gamer/
  modo_gamer.py        # entrypoint: janela + bandeja + atalho; modo --elevado para o helper
  motor.py             # servicos (ordem, espera), processos (identidade, arvore), snapshot atomico
  perfis.json          # seed versionado: manter, grupos A/B/C, programas, revisadoEm por item
  testar.py            # testes do motor com mocks + smoke real dos servicos do Grupo A
  README.md
%LOCALAPPDATA%\ModoGamer\
  perfis.json          # copia de runtime (manda em execucao)
  estado.json          # snapshot atomico da transacao corrente
  estado.bak.json      # copia de seguranca da ultima gravacao boa
  modo-gamer.log       # log append-only
```

## 7. Fases

1. **Fase 1 - Motor + CLI:** `python modo_gamer.py entrar|sair|status` com helper elevado, snapshot atomico e log. Testa **cada** servico do Grupo A um a um (parar, conferir via `sc query`, religar, conferir) - nao so tres escolhidos a mao (fecha R13/S10). OneDrive fora do fechamento nesta fase.
2. **Fase 2 - UI Tkinter:** tela unica, Personalizar dobravel, bandeja, X minimiza, Ctrl+Alt+G, tela de restauracao pos-crash.
3. **Fase 3 - Programas de janela:** identidade completa, gracioso com confirmacao do `/F`, reabertura conferida por janela.
4. **Fase 4 (opcional):** atalho na area de trabalho, icone via PyInstaller se Douglas pedir, suspensao de arvore inteira como estudo separado.

## 8. Decision Log

| # | Decisao | Alternativas | Por que |
|---|---|---|---|
| D1 | Lista fechada em `perfis.json`, zero heuristica | para tudo que nao for sistema | reversibilidade e auditoria |
| D2 | Python stdlib + Tkinter v1, runner `pyw` medido | C#, Rust/Tauri, AHK, PySide6 | zero setup (medido), stack do Douglas; troca de UI nao toca o motor |
| D3 | Servico so para na sessao, nunca Disabled | mudar StartType | volta ao estado anterior sem reboot |
| D4 | `/F` so com sim explicito em tela | `/F` automatico apos timeout | nao perder documento/aba sem o Douglas mandar |
| D5 | Perfil/estado em `%LOCALAPPDATA%`, repo e seed | JSON sob o OneDrive | sync em conflito e vetor de escalation quando processo elevado le o arquivo |
| D6 | Helper elevado efemero; UI nunca elevada | app inteiro elevado / tarefa agendada Highest | programa relancado com token normal; sem superficie admin por horas de jogo |
| D7 | OneDrive fora do fechamento automatico na v1 | fechar por WM_CLOSE / `/F` direto | medido: sem janela principal; fechar a forca no meio do sync gera conflito |
| D8 | Suspensao de processos fora da v1 | suspender processo principal | congela um, nao a arvore; regra de escrita nao observavel |
| D9 | Plano de energia intocado na v1 | trocar e restaurar na saida | ja e Alto desempenho; GHelper vivo comandaria por cima de qualquer modo |
| D10 | Snapshot atomico, backup, so apaga apos restauracao confirmada | gravacao direta e apagar na saida | crash no meio nao pode deixar prova truncada nem apagar a unica copia |

### Registro do aceite (origem C6/U8)

Explicado ao desenho: neste LTSC o antimalware em disco esta Disabled; manter `SecurityHealthService`/`wscsvc`/`MDCoreSvc` fora da lista de parada preserva apenas UI e reporting, nao protecao ativa. A v2 registra isso como fato, nao como mitigacao vendida. Decisao pendente do Douglas: aceitar o risco como esta (nao e o Modo Gamer que desliga a protecao; ela ja esta desligada no sistema) ou tratar a protecao do PC como projeto separado antes de usar o modo gamer em sessao online longa.

## 9. Criterios de aceite (teste real, por item)

1. Cada servico do Grupo A: `sc query` antes (Running), parar, `sc query` (Stopped), religar, `sc query` (Running). Os quatro itens, um a um, saida colada no relatorio.
2. Entrar duas vezes seguidas: a segunda e impossivel pela tela (botao some) e inofensiva via CLI (guarda de reentrada responde "ja ativo").
3. Crash simulado (matar o painel com o modo ativo): reabrir mostra a tela de restauracao; "Religar tudo" devolve os servicos ao estado anterior conferido via `sc query`.
4. Chrome marcado: fecha gracioso sem `/F` quando a janela responde; com a janela travada, o app pergunta antes do `/F` e nao age sem sim.
5. Sem UAC concedido: nenhum servico e alterado e a tela diz "nada foi parado, permissao negada".
6. RAM: numero exibido e RAM livre antes/depois via `GlobalMemoryStatusEx`, nunca soma de working sets.
7. `estado.json` ausente ou corrompido: Sair e no-op seguro com aviso. Snapshot corrompido: o app tenta ler `estado.bak.json`; ele so substitui o principal se o id de transacao bater com a transacao corrente (ultimo id gravado no log) - confirmado, a abertura mostra a tela de restauracao da sec. 3.7 sobre os dados do backup, com aviso de que o arquivo principal estava corrompido; divergindo o id ou falhando os dois, nenhuma restauracao e executada e a tela diz para religar manualmente pelo servicos.msc; nunca ha restauracao cega.

## 10. Objecoes e resolucao (consolidado por mecanismo)

Origens: S = Skeptic, C = Constraint Guardian, U = User Advocate. Severidade consolidada = a maior entre as origens.

| ID | Origens | Sev | Objecao (resumo) | Resolucao na v2 | Onde |
|---|---|---|---|---|---|
| R1 | S1, S2, C8 | alta | Snapshot nao atomico, reentrada sobrescreve, apagamento sem confirmacao | Escrita atomica tmp+replace com backup, id de transacao, item planejado/feito/falhou; guarda de reentrada (botao some + CLI recusa); so apaga apos restauracao confirmada item a item | sec. 0.4, 0.6, 3.6, 9.2, 9.3 |
| R2 | S3, S7 | alta | Identidade so pelo nome, PID reutilizado, arvore multi-processo, reabertura contraditoria | Identidade PID+caminho+sessao+criacao conferida antes de agir; arvore inteira no snapshot; relanca so o dono da janela principal e confere janela visivel | sec. 2.3, sec. 5 RS2/RS10, 9.4 |
| R3 | C1, S5 | alta | Parada SCM nao e binaria: dependentes, PENDING, cascata WSL/Hyper-V | Ordem por dependencia lida na hora, espera de transicao com timeout, estado dos dependentes no snapshot, checagem de container/VM dentro do helper segundos antes | sec. 2.2 Grupo C, 3.3 (regras do lote), sec. 5 RS6 |
| R4 | C2 | alta | Servicos per-user com sufixo de sessao nunca casam com nome fixo | Fora da lista na v1; nome-base no perfil resolvido para a instancia viva por prefixo se um dia entrar | sec. 2.2 |
| R5 | C3, S4 | alta | Gracioso nao funciona em app de bandeja; OneDrive a meio de sync | Medido handle 0; OneDrive e similares fora do fechamento automatico na v1; sem janela principal nao entra no lote | sec. 1, 2.3, D7 |
| R6 | C4 | alta | Suspender congela processo, nao arvore; regra de escrita nao observavel | Suspensao removida da v1; fase futura com arvore inteira | sec. 2.4, D8 |
| R7 | C5 | alta | Painel elevado por horas e filho elevado relancado com token admin | Helper elevado efemero so para o lote; UI e relancadas com token normal; tarefa Highest nao e padrao | sec. 0.5, D6 |
| R8 | C6 | alta | Manter SecurityHealthService nao e antimalware; JSON sob OneDrive alimenta processo elevado | Fato registrado sem vender mitigacao; runtime em LOCALAPPDATA, schema validado, nunca-parar hardcoded | sec. 1, 4, sec. 5 RS8, Registro do aceite |
| R9 | S9, U5, U6 | alta | Falha parcial vendida como binario; erro tecnico sem traducao | Status "GAMER ATIVO COM FALHAS (N)" com lista simples, tentar de novo/sair; detalhe tecnico expandivel | sec. 3.5 |
| R10 | U1, U2, U3, U10 | alta | 27 checkboxes tecnicos na primeira tela; dois botoes; defaults perigosos; metricas sem base | Tela unica com um botao (o outro some), resumo curto, Personalizar dobravel; programas desmarcados por padrao; RAM livre util no lugar de contagem de processos | sec. 3.1, 3.2, 9.6 |
| R11 | U4, U9 | alta | Bandeja some em tela cheia; X no meio do jogo indefinido; UAC sem aviso | X minimiza para bandeja (nunca encerra), menu da bandeja com Sair, Ctrl+Alt+G traz a frente; aviso de UAC em linguagem simples antes do clique | sec. 3.1, 3.4 |
| R12 | C10 | media | Polling WMI durante o jogo; "liberados X MB" medico falso | Medicao so com janela aberta, uma vez por abertura; liberado = RAM livre antes/depois via GlobalMemoryStatusEx | sec. 3.1, 3.4, 9.6 |
| R13 | C7, S10 | media | Lista apodrece; prova tirada de 3 servicos inofensivos | `revisadoEm` por item com aviso de vencimento na tela; Fase 1 testa cada servico do Grupo A um a um | sec. 2.2, 7, 9.1 |
| R14 | S6 | media | Servico volta por gatilho; saida mascara divergencia | Saida rele estado vivo; "ja estava ativo" registrado; nenhuma briga com gatilho em tempo real | sec. 3.6, sec. 5 RS9 |
| R15 | S8 | media | Plano de energia disputado pelo GHelper; regra indefinida | Plano fora da v1 (ja Alto desempenho medido; GHelper comanda) | sec. 3.8, D9 |
| R16 | C9 | media | Runtime `pyw` vs PyInstaller indefinido | Medido: `py -3.11` com Tk 8.6 e `pyw.exe` presentes; runner = atalho `pyw`; PyInstaller so sob pedido | sec. 1, 4, D2 |
| R17 | U7 | alta | Tela de restauracao pos-crash nao desenhada | Tela dedicada em linguagem simples na abertura; comportamento apos reboot tratado sem promessa impossivel | sec. 3.7, 9.3 |
| R18 | U8 | media | Itens com consequencia misturados aos comuns | Grupo B com aviso de uma frase, desmarcado por padrao; Spooler e UsoSvc so entram cientes | sec. 2.2 |
| R19 | U3 (defaults) | alta | Nao definido o que nasce marcado | Grupo A marcado; todo programa e todo item com consequencia desmarcado por padrao | sec. 2.2, 2.3, 3.2 |

> Nota de contagem: 30 objecoes brutas (S1-S10, C1-C10, U1-U10) consolidadas em 19 linhas R por mecanismo. U3 aparece em R10 (tela) e R19 (defaults) porque trata dos dois mecanismos.

## 11. Defaults adotados para as perguntas em aberto do dono

- **Q1 (mais algum programa vivo?):** keep-list de programas do usuario e exatamente os 6 citados (Hydra, AHK, Afterburner, RTSS, GHelper, Tailscale); o painel Modo Gamer tambem fica vivo, obvio, mas nao conta nesses 6. Discord fica desmarcado por padrao; se quer voz no jogo, marca uma vez na Personalizar e fica salvo.
- **Q2 (fechar ou suspender Chrome?):** fechar, gracioso, desmarcado por padrao. Suspender saiu da v1 (D8).
- **Q3 (atalho e bandeja?):** sim, bandeja com X minimizando e Ctrl+Alt+G. Atalho na area de trabalho na Fase 4.
- **Q4 (plano de energia?):** intocado na v1 (D9), porque ja esta em Alto desempenho medido.

Pendencia unica que so o Douglas fecha: o Registro do aceite da protecao (sec. 8) - aceitar como esta ou tratar antes. Nao bloqueia a Fase 1, que so testa servicos do Grupo A.
