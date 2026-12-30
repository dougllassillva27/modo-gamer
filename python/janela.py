# -*- coding: utf-8 -*-
"""Janela do Modo Gamer (Tkinter) - refeita leve.

Desenho: UM Canvas so. Nada de centenas de widgets: topos, botoes,
cartao, lista rolavel e rodape sao itens desenhados e redesenhados
somente quando o estado muda. Rodinha do mouse rola enquanto o cursor
estiver sobre a lista (o proprio Canvas recebe o evento).

Visual: tokens do hedesign (PycodeBR) no tema escuro - fundo #131316,
superficie #1d1d22, tinta quente, um botao principal por tela, cor diz
o estado (verde feito/normal, laranja espera voce, vermelho problema),
linha de 1px para moldura e tom forte para alvos de toque.

Fluxo (design sec. 3): um botao so na tela principal; Personalizar
abre a lista (servicos por grupo + programas descobertos, com busca);
X minimiza para a bandeja (nunca encerra); Ctrl+Alt+G traz a frente;
snapshot orfao na abertura vira tela de restauracao. A janela nunca
roda elevada: parar/religar passa pelo helper via UAC, e a
confirmacao de forca continua roteada por fila para esta thread.
"""
from __future__ import annotations

import datetime
import queue
import threading
import tkinter as tk
from pathlib import Path

import motor
import ui_texto as U

# BooleanVar.__del__ fora da mainloop solta RuntimeError no stderr quando
# alguem destroi variaveis Tk em teste. Ruido sem efeito: suprimido aqui.
_orig_del_var = tk.Variable.__del__


def _del_var_silencioso(self):
    try:
        _orig_del_var(self)
    except RuntimeError:
        pass


tk.Variable.__del__ = _del_var_silencioso

# --- tokens hedesign, tema escuro (transcritos de tokens/tokens.css) ---
BG = "#131316"          # --he-bg
BG_ALAGADO = "#0d0d10"  # --he-bg-sunken
SUPERFICIE = "#1d1d22"  # --he-surface
MACIA = "#18181c"       # --he-soft
ELEVADO = "#26262d"     # --he-raise
TINTA = "#f2f0eb"       # --he-ink
TINTA2 = "#d9d6cf"      # --he-ink-2
MUTADA = "#aaa69e"      # --he-muted
LEGENDA = "#96928a"     # --he-faint
LINHA = "#2b2b31"       # --he-line sobre BG (aprox. 10% branco)
LINHA_FORTE = "#4a4a52"  # alvo de toque >= 3:1 sobre BG (regra do sistema)
HOVER = "#24242a"       # --he-hover-strong sobre a superficie
PRINCIPAL = "#f2f0eb"   # botao principal em tinta, no escuro e claro
PRINCIPAL_TEXTO = "#131316"
VERDE = "#3fc463"       # --he-green (viva)
VERDE_TX = "#7bdc94"    # --he-green-fg
VERDE_BG = "#243e2f"    # --he-green-bg
LARANJA = "#ff8a3d"     # --he-orange (viva: "espera voce")
LARANJA_TX = "#ffb07a"  # --he-orange-fg
LARANJA_BG = "#4a3327"  # --he-orange-bg
VERMELHO = "#ff8a80"    # --he-danger
VERMELHO_BG = "#3d2222"
AZUL = "#5aa9ee"        # --he-blue
AZUL_TX = "#8cc4f6"
VIOLETA = "#a67be6"     # --he-violet
TRILHO = ["#5aa9ee", "#a67be6", "#ec63b8", "#ff8a3d", "#35c2bb", "#3fc463"]

FONTE_TITULO = ("Segoe UI", 22, "bold")
FONTE_STATUS = ("Segoe UI", 12, "bold")
FONTE_CORPO = ("Segoe UI", 11)
FONTE_PEQUENA = ("Segoe UI", 10)
FONTE_MINUSCULA = ("Segoe UI", 9)
FONTE_BOTAO = ("Segoe UI", 12, "bold")

PAD = 20            # respiro (--he-s-5 = 24, lateral 20 cabe no canvas)
ALT_LINHA = 44      # alvo de toque >= 40 px (regra do sistema)
ALT_LINHA_GRUPO = 30
RAIO = 10


def _fonte(tamanho: int, negrito: bool = False):
    return ("Segoe UI", tamanho, "bold" if negrito else "normal")


class JanelaGamer(tk.Tk):
    def __init__(self, raiz: Path, runtime: Path, runner_elevado, perfil: dict,
                 aviso_perfil: str = ""):
        super().__init__()
        self.title("Modo Gamer")
        self.configure(bg=BG)
        self.geometry("560x620")
        self.minsize(480, 520)
        self.raiz = raiz
        self.runtime = runtime
        self.runner = runner_elevado
        self.perfil = perfil
        self.aviso_perfil = aviso_perfil

        self._fila_fundo: queue.Queue = queue.Queue()
        self._depois_fim = None
        self._ocupado = False
        self._modo_tela = "normal"      # normal | gamer | restauracao
        self._pers_aberto = False
        self._descobrindo = False
        self._rolagem = 0.0             # 0.0 .. 1.0 fracao do topo
        self._status_cache = {"modo": "normal", "falhas": 0, "itens": 0}
        self._falhas: list[dict] = []
        self._parados: list[str] = []
        self._orfao = None
        self._ram_texto = ""
        self._criado_em = ""

        # selecao editavel (dicts puros, nada de widget por linha)
        self._svc_marcado: dict[str, bool] = {}
        self._prog_marcado: dict[str, bool] = {}
        self._prog_fora: set[str] = set()   # marcados fora do filtro da busca
        self._prog_universo: list[dict] = []  # descoberta completa
        self._prog_filtro = ""
        self._busca_var = tk.StringVar()
        self._busca_var.trace_add("write", self._ao_digitar_busca)

        self._canvas = tk.Canvas(self, bg=BG, highlightthickness=0)
        self._canvas.pack(fill="both", expand=True)
        # Entry de busca real, invisivel sobre o campo desenhado: recebe o
        # foco e as teclas; o texto e redesenhado no canvas a cada tecla.
        self._entry_busca = tk.Entry(self, textvariable=self._busca_var,
                                     bg=SUPERFICIE, fg=TINTA,
                                     insertbackground=TINTA, bd=0,
                                     highlightthickness=0, font=FONTE_CORPO)
        self._canvas.bind("<MouseWheel>", self._ao_roda)
        self._canvas.bind("<Button-1>", self._ao_clique)
        self._canvas.bind("<Configure>", self._ao_redimensionar)
        self._canvas.bind("<Enter>", lambda _e: self.focus_set())

        self._ligar_atalho()
        self.protocol("WM_DELETE_WINDOW", self.minimizar_para_bandeja)
        self.after(100, self._vigiar_fila)
        self._inicializar()

    # ----------------------------------------------------------- estado
    def _inicializar(self):
        self._montar_marcacoes_do_perfil()
        try:
            self._ram_texto = f"RAM livre: {motor.ram_livre_gb():.1f} GB"
        except Exception:
            self._ram_texto = "RAM livre: indisponivel"
        orfao = U.snapshot_orfao(self.runtime)
        if orfao is not None:
            self._orfao = orfao
            self._modo_tela = "restauracao"
            self._status_cache = {"modo": "gamer", "falhas": 0,
                                  "itens": len(orfao["snap"].get("itens", []))}
        else:
            st = motor.status(self.runtime)
            self._status_cache = st
            self._modo_tela = "gamer" if st.get("modo") == "gamer" else "normal"
            if self._modo_tela == "gamer":
                self._carregar_resultado()
        self._desenhar()

    def _montar_marcacoes_do_perfil(self):
        self._svc_marcado = {s["nome"]: bool(s.get("padrao"))
                             for s in self.perfil.get("servicos", [])}
        self._prog_marcado = {exe: True
                              for exe in motor._selecao_de(self.perfil)}
        self._prog_fora = set()

    def _carregar_resultado(self):
        snap = motor.carregar_snapshot(self.runtime)
        if not snap:
            self._falhas, self._parados, self._criado_em = [], [], ""
            return
        self._falhas = U.itens_falhos(snap)
        self._parados = U.linhas_parados(snap, self.perfil)
        self._criado_em = str(snap.get("criadoEm") or "")[:16].replace("T", " ")

    def _atualizar_ram(self):
        try:
            self._ram_texto = f"RAM livre: {motor.ram_livre_gb():.1f} GB"
        except Exception:
            self._ram_texto = "RAM livre: indisponivel"

    # ----------------------------------------------------------- desenho
    def _ao_redimensionar(self, evento):
        tam = (evento.width, evento.height)
        if tam == getattr(self, "_ultimo_tam", None):
            return
        self._ultimo_tam = tam
        if tam[0] > 100 and tam[1] > 100:
            self._desenhar()

    def _desenhar(self, forcar: bool = False):
        if getattr(self, "_desenhando", False):
            return
        # canvas recem-criado tem 1x1: desenhar agora grava itens na
        # geometria errada que sobrevivem ao primeiro delete (fantasmas).
        if not forcar and (self._canvas.winfo_width() <= 100
                           or self._canvas.winfo_height() <= 100):
            return
        self._desenhando = True
        try:
            self._desenhar_agora()
        finally:
            self._desenhando = False

    def _desenhar_agora(self):
        c = self._canvas
        # delete("todos") NAO apaga itens neste Tk (medido: acumulam e viram
        # fantasmas). Limpeza correta e apagar item a item por id.
        for _item in c.find_all():
            c.delete(_item)
        larg = max(c.winfo_width(), 480)
        alt = max(c.winfo_height(), 520)

        # trilho de seis tons no topo (assinatura do sistema)
        cada = larg / 6.0
        for i, cor in enumerate(TRILHO):
            c.create_rectangle(i * cada, 0, (i + 1) * cada + 1, 3,
                               fill=cor, outline="")

        y = 18
        c.create_text(PAD, y, anchor="nw", text="Modo gamer", fill=TINTA,
                      font=FONTE_TITULO)
        y += 34
        # selo de estado: ponto + texto (estado nunca so pela cor)
        modo = self._modo_tela
        falhas = int(self._status_cache.get("falhas") or 0)
        if modo == "normal":
            cor, rotulo = VERDE, "Normal"
        elif modo == "restauracao":
            cor, rotulo = LARANJA, "Sessao interrompida"
        elif falhas:
            cor, rotulo = VERMELHO, f"Ativo com {falhas} falha(s)"
        else:
            cor, rotulo = VERDE, "Ativo"
        c.create_oval(PAD, y + 5, PAD + 10, y + 15, fill=cor, outline="")
        c.create_text(PAD + 18, y, anchor="nw", text=rotulo, fill=cor,
                      font=FONTE_STATUS)
        c.create_text(larg - PAD, y, anchor="ne", text=self._ram_texto,
                      fill=LEGENDA, font=FONTE_PEQUENA)
        y += 26
        if self._criado_em and modo == "gamer":
            c.create_text(PAD, y, anchor="nw",
                          text=f"Desde {self._criado_em}", fill=LEGENDA,
                          font=FONTE_MINUSCULA)
            y += 18
        y += 6

        # cartao principal (superficie sobre o fundo, fio de 1 px)
        topo_cartao = y
        y = self._desenhar_cartao(c, larg, y, topo_cartao)
        y += 14

        # Personalizar (abre/fecha a lista rolavel)
        pers_rotulo = "Fechar personalizacao" if self._pers_aberto \
            else "Personalizar servicos e programas"
        c.create_text(PAD, y, anchor="nw", text=pers_rotulo, fill=MUTADA,
                      font=FONTE_CORPO, tags=("pers_botao",))
        y += 24
        if self._pers_aberto:
            y = self._desenhar_personalizar(c, larg, y, alt)
            y += 10

        # salvar (visivel com o Personalizar aberto, fora da rolagem)
        if self._pers_aberto:
            y = self._botao_secundario(c, larg, y, "Salvar personalizacao", "salvar")
            y += 8

        if self.aviso_perfil:
            c.create_text(PAD, alt - 16, anchor="sw", text=self.aviso_perfil,
                          fill=LEGENDA, font=FONTE_MINUSCULA)

    def _desenhar_cartao(self, c, larg, y, _topo):
        x0, x1 = PAD, larg - PAD
        # mede primeiro para fechar o retangulo
        if self._modo_tela == "restauracao":
            linhas = self._linhas_restauracao()
        elif self._modo_tela == "gamer":
            linhas = self._linhas_gamer()
        else:
            linhas = self._linhas_normal()
        resumo = U.resumo_entrar(self.perfil)
        texto_botao = {"normal": "Entrar no modo gamer",
                       "gamer": "Sair do modo gamer",
                       "restauracao": "Religar tudo"}[self._modo_tela]
        altura_cartao = 14 + 48 + 8 + max(1, len(linhas)) * 20 + 14
        self._botao_rect = (x0 + 14, y + 14, x1 - 14, y + 14 + 48)
        c.create_rectangle(x0, y, x1, y + altura_cartao, fill=SUPERFICIE,
                           outline=LINHA, width=1)
        # o botao principal: um por tela, em tinta
        bx0, by0, bx1, by1 = self._botao_rect
        estado = "desabilitado" if self._ocupado else "ativo"
        fundo_botao = ELEVADO if self._ocupado else PRINCIPAL
        c.create_rectangle(bx0, by0, bx1, by1, fill=fundo_botao, outline="",
                           tags=("principal", estado))
        c.create_text((bx0 + bx1) / 2, (by0 + by1) / 2,
                      text=("Trabalhando..." if self._ocupado else texto_botao),
                      fill=PRINCIPAL_TEXTO if not self._ocupado else MUTADA,
                      font=FONTE_BOTAO, tags=("principal", estado))
        ty = by1 + 10
        for linha in linhas:
            cor = MUTADA
            if linha.startswith("Parados agora"):
                cor, linha = TINTA, linha  # cabeca da lista em tinta forte
            c.create_text(x0 + 14, ty, anchor="nw", text=linha, fill=cor,
                          font=FONTE_CORPO)
            ty += 20
        return y + altura_cartao

    def _linhas_normal(self):
        r = U.resumo_entrar(self.perfil)
        linhas = [f"Para {r['servicos']} servico(s) e fecha "
                  f"{r['programas']} programa(s) marcados."]
        if r["programas"] == 0:
            linhas.append("Nenhum programa sera fechado.")
        linhas.append("O Windows pode pedir permissao. Sem ela, nada e parado.")
        return linhas

    def _linhas_gamer(self):
        linhas = []
        if self._parados:
            linhas.append("Parados agora:")
            linhas.extend(self._parados[:12])
            if len(self._parados) > 12:
                linhas.append(f"... e mais {len(self._parados) - 12}")
        else:
            linhas.append("Nada parado nesta sessao.")
        for item in self._falhas[:4]:
            t = U.texto_falha(item, self.perfil)
            linhas.append(t["titulo"])
        return linhas

    def _linhas_restauracao(self):
        linhas = ["A ultima sessao parou no meio. Religar o que estava parado?"]
        if self._orfao and self._orfao.get("origem") == "backup":
            linhas.append("O arquivo principal estava corrompido. "
                          "Usei a copia de seguranca.")
        linhas.append("Apos reiniciar, servicos automaticos ja voltaram "
                      "sozinhos. So o que continuar parado sera religado.")
        return linhas

    # ------------------------------------------------------ personalizar
    def _desenhar_personalizar(self, c, larg, y, alt_tela):
        rodape_y = alt_tela - 84  # Salvar + aviso ficam sempre visiveis
        c.create_text(PAD, y, anchor="nw",
                      text="O que vai parar e fechar ao entrar", fill=TINTA,
                      font=FONTE_BOTAO)
        y += 26
        c.create_text(PAD, y, anchor="nw",
                      text="Servicos e programas marcados. Role para ver tudo.",
                      fill=LEGENDA, font=FONTE_PEQUENA)
        y += 22
        # campo de busca desenhado (o Entry real fica invisivel sobre ele)
        self._busca_rect = (PAD, y, larg - PAD, y + 36)
        bx0, by0, bx1, by1 = self._busca_rect
        c.create_rectangle(bx0, by0, bx1, by1, fill=SUPERFICIE,
                           outline=LINHA_FORTE, width=1, tags=("busca",))
        c.create_text(bx0 + 12, (by0 + by1) / 2, anchor="w",
                      text=self._busca_var.get() or "Buscar programa...",
                      fill=MUTADA if not self._busca_var.get() else TINTA,
                      font=FONTE_CORPO, tags=("busca",))
        y = by1 + 8
        c.create_text(PAD, y, anchor="nw", text=self._pers_status_texto(),
                      fill=LEGENDA, font=FONTE_MINUSCULA)
        y += 20
        # UMA area rolavel so: servicos primeiro, programas depois.
        self._lista_top = y
        self._lista_bottom = rodape_y
        itens = self._itens_todos_visiveis()
        total_altura = sum(
            ALT_LINHA_GRUPO if _eh_cabeca(i) else ALT_LINHA for i in itens)
        visivel = max(0, self._lista_bottom - self._lista_top)
        max_desl = max(0, total_altura - visivel)
        desl = int(self._rolagem * max_desl)
        self._rolagem_max = max_desl
        fundo = c.create_rectangle(PAD, self._lista_top, larg - PAD,
                                   self._lista_bottom, fill=MACIA,
                                   outline=LINHA, width=1)
        c.tag_lower(fundo)
        hoje = datetime.date.today()
        yy = self._lista_top - desl
        for item in itens:
            if _eh_cabeca(item):
                if yy + ALT_LINHA_GRUPO > self._lista_top and yy < self._lista_bottom:
                    c.create_text(PAD + 12, yy + 6, anchor="nw",
                                  text=item["rotulo"], fill=TINTA,
                                  font=FONTE_STATUS)
                yy += ALT_LINHA_GRUPO
                continue
            if yy + ALT_LINHA <= self._lista_top or yy >= self._lista_bottom:
                yy += ALT_LINHA
                continue
            vencido = False
            if item["tipo"] == "svc":
                vencido = motor.item_vencido(
                    str(item.get("revisadoEm", "")), (hoje.year, hoje.month))
            self._linha(c, larg, yy, item["tipo"], item["chave"],
                        item["rotulo"], bool(item["marcado"]),
                        detalhe=item["detalhe"], vencido=vencido)
            yy += ALT_LINHA
        # barrinha fina de rolagem (1 px, cor do fundo, some no fundo)
        if max_desl > 0 and visivel > 0:
            thumb_h = max(24, int(visivel * visivel / max(1, total_altura)))
            thumb_y = self._lista_top + int(
                (desl / max(1, max_desl)) * max(0, visivel - thumb_h))
            c.create_rectangle(larg - PAD - 3, thumb_y, larg - PAD - 2,
                               thumb_y + thumb_h, fill=MUTADA, outline="")
        return self._lista_bottom

    def _itens_todos_visiveis(self) -> list[dict]:
        """Servicos (sempre) + programas filtrados, numa lista rolavel so."""
        hoje = datetime.date.today()
        itens: list[dict] = [{"cabeca": True, "rotulo": "Servicos"}]
        for s in self.perfil.get("servicos", []):
            itens.append({
                "tipo": "svc", "chave": s["nome"],
                "rotulo": U.amigavel_de(s), "detalhe": "",
                "marcado": bool(self._svc_marcado.get(s["nome"])),
                "revisadoEm": str(s.get("revisadoEm", "")),
            })
        itens.append({"cabeca": True, "rotulo": "Programas abertos agora"})
        itens.extend(self._itens_programas_visiveis(sem_cabeca=True))
        return itens

    def _itens_programas_visiveis(self, sem_cabeca: bool = False) -> list[dict]:
        """Linhas de programa (filtradas pela busca), com cabeca de grupo
        opcional. sem_cabeca=True devolve so as linhas (uso na lista unica).
        """
        grupos = [("Com janela", [i for i in self._prog_universo
                                  if int(i.get("janela") or 0)]),
                  ("Sem janela (bandeja)", [i for i in self._prog_universo
                                            if not int(i.get("janela") or 0)
                                            and i.get("caminho")]),
                  ("Salvos, nao abertos agora", [i for i in self._prog_universo
                                                 if not i.get("caminho")])]
        chave = (self._busca_var.get() or "").strip().lower()
        itens: list[dict] = []
        for rotulo, grupo in grupos:
            visiveis = []
            for it in grupo:
                exe = str(it.get("exe", "")).lower()
                if not exe:
                    continue
                if chave and chave not in str(it.get("amigavel", "")).lower() \
                        and chave not in exe:
                    continue
                marcado = bool(self._prog_marcado.get(exe)) \
                    or exe in self._prog_fora
                visiveis.append({
                    "tipo": "prog", "chave": exe,
                    "rotulo": str(it.get("amigavel") or exe),
                    "detalhe": exe, "marcado": marcado})
            if visiveis:
                if not sem_cabeca:
                    itens.append({"cabeca": True, "rotulo": rotulo})
                itens.extend(visiveis)
        if not itens:
            itens = [{"tipo": "prog", "chave": "",
                      "rotulo": "Nenhum programa aberto agora.",
                      "detalhe": "", "marcado": False, "vazio": True}]
        return itens

    def _pers_status_texto(self) -> str:
        if self._descobrindo:
            return "Buscando programas abertos..."
        n = len(self._prog_universo)
        if n == 0:
            return "Nenhum programa aberto encontrado agora."
        marcados = sum(1 for v in self._prog_marcado.values() if v)
        return (f"{n} programa(s) abertos. {marcados} marcado(s) para fechar.")

    def _linha(self, c, larg, y, tipo, chave, rotulo, marcado,
               detalhe="", vencido=False):
        """Uma linha desenhada: interruptor + rotulo. Retorna o novo y."""
        cor_rotulo = LARANJA_TX if vencido else TINTA
        x0 = PAD + 12
        # interruptor pills (42x24), verde ligado / cinza desligado
        fundo_sw = VERDE_BG if marcado else ELEVADO
        borda_sw = VERDE if marcado else LINHA_FORTE
        c.create_oval(x0, y + 10, x0 + 42, y + 34, fill=fundo_sw,
                      outline=borda_sw, width=1,
                      tags=(f"linha:{tipo}:{chave}",))
        knob_x = x0 + 24 if marcado else x0 + 4
        c.create_oval(knob_x, y + 14, knob_x + 14, y + 28, fill=TINTA,
                      outline="", tags=(f"linha:{tipo}:{chave}",))
        texto = rotulo
        if vencido:
            texto += " (revisao vencida)"
        c.create_text(x0 + 54, y + 8, anchor="nw", text=texto, fill=cor_rotulo,
                      font=FONTE_CORPO, tags=(f"linha:{tipo}:{chave}",))
        if detalhe:
            c.create_text(x0 + 54, y + 24, anchor="nw", text=detalhe,
                          fill=LEGENDA, font=FONTE_PEQUENA,
                          tags=(f"linha:{tipo}:{chave}",))
        return y + ALT_LINHA

    def _botao_secundario(self, c, larg, y, texto, tag):
        x0, x1 = PAD, larg - PAD
        self._salvar_rect = (x0, y, x1, y + 44)
        c.create_rectangle(x0, y, x1, y + 44, fill=ELEVADO, outline=LINHA_FORTE,
                           width=1, tags=(tag,))
        c.create_text((x0 + x1) / 2, y + 22, text=texto, fill=TINTA,
                      font=FONTE_BOTAO, tags=(tag,))
        return y + 44

    # ----------------------------------------------------------- eventos
    def _ao_roda(self, evento):
        if not self._pers_aberto:
            return "break"
        # so rola dentro da lista; sobre servicos/topo tambem (area toda)
        max_desl = getattr(self, "_rolagem_max", 0)
        if max_desl <= 0:
            return "break"
        passos = -3 if evento.delta > 0 else 3
        self._rolagem = min(1.0, max(0.0, self._rolagem + passos / 60.0))
        self._desenhar()
        return "break"

    def _ao_clique(self, evento):
        x, y = evento.x, evento.y
        # botao principal
        if hasattr(self, "_botao_rect"):
            bx0, by0, bx1, by1 = self._botao_rect
            if bx0 <= x <= bx1 and by0 <= y <= by1 and not self._ocupado:
                self._ao_principal()
                return
        # salvar
        if self._pers_aberto and hasattr(self, "_salvar_rect"):
            sx0, sy0, sx1, sy1 = self._salvar_rect
            if sx0 <= x <= sx1 and sy0 <= y <= sy1:
                self._salvar()
                return
        # campo de busca: entrega o foco ao Entry invisivel
        if self._pers_aberto and hasattr(self, "_busca_rect"):
            gx0, gy0, gx1, gy1 = self._busca_rect
            if gx0 <= x <= gx1 and gy0 <= y <= gy1:
                self._entry_busca.focus_set()
                return
        # alternar personalizar (texto clicavel)
        tags_encontradas = self._canvas.find_overlapping(x, y, x, y)
        for item_id in tags_encontradas:
            tags = self._canvas.gettags(item_id)
            if "pers_botao" in tags:
                self._alternar_personalizar()
                return
            for tag in tags:
                if tag.startswith("linha:"):
                    partes = tag.split(":")
                    if len(partes) == 3:
                        self._alternar_linha(partes[1], partes[2])
                    return

    def _alternar_linha(self, tipo, chave):
        if tipo == "svc":
            self._svc_marcado[chave] = not self._svc_marcado.get(chave, False)
        elif tipo == "prog":
            novo = not self._prog_marcado.get(chave, False)
            if novo:
                self._prog_marcado[chave] = True
                self._prog_fora.discard(chave)
            else:
                self._prog_marcado.pop(chave, None)
                self._prog_fora.discard(chave)
        self._desenhar()

    def _ao_digitar_busca(self, *_a):
        self._prog_filtro = (self._busca_var.get() or "").strip().lower()
        if self._pers_aberto:
            self._desenhar()

    def _alternar_personalizar(self):
        self._pers_aberto = not self._pers_aberto
        self._rolagem = 0.0
        if self._pers_aberto:
            self._descobrindo = True
            self._descobrir_programas_async()
        self._desenhar()

    def _descobrir_programas_async(self):
        def trabalho():
            prov = self._novo_provider()
            if prov is None:
                return ("erro", "provedor de processos indisponivel")
            try:
                itens = motor.descobrir_programas(prov)
            except Exception as exc:
                return ("erro", str(exc))
            return ("ok", itens)

        def depois(resultado):
            self._descobrindo = False
            tipo, valor = resultado
            if tipo == "erro":
                self._pers_status_texto_atual = f"Nao consegui listar: {valor}"
                self._prog_universo = self._programas_salvos_fora_da_lista()
            else:
                self._prog_universo = self._mesclar_descoberta(valor)
            self._desenhar()

        self._rodar_fundo(trabalho, depois, silencioso=True)

    def _mesclar_descoberta(self, descobertos: list[dict]) -> list[dict]:
        """Universo final: descobertos agora + salvos nao abertos agora."""
        vistos = {str(i.get("exe", "")).lower() for i in descobertos}
        extras = []
        for p in self.perfil.get("programas", []):
            exe = str(p.get("exe", "")).lower()
            if exe and exe not in vistos:
                extras.append({"exe": exe,
                               "amigavel": str(p.get("amigavel") or exe),
                               "caminho": "", "janela": 0, "titulo": "",
                               "pid": 0})
                vistos.add(exe)
        return list(descobertos) + extras

    def _programas_salvos_fora_da_lista(self) -> list[dict]:
        return [{"exe": str(p.get("exe", "")).lower(),
                 "amigavel": str(p.get("amigavel") or p.get("exe", "")),
                 "caminho": "", "janela": 0, "titulo": "", "pid": 0}
                for p in self.perfil.get("programas", [])
                if str(p.get("exe", "")).strip()]

    # ------------------------------------------------------------- salvar
    def _perfil_editado(self) -> dict:
        novo = {"schema": motor.SCHEMA_PERFIL, "servicos": [], "programas": [],
                "selecao_programas": []}
        for s in self.perfil.get("servicos", []):
            copia = dict(s)
            copia["padrao"] = bool(self._svc_marcado.get(s["nome"], False))
            novo["servicos"].append(copia)
        marcadas = {exe for exe, v in self._prog_marcado.items() if v}
        marcadas |= set(self._prog_fora)
        salvas = set(motor._selecao_de(self.perfil))
        universo = {str(i.get("exe", "")).lower()
                    for i in getattr(self, "_prog_universo", [])}
        mantidas = salvas - universo
        novo["selecao_programas"] = sorted(marcadas | mantidas)
        for exe in novo["selecao_programas"]:
            rotulo = exe
            for p in self.perfil.get("programas", []):
                if str(p.get("exe", "")).lower() == exe:
                    rotulo = str(p.get("amigavel") or p.get("nome") or exe)
                    break
            else:
                for it in getattr(self, "_prog_universo", []):
                    if str(it.get("exe", "")).lower() == exe:
                        rotulo = str(it.get("amigavel") or exe)
                        break
            novo["programas"].append({
                "nome": exe[:-4] if exe.endswith(".exe") else exe,
                "amigavel": rotulo, "exe": exe, "padrao": True, "foraV1": False})
        return novo

    def _salvar(self):
        if self._ocupado:
            return
        novo = self._perfil_editado()
        ok, erros, limpo = motor.validar_perfil(novo)
        if not ok:
            self.aviso_perfil = "Perfil invalido: " + "; ".join(erros[:3])
            self._desenhar()
            return
        destino = self.runtime / "perfis.json"
        destino.write_text(motor.json.dumps(limpo, ensure_ascii=False, indent=2),
                           encoding="utf-8")
        self.perfil = limpo
        self._montar_marcacoes_do_perfil()
        self.aviso_perfil = "Personalizacao salva."
        self._atualizar_ram()
        self._inicializar()
        self._desenhar()

    # ------------------------------------------------------------- acoes
    def _ao_principal(self):
        if self._ocupado:
            return
        orfao = U.snapshot_orfao(self.runtime)
        if orfao is not None:
            self._ao_sair()
        elif self._status_cache.get("modo") == "gamer":
            self._ao_sair()
        else:
            self._ao_entrar()

    def _rodar_fundo(self, trabalho, depois, silencioso: bool = False):
        self._ocupado = True
        self._depois_fim = depois
        if not silencioso:
            self._desenhar()

        def alvo():
            try:
                resultado = ("ok", trabalho())
            except Exception as exc:
                resultado = ("erro", exc)
            self._fila_fundo.put(resultado)

        threading.Thread(target=alvo, daemon=True).start()

    def _vigiar_fila(self):
        try:
            resultado = self._fila_fundo.get_nowait()
        except queue.Empty:
            resultado = None
        if resultado is not None:
            tipo, valor = resultado
            if tipo == "confirmar":
                valor()
            else:
                depois, self._depois_fim = self._depois_fim, None
                self._fim_fundo(resultado, depois)
        self.after(100, self._vigiar_fila)

    def _fim_fundo(self, resultado, depois):
        self._ocupado = False
        tipo, valor = resultado
        if tipo == "erro":
            self._mostrar_erro(valor)
            # silencioso (descoberta) nao troca a tela principal
            return
        depois(valor)
        self._desenhar()

    def _mostrar_erro(self, exc: Exception):
        nome = type(exc).__name__
        if nome == "UacNegado":
            self.aviso_perfil = "Nada foi alterado: permissao negada no Windows."
        elif isinstance(exc, motor.JaAtivo):
            self.aviso_perfil = "O modo gamer ja estava ativo. Nada mudou."
        else:
            self.aviso_perfil = f"Algo deu errado: {exc}"
        self._atualizar_ram()

    def _ao_entrar(self):
        def trabalho():
            return motor.entrar(self.runtime, self.perfil, self.runner,
                                raiz=self.raiz,
                                provider=self._novo_provider(),
                                confirmar_forca=self._confirmar_forca)

        def depois(_resumo):
            self._status_cache = motor.status(self.runtime)
            self._modo_tela = "gamer"
            self._carregar_resultado()
            self._atualizar_ram()

        self._rodar_fundo(trabalho, depois)

    def _ao_tentar_de_novo(self):
        def trabalho():
            motor.sair(self.runtime, self.runner,
                       provider=self._novo_provider(),
                       lancador=self._lancador_padrao())
            return motor.entrar(self.runtime, self.perfil, self.runner,
                                raiz=self.raiz,
                                provider=self._novo_provider(),
                                confirmar_forca=self._confirmar_forca)

        def depois(_resumo):
            self._status_cache = motor.status(self.runtime)
            self._modo_tela = "gamer"
            self._carregar_resultado()
            self._atualizar_ram()

        self._rodar_fundo(trabalho, depois)

    def _ao_sair(self):
        def trabalho():
            return motor.sair(self.runtime, self.runner,
                              provider=self._novo_provider(),
                              lancador=self._lancador_padrao())

        def depois(notas):
            self._status_cache = {"modo": "normal", "falhas": 0, "itens": 0}
            self._modo_tela = "normal"
            self._falhas, self._parados, self._criado_em = [], [], ""
            self._atualizar_ram()
            if notas:
                self.aviso_perfil = " | ".join(str(n) for n in notas[:4])

        self._rodar_fundo(trabalho, depois)

    @staticmethod
    def _novo_provider():
        try:
            return motor.ProviderWmi()
        except Exception:
            return None

    @staticmethod
    def _lancador_padrao():
        def lancar(caminho, args):
            motor.lancador_padrao(caminho, list(args))
        return lancar

    def _confirmar_forca(self, item: dict) -> bool:
        amigavel = str(item.get("amigavel") or item.get("nome") or "programa")
        titulo_item = str(item.get("titulo") or "").strip()
        msg = (f"{amigavel} nao fechou com educacao.\n"
               "Fechar a forca? Pode perder trabalho nao salvo.")
        if titulo_item:
            msg += f"\nJanela: {titulo_item}"
        if threading.current_thread() is threading.main_thread():
            return self._perguntar_forca(msg)
        resposta: dict = {}
        evento = threading.Event()

        def mostrar():
            resposta["sim"] = self._perguntar_forca(msg)
            evento.set()

        self._fila_fundo.put(("confirmar", mostrar))
        evento.wait()
        return bool(resposta.get("sim", False))

    def _perguntar_forca(self, msg: str) -> bool:
        import tkinter.messagebox as mb
        return bool(mb.askyesno("Fechar a forca?", msg, parent=self))

    def _descartar_orfao(self):
        motor.apagar_snapshot(self.runtime)
        motor.registrar_log(self.runtime, "snapshot orfao descartado pelo usuario")
        self._orfao = None
        self._status_cache = {"modo": "normal", "falhas": 0, "itens": 0}
        self._modo_tela = "normal"
        self._desenhar()

    # ------------------------------------------------- bandeja e atalho
    def _ligar_atalho(self):
        self.bind_all("<Control-Alt-g>", lambda _e: self._trazer_frente())
        self.bind_all("<Control-Alt-G>", lambda _e: self._trazer_frente())

    def _trazer_frente(self, _e=None):
        try:
            self.deiconify()
        except Exception:
            pass
        self.lift()
        try:
            self.focus_force()
        except Exception:
            pass

    def minimizar_para_bandeja(self):
        self.withdraw()


def _eh_cabeca(item: dict) -> bool:
    return bool(item.get("cabeca"))


def abrir(raiz: Path, runtime: Path, runner_elevado) -> int:
    perfil, _origem, aviso = motor.garantir_perfil_runtime(raiz, runtime)
    app = JanelaGamer(raiz, runtime, runner_elevado, perfil, aviso)
    app.mainloop()
    return 0
