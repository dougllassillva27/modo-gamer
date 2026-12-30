# Modo Gamer

Um painel de um botao so: ao entrar no modo gamer, para servicos desnecessarios
e (na Fase 3) fecha programas pesados; ao sair, religa tudo sem reiniciar o PC.

**Desenho aprovado:** ver `design-v2.md` (review multi-agente, 19/19 + D3 fechados).
**Estado:** Fase 1 (motor + CLI) implementada e verificada no PC real. Fase 2 (janela) e Fase 3 (programas por descoberta) implementadas na mesma noite.

## Como usar

Clique duas vezes em `modo-gamer.bat` (ou rode `pyw -3.11 modo_gamer.py`).
A janela tem um botao so: **ENTRAR NO MODO GAMER**. Ao sair do jogo, o mesmo
botao vira **SAIR DO MODO GAMER** e religa tudo. O X minimiza para a bandeja
(nunca encerra o modo); Ctrl+Alt+G traz a janela de volta.

CLI (mesmo motor):

```bat
py -3.11 modo_gamer.py entrar    :: para os servicos do perfil (pede UAC uma vez)
py -3.11 modo_gamer.py sair      :: religa e limpa o snapshot
py -3.11 modo_gamer.py status    :: modo atual e RAM livre
```

Padrao de fabrica (Grupo A, marcados): telemetria, Superfetch, indexacao de
arquivos e medicao de uso de dados. Grupo B (updates, impressora, Office) e
Grupo C (WSL/Hyper-V, AnyDesk, Windhawk, IIS) nascem desmarcados - edicao pela
tela chega na Fase 2; ate la, ajuste `padrao: true` em
`%LOCALAPPDATA%\ModoGamer\perfis.json`.

## O que ja esta pronto

- **Interface refeita leve (pós-feedback):** um único Canvas desenhado -
  2 widgets no total contra centenas antes. Nada de widget por linha:
  redesenho so acontece quando o estado muda, rodinha rola sobre toda a
  area, e a lista e uma so (servicos + programas descobertos, com busca).
  Visual nos tokens do hedesign (PycodeBR) no tema escuro: fundo #131316,
  superficie #1d1d22, tinta quente, trilho de seis tons no topo, um botao
  principal em tinta por tela, cor dizendo o estado, alvos de 44 px.
  Descoberto na refeitura: `delete("todos")` nao apaga itens neste Tk -
  a limpeza correta e apagar item a item por id (era a causa dos textos
  fantasma/duplicados da versao anterior).
- **Lista de parados ao iniciar:** a tela gamer mostra "Parados agora:" com
  nome amigavel e tecnico de cada servico parado e programa fechado.
- **Programas por descoberta (Fase 3 reescrita a pedido):** o Personalizar
  lista TODOS os programas da sua sessao em execucao (com janela ou de
  bandeja, OneDrive incluso), com busca. Voce marca, salva, e o app fecha e
  religa so os marcados. Com janela: WM_CLOSE com identidade completa
  conferida; sem janela: fecha a arvore com sua confirmacao explicita;
  `/F` sempre so com o seu sim em modal na thread da janela. Processo do
  sistema e a sua keep-list (Hydra, AHK, Afterburner, RTSS, GHelper,
  Tailscale) nunca aparecem nem fecham.
- **Provider leve:** leitura WMI com cache de 3 s e vida conferida por
  `OpenProcess` (sem PowerShell em loop) - foi isso que tirava o peso da
  janela. A confirmacao de forca roda na thread da janela por fila.
- **Rodinha sobre toda a area** do Personalizar (nao so a barrinha) e clique
  em qualquer parte da linha.

- **Janela Tkinter (Fase 2 adiantada a pedido):** tema escuro, um botao so,
  Personalizar dobravel com Grupos A/B/C e programas, aviso de UAC em linguagem
  simples, status "GAMER ATIVO COM FALHAS (N)", tela de restauracao quando ha
  snapshot orfao na abertura, X minimizando e Ctrl+Alt+G. Verificada por
  captura de tela (NORMAL, RAM real, botao unico) e por dirigir os widgets
  (Personalizar abre, marca itens e recalcula o resumo).
- **Lançador `modo-gamer.bat`:** abre a janela sem console (pyw); se nao
  achar o pyw, abre pelo python normal.

- **Snapshot atomico** com copia de seguranca e txid no log; crash no meio nao
  perde o estado (a abertura oferece religar, Fase 2).
- **Guarda de reentrada:** entrar duas vezes nao sobrescreve o snapshot.
- **Lista dura de nunca parar** no motor (rede, login, audio, seguranca ficam
  fora mesmo se o perfil pedir). Tipo de inicializacao nunca e alterado.
- **Helper elevado efemero:** a janela nunca fica admin; so o filho que para
  ou religa servicos abre com UAC e encerra em seguida.
- **Parada com ordem por dependencia** lida do SCM vivo na hora, timeout de
  10 s por transicao, estado dos dependentes no snapshot.
- Fallback de restauracao por `estado.bak.json` casado pelo txid do log.

## Proximas fases

- **Fase 4 (opcional):** atalho na area de trabalho; icone via PyInstaller se
  voce pedir; suspensao de arvore inteira como estudo separado.

## Arquivos

| Arquivo | Papel |
|---|---|
| `modo_gamer.py` | CLI + helper elevado (`--helper`) + abre a janela |
| `janela.py` | janela Tkinter (Fase 2) |
| `ui_texto.py` | textos e decisoes puras da janela (testavel sem Tk) |
| `modo-gamer.bat` | lancador sem console (pyw) |
| `motor.py` | SCM via ctypes, snapshot, perfil, transacao entrar/sair |
| `perfis.json` | seed versionado (a copia de runtime em `%LOCALAPPDATA%\ModoGamer\` manda) |
| `testar.py` | suite unittest (fakes + smoke real com `--smoke-real`) |
| `design-v1.md` / `design-v2.md` | historico e desenho aprovado |

Runtime (fora do Git): `%LOCALAPPDATA%\ModoGamer\` com `perfis.json`,
`estado.json`, `estado.bak.json`, `resultado.json` e `modo-gamer.log`.

## Testes

```bat
py -3.11 testar.py                 :: suite com fakes (sem admin)
py -3.11 testar.py --smoke-real    :: para/religa o Grupo A de verdade (UAC)
```

Verificado em 29/12/2026: entrar parou os 4 servicos do Grupo A e sair os
religou, conferido com `sc query` nos dois sentidos.
