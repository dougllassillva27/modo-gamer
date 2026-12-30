# -*- coding: utf-8 -*-
"""Texto e decisoes puras da janela do Modo Gamer (design sec. 3).

Sem Tk aqui: tudo devolve strings/estruturas para a janela desenhar.
Nada de travessao (U+2014/U+2013) em texto visivel ao Douglas.
"""
from __future__ import annotations

from pathlib import Path

import motor

# Nome amigavel por servico quando o perfil nao trouxer (fallback seguro).
AMIGAVEL_PADRAO = {
    "diagtrack": "Telemetria do Windows",
    "sysmain": "Superfetch (memoria)",
    "wsearch": "Indexacao de arquivos",
    "dusmsvc": "Medicao de uso de dados",
    "usosvc": "Atualizacoes do Windows",
    "spooler": "Impressora",
    "clicktorunsvc": "Recurso do Office",
}


def amigavel_de(svc: dict) -> str:
    nome = str(svc.get("nome", ""))
    amigavel = str(svc.get("amigavel", "")).strip()
    if amigavel:
        return amigavel
    return AMIGAVEL_PADRAO.get(nome.lower(), nome)


def resumo_entrar(perfil: dict) -> dict:
    """Contagens reais do que o Entrar vai fazer (design sec. 3.1)."""
    servicos = [s for s in perfil.get("servicos", []) if s.get("padrao")]
    selecao = motor._selecao_de(perfil)
    return {"servicos": len(servicos), "programas": len(selecao),
            "nomes_servicos": [s["nome"] for s in servicos],
            "programas_nomes": sorted(selecao)}


def titulo_status(modo: str, falhas: int) -> str:
    if modo != "gamer":
        return "NORMAL"
    if falhas > 0:
        return f"MODO GAMER ATIVO COM FALHAS ({falhas})"
    return "MODO GAMER ATIVO"


def texto_falha(item: dict, perfil: dict | None = None) -> dict:
    """Traduz um item falhou/recusado para linguagem simples + linha tecnica."""
    nome = str(item.get("nome", "?"))
    amigavel = nome
    if perfil:
        for s in perfil.get("servicos", []):
            if str(s.get("nome", "")).lower() == nome.lower():
                amigavel = amigavel_de(s)
                break
    else:
        amigavel = AMIGAVEL_PADRAO.get(nome.lower(), nome)
    resultado = str(item.get("resultado", ""))
    ultimo = str(item.get("ultimoEstado") or "")
    erro = str(item.get("erro") or "")
    tecnico = " | ".join(p for p in [f"resultado={resultado}", erro,
                                     f"ultimoEstado={ultimo}" if ultimo else ""] if p)
    if resultado == "recusado":
        titulo = f"{amigavel}: protegido, nao foi parado."
        acao = "Pode ignorar e jogar assim mesmo."
    elif "STOP_PENDING" in ultimo or "START_PENDING" in ultimo:
        titulo = f"{amigavel}: nao respondeu a tempo de parar."
        acao = "Pode ignorar e jogar, ou tentar de novo."
    elif "nao encontrado" in erro.lower():
        titulo = f"{amigavel}: nao existe mais neste Windows."
        acao = "Pode ignorar e jogar assim mesmo."
    else:
        titulo = f"{amigavel}: nao foi parado."
        acao = "Pode ignorar e jogar, ou tentar de novo."
    return {"titulo": titulo, "acao": acao, "tecnico": tecnico}


def snapshot_orfao(runtime: Path) -> dict | None:
    """Snapshot existente na abertura = transacao nao encerrada (crash antes
    do Sair limpo). Devolve {'snap': ..., 'origem': 'principal'|'backup'}."""
    snap, origem, _aviso = motor.carregar_com_recuperacao(runtime)
    if snap is None:
        return None
    return {"snap": snap, "origem": origem}


def itens_falhos(snap: dict) -> list[dict]:
    return [i for i in snap.get("itens", [])
            if i.get("resultado") in ("falhou", "recusado")]


def linhas_parados(snap: dict, perfil: dict | None = None) -> list[str]:
    """Uma linha por item parado com sucesso: nome amigavel + tecnico."""
    por_nome = {}
    if perfil:
        for s in perfil.get("servicos", []):
            por_nome[str(s.get("nome", "")).lower()] = amigavel_de(s)
    linhas: list[str] = []
    for item in snap.get("itens", []):
        if item.get("resultado") != "feito":
            continue
        tipo = str(item.get("tipo", ""))
        nome = str(item.get("nome", ""))
        if tipo == "servico":
            amigavel = por_nome.get(nome.lower()) or AMIGAVEL_PADRAO.get(
                nome.lower(), nome)
            linhas.append(f"Parado: {amigavel} ({nome})")
        elif tipo == "programa":
            amigavel = str(item.get("amigavel") or nome)
            exe = str(item.get("exe") or "")
            linhas.append(f"Fechado: {amigavel} ({exe})" if exe
                          else f"Fechado: {amigavel}")
    return linhas
