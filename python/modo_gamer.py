# -*- coding: utf-8 -*-
"""Modo Gamer - entrada.

Uso:
  pyw modo_gamer.py                 -> abre a janela (Fase 2, a seguir)
  python modo_gamer.py entrar       -> CLI Fase 1 (pede UAC uma vez)
  python modo_gamer.py sair         -> religa e limpa o snapshot
  python modo_gamer.py status       -> modo atual e RAM livre
  python modo_gamer.py --helper parar|religar  (interno, elevado via UAC)

A janela nunca roda elevada (design sec. 0.5 e D6): quem para servicos e um
filho efemero aberto com ShellExecuteW "runas" que executa o lote, grava o
snapshot em disco e encerra. A UI relanca programas sempre sem elevacao.
"""
from __future__ import annotations

import ctypes
import subprocess
import sys
from pathlib import Path

import motor

RAIZ = Path(__file__).resolve().parent
RUNTIME = motor.nome_runtime()

SW_HIDE = 0
SW_SHOW = 5
SE_ERR_ACCESSDENIED = 5


class UacNegado(RuntimeError):
    """O usuario cancelou o prompt de permissao do Windows."""


def _cmd_helper(acao: str) -> list[str]:
    pyw = str(Path(sys.executable).with_name("pythonw.exe"))
    if not Path(pyw).exists():
        pyw = sys.executable
    return [pyw, str(RAIZ / "modo_gamer.py"), "--helper", acao]


def runner_elevado(acao: str):
    """Roda o helper elevado via UAC e espera terminar. Devolve as notas
    gravadas em disco pelo filho (arquivo resultado.json no runtime)."""
    resultado = RUNTIME / "resultado.json"
    if resultado.exists():
        resultado.unlink()
    params = subprocess.list2cmdline(_cmd_helper(acao)[1:])
    ret = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", _cmd_helper(acao)[0], params, str(RAIZ), SW_HIDE)
    if ret <= 32:
        if ret == SE_ERR_ACCESSDENIED:
            raise UacNegado("permissao negada no prompt do Windows")
        raise RuntimeError(f"ShellExecute falhou com codigo {ret}")
    # espera o filho gravar o resultado (ate 120 s: 4 servicos com timeout 10 s cada)
    import time
    fim = time.monotonic() + 120.0
    while time.monotonic() < fim:
        if resultado.exists():
            break
        time.sleep(0.25)
    else:
        raise TimeoutError("o ajudante nao respondeu em 120 s")
    dados = motor._ler_json_seguro(resultado)
    if dados is None:
        raise RuntimeError("resultado do ajudante ilegivel")
    if acao == "religar":
        return dados.get("notas", [])
    return dados


def _helper_principal(acao: str) -> int:
    """Filho elevado: executa o lote a partir do snapshot em disco."""
    motor.load_tx_do_disco(RUNTIME)
    scm = motor.ScmReal()
    if acao == "parar":
        motor.parar_servicos(motor._tx_atual, motor._tx_nomes, scm)
        motor.salvar_snapshot(motor._tx_atual, RUNTIME)
        (RUNTIME / "resultado.json").write_text(
            motor.json.dumps({"ok": True}), encoding="utf-8")
    elif acao == "religar":
        notas = motor.religar_servicos(motor._tx_itens, scm)
        (RUNTIME / "resultado.json").write_text(
            motor.json.dumps({"notas": notas}, ensure_ascii=False),
            encoding="utf-8")
    else:
        print(f"acao desconhecida: {acao}")
        return 2
    return 0


def _perfil_atual() -> dict:
    perfil, _origem, _aviso = motor.garantir_perfil_runtime(RAIZ, RUNTIME)
    return perfil


def _cmd_entrar() -> int:
    perfil = _perfil_atual()
    try:
        resumo = motor.entrar(RUNTIME, perfil, runner_elevado)
    except motor.JaAtivo:
        print("Modo gamer ja esta ativo. Nada foi alterado.")
        return 0
    except UacNegado:
        print("Nada foi parado: permissao negada no prompt do Windows.")
        return 1
    for d in resumo["detalhes"]:
        if d["resultado"] == "feito":
            print(f"  [ok] {d['nome']} parado" + (f" ({d['nota']})" if d["nota"] else ""))
        else:
            extra = d.get("erro") or d.get("ultimoEstado") or d["resultado"]
            print(f"  [falha] {d['nome']}: {extra}")
    print(f"Entrar concluido: {resumo['ok']} parados, {resumo['falhas']} falhas.")
    print(f"RAM livre agora: {motor.ram_livre_gb():.1f} GB")
    return 0


def _cmd_sair() -> int:
    try:
        notas = motor.sair(RUNTIME, runner_elevado)
    except UacNegado:
        print("Nada foi religado: permissao negada no prompt do Windows.")
        return 1
    for n in notas:
        print(f"  {n}")
    print("Modo gamer encerrado.")
    return 0


def _cmd_status() -> int:
    st = motor.status(RUNTIME)
    print(f"modo: {st['modo']} | txid: {st['txid']} | itens: {st['itens']} | "
          f"falhas: {st['falhas']}")
    print(f"RAM livre: {motor.ram_livre_gb():.1f} GB")
    return 0


def main(argv: list[str]) -> int:
    if argv and argv[0] == "--helper":
        if len(argv) != 2:
            print("uso: --helper parar|religar")
            return 2
        return _helper_principal(argv[1])
    if not argv:
        import janela
        return janela.abrir(RAIZ, RUNTIME, runner_elevado)
    acao = argv[0]
    if acao == "entrar":
        return _cmd_entrar()
    if acao == "sair":
        return _cmd_sair()
    if acao == "status":
        return _cmd_status()
    print(f"comando desconhecido: {acao} (use entrar, sair ou status)")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
