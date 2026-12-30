# -*- coding: utf-8 -*-
"""Testes do Modo Gamer - motor (sem UI, sem tocar no sistema real exceto smoke explicito).

Uso:
  py -3.11 testar.py            -> suite rapida com fakes (nada de admin)
  py -3.11 testar.py --smoke-real -> tambem para/religa servicos do Grupo A de verdade (pede UAC)
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import motor  # noqa: E402


def perfil_valido_minimo():
    return {
        "schema": 1,
        "servicos": [
            {"nome": "DiagTrack", "amigavel": "Telemetria do Windows",
             "consequencia": "coleta de diagnostico adiada", "grupo": "A",
             "padrao": True, "revisadoEm": "2026-12", "preCheck": None},
            {"nome": "UsoSvc", "amigavel": "Atualizacoes do Windows",
             "consequencia": "adiar atualizacoes durante a sessao", "grupo": "B",
             "padrao": False, "revisadoEm": "2026-12", "preCheck": None},
        ],
        "programas": [
            {"nome": "chrome", "amigavel": "Google Chrome", "exe": "chrome.exe",
             "padrao": False, "foraV1": False},
            {"nome": "onedrive", "amigavel": "OneDrive", "exe": "OneDrive.exe",
             "padrao": False, "foraV1": True},
        ],
    }


class TestePerfil(unittest.TestCase):
    def test_perfil_valido_passa(self):
        ok, erros, limpo = motor.validar_perfil(perfil_valido_minimo())
        self.assertTrue(ok, erros)
        self.assertEqual(len(limpo["servicos"]), 2)

    def test_perfil_rejeita_servico_nunca_parar(self):
        p = perfil_valido_minimo()
        p["servicos"].append({"nome": "RpcSs", "amigavel": "RPC", "consequencia": "",
                              "grupo": "A", "padrao": True, "revisadoEm": "2026-12",
                              "preCheck": None})
        ok, erros, _ = motor.validar_perfil(p)
        self.assertFalse(ok)
        self.assertTrue(any("RpcSs" in e for e in erros))

    def test_perfil_rejeita_servico_de_seguranca(self):
        p = perfil_valido_minimo()
        p["servicos"].append({"nome": "SecurityHealthService", "amigavel": "X",
                              "consequencia": "", "grupo": "A", "padrao": True,
                              "revisadoEm": "2026-12", "preCheck": None})
        ok, erros, _ = motor.validar_perfil(p)
        self.assertFalse(ok)

    def test_perfil_rejeita_programa_da_keeplist(self):
        p = perfil_valido_minimo()
        p["selecao_programas"] = ["rtss.exe"]
        ok, erros, _ = motor.validar_perfil(p)
        self.assertFalse(ok)
        self.assertTrue(any("protegido" in e.lower() for e in erros))

    def test_perfil_rejeita_exe_com_caminho(self):
        p = perfil_valido_minimo()
        p["selecao_programas"] = [r"C:\x\chrome.exe"]
        ok, erros, _ = motor.validar_perfil(p)
        self.assertFalse(ok)

    def test_perfil_rejeita_grupo_invalido_e_revisao_ruim(self):
        p = perfil_valido_minimo()
        p["servicos"][0]["grupo"] = "Z"
        p["servicos"][0]["revisadoEm"] = "2026-13"
        ok, erros, _ = motor.validar_perfil(p)
        self.assertFalse(ok)
        self.assertGreaterEqual(len(erros), 2)

    def test_item_vencido_mais_de_6_meses(self):
        self.assertTrue(motor.item_vencido("2026-01", (2026, 9)))
        self.assertFalse(motor.item_vencido("2026-06", (2026, 9)))
        self.assertFalse(motor.item_vencido("2026-12", (2026, 9)))

    def test_garantir_perfil_copia_seed_e_reseta_invalido(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp) / "raiz"
            runtime = Path(tmp) / "runtime"
            raiz.mkdir()
            (raiz / "perfis.json").write_text(
                json.dumps(perfil_valido_minimo()), encoding="utf-8")
            perfil, origem, aviso = motor.garantir_perfil_runtime(raiz, runtime)
            self.assertEqual(origem, "seed")
            self.assertEqual(perfil["schema"], 2)  # normalizado na copia
            self.assertTrue((runtime / "perfis.json").exists())
            # corrompe o runtime: deve voltar para a seed com aviso
            (runtime / "perfis.json").write_text("{quebrado", encoding="utf-8")
            perfil2, origem2, aviso2 = motor.garantir_perfil_runtime(raiz, runtime)
            self.assertEqual(origem2, "seed")
            self.assertIn("invalido", aviso2.lower())

    def test_seed_do_projeto_e_valido(self):
        raiz = Path(__file__).parent
        dados = json.loads((raiz / "perfis.json").read_text(encoding="utf-8"))
        ok, erros, _ = motor.validar_perfil(dados)
        self.assertTrue(ok, erros)
        nomes = {s["nome"] for s in dados["servicos"]}
        self.assertTrue({"DiagTrack", "SysMain", "WSearch", "DusmSvc"} <= nomes)


class TesteSnapshot(unittest.TestCase):
    def test_salvar_e_carregar_atomico_com_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            s1 = motor.novo_snapshot()
            s1["marcador"] = "primeiro"
            motor.salvar_snapshot(s1, d)
            carregado = motor.carregar_snapshot(d)
            self.assertEqual(carregado["marcador"], "primeiro")
            self.assertTrue(carregado["txid"])
            s2 = motor.novo_snapshot()
            s2["marcador"] = "segundo"
            motor.salvar_snapshot(s2, d)
            bak = json.loads((d / "estado.bak.json").read_text(encoding="utf-8"))
            # o backup guarda a ultima gravacao boa (mesmo txid do principal)
            self.assertEqual(bak["marcador"], "segundo")
            self.assertEqual(bak["txid"], s2["txid"])
            self.assertEqual(motor.carregar_snapshot(d)["marcador"], "segundo")

    def test_recuperacao_usa_bak_quando_principal_corrompe(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            s1 = motor.novo_snapshot()
            motor.salvar_snapshot(s1, d)
            s2 = motor.novo_snapshot()
            motor.salvar_snapshot(s2, d)
            s3 = motor.novo_snapshot()
            motor.salvar_snapshot(s3, d)
            (d / "estado.json").write_text("{truncado", encoding="utf-8")
            snap, origem, aviso = motor.carregar_com_recuperacao(d)
            # o bak guarda a ultima gravacao boa (s3, mesmo txid do principal)
            self.assertIsNotNone(snap, aviso)
            self.assertEqual(origem, "backup")
            self.assertEqual(snap["txid"], s3["txid"])

    def test_recuperacao_aceita_bak_com_txid_corrente(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            s1 = motor.novo_snapshot()
            motor.salvar_snapshot(s1, d)
            # principal corrompido logo apos a unica gravacao: bak == corrente
            (d / "estado.json").write_text("{truncado", encoding="utf-8")
            snap, origem, aviso = motor.carregar_com_recuperacao(d)
            self.assertIsNotNone(snap)
            self.assertEqual(origem, "backup")
            self.assertEqual(snap["txid"], s1["txid"])

    def test_snapshot_ativo_e_guarda_de_reentrada(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self.assertFalse(motor.snapshot_ativo(d))
            motor.salvar_snapshot(motor.novo_snapshot(), d)
            self.assertTrue(motor.snapshot_ativo(d))
            motor.apagar_snapshot(d)
            self.assertFalse(motor.snapshot_ativo(d))
            self.assertFalse((d / "estado.json").exists())

    def test_log_guarda_txid(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            s = motor.novo_snapshot()
            motor.salvar_snapshot(s, d)
            self.assertEqual(motor.ultimo_txid_log(d), s["txid"])


class TesteRam(unittest.TestCase):
    def test_ram_livre_positiva(self):
        livre = motor.ram_livre_gb()
        self.assertGreater(livre, 0)
        self.assertLess(livre, 1024)


# ---------------------------------------------------------------- servicos fake


class FakeScm:
    """SCM falso em memoria: servicos(nome -> dict), estado, dependencias.

    Dependencias declaradas como {servico: [bases]} (o servico depende das
    bases). Parar base com dependente rodando devolve erro 1056 igual ao real,
    a menos que stop_service_with_dependents seja usado.
    """

    def __init__(self, servicos, dependencias=None):
        # servicos: {nome: {"estado": "RUNNING"/"STOPPED", "aceitaStop": bool}}
        self.servicos = {k: dict(v) for k, v in servicos.items()}
        self.dependentes = {k: [] for k in servicos}
        for svc, bases in (dependencias or {}).items():
            for b in bases:
                self.dependentes.setdefault(b, []).append(svc)
        self.bases = dependencias or {}
        self.log = []

    def estado(self, nome):
        s = self.servicos.get(nome)
        return s["estado"] if s else None

    def aceita_stop(self, nome):
        s = self.servicos.get(nome)
        return s["aceitaStop"] if s else None

    def dependentes_de(self, nome):
        return [d for d in self.dependentes.get(nome, []) if d in self.servicos]

    def bases_de(self, nome):
        return list(self.bases.get(nome, []))

    def parar(self, nome):
        """Para UM servico. Erro se dependente rodando (1056) ou nao aceita stop."""
        s = self.servicos.get(nome)
        if s is None:
            return (False, 1060, None)
        if s["estado"] == "STOPPED":
            return (True, 0, "STOPPED")
        if not s["aceitaStop"]:
            return (False, 1052, s["estado"])
        for d in self.dependentes_de(nome):
            if self.servicos[d]["estado"] == "RUNNING":
                return (False, 1056, s["estado"])
        s["estado"] = "STOPPED"
        self.log.append(("STOP", nome))
        return (True, 0, "STOPPED")

    def parar_com_dependentes(self, nome):
        """Para o servico e todos os dependentes rodando (ordem topo)."""
        fila = []
        vistos = set()

        def visita(n):
            if n in vistos:
                return
            vistos.add(n)
            for d in self.dependentes_de(n):
                visita(d)
            fila.append(n)

        visita(nome)
        for n in fila:
            ok, cod, _ = self.parar(n)
            if not ok and cod != 0:
                return False
        return True

    def iniciar(self, nome):
        s = self.servicos.get(nome)
        if s is None:
            return (False, 1060, None)
        s["estado"] = "RUNNING"
        self.log.append(("START", nome))
        return (True, 0, "RUNNING")


class ScmPendurado(FakeScm):
    """SCM cujo STOP nunca completa: fica em STOP_PENDING para sempre."""

    def parar(self, nome):
        s = self.servicos.get(nome)
        if s is not None and s["estado"] == "RUNNING":
            s["estado"] = "STOP_PENDING"
        return (True, 0, "STOP_PENDING")


def _snap(itens):
    s = motor.novo_snapshot()
    s["itens"] = list(itens)
    return s


def _item(nome, estado_anterior="RUNNING"):
    return {"tipo": "servico", "nome": nome, "estadoAnterior": estado_anterior,
            "resultado": "planejado", "dependentes": []}


class TesteParadaServicos(unittest.TestCase):
    def _scm_base(self):
        return FakeScm(
            {
                "DiagTrack": {"estado": "RUNNING", "aceitaStop": True},
                "SysMain": {"estado": "RUNNING", "aceitaStop": True},
                "DepFilho": {"estado": "RUNNING", "aceitaStop": True},
                "DepNeto": {"estado": "RUNNING", "aceitaStop": True},
                "DepParado": {"estado": "STOPPED", "aceitaStop": True},
            },
            dependencias={
                "DepFilho": ["DiagTrack"],
                "DepNeto": ["DepFilho"],
                "DepParado": ["DiagTrack"],
            },
        )

    def test_parar_simples(self):
        scm = self._scm_base()
        snap = _snap([_item("SysMain")])
        motor.parar_servicos(snap, ["SysMain"], scm, espera_s=1.0)
        self.assertEqual(scm.estado("SysMain"), "STOPPED")
        self.assertEqual(snap["itens"][0]["resultado"], "feito")

    def test_ordem_dependente_antes_da_base(self):
        scm = self._scm_base()
        snap = _snap([_item("DiagTrack")])
        motor.parar_servicos(snap, ["DiagTrack"], scm, espera_s=1.0)
        ordem = [n for a, n in scm.log if a == "STOP"]
        self.assertLess(ordem.index("DepNeto"), ordem.index("DepFilho"))
        self.assertLess(ordem.index("DepFilho"), ordem.index("DiagTrack"))
        self.assertEqual(scm.estado("DiagTrack"), "STOPPED")
        self.assertEqual(scm.estado("DepNeto"), "STOPPED")
        deps = {d["nome"]: d["estadoAnterior"] for d in snap["itens"][0]["dependentes"]}
        self.assertEqual(deps["DepFilho"], "RUNNING")
        self.assertEqual(deps["DepParado"], "STOPPED")

    def test_sem_aceitar_stop_vira_falhou_e_lote_segue(self):
        scm = self._scm_base()
        scm.servicos["SysMain"]["aceitaStop"] = False
        snap = _snap([_item("SysMain"), _item("DiagTrack")])
        motor.parar_servicos(snap, ["SysMain", "DiagTrack"], scm, espera_s=1.0)
        por_nome = {i["nome"]: i["resultado"] for i in snap["itens"]}
        self.assertEqual(por_nome["SysMain"], "falhou")
        self.assertEqual(por_nome["DiagTrack"], "feito")

    def test_timeout_pending_vira_falhou(self):
        scm = ScmPendurado({"SysMain": {"estado": "RUNNING", "aceitaStop": True}})
        snap = _snap([_item("SysMain")])
        motor.parar_servicos(snap, ["SysMain"], scm, espera_s=0.3)
        self.assertEqual(snap["itens"][0]["resultado"], "falhou")
        self.assertIn("STOP_PENDING", snap["itens"][0].get("ultimoEstado", ""))

    def test_religar_so_quem_estava_rodando_e_ja_ativo(self):
        scm = self._scm_base()
        snap = _snap([_item("DiagTrack")])
        motor.parar_servicos(snap, ["DiagTrack"], scm, espera_s=1.0)
        # DepParado voltou por gatilho proprio: nao conta como religado pelo app
        motor.religar_servicos(snap["itens"], scm, espera_s=1.0)
        ordem = [n for a, n in scm.log if a == "START"]
        self.assertIn("DiagTrack", ordem)
        self.assertIn("DepFilho", ordem)
        self.assertNotIn("DepParado", ordem)
        ordem_stop = [n for a, n in scm.log if a == "STOP"]
        self.assertLess(ordem_stop.index("DepNeto"), ordem_stop.index("DepFilho"))

    def test_servico_ja_parado_nao_entra_no_lote(self):
        scm = self._scm_base()
        scm.servicos["SysMain"]["estado"] = "STOPPED"
        snap = _snap([_item("SysMain", "STOPPED")])
        motor.parar_servicos(snap, ["SysMain"], scm, espera_s=1.0)
        self.assertEqual(snap["itens"][0]["resultado"], "feito")
        self.assertEqual(snap["itens"][0].get("nota"), "ja estava parado")

    def test_nunca_parar_recusa_mesmo_com_item(self):
        scm = FakeScm({"RpcSs": {"estado": "RUNNING", "aceitaStop": True}})
        snap = _snap([_item("RpcSs")])
        motor.parar_servicos(snap, ["RpcSs"], scm, espera_s=1.0)
        self.assertEqual(scm.estado("RpcSs"), "RUNNING")
        self.assertEqual(snap["itens"][0]["resultado"], "recusado")


# ------------------------------------------------------------------ transacao com fake


class RunnerFalso:
    """Runner de helper elevado injetavel: executa a acao no mesmo processo
    contra um SCM dado (simula o filho elevado sem UAC)."""

    def __init__(self, acao):
        self.acao = acao
        self.chamadas = []

    def __call__(self, acao):
        self.chamadas.append(acao)
        return self.acao(acao)


class TesteTransacao(unittest.TestCase):
    def _perfil_grupo_a(self):
        return {
            "schema": 1,
            "servicos": [
                {"nome": "DiagTrack", "amigavel": "Telemetria", "consequencia": "",
                 "grupo": "A", "padrao": True, "revisadoEm": "2026-12", "preCheck": None},
                {"nome": "SysMain", "amigavel": "Superfetch", "consequencia": "",
                 "grupo": "A", "padrao": True, "revisadoEm": "2026-12", "preCheck": None},
                {"nome": "UsoSvc", "amigavel": "Updates", "consequencia": "",
                 "grupo": "B", "padrao": False, "revisadoEm": "2026-12", "preCheck": None},
            ],
            "programas": [],
        }

    def test_entrar_para_so_grupo_a_e_grava_snapshot(self):
        scm = FakeScm({
            "DiagTrack": {"estado": "RUNNING", "aceitaStop": True},
            "SysMain": {"estado": "RUNNING", "aceitaStop": True},
            "UsoSvc": {"estado": "RUNNING", "aceitaStop": True},
        })
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)

            def acao(_):
                motor.parar_servicos(motor._tx_atual, motor._tx_nomes, scm, espera_s=1.0)
                motor.salvar_snapshot(motor._tx_atual, rt)

            runner = RunnerFalso(acao)
            resumo = motor.entrar(rt, self._perfil_grupo_a(), runner, espera_s=1.0,
                                  raiz=Path(__file__).parent)
            self.assertEqual(scm.estado("DiagTrack"), "STOPPED")
            self.assertEqual(scm.estado("UsoSvc"), "RUNNING")
            self.assertTrue(motor.snapshot_ativo(rt))
            self.assertEqual(resumo["ok"], 2)
            self.assertEqual(resumo["falhas"], 0)

    def test_entrar_duas_vezes_recusa_pela_guarda(self):
        scm = FakeScm({"DiagTrack": {"estado": "RUNNING", "aceitaStop": True}})
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)

            def acao(_):
                motor.parar_servicos(motor._tx_atual, motor._tx_nomes, scm, espera_s=1.0)
                motor.salvar_snapshot(motor._tx_atual, rt)

            runner = RunnerFalso(acao)
            motor.entrar(rt, self._perfil_grupo_a(), runner, espera_s=1.0,
                         raiz=Path(__file__).parent)
            scm.servicos["DiagTrack"]["estado"] = "RUNNING"
            with self.assertRaises(motor.JaAtivo):
                motor.entrar(rt, self._perfil_grupo_a(), runner, espera_s=1.0,
                             raiz=Path(__file__).parent)

    def test_sair_religa_e_apaga_snapshot(self):
        scm = FakeScm({
            "DiagTrack": {"estado": "RUNNING", "aceitaStop": True},
            "SysMain": {"estado": "RUNNING", "aceitaStop": True},
        })
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)

            def acao_parar(_):
                motor.parar_servicos(motor._tx_atual, motor._tx_nomes, scm, espera_s=1.0)
                motor.salvar_snapshot(motor._tx_atual, rt)

            def acao_religar(_):
                return motor.religar_servicos(motor.carregar_snapshot(rt)["itens"],
                                              scm, espera_s=1.0)

            motor.entrar(rt, self._perfil_grupo_a(),
                         RunnerFalso(acao_parar), espera_s=1.0,
                         raiz=Path(__file__).parent)
            self.assertEqual(scm.estado("DiagTrack"), "STOPPED")
            resumo = motor.sair(rt, RunnerFalso(acao_religar), espera_s=1.0)
            self.assertEqual(scm.estado("DiagTrack"), "RUNNING")
            self.assertFalse(motor.snapshot_ativo(rt))
            self.assertIn("DiagTrack", " ".join(resumo))

    def test_sair_sem_snapshot_e_noop_seguro(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)

            def nunca(_):
                raise AssertionError("runner nao devia ser chamado")

            notas = motor.sair(rt, RunnerFalso(nunca))
            self.assertEqual(notas, ["nada para religar: nenhum modo gamer ativo"])

    def test_status_sem_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)
            st = motor.status(rt)
            self.assertEqual(st["modo"], "normal")
            self.assertEqual(st["txid"], None)


# ------------------------------------------------------------------ texto da UI


def _perfil_ui():
    return {
        "schema": 1,
        "servicos": [
            {"nome": "DiagTrack", "amigavel": "Telemetria do Windows",
             "consequencia": "A coleta de diagnostico fica adiada.", "grupo": "A",
             "padrao": True, "revisadoEm": "2026-12", "preCheck": None},
            {"nome": "UsoSvc", "amigavel": "Atualizacoes do Windows",
             "consequencia": "Adia atualizacoes do Windows durante a sessao.",
             "grupo": "B", "padrao": False, "revisadoEm": "2026-12", "preCheck": None},
            {"nome": "WSLService", "amigavel": "Linux do Windows (WSL)",
             "consequencia": "Linux do Windows parado se nenhum container estiver ativo.",
             "grupo": "C", "padrao": False, "revisadoEm": "2026-01", "preCheck": "wsl-ocioso"},
        ],
        "programas": [
            {"nome": "chrome", "amigavel": "Google Chrome", "exe": "chrome.exe",
             "padrao": False, "foraV1": False},
            {"nome": "discord", "amigavel": "Discord", "exe": "Discord.exe",
             "padrao": False, "foraV1": False},
            {"nome": "onedrive", "amigavel": "OneDrive", "exe": "OneDrive.exe",
             "padrao": False, "foraV1": True},
        ],
    }


class TesteTextoUi(unittest.TestCase):
    def test_resumo_conta_so_marcados(self):
        import ui_texto as U
        marcado = _perfil_ui()
        marcado["servicos"][1]["padrao"] = True
        r = U.resumo_entrar(marcado)
        self.assertEqual(r["servicos"], 2)
        self.assertEqual(r["programas"], 0)

    def test_texto_erro_traduz_falha_sem_jargao(self):
        import ui_texto as U
        t = U.texto_falha({"nome": "DiagTrack", "resultado": "falhou",
                           "ultimoEstado": "STOP_PENDING", "erro": "ControlService devolveu 1052"})
        self.assertIn("Telemetria", t["titulo"])
        self.assertIn("tentar de novo", t["acao"])
        self.assertNotIn("1052", t["titulo"])
        self.assertIn("1052", t["tecnico"])

    def test_status_titulo_com_falhas(self):
        import ui_texto as U
        self.assertEqual(U.titulo_status("gamer", 0), "MODO GAMER ATIVO")
        self.assertEqual(U.titulo_status("gamer", 2), "MODO GAMER ATIVO COM FALHAS (2)")
        self.assertEqual(U.titulo_status("normal", 0), "NORMAL")

    def test_orfao_detecta_snapshot_e_backup(self):
        import ui_texto as U
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)
            self.assertIsNone(U.snapshot_orfao(rt))
            motor.salvar_snapshot(motor.novo_snapshot(), rt)
            s = U.snapshot_orfao(rt)
            self.assertEqual(s["origem"], "principal")
            (rt / "estado.json").write_text("{quebrado", encoding="utf-8")
            s2 = U.snapshot_orfao(rt)
            self.assertEqual(s2["origem"], "backup")

    def test_linhas_parados_lista_amigavel_e_tecnico(self):
        import ui_texto as U
        snap = {"itens": [
            {"tipo": "servico", "nome": "DiagTrack", "resultado": "feito"},
            {"tipo": "servico", "nome": "SysMain", "resultado": "feito"},
            {"tipo": "servico", "nome": "UsoSvc", "resultado": "falhou"},
            {"tipo": "programa", "nome": "chrome", "amigavel": "Google Chrome",
             "resultado": "feito"},
        ]}
        linhas = U.linhas_parados(snap, _perfil_ui())
        self.assertEqual(linhas[0], "Parado: Telemetria do Windows (DiagTrack)")
        self.assertTrue(any("Superfetch" in x for x in linhas))
        self.assertTrue(any("Google Chrome" in x for x in linhas))
        self.assertFalse(any("UsoSvc" in x for x in linhas))


# ------------------------------------------------------------------ programas (Fase 3)


def _proc(pid, ppid, nome, caminho, janela=0, sessao=1, criacao=1000,
          titulo="", responde=True, comando=""):
    return {"pid": pid, "ppid": ppid, "nome": nome, "caminho": caminho,
            "sessao": sessao, "criacao": criacao, "janela": janela,
            "titulo": titulo, "responde": responde, "comando": comando,
            "vivo": True}


class FakeProvider:
    """Provedor de processos falso: fecha gracioso so se responde=True."""

    def __init__(self, processos):
        self.procs = {p["pid"]: dict(p) for p in processos}
        self.forcados = []
        self.fechamentos = []

    def processos(self):
        return [{k: p[k] for k in ("pid", "ppid", "nome", "caminho", "sessao",
                                    "criacao", "janela", "titulo")}
                for p in self.procs.values() if p["vivo"]]

    def linha_de_comando(self, pid):
        return self.procs[pid]["comando"]

    def enviar_fechar(self, hwnd):
        self.fechamentos.append(hwnd)
        for p in self.procs.values():
            if p["vivo"] and p["janela"] == hwnd and p["responde"]:
                p["vivo"] = False

    def vivo(self, pid):
        p = self.procs.get(pid)
        return bool(p and p["vivo"])

    def forcar(self, pids):
        for pid in pids:
            self.forcados.append(pid)
            if pid in self.procs:
                self.procs[pid]["vivo"] = False

    def adicionar(self, p):
        self.procs[p["pid"]] = dict(p)


def _perfil_prog():
    return {
        "schema": 2,
        "servicos": [
            {"nome": "DiagTrack", "amigavel": "Telemetria do Windows",
             "consequencia": "", "grupo": "A", "padrao": True,
             "revisadoEm": "2026-12", "preCheck": None}],
        "programas": [
            {"nome": "chrome", "amigavel": "Google Chrome", "exe": "chrome.exe",
             "padrao": True, "foraV1": False},
            {"nome": "discord", "amigavel": "Discord", "exe": "Discord.exe",
             "padrao": True, "foraV1": False},
            {"nome": "onedrive", "amigavel": "OneDrive", "exe": "OneDrive.exe",
             "padrao": True, "foraV1": False},
        ],
        "selecao_programas": ["chrome.exe", "discord.exe", "onedrive.exe"],
    }


def _provider_padrao():
    return FakeProvider([
        _proc(100, 4, "chrome.exe", r"C:\Chrome\chrome.exe", janela=55,
              titulo="Nova guia",
              comando=r'"C:\Chrome\chrome.exe" --profile-dir="C:\Perfil X"'),
        _proc(101, 100, "chrome.exe", r"C:\Chrome\chrome.exe", janela=0),
        _proc(200, 4, "Discord.exe", r"C:\Discord\Discord.exe", janela=0),
        _proc(300, 4, "OneDrive.exe", r"C:\OneDrive\OneDrive.exe", janela=0),
    ])


class TesteProgramasFake(unittest.TestCase):
    def test_capturar_selecao_inclui_bandeja(self):
        provider = _provider_padrao()
        itens = motor.capturar_programas(_perfil_prog(), provider)
        por_nome = {i["nome"]: i for i in itens}
        # selecao nova: OneDrive entra (sem janela, fecha com confirmacao)
        self.assertIn("onedrive", por_nome)
        self.assertTrue(por_nome["onedrive"]["semJanela"])
        self.assertTrue(por_nome["discord"]["semJanela"])
        self.assertEqual(por_nome["discord"]["resultado"], "planejado")
        chrome = por_nome["chrome"]
        self.assertEqual(chrome["pid"], 100)
        self.assertIn(101, chrome["arvore"])
        # o caminho com espaco fica num token so (regra Windows de aspas)
        self.assertEqual(chrome["args"], ["--profile-dir=C:\\Perfil X"])
        self.assertTrue(any("Perfil X" in a for a in chrome["args"]))

    def test_fechar_gracioso(self):
        provider = _provider_padrao()
        snap = {"itens": motor.capturar_programas(_perfil_prog(), provider)}
        motor.fechar_programas(snap, provider, espera_s=0.5, intervalo_s=0.05)
        chrome = [i for i in snap["itens"] if i["nome"] == "chrome"][0]
        self.assertEqual(chrome["resultado"], "feito")
        self.assertFalse(provider.vivo(100))
        self.assertEqual(provider.forcados, [])

    def test_identidade_trocada_bloqueia_fechamento(self):
        provider = _provider_padrao()
        snap = {"itens": motor.capturar_programas(_perfil_prog(), provider)}
        provider.procs[100]["caminho"] = r"C:\Outro\chrome.exe"
        confirmou = []

        def confirmar(item):
            confirmou.append(item["nome"])
            return False

        motor.fechar_programas(snap, provider, confirmar_forca=confirmar,
                               espera_s=0.5, intervalo_s=0.05)
        chrome = [i for i in snap["itens"] if i["nome"] == "chrome"][0]
        self.assertEqual(chrome["resultado"], "falhou")
        self.assertTrue(provider.vivo(100))
        self.assertEqual(provider.fechamentos, [])
        # so os de bandeja chegam na confirmacao; o trocado nao
        self.assertNotIn("chrome", confirmou)

    def test_forca_so_com_sim(self):
        provider = _provider_padrao()
        provider.procs[100]["responde"] = False
        snap = {"itens": motor.capturar_programas(_perfil_prog(), provider)}
        motor.fechar_programas(snap, provider, confirmar_forca=lambda i: False,
                               espera_s=0.4, intervalo_s=0.05)
        chrome = [i for i in snap["itens"] if i["nome"] == "chrome"][0]
        self.assertEqual(chrome["resultado"], "falhou")
        self.assertEqual(provider.forcados, [])

        provider2 = _provider_padrao()
        provider2.procs[100]["responde"] = False
        snap2 = {"itens": motor.capturar_programas(_perfil_prog(), provider2)}
        motor.fechar_programas(snap2, provider2, confirmar_forca=lambda i: True,
                               espera_s=0.4, intervalo_s=0.05)
        chrome2 = [i for i in snap2["itens"] if i["nome"] == "chrome"][0]
        self.assertEqual(chrome2["resultado"], "feito")
        self.assertIn(100, provider2.forcados)
        self.assertIn(101, provider2.forcados)

    def test_nao_estava_aberto_nao_relanca(self):
        provider = _provider_padrao()
        perfil = _perfil_prog()
        perfil["selecao_programas"] = ["firefox.exe"]
        itens = motor.capturar_programas(perfil, provider)
        self.assertEqual(itens[0]["resultado"], "feito")
        self.assertEqual(itens[0]["nota"], "nao estava aberto")
        lancou = []
        notas = motor.reabrir_programas(itens, provider,
                                        lancador=lambda c, a: lancou.append(c),
                                        espera_s=0.3)
        self.assertEqual(lancou, [])
        self.assertEqual(notas, [])

    def test_reabrir_confere_janela_ou_segundo_plano(self):
        provider = _provider_padrao()
        snap = {"itens": motor.capturar_programas(_perfil_prog(), provider)}
        motor.fechar_programas(snap, provider, espera_s=0.5, intervalo_s=0.05)

        def lancar_com_janela(caminho, args):
            provider.adicionar(_proc(900, 4, "chrome.exe", caminho, janela=777))

        notas = motor.reabrir_programas(snap["itens"], provider,
                                        lancador=lancar_com_janela, espera_s=2.0)
        # o rotulo vem do titulo da janela ("Nova guia"), nao do nome do perfil
        self.assertTrue(any("reaberto" in n for n in notas), notas)

        provider2 = _provider_padrao()
        snap2 = {"itens": motor.capturar_programas(_perfil_prog(), provider2)}
        motor.fechar_programas(snap2, provider2, espera_s=0.5, intervalo_s=0.05)
        notas2 = motor.reabrir_programas(snap2["itens"], provider2,
                                         lancador=lambda c, a: None, espera_s=0.4)
        self.assertTrue(any("segundo plano" in n for n in notas2), notas2)

    def test_entrar_sair_com_programa(self):
        provider = _provider_padrao()
        scm = FakeScm({"DiagTrack": {"estado": "RUNNING", "aceitaStop": True}})
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)

            def acao_parar(_):
                motor.parar_servicos(motor._tx_atual, motor._tx_nomes, scm, espera_s=1.0)
                motor.salvar_snapshot(motor._tx_atual, rt)

            motor.entrar(rt, _perfil_prog(), RunnerFalso(acao_parar), espera_s=1.0,
                         raiz=Path(__file__).parent, provider=provider,
                         espera_prog_s=0.5)
            snap = motor.carregar_snapshot(rt)
            por_nome = {i["nome"]: i for i in snap["itens"]}
            self.assertEqual(por_nome["chrome"]["resultado"], "feito")
            self.assertEqual(por_nome["discord"]["resultado"], "falhou")
            # OneDrive entrou na selecao nova: sem janela, sem confirmacao
            # fica aberto (falhou), nao some do snapshot
            self.assertEqual(por_nome["onedrive"]["resultado"], "falhou")
            self.assertTrue(por_nome["onedrive"]["semJanela"])
            self.assertFalse(provider.vivo(100))
            self.assertTrue(provider.vivo(300))
            self.assertEqual(scm.estado("DiagTrack"), "STOPPED")

            def lancar(caminho, args):
                provider.adicionar(_proc(900, 4, "chrome.exe", caminho, janela=777))

            def acao_religar(_):
                return motor.religar_servicos(motor._tx_itens, scm, espera_s=1.0)

            notas = motor.sair(rt, RunnerFalso(acao_religar), provider=provider,
                               lancador=lancar, espera_reabertura_s=2.0)
            self.assertEqual(scm.estado("DiagTrack"), "RUNNING")
            self.assertTrue(any("reaberto" in n for n in notas), notas)
            self.assertFalse(motor.snapshot_ativo(rt))


class TesteJanelaRola(unittest.TestCase):
    def test_personalizar_rola_sem_estourar_a_tela(self):
        import tkinter as tk
        try:
            import janela
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"janela indisponivel: {exc}")
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)
            try:
                app = janela.JanelaGamer(Path(__file__).parent, rt,
                                         lambda acao: {}, _perfil_ui())
            except tk.TclError as exc:
                self.skipTest(f"sem display: {exc}")
            try:
                app.geometry("560x860")
                app._alternar_personalizar()
                # espera a descoberta voltar (WMI frio demora) - sem ela a
                # lista so tem servicos e ainda cabe sem rolar
                import time as _time
                fim = _time.time() + 20
                while _time.time() < fim:
                    app.update()
                    _time.sleep(0.2)
                    if getattr(app, "_rolagem_max", 0) > 0:
                        break
                app.update_idletasks()
                app.update()
                altura_janela = app.winfo_height()
                altura_tela = app.winfo_screenheight()
                # interface nova: UM canvas, lista clipada dentro dele.
                # estourar = janela acima da tela; rolar = _rolagem_max > 0.
                app._desenhar()
                app.update_idletasks()
                self.assertLessEqual(altura_janela, altura_tela)
                self.assertGreater(getattr(app, "_rolagem_max", 0), 0)
                # servicos do topo continuam desenhaveis apos abrir
                self.assertTrue(app._pers_aberto)
            finally:
                app.destroy()


if __name__ == "__main__":
    unittest.main(verbosity=2)
