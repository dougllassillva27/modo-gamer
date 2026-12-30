# -*- coding: utf-8 -*-
"""Motor do Modo Gamer: servicos, processos, snapshot.

Fase 1 implementada (fundacao): snapshot atomico com backup, txid em log,
validacao de perfil com lista dura de nunca-parar, leitura de RAM livre.
Servicos SCM e processos entram nos ciclos seguintes (mesmo arquivo).
"""
from __future__ import annotations

import ctypes
import datetime
import json
import os
import re
import secrets
import time
from pathlib import Path

SCHEMA_SNAPSHOT = 1
SCHEMA_PERFIL = 2

GRUPOS_VALIDOS = {"A", "B", "C"}
_RE_REVISAO = re.compile(r"^(\d{4})-(\d{2})$")
_RE_EXE = re.compile(r"^[\w\-. ]+\.exe$", re.IGNORECASE)

# Lista dura: o motor recusa parar estes servicos mesmo se o perfil pedir.
NUNCA_PARAR = {
    "rpcss", "dcomlaunch", "plugplay", "power", "lsm", "eventlog", "bfe",
    "mpssvc", "dhcp", "dnscache", "wcmsvc", "nsi", "schedule", "profsvc",
    "usermanager", "audiosrv", "audioendpointbuilder", "winmgmt", "samss",
    "gpsvc", "cryptsvc", "coremessagingregistrar", "brokerinfrastructure",
    "appinfo", "fontcache", "themes", "staterepository", "camsvc", "cdpsvc",
    "installservice", "vaultsvc", "hidserv", "shellhwetection",
    "securityhealthservice", "wscsvc", "mdcoresvc", "windefend", "sense",
    "wdnissvc",
    # cluster de rede/virtualizacao: parar aqui derruba o Default Switch
    # e pode pendurar o entrar (medido em 30/12/2026)
    "hns", "vmcompute", "vmms", "vmsp", "wslservice", "lxssmanager",
    "hvhost", "vmickvpexchange", "vmicguestinterface", "vmicshutdown",
    "vmictimesync", "vmicvss", "vmicrdv", "vmicvmsession",
}

# Keep-list: programas que o perfil nunca pode mandar fechar (lista do dono).
KEEP_LIST_EXES = {
    "hydra neo.exe", "autohotkey.exe", "autohotkey64.exe", "autohotkeyu64.exe",
    "msiafterburner.exe", "rtss.exe", "ghelper.exe", "tailscale.exe",
    "tailscale-ipn.exe",
}

# Sistema/sessao: fechar quebraria a propria sessao grafica. Nem aparece na
# lista de descoberta, e o motor recusa se a selecao for editada a mao.
PROTEGIDOS_EXES = KEEP_LIST_EXES | {
    "idle", "system", "registry", "smss.exe", "csrss.exe", "wininit.exe",
    "winlogon.exe", "services.exe", "lsass.exe", "svchost.exe", "dwm.exe",
    "explorer.exe", "conhost.exe", "fontdrvhost.exe", "sihost.exe",
    "ctfmon.exe", "runtimebroker.exe", "searchhost.exe",
    "searchprotocolhost.exe", "searchfilterhost.exe", "startmenuexperiencehost.exe",
    "shellexperiencehost.exe", "textinputhost.exe", "applicationframehost.exe",
    "systemsettings.exe", "csrss.exe", "sppsvc.exe", "trustedinstaller.exe",
    "vssvc.exe", "mpcmdrun.exe", "nissrv.exe", "securityhealthservice.exe",
    "securityhealthsystray.exe", "msascuil.exe",
    # contrapartidas em exe de servicos parados pelo helper: o servico para
    # primeiro e o processo sai junto; fechar por programa so gera
    # identidade divergente (medido em 30/12/2026)
    "anydesk.exe", "filesynchelper.exe", "officeclicktorun.exe",
    "googlechromecredentialprovider.exe",
    # Credential Guard / processos isolados criticos: terminar qualquer um
    # destes derruba o Windows com BSOD 0xEF (medido em 30/12/2026)
    "lsaiso.exe", "ngciso.exe",
    # contrapartidas em exe de servicos que ja estao na lista dura
    "mpdefendercoreservice.exe", "msmpeng.exe",
    # sessao de entrada e overlay: fechar quebra ponteiro/teclado/sessao
    # grafica (medido em 30/12/2026: ponteiro sumiu com o overlay Intel fora)
    "taskmgr.exe", "quicklook.exe", "wscript.exe", "cscript.exe",
    "igfxem.exe", "igfxcuiservice.exe", "igfxtray.exe", "igfxpersist.exe",
    "intelgraphicssoftware.service.exe", "ashotplugctrl.exe",
    "asmonitorcontrol.exe",
    "dllhost.exe", "rundll32.exe", "consent.exe", "credentialuibroker.exe",
    "logonui.exe", "fontdrvhost.exe", "audiodg.exe", "spoolss.exe",
    "searchindexer.exe", "searchprotocolhost.exe", "searchfilterhost.exe",
    # cluster WSL/Hyper-V: fora da lista de programas tambem (parar derruba
    # o Default Switch e pode pendurar o entrar; medido em 30/12/2026)
    "vmcompute.exe", "vmms.exe", "vmsp.exe", "vmwp.exe", "vmspvss.exe",
    "wslservice.exe", "wslhost.exe", "wsl.exe", "bash.exe", "lxssmanager.exe",
    "console.exe", "hvhost.exe", "vmicsvc.exe", "vmictimesync.exe",
    "vmicguestinterface.exe", "vmickvpexchange.exe", "vmicshutdown.exe",
    "vmicvss.exe", "vmicrdv.exe", "hnssvc.exe", "hns.exe",
}

MESES_PARA_VENCER = 6


def nome_runtime() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "ModoGamer"


def _revisao_ok(valor: str) -> bool:
    m = _RE_REVISAO.match(valor or "")
    if not m:
        return False
    ano, mes = int(m.group(1)), int(m.group(2))
    return 2000 <= ano <= 2100 and 1 <= mes <= 12


def item_vencido(revisado_em: str, hoje: tuple[int, int] | None = None) -> bool:
    """True se a revisao do item passou de 6 meses (design sec. 2.2)."""
    if not _revisao_ok(revisado_em):
        return True
    ano, mes = int(revisado_em[:4]), int(revisado_em[5:7])
    if hoje is None:
        agora = datetime.date.today()
        hoje = (agora.year, agora.month)
    idade_meses = (hoje[0] - ano) * 12 + (hoje[1] - mes)
    return idade_meses > MESES_PARA_VENCER


def validar_perfil(perfil) -> tuple[bool, list[str], dict | None]:
    """Valida o perfil de runtime. Servico da lista dura ou programa da
    keep-list/protegidos derruba o perfil inteiro (design sec. 4 e 5 RS8).

    Schema 2: 'programas' virou selecao do dono por exe (descoberta na tela).
    Perfil schema 1 (lista fechada antiga) e aceito lendo so as marcacoes.
    """
    erros: list[str] = []
    if not isinstance(perfil, dict):
        return False, ["perfil nao e um objeto JSON"], None
    schema = perfil.get("schema")
    if schema not in (1, SCHEMA_PERFIL):
        erros.append(f"schema do perfil invalido: {schema!r}")
    servicos = perfil.get("servicos")
    if not isinstance(servicos, list) or not servicos:
        erros.append("lista 'servicos' ausente ou vazia")
        servicos = []
    vistos: set[str] = set()
    limpos: list[dict] = []
    for s in servicos:
        if not isinstance(s, dict):
            erros.append(f"item de servico nao e objeto: {s!r}")
            continue
        nome = str(s.get("nome", "")).strip()
        chave = nome.lower()
        if not nome:
            erros.append("servico sem nome")
            continue
        if chave in vistos:
            erros.append(f"servico duplicado: {nome}")
            continue
        vistos.add(chave)
        if chave in NUNCA_PARAR:
            erros.append(f"servico na lista dura de nunca parar: {nome}")
        if s.get("grupo") not in GRUPOS_VALIDOS:
            erros.append(f"grupo invalido em {nome}: {s.get('grupo')!r}")
        if not _revisao_ok(str(s.get("revisadoEm", ""))):
            erros.append(f"revisadoEm invalido em {nome}: {s.get('revisadoEm')!r}")
        if not str(s.get("amigavel", "")).strip():
            erros.append(f"sem nome amigavel: {nome}")
        limpos.append({
            "nome": nome,
            "amigavel": str(s.get("amigavel", nome)),
            "consequencia": str(s.get("consequencia", "")),
            "grupo": s.get("grupo"),
            "padrao": bool(s.get("padrao", False)),
            "revisadoEm": str(s.get("revisadoEm", "")),
            "preCheck": s.get("preCheck"),
        })
    selecao = _selecao_de(perfil)  # exe(lower) -> True (fechar no modo gamer)
    limpos_prog: list[dict] = []
    for exe_chave in sorted(selecao):
        if "\\" in exe_chave or "/" in exe_chave or ":" in exe_chave:
            erros.append(f"exe invalido na selecao (so nome, sem caminho): {exe_chave!r}")
            continue
        if exe_chave in PROTEGIDOS_EXES:
            erros.append(f"programa protegido nao pode fechar: {exe_chave}")
            continue
        # nome amigavel sai do perfil antigo quando existir; senao, do exe
        rotulo = exe_chave
        for p in (perfil.get("programas") or []):
            if isinstance(p, dict) and str(p.get("exe", "")).lower() == exe_chave:
                rotulo = str(p.get("amigavel") or p.get("nome") or exe_chave)
                break
        limpos_prog.append({
            "nome": exe_chave[:-4] if exe_chave.endswith(".exe") else exe_chave,
            "amigavel": rotulo,
            "exe": exe_chave,
            "padrao": True,
            "foraV1": False,
        })
    if erros:
        return False, erros, None
    limpo = {"schema": SCHEMA_PERFIL, "servicos": limpos,
             "programas": limpos_prog,
             "selecao_programas": sorted(selecao)}
    return True, [], limpo


def _selecao_de(perfil: dict) -> set[str]:
    """Exes (lower) que o dono marcou para fechar. Aceita a selecao nova
    ('selecao_programas') e a lista antiga ('programas' com padrao)."""
    sel: set[str] = set()
    nova = perfil.get("selecao_programas")
    if isinstance(nova, list):
        for item in nova:
            exe = str(item).strip().lower()
            if exe:
                sel.add(exe)
        return sel
    for p in (perfil.get("programas") or []):
        if isinstance(p, dict) and p.get("padrao"):
            exe = str(p.get("exe", "")).strip().lower()
            if exe and not p.get("foraV1"):
                sel.add(exe)
    return sel


def _ler_json_seguro(caminho: Path):
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except Exception:
        return None


def garantir_perfil_runtime(raiz: Path, runtime: Path) -> tuple[dict, str, str]:
    """Devolve (perfil, origem, aviso). Ordem: runtime valido manda;
    invalido cai para a seed do repo com aviso; seed invalida e erro duro."""
    runtime.mkdir(parents=True, exist_ok=True)
    destino = runtime / "perfis.json"
    if destino.exists():
        dados = _ler_json_seguro(destino)
        ok, _, limpo = validar_perfil(dados)
        if ok:
            return limpo, "runtime", ""
        aviso = "perfil de runtime invalido, voltando para a copia do projeto"
    else:
        aviso = ""
    seed = _ler_json_seguro(raiz / "perfis.json")
    ok, erros, limpo = validar_perfil(seed)
    if not ok:
        raise ValueError(f"perfis.json do projeto invalido: {erros}")
    destino.write_text(json.dumps(limpo, ensure_ascii=False, indent=2),
                       encoding="utf-8")
    return limpo, "seed", aviso


# ---------------------------------------------------------------- snapshot

def novo_snapshot() -> dict:
    return {
        "schema": SCHEMA_SNAPSHOT,
        "txid": secrets.token_hex(8),
        "criadoEm": datetime.datetime.now().isoformat(timespec="seconds"),
        "modo": None,
        "itens": [],
    }


def _escrever_atomico(dados: dict, destino: Path) -> None:
    tmp = destino.with_suffix(".tmp.json")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    os.replace(tmp, destino)


def salvar_snapshot(snap: dict, runtime: Path) -> None:
    """Grava com backup: o principal e substituido atomicamente e a copia de
    seguranca guarda a mesma gravacao boa (mesmo txid). Assim, corrompeu o
    principal depois de qualquer salvamento, o bak recupera a transacao
    corrente. O txid vai para o log append-only (design sec. 0.4 e 9 item 7)."""
    runtime.mkdir(parents=True, exist_ok=True)
    principal = runtime / "estado.json"
    _escrever_atomico(snap, principal)
    _escrever_atomico(snap, runtime / "estado.bak.json")
    _registrar_log(runtime, f"snapshot salvo txid={snap['txid']} modo={snap.get('modo')}")


def txids_do_log(runtime: Path) -> list[str]:
    """Todos os txid na ordem em que foram gravados no log."""
    log = runtime / "modo-gamer.log"
    if not log.exists():
        return []
    achados = []
    for linha in log.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.search(r"txid=([0-9a-f]+)", linha)
        if m:
            achados.append(m.group(1))
    return achados


def _registrar_log(runtime: Path, mensagem: str) -> None:
    runtime.mkdir(parents=True, exist_ok=True)
    carimbo = datetime.datetime.now().isoformat(timespec="seconds")
    with open(runtime / "modo-gamer.log", "a", encoding="utf-8") as arq:
        arq.write(f"{carimbo} {mensagem}\n")


def registrar_log(runtime: Path, mensagem: str) -> None:
    _registrar_log(runtime, mensagem)


def ultimo_txid_log(runtime: Path) -> str | None:
    log = runtime / "modo-gamer.log"
    if not log.exists():
        return None
    ultimo = None
    for linha in log.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.search(r"txid=([0-9a-f]+)", linha)
        if m:
            ultimo = m.group(1)
    return ultimo


def _snapshot_valido(dados) -> bool:
    return (isinstance(dados, dict)
            and dados.get("schema") == SCHEMA_SNAPSHOT
            and isinstance(dados.get("txid"), str)
            and isinstance(dados.get("itens"), list))


def carregar_snapshot(runtime: Path) -> dict | None:
    dados = _ler_json_seguro(runtime / "estado.json")
    return dados if _snapshot_valido(dados) else None


def carregar_com_recuperacao(runtime: Path) -> tuple[dict | None, str, str]:
    """Principal valido -> ('principal'). Corrompido -> tenta o backup, que
    so e aceito se o txid estiver entre os ultimos dois do log: o corrente
    (gravacao unica) ou o anterior (corrupcao apos a segunda gravacao).
    Design sec. 9 item 7."""
    snap = carregar_snapshot(runtime)
    if snap is not None:
        return snap, "principal", ""
    principal = runtime / "estado.json"
    bak = runtime / "estado.bak.json"
    if not principal.exists() and not bak.exists():
        return None, "nenhum", "nenhum snapshot encontrado"
    if bak.exists():
        dados = _ler_json_seguro(bak)
        recentes = set(txids_do_log(runtime)[-2:])
        if _snapshot_valido(dados) and dados["txid"] in recentes:
            return dados, "backup", "arquivo principal corrompido, usando a copia de seguranca"
    return None, "nenhum", "snapshot corrompido e copia de seguranca nao confere com o log"


def snapshot_ativo(runtime: Path) -> bool:
    return carregar_snapshot(runtime) is not None


def apagar_snapshot(runtime: Path) -> None:
    for nome in ("estado.json", "estado.bak.json"):
        alvo = runtime / nome
        if alvo.exists():
            alvo.unlink()


# ------------------------------------------------------------------- memoria

class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def ram_livre_gb() -> float:
    """RAM fisica livre via GlobalMemoryStatusEx (design R12)."""
    st = _MemoryStatus()
    st.dwLength = ctypes.sizeof(_MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        raise OSError("GlobalMemoryStatusEx falhou")
    return st.ullAvailPhys / (1024 ** 3)


# ------------------------------------------------------------------ servicos SCM
#
# Estruturas do SCM (advapi32). EnumServicesStatusExA com level 0 devolve
# ENUM_SERVICE_STATUS_PROCESS; dependentes via QueryServiceConfig2A
# (info level 1 = SERVICE_CONFIG_REQUIRED_PRIVILEGES_INFO, lpBuffer e uma
# string lpDependencies com lista dupla-nula de nomes).

SERVICE_STOPPED = 1
SERVICE_START_PENDING = 2
SERVICE_STOP_PENDING = 3
SERVICE_RUNNING = 4
SERVICE_CONTINUE_PENDING = 5
SERVICE_PAUSE_PENDING = 6
SERVICE_PAUSED = 7

ESTADO_POR_CODIGO = {
    SERVICE_STOPPED: "STOPPED",
    SERVICE_START_PENDING: "START_PENDING",
    SERVICE_STOP_PENDING: "STOP_PENDING",
    SERVICE_RUNNING: "RUNNING",
    SERVICE_CONTINUE_PENDING: "CONTINUE_PENDING",
    SERVICE_PAUSE_PENDING: "PAUSE_PENDING",
    SERVICE_PAUSED: "PAUSED",
}

SERVICE_ACCEPT_STOP = 0x00000001
SERVICE_WIN32_OWN_PROCESS = 0x10
SERVICE_WIN32_SHARE_PROCESS = 0x20
SERVICE_CONTROL_STOP = 0x00000001
SC_MANAGER_ENUMERATE_SERVICE = 0x0004
SC_MANAGER_ALL_ACCESS = 0xF003F
SERVICE_QUERY_CONFIG = 0x0001
SERVICE_QUERY_STATUS = 0x0004
SERVICE_START = 0x0010
SERVICE_STOP = 0x0020
SERVICE_ENUMERATE_DEPENDENTS = 0x0008

ERROR_SERVICE_NOT_ACTIVE = 1062
ERROR_SERVICE_ALREADY_RUNNING = 1056
ERROR_INSUFFICIENT_BUFFER = 122


class _ServiceStatus(ctypes.Structure):
    _fields_ = [
        ("dwServiceType", ctypes.c_ulong),
        ("dwCurrentState", ctypes.c_ulong),
        ("dwControlsAccepted", ctypes.c_ulong),
        ("dwWin32ExitCode", ctypes.c_ulong),
        ("dwServiceSpecificExitCode", ctypes.c_ulong),
        ("dwCheckPoint", ctypes.c_ulong),
        ("dwWaitHint", ctypes.c_ulong),
    ]


class _EnumEntry(ctypes.Structure):
    _fields_ = [
        ("lpServiceName", ctypes.c_char_p),
        ("lpDisplayName", ctypes.c_char_p),
        ("ServiceStatus", _ServiceStatus),
    ]


class ScmReal:
    """Cliente SCM minimo via ctypes. Cada metodo abre e fecha seus handles.

    Assinaturas com restype/argtypes explicitos: sem isso o ctypes devolve
    handles de 64 bits truncados para int e a chamada seguinte le handle 0.
    """

    def __init__(self):
        self._adv = ctypes.windll.advapi32
        self._kernel = ctypes.windll.kernel32
        vp = ctypes.c_void_p
        ul = ctypes.c_ulong
        ws = ctypes.c_wchar_p
        self._adv.OpenSCManagerW.restype = vp
        self._adv.OpenSCManagerW.argtypes = [ws, ws, ul]
        self._adv.OpenServiceW.restype = vp
        self._adv.OpenServiceW.argtypes = [vp, ws, ul]
        self._adv.CloseServiceHandle.restype = ctypes.c_bool
        self._adv.CloseServiceHandle.argtypes = [vp]
        self._adv.QueryServiceStatus.restype = ctypes.c_bool
        self._adv.QueryServiceStatus.argtypes = [vp, ctypes.POINTER(_ServiceStatus)]
        self._adv.ControlService.restype = ctypes.c_bool
        self._adv.ControlService.argtypes = [vp, ul, ctypes.POINTER(_ServiceStatus)]
        self._adv.StartServiceW.restype = ctypes.c_bool
        self._adv.StartServiceW.argtypes = [vp, ul, ctypes.c_void_p]
        self._adv.EnumDependentServicesW.restype = ctypes.c_bool
        self._adv.EnumDependentServicesW.argtypes = [
            vp, ul, ctypes.c_void_p, ul, ctypes.POINTER(ctypes.c_char_p),
            ctypes.POINTER(ul), ctypes.POINTER(ul)]
        self._adv.QueryServiceConfigW.restype = ctypes.c_bool
        self._adv.QueryServiceConfigW.argtypes = [
            vp, vp, ul, ctypes.POINTER(ul)]

    # ---------------------------------------------------------- internos
    def _abrir_sc_manager(self):
        h = self._adv.OpenSCManagerW(None, None, SC_MANAGER_ENUMERATE_SERVICE)
        if not h:
            raise OSError(ctypes.get_last_error(),
                          "OpenSCManager falhou")
        return h

    def _abrir_servico(self, nome, acesso):
        mgr = self._abrir_sc_manager()
        try:
            h = self._adv.OpenServiceW(mgr, nome, acesso)
            if not h:
                raise OSError(ctypes.get_last_error(),
                              f"OpenService({nome}) falhou")
            return h
        finally:
            self._adv.CloseServiceHandle(mgr)

    def _fechar(self, h):
        if h:
            self._adv.CloseServiceHandle(h)

    # ---------------------------------------------------------- leituras
    def estado(self, nome):
        h = self._abrir_servico(nome, SERVICE_QUERY_STATUS)
        try:
            st = _ServiceStatus()
            if not self._adv.QueryServiceStatus(h, ctypes.byref(st)):
                raise OSError(ctypes.get_last_error(),
                              f"QueryServiceStatus({nome}) falhou")
            return ESTADO_POR_CODIGO.get(st.dwCurrentState,
                                          f"STATE_{st.dwCurrentState}")
        finally:
            self._fechar(h)

    def aceita_stop(self, nome):
        h = self._abrir_servico(nome, SERVICE_QUERY_STATUS)
        try:
            st = _ServiceStatus()
            if not self._adv.QueryServiceStatus(h, ctypes.byref(st)):
                raise OSError(ctypes.get_last_error(),
                              f"QueryServiceStatus({nome}) falhou")
            return bool(st.dwControlsAccepted & SERVICE_ACCEPT_STOP)
        finally:
            self._fechar(h)

    def dependentes_de(self, nome):
        """Dependentes diretos via EnumDependentServicesW (design sec. 3.3)."""
        h = self._abrir_servico(nome, SERVICE_ENUMERATE_DEPENDENTS)
        try:
            return self._ler_dependentes(h)
        finally:
            self._fechar(h)

    def _ler_dependentes(self, h):
        self._adv.EnumDependentServicesW.restype = ctypes.c_bool
        buf = ctypes.c_char_p()
        precisa = ctypes.c_ulong(0)
        servicos_ret = ctypes.c_ulong(0)
        # EnumDependentServicesW expoe o tamanho necessario na primeira chamada
        self._adv.EnumDependentServicesW(
            h, 0, None, 0, ctypes.byref(buf), ctypes.byref(precisa),
            ctypes.byref(servicos_ret))
        if precisa.value == 0:
            return []
        dados = (ctypes.c_char * precisa.value)()
        # buffer real e _EnumEntry[]; passamos o ponteiro cru
        ponteiro = ctypes.cast(dados, ctypes.POINTER(_EnumEntry))
        ok = self._adv.EnumDependentServicesW(
            h, 0, ponteiro, precisa.value, ctypes.byref(buf),
            ctypes.byref(precisa), ctypes.byref(servicos_ret))
        if not ok:
            raise OSError(ctypes.get_last_error(),
                          "EnumDependentServices falhou")
        nomes = []
        for i in range(servicos_ret.value):
            bruto = ponteiro[i].lpServiceName
            if bruto:
                nomes.append(bruto.decode("utf-8", "replace"))
        return nomes

    def bases_de(self, nome):
        """Bases das quais o servico depende (QueryServiceConfigW).

        Dependencias vivem no QUERY_SERVICE_CONFIGW (sem informacao extra);
        o info level 1 e SERVICE_CONFIG_DESCW (descricao), nao dependencias.
        Duas passadas: buffer nulo revela o tamanho; o ponteiro
        lpDependencies ja vem absoluto dentro do buffer.
        """
        h = self._abrir_servico(nome, SERVICE_QUERY_CONFIG)
        try:
            precisa = ctypes.c_ulong(0)
            self._adv.QueryServiceConfigW(h, None, 0, ctypes.byref(precisa))
            tamanho = max(precisa.value, ctypes.sizeof(_ExtrairDeps))
            buf = ctypes.create_string_buffer(tamanho)
            ok = self._adv.QueryServiceConfigW(
                h, buf, tamanho, ctypes.byref(precisa))
            if not ok:
                raise OSError(ctypes.get_last_error(),
                              f"QueryServiceConfig({nome}) falhou")
            deps = ctypes.cast(buf, ctypes.POINTER(_ExtrairDeps)).contents
            if not deps.lpDependencies:
                return []
            texto = ctypes.wstring_at(deps.lpDependencies)
            return [n for n in texto.split("\x00") if n]
        finally:
            self._fechar(h)

    # ---------------------------------------------------------- accoes
    def parar(self, nome):
        """Unico STOP sem dependentes. Devolve (ok, codigo_erro, estado)."""
        h = self._abrir_servico(nome, SERVICE_STOP | SERVICE_QUERY_STATUS)
        try:
            st = _ServiceStatus()
            if not self._adv.ControlService(h, SERVICE_CONTROL_STOP,
                                            ctypes.byref(st)):
                erro = ctypes.get_last_error()
                return (False, erro,
                        ESTADO_POR_CODIGO.get(st.dwCurrentState))
            return (True, 0, ESTADO_POR_CODIGO.get(st.dwCurrentState))
        finally:
            self._fechar(h)

    def parar_com_dependentes(self, nome):
        """STOP com dependentes (o SCM para a arvore inteira na ordem)."""
        h = self._abrir_servico(nome, SERVICE_STOP | SERVICE_QUERY_STATUS)
        try:
            st = _ServiceStatus()
            ok = self._adv.ControlService(h, SERVICE_CONTROL_STOP,
                                          ctypes.byref(st))
            if not ok:
                return (False, ctypes.get_last_error(),
                        ESTADO_POR_CODIGO.get(st.dwCurrentState))
            return (True, 0, ESTADO_POR_CODIGO.get(st.dwCurrentState))
        finally:
            self._fechar(h)

    def iniciar(self, nome):
        h = self._abrir_servico(nome, SERVICE_START | SERVICE_QUERY_STATUS)
        try:
            ok = self._adv.StartServiceW(h, 0, None)
            if not ok:
                erro = ctypes.get_last_error()
                if erro == ERROR_SERVICE_ALREADY_RUNNING:
                    return (True, 0, "RUNNING")
                return (False, erro, None)
            return (True, 0, "RUNNING")
        finally:
            self._fechar(h)


class _ExtrairDeps(ctypes.Structure):
    """QUERY_SERVICE_CONFIGW - so o campo lpDependencies e lido."""
    _fields_ = [
        ("dwServiceType", ctypes.c_ulong),
        ("dwStartType", ctypes.c_ulong),
        ("dwErrorControl", ctypes.c_ulong),
        ("lpBinaryPathName", ctypes.c_wchar_p),
        ("lpLoadOrderGroup", ctypes.c_wchar_p),
        ("dwTagId", ctypes.c_ulong),
        ("lpDependencies", ctypes.c_wchar_p),
        ("lpServiceStartName", ctypes.c_wchar_p),
        ("lpDisplayName", ctypes.c_wchar_p),
    ]


def _esperar_estado(scm, nome, alvo, timeout_s, intervalo_s=0.5):
    """Espera ate o estado alvo ou timeout. Devolve (atingiu, ultimo_estado)."""
    fim = time.monotonic() + timeout_s
    ultimo = None
    while True:
        try:
            ultimo = scm.estado(nome)
        except Exception:
            ultimo = None
        if ultimo == alvo:
            return True, ultimo
        if time.monotonic() >= fim:
            return False, ultimo
        time.sleep(intervalo_s)


def _aresta_dependentes(scm, nomes):
    """Fecha nomes com dependentes (diretos e transitivos) lendo do SCM vivo."""
    todos: dict[str, str] = {}
    fila = list(nomes)
    vistos = set()
    while fila:
        atual = fila.pop(0)
        if atual in vistos:
            continue
        vistos.add(atual)
        todos[atual] = scm.estado(atual)
        try:
            deps = scm.dependentes_de(atual)
        except Exception:
            deps = []
        for d in deps:
            if d not in vistos:
                fila.append(d)
    return todos


def _ordem_parada(scm, grupo):
    """Dependente primeiro, base depois (grafo aciclico via DFS)."""
    ordem: list[str] = []
    vistos: set[str] = set()

    def visita(n):
        if n in vistos:
            return
        vistos.add(n)
        for d in scm.dependentes_de(n):
            visita(d)
        ordem.append(n)

    for n in grupo:
        visita(n)
    return ordem


def parar_servicos(snap: dict, nomes: list[str], scm, espera_s: float = 10.0) -> dict:
    """Para os servicos nomeados atualizando snap['itens'] in-place.

    Regras (design sec. 3.3): dependencia lida do SCM vivo segundos antes;
    dependente para antes da base; transicao com timeout; base nao para se
    o dependente falhou; estado dos dependentes entra no snapshot antes do
    STOP do ramo; StartType nunca e alterado.
    """
    por_nome = {i["nome"]: i for i in snap["itens"]}
    # leitura viva: estado atual + dependentes transitivos de todos os nomes
    estados = {}
    for n in nomes:
        try:
            estados.update(_aresta_dependentes(scm, [n]))
        except Exception:
            estados[n] = None
    resultado_por_nome: dict[str, dict] = {}
    falhou = False
    for nome in nomes:
        item = por_nome.get(nome)
        if nome.lower() in NUNCA_PARAR:
            if item is not None:
                item["resultado"] = "recusado"
                item["nota"] = "servico protegido pelo motor"
            resultado_por_nome[nome] = {"ok": False}
            continue
        estado_atual = estados.get(nome)
        if estado_atual == "STOPPED":
            if item is not None:
                item["estadoAnterior"] = "STOPPED"
                item["resultado"] = "feito"
                item["nota"] = "ja estava parado"
            resultado_por_nome[nome] = {"ok": True}
            continue
        if estado_atual is None:
            if item is not None:
                item["resultado"] = "falhou"
                item["erro"] = "servico nao encontrado"
            resultado_por_nome[nome] = {"ok": False}
            falhou = True
            continue
        # ramo: dependentes transitivos (so os que estao rodando param junto)
        deps = _aresta_dependentes(scm, [nome])
        ordem = _ordem_parada(scm, [nome])  # topo: dependentes primeiro
        lista_deps = []
        for d in ordem:
            if d == nome:
                continue
            lista_deps.append({"nome": d, "estadoAnterior": deps.get(d)})
        if item is not None:
            item["dependentes"] = lista_deps
        ok_ramo = True
        for alvo in ordem:
            if scm.estado(alvo) == "STOPPED":
                continue
            ok, cod, _est = scm.parar(alvo)
            if cod == ERROR_SERVICE_NOT_ACTIVE:
                ok = True
            if not ok:
                ok_ramo = False
                if item is not None and alvo == nome:
                    item["erro"] = f"ControlService devolveu {cod}"
                break
            atingiu, ultimo = _esperar_estado(scm, alvo, "STOPPED", espera_s)
            if not atingiu:
                ok_ramo = False
                if item is not None and alvo == nome:
                    item["ultimoEstado"] = ultimo or "DESCONHECIDO"
                break
        if item is not None:
            item["resultado"] = "feito" if ok_ramo else "falhou"
            if not ok_ramo and not item.get("ultimoEstado"):
                item["ultimoEstado"] = scm.estado(nome)
        resultado_por_nome[nome] = {"ok": ok_ramo}
        if not ok_ramo:
            falhou = True
    return resultado_por_nome


def religar_servicos(itens: list[dict], scm, espera_s: float = 10.0) -> list[str]:
    """Religa servicos parados pelo app. Devolve lista de notas (linhas de log).

    So religa quem estava rodando quando o ramo comecou; servico ja ativo
    por gatilho proprio e registrado como 'ja estava ativo' (design sec. 3.6).
    Ordem invertida a da parada: base primeiro, dependente depois.
    """
    notas: list[str] = []
    for item in itens:
        if item.get("tipo") != "servico":
            continue
        if item.get("resultado") not in ("feito", "falhou"):
            continue
        nome = item["nome"]
        # servicos do ramo na ordem base -> dependente
        ramo = [d["nome"] for d in item.get("dependentes", [])
                if d.get("estadoAnterior") != "STOPPED"]
        if item.get("estadoAnterior") == "RUNNING":
            ramo.append(nome)
        for alvo in reversed(ramo):
            estado = scm.estado(alvo)
            if estado == "RUNNING":
                notas.append(f"{alvo}: ja estava ativo")
                continue
            ok, cod, _ = scm.iniciar(alvo)
            if not ok:
                notas.append(f"{alvo}: falhou ao religar (erro {cod})")
                continue
            atingiu, _ = _esperar_estado(scm, alvo, "RUNNING", espera_s)
            notas.append(f"{alvo}: religado" if atingiu
                         else f"{alvo}: nao confirmou RUNNING em {espera_s:.0f}s")
    return notas


# --------------------------------------------------------------- transacao (Fase 1)
#
# Contrato do runner elevado injetado (testes usam um falso, a UI usa
# ShellExecuteW "runas" para o modo --helper deste mesmo modulo):
#   - acao == "parar":   runner chama motor.parar_servicos(_tx_atual, _tx_nomes, scm)
#   - acao == "religar": runner chama motor.religar_servicos(_tx_itens, scm)
# _tx_atual/_tx_nomes/_tx_itens sao preenchidos logo antes da chamada.
# Na producao real o filho le o snapshot do disco (load_tx_do_disco).

_tx_atual: dict | None = None
_tx_nomes: list[str] = []
_tx_itens: list[dict] = []


class JaAtivo(RuntimeError):
    """Modo gamer ja ativo: guarda de reentrada (design sec. 9 item 2)."""


def load_tx_do_disco(runtime: Path) -> None:
    """Preenche _tx_atual/_tx_nomes/_tx_itens a partir do snapshot em disco."""
    global _tx_atual, _tx_nomes, _tx_itens
    snap = carregar_snapshot(runtime)
    if snap is None:
        raise ValueError("snapshot nao encontrado para o helper")
    _tx_atual = snap
    _tx_nomes = [i["nome"] for i in snap["itens"] if i.get("tipo") == "servico"]
    _tx_itens = list(snap["itens"])


def _resumo(snap: dict) -> dict:
    ok = sum(1 for i in snap["itens"] if i.get("resultado") == "feito")
    falhas = [i for i in snap["itens"] if i.get("resultado") in ("falhou", "recusado")]
    return {"ok": ok, "falhas": len(falhas),
            "detalhes": [{"nome": i["nome"], "resultado": i["resultado"],
                          "erro": i.get("erro"), "ultimoEstado": i.get("ultimoEstado"),
                          "nota": i.get("nota", "")} for i in snap["itens"]]}


def entrar(runtime: Path, perfil: dict, runner_elevado, espera_s: float = 10.0,
           raiz: Path | None = None, provider=None, espera_prog_s: float = 5.0,
           intervalo_prog_s: float = 0.25, confirmar_forca=None) -> dict:
    """Entra no modo gamer: snapshot atomico, lote elevado, resumo.

    runner_elevado(acao) executa o lote elevado e devolve o resultado:
    para "parar", o dict de parar_servicos; para "religar", a lista de notas.
    Programas (Fase 3) rodam na thread da janela, sem elevacao: captura,
    fechamento gracioso e /F so com confirmar_forca(item) -> bool explicito.
    """
    global _tx_atual, _tx_nomes, _tx_itens
    if snapshot_ativo(runtime):
        raise JaAtivo("modo gamer ja esta ativo")
    nomes = [s["nome"] for s in perfil["servicos"] if s.get("padrao")]
    snap = novo_snapshot()
    snap["modo"] = "gamer"
    snap["itens"] = [
        {"tipo": "servico", "nome": n, "estadoAnterior": "RUNNING",
         "resultado": "planejado", "dependentes": []}
        for n in nomes
    ]
    # estado anterior real, lido do SCM vivo antes de qualquer parada
    scm_leitura = ScmReal()
    for item in snap["itens"]:
        try:
            item["estadoAnterior"] = scm_leitura.estado(item["nome"])
        except Exception:
            item["estadoAnterior"] = None
    if provider is not None:
        snap["itens"].extend(capturar_programas(perfil, provider))
    salvar_snapshot(snap, runtime)
    _tx_atual = snap
    _tx_nomes = nomes
    _tx_itens = list(snap["itens"])
    runner_elevado("parar")
    # o runner (producao) relanca um processo separado: reler do disco
    relido = carregar_snapshot(runtime)
    if relido is not None and relido["txid"] == snap["txid"]:
        snap = relido
    else:
        relido = None
    if provider is not None:
        # o motor de programas trabalha sobre os itens do snapshot em disco
        alvo = relido if relido is not None else snap
        fechar_programas(alvo, provider, confirmar_forca=confirmar_forca,
                         espera_s=espera_prog_s, intervalo_s=intervalo_prog_s)
        salvar_snapshot(alvo, runtime)
        snap = alvo
    resumo = _resumo(snap)
    registrar_log(runtime,
                   f"entrar txid={snap['txid']} ok={resumo['ok']} falhas={resumo['falhas']}")
    return resumo


def sair(runtime: Path, runner_elevado, espera_s: float = 10.0, provider=None,
         lancador=None, espera_reabertura_s: float = 10.0) -> list[str]:
    """Sai do modo gamer relendo o estado vivo. Sem snapshot: no-op seguro.

    Servicos religam pelo helper elevado; programas sao relancados pela
    propria janela (token normal, nunca herdado do helper - design sec. 0.5).
    """
    global _tx_itens
    snap, origem, _aviso = carregar_com_recuperacao(runtime)
    if snap is None:
        return ["nada para religar: nenhum modo gamer ativo"]
    _tx_itens = list(snap["itens"])
    notas = runner_elevado("religar")
    if notas is None:
        notas = []
    notas = [str(n) for n in notas]
    if provider is not None and lancador is not None:
        notas.extend(reabrir_programas(snap["itens"], provider, lancador,
                                       espera_s=espera_reabertura_s))
    registrar_log(runtime, f"sair txid={snap['txid']} origem={origem} notas={notas}")
    # snapshot so e apagado apos o religamento confirmado (design sec. 9 item 7)
    apagar_snapshot(runtime)
    return notas


def status(runtime: Path) -> dict:
    snap = carregar_snapshot(runtime)
    if snap is None:
        return {"modo": "normal", "txid": None, "itens": 0, "falhas": 0}
    falhas = sum(1 for i in snap["itens"]
                 if i.get("resultado") in ("falhou", "recusado"))
    return {"modo": snap.get("modo") or "gamer", "txid": snap["txid"],
            "itens": len(snap["itens"]), "falhas": falhas,
            "criadoEm": snap.get("criadoEm")}


# --------------------------------------------------------------- programas (Fase 3)
#
# Contrato do provider injetado (testes usam um fake):
#   processos()          -> lista de dicts pid/ppid/nome/caminho/sessao/
#                           criacao/janela/titulo dos processos vivos
#   linha_de_comando(pid)-> string crua da linha de comando
#   enviar_fechar(hwnd)  -> posta WM_CLOSE na janela
#   vivo(pid)            -> bool
#   forcar(pids)         -> TerminateProcess em cada pid da lista
# Regras do desenho sec. 2.3: identidade completa conferida antes de fechar,
# gracioso primeiro, /F so com sim explicito, relanca so o dono da janela
# principal e confere janela visivel (senao "reabriu em segundo plano").

import shlex as _shlex
import subprocess as _subprocess


def _dividir_comando(cmdline: str) -> list[str]:
    """Divide a linha de comando Windows (regra CommandLineToArgvW):
    aspas abrem/fecham grupo mesmo grudadas em --flag="valor com espaco"."""
    if not cmdline:
        return []
    tokens: list[str] = []
    atual: list[str] = []
    dentro = False
    i = 0
    while i < len(cmdline):
        ch = cmdline[i]
        if ch == "\\" and i + 1 < len(cmdline) and cmdline[i + 1] == '"':
            atual.append("\\")
            i += 2
            continue
        if ch == '"':
            dentro = not dentro
            i += 1
            continue
        if ch in " \t" and not dentro:
            if atual:
                tokens.append("".join(atual))
                atual = []
            i += 1
            continue
        atual.append(ch)
        i += 1
    if atual:
        tokens.append("".join(atual))
    return tokens


def _arvore_de(processos: list[dict], raiz_pid: int) -> list[int]:
    filhos: dict[int, list[int]] = {}
    for p in processos:
        filhos.setdefault(int(p["ppid"]), []).append(int(p["pid"]))
    vistos: list[int] = []
    pilha = [raiz_pid]
    marca = set()
    while pilha:
        atual = pilha.pop(0)
        if atual in marca:
            continue
        marca.add(atual)
        vistos.append(atual)
        pilha.extend(filhos.get(atual, []))
    return vistos


def _rotulo_programa(proc: dict) -> str:
    """Nome visivel do programa: titulo da janela, senao o nome do exe."""
    titulo = str(proc.get("titulo") or "").strip()
    if titulo:
        return titulo
    return str(proc.get("nome") or "programa")


def descobrir_programas(provider, sessao_atual=None) -> list[dict]:
    """Lista o que o dono pode marcar na tela: processos da propria sessao
    com caminho executavel, fora da lista protegida. Um item por exe; o
    representante e o de maior janela (maior hwnd numerico nao serve - usa
    o primeiro com janela, ou o primeiro). Nada de sistema/sessao 0."""
    if sessao_atual is None:
        try:
            sessao_atual = _sessao_atual()
        except Exception:
            sessao_atual = None
    por_exe: dict[str, dict] = {}
    for p in provider.processos():
        nome = str(p.get("nome") or "").strip()
        chave = nome.lower()
        if not chave or not str(p.get("caminho") or "").strip():
            continue
        if chave in PROTEGIDOS_EXES:
            continue
        if sessao_atual is not None and int(p.get("sessao") or 0) != int(sessao_atual):
            continue
        atual = por_exe.get(chave)
        if atual is None:
            por_exe[chave] = p
        elif int(p.get("janela") or 0) and not int(atual.get("janela") or 0):
            por_exe[chave] = p
    itens = []
    for chave in sorted(por_exe):
        p = por_exe[chave]
        itens.append({
            "exe": chave,
            "nome": str(p.get("nome") or chave),
            "amigavel": _rotulo_programa(p),
            "caminho": str(p.get("caminho") or ""),
            "janela": int(p.get("janela") or 0),
            "titulo": str(p.get("titulo") or ""),
            "pid": int(p.get("pid") or 0),
        })
    return itens


def _sessao_atual() -> int:
    k32 = ctypes.windll.kernel32
    return int(k32.GetCurrentProcessId() and _process_session_id())


def _process_session_id() -> int:
    k32 = ctypes.windll.kernel32
    sessao = ctypes.c_ulong(0)
    pid = k32.GetCurrentProcessId()
    k32.ProcessIdToSessionId(pid, ctypes.byref(sessao))
    return int(sessao.value)


def capturar_programas(perfil: dict, provider) -> list[dict]:
    """Captura a identidade de cada exe marcado na selecao do dono.

    Um item por exe selecionado. Sem processo vivo: 'nao estava aberto'
    (feito, nada a fechar). Processo sem janela (bandeja/segundo plano):
    fecha a arvore inteira com confirmacao explicita - e o caso OneDrive,
    IDMan, QuickLook, PhoneBoxAgent, PowerToys. Com janela: WM_CLOSE no
    dono da janela principal primeiro (fechar_programas).
    """
    selecao = _selecao_de(perfil)
    vivos = provider.processos()
    por_exe: dict[str, list[dict]] = {}
    for p in vivos:
        por_exe.setdefault(str(p.get("nome") or "").lower(), []).append(p)
    itens: list[dict] = []
    for exe in sorted(selecao):
        achados = por_exe.get(exe, [])
        item: dict = {
            "tipo": "programa",
            "nome": exe[:-4] if exe.endswith(".exe") else exe,
            "amigavel": exe,
            "exe": exe,
            "resultado": "planejado",
        }
        if not achados:
            item["resultado"] = "feito"
            item["nota"] = "nao estava aberto"
            itens.append(item)
            continue
        com_janela = [p for p in achados if int(p.get("janela") or 0) != 0]
        # Dono = raiz do exe (mestre), NAO o primeiro com janela: apps
        # multi-processo (Chrome etc.) tem a janela num filho; capturar o
        # filho faz a identidade divergir quando ele sai e o mestre fica.
        pids = {int(p["pid"]) for p in achados}
        dono = next(
            (p for p in achados if int(p.get("ppid") or 0) not in pids),
            achados[0],
        )
        rotulo = _rotulo_programa(com_janela[0]) if com_janela else _rotulo_programa(dono)
        item.update({
            "amigavel": rotulo,
            "pid": int(dono["pid"]),
            "caminho": str(dono.get("caminho") or ""),
            "sessao": int(dono.get("sessao") or 0),
            "criacao": dono.get("criacao"),
            "janela": int(dono.get("janela") or 0),
            "titulo": str(dono.get("titulo") or ""),
            "semJanela": not com_janela,
            "arvore": _arvore_de(vivos, int(dono["pid"])),
        })
        try:
            cmdline = provider.linha_de_comando(int(dono["pid"])) or ""
        except Exception:
            cmdline = ""
        partes = _dividir_comando(cmdline)
        item["args"] = partes[1:] if len(partes) > 1 else []
        itens.append(item)
    return itens


def _identidade_confere(item: dict, provider) -> bool:
    """Rele PID+caminho+sessao+criacao e compara os quatro (design R2)."""
    for p in provider.processos():
        if int(p.get("pid", -1)) != int(item.get("pid", -2)):
            continue
        if str(p.get("caminho") or "").lower() != str(item.get("caminho") or "").lower():
            return False
        if int(p.get("sessao") or 0) != int(item.get("sessao") or 0):
            return False
        if item.get("criacao") is not None and p.get("criacao") != item.get("criacao"):
            return False
        return True
    return False


def fechar_programas(snap: dict, provider, confirmar_forca=None,
                     espera_s: float = 5.0, intervalo_s: float = 0.25) -> None:
    """Fecha programas do snapshot. Com janela: WM_CLOSE primeiro, /F so com
    sim explicito. Sem janela (bandeja): so com sim explicito, a arvore
    inteira de uma vez. Atualiza resultado/nota in-place."""
    for item in snap["itens"]:
        if item.get("tipo") != "programa":
            continue
        if not item.get("pid"):
            continue  # nao estava aberto: nada a fechar
        if not _identidade_confere(item, provider):
            item["resultado"] = "falhou"
            item["nota"] = "identidade mudou antes de fechar (protegido)"
            item["erro"] = "identidade divergente"
            continue
        pid = int(item["pid"])
        if item.get("semJanela"):
            item["resultado"] = "falhou"
            item["nota"] = "sem janela: continua aberto (forca nao confirmada)"
            if confirmar_forca is not None and confirmar_forca(item):
                pids = [int(p) for p in item.get("arvore", []) if provider.vivo(int(p))]
                if pid not in pids:
                    pids.insert(0, pid)
                provider.forcar(pids)
                item["resultado"] = "feito"
                item["nota"] = "fechado a forca com confirmacao (sem janela)"
            continue
        item["resultado"] = "falhou"
        item["nota"] = "nao fechou"
        hwnd = int(item.get("janela") or 0)
        if hwnd:
            provider.enviar_fechar(hwnd)
        fim = time.monotonic() + espera_s
        while time.monotonic() < fim:
            if not provider.vivo(pid):
                item["resultado"] = "feito"
                item["nota"] = "fechado com educacao"
                break
            time.sleep(intervalo_s)
        if item["resultado"] == "feito":
            continue
        # persistiu: so forca com sim explicito item a item (D4)
        if confirmar_forca is not None and confirmar_forca(item):
            pids = [int(p) for p in item.get("arvore", []) if provider.vivo(int(p))]
            if pid not in pids:
                pids.insert(0, pid)
            provider.forcar(pids)
            item["resultado"] = "feito"
            item["nota"] = "fechado a forca com confirmacao"
        else:
            item["nota"] = "continua aberto (forca nao confirmada)"


def lancador_padrao(caminho: str, args: list[str]) -> None:
    """Relanca o programa pela janela (token normal, nunca elevado)."""
    _subprocess.Popen([caminho, *list(args)],
                      creationflags=getattr(_subprocess, "CREATE_NO_WINDOW", 0))


def reabrir_programas(itens: list[dict], provider, lancador,
                      espera_s: float = 10.0, intervalo_s: float = 0.5) -> list[str]:
    """Relanca o dono (com janela) ou o processo principal (sem janela) e
    confere: janela visivel, ou processo vivo de novo no caso bandeja."""
    notas: list[str] = []
    for item in itens:
        if item.get("tipo") != "programa" or item.get("resultado") != "feito":
            continue
        if not item.get("pid"):
            continue  # nao estava aberto: nao relanca
        caminho = str(item.get("caminho") or "")
        if not caminho:
            notas.append(f"{item.get('amigavel', item.get('nome'))}: sem caminho para reabrir")
            continue
        lancador(caminho, list(item.get("args", [])))
        exe = str(item.get("exe", "")).lower()
        amigavel = str(item.get("amigavel") or item.get("nome") or exe)
        achou_janela = False
        achou_processo = False
        fim = time.monotonic() + espera_s
        while time.monotonic() < fim:
            for p in provider.processos():
                if str(p.get("nome", "")).lower() == exe:
                    achou_processo = True
                    if int(p.get("janela") or 0) != 0:
                        achou_janela = True
                        break
            if achou_janela or achou_processo:
                break
            time.sleep(intervalo_s)
        if achou_janela:
            notas.append(f"{amigavel}: reaberto")
        elif achou_processo:
            notas.append(f"{amigavel}: reabriu em segundo plano")
        else:
            notas.append(f"{amigavel}: nao voltou")
    return notas


# --------------------------------------------------- provider real (Fase 3)
#
# Leitura via WMI somente leitura (Win32_Process) com cache curto (1 s):
# fechar/religar confere vida centenas de vezes; sem cache cada verificacao
# disparava um PowerShell novo e a janela travava. Vida = OpenProcess leve.
# Fechamento gracioso = PostMessage WM_CLOSE, SEMPRE na thread da janela
# (nunca via helper elevado). forcar() = OpenProcess+TerminateProcess,
# so e chamado apos o sim explicito.

WM_CLOSE = 0x0010
TTL_CACHE_S = 3.0
STILL_ACTIVE = 259


class ProviderWmi:
    """Le processos via WMI (com cache) e age so sobre janela/processo conferidos."""

    def __init__(self):
        import subprocess as _sp
        self._sp = _sp
        self._kernel = ctypes.windll.kernel32
        self._user = ctypes.windll.user32
        vp = ctypes.c_void_p
        self._kernel.OpenProcess.restype = vp
        self._kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_bool, ctypes.c_ulong]
        self._kernel.TerminateProcess.restype = ctypes.c_bool
        self._kernel.TerminateProcess.argtypes = [vp, ctypes.c_uint]
        self._kernel.CloseHandle.restype = ctypes.c_bool
        self._kernel.CloseHandle.argtypes = [vp]
        self._kernel.GetExitCodeProcess.restype = ctypes.c_bool
        self._kernel.GetExitCodeProcess.argtypes = [vp, ctypes.POINTER(ctypes.c_ulong)]
        self._user.PostMessageW.restype = ctypes.c_bool
        self._user.PostMessageW.argtypes = [vp, ctypes.c_uint, vp, vp]
        self._user.IsWindow.restype = ctypes.c_bool
        self._user.IsWindow.argtypes = [vp]
        self._user.EnumWindows.restype = ctypes.c_bool
        self._user.GetWindowThreadProcessId.restype = ctypes.c_ulong
        self._user.GetWindowThreadProcessId.argtypes = [vp, ctypes.POINTER(ctypes.c_ulong)]
        self._user.GetWindowTextW.restype = ctypes.c_int
        self._user.GetWindowTextW.argtypes = [vp, ctypes.c_wchar_p, ctypes.c_int]
        self._user.IsWindowVisible.restype = ctypes.c_bool
        self._user.IsWindowVisible.argtypes = [vp]
        self._cache: list[dict] | None = None
        self._cache_em = 0.0

    # ------------------------------------------------------------ leitura
    def _janelas_por_pid(self) -> dict[int, tuple[int, str]]:
        achados: dict[int, tuple[int, str]] = {}
        cb_tipo = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        buffer = ctypes.c_wchar * 260

        def callback(hwnd, _lparam):
            if not self._user.IsWindowVisible(hwnd):
                return True
            pid = ctypes.c_ulong(0)
            self._user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value and pid.value not in achados:
                titulo_buf = buffer()
                tam = self._user.GetWindowTextW(hwnd, titulo_buf, 260)
                titulo = titulo_buf.value if tam > 0 else ""
                achados[int(pid.value)] = (int(hwnd), titulo or "")
            return True

        self._user.EnumWindows(cb_tipo(callback), None)
        return achados

    def processos(self, force: bool = False) -> list[dict]:
        agora = time.monotonic()
        if not force and self._cache is not None and (agora - self._cache_em) < TTL_CACHE_S:
            return self._cache
        import subprocess as _sp
        ps = (
            "Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,"
            "Name,ExecutablePath,SessionId,CreationDate | ConvertTo-Json -Compress"
        )
        r = self._sp.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=30,
            creationflags=getattr(self._sp, "CREATE_NO_WINDOW", 0))
        dados = json.loads(r.stdout or "[]")
        if isinstance(dados, dict):
            dados = [dados]
        janelas = self._janelas_por_pid()
        saida = []
        for p in dados:
            pid = int(p.get("ProcessId") or 0)
            hwnd, titulo = janelas.get(pid, (0, ""))
            saida.append({
                "pid": pid,
                "ppid": int(p.get("ParentProcessId") or 0),
                "nome": str(p.get("Name") or ""),
                "caminho": str(p.get("ExecutablePath") or ""),
                "sessao": int(p.get("SessionId") or 0),
                "criacao": str(p.get("CreationDate") or ""),
                "janela": hwnd,
                "titulo": titulo,
            })
        self._cache = saida
        self._cache_em = agora
        return saida

    def linha_de_comando(self, pid: int) -> str:
        ps = ("(Get-CimInstance Win32_Process -Filter \"ProcessId=" + str(int(pid))
              + "\").CommandLine")
        r = self._sp.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=20,
            creationflags=getattr(self._sp, "CREATE_NO_WINDOW", 0))
        return (r.stdout or "").strip()

    # ------------------------------------------------------------ acoes
    def enviar_fechar(self, hwnd: int) -> None:
        if hwnd and self._user.IsWindow(hwnd):
            self._user.PostMessageW(hwnd, WM_CLOSE, None, None)

    def vivo(self, pid: int) -> bool:
        """Vida leve: abre o processo e le o codigo de saida. Sem WMI aqui -
        esta e a chamada que o fechar/religar repete em loop."""
        h = self._kernel.OpenProcess(0x1000, False, int(pid))  # QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            codigo = ctypes.c_ulong(0)
            if not self._kernel.GetExitCodeProcess(h, ctypes.byref(codigo)):
                return False
            return int(codigo.value) == STILL_ACTIVE
        finally:
            self._kernel.CloseHandle(h)

    def forcar(self, pids: list[int]) -> None:
        for pid in pids:
            h = self._kernel.OpenProcess(0x0001, False, int(pid))
            if h:
                try:
                    self._kernel.TerminateProcess(h, 1)
                finally:
                    self._kernel.CloseHandle(h)
