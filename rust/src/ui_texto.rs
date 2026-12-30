//! Texto e decisoes puras da janela (sem GUI aqui).

use std::collections::HashMap;

use crate::motor::{selecao_de, ItemSnapshot, Perfil, Snapshot};

pub const AMIGAVEL_PADRAO: &[(&str, &str)] = &[
    ("diagtrack", "Telemetria do Windows"),
    ("sysmain", "Superfetch (memoria)"),
    ("wsearch", "Indexacao de arquivos"),
    ("dusmsvc", "Medicao de uso de dados"),
    ("usosvc", "Atualizacoes do Windows"),
    ("spooler", "Impressora"),
    ("clicktorunsvc", "Recurso do Office"),
];

pub fn amigavel_de(nome: &str, amigavel: &str) -> String {
    if !amigavel.trim().is_empty() {
        return amigavel.to_string();
    }
    for (chave, rotulo) in AMIGAVEL_PADRAO {
        if nome.to_lowercase() == *chave {
            return rotulo.to_string();
        }
    }
    nome.to_string()
}

pub fn resumo_entrar(perfil: &Perfil) -> (usize, usize) {
    let servicos = perfil.servicos.iter().filter(|s| s.padrao).count();
    let programas = selecao_de(perfil).len();
    (servicos, programas)
}

pub fn titulo_status(modo: &str, falhas: usize) -> String {
    if modo != "gamer" {
        return "NORMAL".into();
    }
    if falhas > 0 {
        format!("MODO GAMER ATIVO COM FALHAS ({falhas})")
    } else {
        "MODO GAMER ATIVO".into()
    }
}

pub fn itens_falhos(snap: &Snapshot) -> Vec<&ItemSnapshot> {
    snap.itens.iter()
        .filter(|i| matches!(i.resultado.as_str(), "falhou" | "recusado"))
        .collect()
}

pub fn linhas_parados(snap: &Snapshot, perfil: &Perfil) -> Vec<String> {
    let mut por_nome: HashMap<String, String> = HashMap::new();
    for s in &perfil.servicos {
        por_nome.insert(s.nome.to_lowercase(), amigavel_de(&s.nome, &s.amigavel));
    }
    let mut linhas = Vec::new();
    for item in &snap.itens {
        if item.resultado != "feito" {
            continue;
        }
        if item.tipo == "servico" {
            let amigavel = por_nome.get(&item.nome.to_lowercase())
                .cloned()
                .unwrap_or_else(|| amigavel_de(&item.nome, ""));
            linhas.push(format!("Parado: {amigavel} ({})", item.nome));
        } else if item.tipo == "programa" {
            let amigavel = if item.amigavel.is_empty() { &item.nome } else { &item.amigavel };
            if item.exe.is_empty() {
                linhas.push(format!("Fechado: {amigavel}"));
            } else {
                linhas.push(format!("Fechado: {amigavel} ({})", item.exe));
            }
        }
    }
    linhas
}

pub struct TextoFalha {
    pub titulo: String,
    pub acao: String,
    pub tecnico: String,
}

pub fn texto_falha(item: &ItemSnapshot, perfil: &Perfil) -> TextoFalha {
    let mut amigavel = item.nome.clone();
    for s in &perfil.servicos {
        if s.nome.to_lowercase() == item.nome.to_lowercase() {
            amigavel = amigavel_de(&s.nome, &s.amigavel);
            break;
        }
    }
    let ultimo = item.ultimo_estado.clone().unwrap_or_default();
    let erro = item.erro.clone().unwrap_or_default();
    let tecnico = format!("resultado={} | erro={} | ultimoEstado={}",
                          item.resultado, erro, ultimo);
    if item.resultado == "recusado" {
        TextoFalha {
            titulo: format!("{amigavel}: protegido, nao foi parado."),
            acao: "Pode ignorar e jogar assim mesmo.".into(),
            tecnico,
        }
    } else if ultimo.contains("STOP_PENDING") || ultimo.contains("START_PENDING") {
        TextoFalha {
            titulo: format!("{amigavel}: nao respondeu a tempo de parar."),
            acao: "Pode ignorar e jogar, ou tentar de novo.".into(),
            tecnico,
        }
    } else if erro.to_lowercase().contains("nao encontrado") {
        TextoFalha {
            titulo: format!("{amigavel}: nao existe mais neste Windows."),
            acao: "Pode ignorar e jogar assim mesmo.".into(),
            tecnico,
        }
    } else {
        TextoFalha {
            titulo: format!("{amigavel}: nao foi parado."),
            acao: "Pode ignorar e jogar, ou tentar de novo.".into(),
            tecnico,
        }
    }
}
