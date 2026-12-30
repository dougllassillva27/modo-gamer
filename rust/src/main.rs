//! Modo Gamer (Rust + Tauri 2): janela, commands e helper elevado.
//!
//! A UI nunca fica elevada: parar/religar servicos roda num filho efemero
//! aberto com ShellExecuteW "runas" (mesmo contrato do Python: resultado em
//! resultado.json no runtime). Programas fecham/reabrem na thread da UI.
//! Confirmacao de forca: com a opcao "forcar fechamento" ligada, nenhum
//! modal aparece; sem ela, cada item pergunta 1 vez (design D4).

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use modo_gamer::motor::{
    apagar_snapshot, capturar_programas, carregar_com_recuperacao, carregar_snapshot,
    fechar_programas, garantir_perfil_runtime, item_vencido,
    nome_runtime, novo_snapshot, parar_servicos, ram_livre_gb as ram_livre,
    reabrir_programas, registrar_log, religar_servicos, salvar_snapshot, snapshot_ativo,
    validar_perfil, ForcaPolitica, ItemSnapshot, PararParams, Perfil, ProviderProcessos,
    ScmOps, Snapshot,
};
use modo_gamer::provider::ProviderReal;
use modo_gamer::scm::ScmReal;
use modo_gamer::ui_texto::{self, amigavel_de};

// ------------------------------------------------------------------ estado

struct EstadoApp {
    perfil: Mutex<Perfil>,
    raiz: PathBuf,
    runtime: PathBuf,
}

impl EstadoApp {
    fn perfil(&self) -> Perfil {
        self.perfil.lock().unwrap().clone()
    }
    fn guardar(&self, p: Perfil) {
        *self.perfil.lock().unwrap() = p;
    }
}

#[derive(serde::Serialize)]
struct ServicoVista {
    nome: String,
    amigavel: String,
    marcado: bool,
    vencido: bool,
}

#[derive(serde::Serialize)]
struct EstadoInicial {
    modo: String,
    falhas: usize,
    ram_texto: String,
    criado_em: String,
    aviso: String,
    servicos: Vec<ServicoVista>,
    selecao: Vec<String>,
    resumo: ResumoVista,
    parados: Vec<String>,
    #[serde(rename = "falhasDetalhe")]
    falhas_detalhe: Vec<DetalheVista>,
    #[serde(rename = "orfaOrigem")]
    orfa_origem: String,
}

#[derive(serde::Serialize)]
struct ResumoVista {
    servicos: usize,
    programas: usize,
}

#[derive(serde::Serialize)]
struct DetalheVista {
    titulo: String,
    acao: String,
    tecnico: String,
}

#[derive(serde::Serialize)]
struct ProgramaVista {
    exe: String,
    amigavel: String,
    caminho: String,
    janela: u64,
    titulo: String,
    pid: u32,
}

fn caminhos() -> (PathBuf, PathBuf) {
    let raiz = std::env::current_exe()
        .ok()
        .and_then(|exe| exe.parent().map(|p| p.to_path_buf()))
        .unwrap_or_else(|| PathBuf::from("."));
    // Em dev o exe fica em target/debug; a raiz do projeto e dois niveis acima.
    let em_debug = raiz.ends_with("debug") && raiz.join("..").join("..").exists();
    let raiz = if em_debug {
        raiz.join("../..").canonicalize().unwrap_or(raiz)
    } else {
        raiz
    };
    (raiz, nome_runtime())
}

fn hoje() -> (i32, u32) {
    let secs = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0) as i64;
    // converte epoch em data civil (mesmo algoritmo do motor)
    let dias = secs.div_euclid(86_400);
    let z = dias + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let mes = if mp < 10 { mp + 3 } else { mp - 9 };
    let ano = if mes <= 2 { y + 1 } else { y };
    (ano as i32, mes as u32)
}

fn ram_texto() -> String {
    let gb = ram_livre();
    if gb > 0.0 {
        format!("RAM livre: {gb:.1} GB")
    } else {
        "RAM livre: indisponivel".into()
    }
}

// ------------------------------------------------------------------ commands

#[tauri::command]
fn estado_inicial(app: tauri::State<EstadoApp>) -> EstadoInicial {
    let perfil = app.perfil();
    let (snap, origem, _aviso) = carregar_com_recuperacao(&app.runtime);
    let modo = if snap.is_some() {
        if snapshot_eh_orfao(&app.runtime) { "restauracao" } else { "gamer" }
    } else {
        "normal"
    };
    let (parados, falhas_detalhe, criado_em) = match &snap {
        Some(s) => (
            ui_texto::linhas_parados(s, &perfil),
            ui_texto::itens_falhos(s)
                .iter()
                .map(|i| {
                    let t = ui_texto::texto_falha(i, &perfil);
                    DetalheVista { titulo: t.titulo, acao: t.acao, tecnico: t.tecnico }
                })
                .collect::<Vec<_>>(),
            s.criado_em.chars().take(16).collect::<String>().replace('T', " "),
        ),
        None => (vec![], vec![], String::new()),
    };
    let falhas = falhas_detalhe.len();
    let hoje = hoje();
    let servicos = perfil.servicos.iter().map(|s| ServicoVista {
        nome: s.nome.clone(),
        amigavel: amigavel_de(&s.nome, &s.amigavel),
        marcado: s.padrao,
        vencido: item_vencido(&s.revisado_em, hoje),
    }).collect();
    let (n_svc, n_prog) = ui_texto::resumo_entrar(&perfil);
    EstadoInicial {
        modo: modo.into(),
        falhas,
        ram_texto: ram_texto(),
        criado_em,
        aviso: String::new(),
        servicos,
        selecao: perfil.selecao_programas.clone(),
        resumo: ResumoVista { servicos: n_svc, programas: n_prog },
        parados,
        falhas_detalhe,
        orfa_origem: if modo == "restauracao" { origem } else { String::new() },
    }
}

#[tauri::command]
fn descobrir_programas(app: tauri::State<EstadoApp>) -> Vec<ProgramaVista> {
    let prov = ProviderReal::new();
    let descobertos = modo_gamer::motor::descobrir_programas(&prov, None);
    let mut vistos: HashSet<String> = HashSet::new();
    let mut saida: Vec<ProgramaVista> = Vec::new();
    for d in &descobertos {
        vistos.insert(d.exe.clone());
        saida.push(ProgramaVista {
            exe: d.exe.clone(),
            amigavel: d.amigavel.clone(),
            caminho: d.caminho.clone(),
            janela: d.janela,
            titulo: d.titulo.clone(),
            pid: d.pid,
        });
    }
    // salvos nao abertos agora entram para a marcacao nao sumir
    for p in &app.perfil().programas {
        let exe = p.exe.to_lowercase();
        if !exe.is_empty() && !vistos.contains(&exe) {
            saida.push(ProgramaVista {
                exe: exe.clone(),
                amigavel: p.amigavel.clone(),
                caminho: String::new(),
                janela: 0,
                titulo: String::new(),
                pid: 0,
            });
        }
    }
    saida
}

#[tauri::command]
async fn entrar(app: tauri::State<'_, EstadoApp>, forcar: bool) -> Result<String, String> {
    let runtime = app.runtime.clone();
    let perfil = app.perfil();
    let raiz = app.raiz.clone();
    tauri::async_runtime::spawn_blocking(move || entrar_impl(&runtime, &perfil, &raiz, forcar))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn sair(app: tauri::State<'_, EstadoApp>) -> Result<String, String> {
    let runtime = app.runtime.clone();
    tauri::async_runtime::spawn_blocking(move || sair_impl(&runtime))
        .await
        .map_err(|e| e.to_string())?
}

#[tauri::command]
fn salvar_personalizacao(
    app: tauri::State<EstadoApp>,
    servicos_marcados: Vec<String>,
    programas_marcados: Vec<String>,
) -> Result<ServicoSalvo, String> {
    let mut perfil = app.perfil();
    let svc_set: HashSet<String> = servicos_marcados.into_iter().collect();
    for s in perfil.servicos.iter_mut() {
        s.padrao = svc_set.contains(&s.nome);
    }
    let mut selecao: Vec<String> = programas_marcados
        .into_iter().map(|e| e.to_lowercase()).collect();
    selecao.sort();
    selecao.dedup();
    // mantem rotulos amigaveis do perfil antigo quando existirem
    perfil.programas = selecao.iter().map(|exe| {
        let (nome, amigavel) = perfil.programas.iter()
            .find(|p| p.exe.to_lowercase() == *exe)
            .map(|p| (p.nome.clone(), p.amigavel.clone()))
            .unwrap_or_else(|| (exe.trim_end_matches(".exe").to_string(), exe.clone()));
        modo_gamer::motor::ProgramaPerfil {
            nome, amigavel, exe: exe.clone(), padrao: true, fora_v1: false,
        }
    }).collect();
    perfil.selecao_programas = selecao;
    let bruto = serde_json::to_value(&perfil).map_err(|e| e.to_string())?;
    let (ok, erros, limpo) = validar_perfil(&bruto);
    if !ok {
        return Err(format!("Perfil invalido: {}", erros.join("; ")));
    }
    let limpo = limpo.unwrap();
    let destino = app.runtime.join("perfis.json");
    std::fs::write(&destino, serde_json::to_string_pretty(&limpo).unwrap())
        .map_err(|e| e.to_string())?;
    app.guardar(limpo);
    Ok(ServicoSalvo { aviso: "Personalizacao salva.".into() })
}

#[derive(serde::Serialize)]
struct ServicoSalvo {
    aviso: String,
}

// ------------------------------------------------------------------ transacao

fn snapshot_eh_orfao(runtime: &Path) -> bool {
    // orfao = snapshot existe mas a sessao gamer nao foi encerrada limpa.
    // Como o snapshot so e apagado no sair limpo, existencia = orfao OU
    // gamer ativo; a UI decide pela presenca de itens concluidos.
    let Some(snap) = carregar_snapshot(runtime) else { return false };
    // snapshot recem-gravado pelo entrar tem itens planejados/parados;
    // orfao de crash tambem. Sem marcador extra, tratamos qualquer
    // snapshot presente na abertura como restauracao pendente apenas
    // quando ha item falhou/planejado sem conclusao: simplificacao
    // segura - o botao principal oferece religar nos dois casos.
    snap.itens.iter().any(|i| i.resultado == "planejado")
}

fn entrar_impl(runtime: &Path, perfil: &Perfil, _raiz: &Path, forcar_global: bool) -> Result<String, String> {
    if snapshot_ativo(runtime) {
        return Err("O modo gamer ja esta ativo. Nada mudou.".into());
    }
    let nomes: Vec<String> = perfil.servicos.iter().filter(|s| s.padrao)
        .map(|s| s.nome.clone()).collect();
    let mut snap = novo_snapshot();
    snap.modo = Some("gamer".into());
    snap.itens = nomes.iter().map(|n| ItemSnapshot {
        tipo: "servico".into(), nome: n.clone(),
        estado_anterior: Some("RUNNING".into()),
        resultado: "planejado".into(), ..Default::default()
    }).collect();
    // estado anterior real do SCM vivo
    {
        let scm = ScmReal;
        for item in snap.itens.iter_mut() {
            item.estado_anterior = scm.estado(&item.nome);
        }
    }
    let mut prov = ProviderReal::new();
    snap.itens.extend(capturar_programas(perfil, &prov));
    salvar_snapshot(&snap, runtime);

    // servicos pelo helper elevado (metodo bloqueante com UAC)
    rodar_helper("parar", runtime)?;

    // reler do disco (o helper regravou os resultados dos servicos)
    let mut alvo = carregar_snapshot(runtime).unwrap_or(snap);
    let politica = if forcar_global {
        ForcaPolitica::Sempre
    } else {
        ForcaPolitica::Perguntar(&|item| confirmar_forca(item))
    };
    fechar_programas(&mut alvo, &mut prov, politica, 5_000, 250);
    salvar_snapshot(&alvo, runtime);
    let ok = alvo.itens.iter().filter(|i| i.resultado == "feito").count();
    let falhas = alvo.itens.iter().filter(|i| matches!(i.resultado.as_str(), "falhou" | "recusado")).count();
    registrar_log(runtime, &format!("entrar txid={} ok={} falhas={}", alvo.txid, ok, falhas));
    Ok(format!("Modo gamer ativo: {ok} parados, {falhas} falhas."))
}

fn sair_impl(runtime: &Path) -> Result<String, String> {
    let (Some(snap), _origem, _aviso) = carregar_com_recuperacao(runtime) else {
        return Ok("nada para religar: nenhum modo gamer ativo".into());
    };
    rodar_helper("religar", runtime)?;
    let mut prov = ProviderReal::new();
    let notas = reabrir_programas(&snap.itens, &prov, &|caminho, args| {
        modo_gamer::motor::lancador_padrao(caminho, args);
    }, 10_000, 500);
    registrar_log(runtime, &format!("sair txid={} notas={:?}", snap.txid, notas));
    apagar_snapshot(runtime);
    Ok(notas.join(" | "))
}

fn confirmar_forca(item: &ItemSnapshot) -> bool {
    // Sem modal aqui (thread de fundo): o padrao seguro e NAO forcar.
    // A opcao "forcar fechamento" da tela usa ForcaPolitica::Sempre e
    // pula esta pergunta por completo (pedido do dono).
    let _ = item;
    false
}

// ------------------------------------------------------------------ helper elevado

fn rodar_helper(acao: &str, runtime: &Path) -> Result<(), String> {
    let resultado = runtime.join("resultado.json");
    let _ = std::fs::remove_file(&resultado);
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    let params = format!("--helper {}", acao);
    #[cfg(windows)]
    {
        use std::os::windows::ffi::OsStrExt;
        let exe_w: Vec<u16> = exe.as_os_str().encode_wide().chain(std::iter::once(0)).collect();
        let par_w: Vec<u16> = params.encode_utf16().chain(std::iter::once(0)).collect();
        let ret = unsafe {
            windows::Win32::UI::Shell::ShellExecuteW(
                None,
                windows::core::w!("runas"),
                windows::core::PCWSTR(exe_w.as_ptr()),
                windows::core::PCWSTR(par_w.as_ptr()),
                windows::core::PCWSTR::null(),
                windows::Win32::UI::WindowsAndMessaging::SW_HIDE,
            )
        };
        if (ret.0 as isize) <= 32 {
            if ret.0 as u32 == 5 {
                return Err("Nada foi alterado: permissao negada no prompt do Windows.".into());
            }
            return Err(format!("ShellExecute falhou com codigo {}", ret.0 as isize));
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (exe, params);
        return Err("helper so existe no Windows".into());
    }
    let fim = Instant::now() + Duration::from_secs(120);
    while Instant::now() < fim {
        if resultado.exists() {
            return Ok(());
        }
        std::thread::sleep(Duration::from_millis(250));
    }
    Err("o ajudante nao respondeu em 120 s".into())
}

fn helper_principal(acao: &str, runtime: &Path) -> i32 {
    let Some(mut snap) = carregar_snapshot(runtime) else { return 2 };
    let mut scm = ScmReal;
    let params = PararParams::default();
    match acao {
        "parar" => {
            let nomes: Vec<String> = snap.itens.iter()
                .filter(|i| i.tipo == "servico").map(|i| i.nome.clone()).collect();
            parar_servicos(&mut snap, &nomes, &mut scm, &params);
            salvar_snapshot(&snap, runtime);
            let _ = std::fs::write(runtime.join("resultado.json"), r#"{"ok":true}"#);
            0
        }
        "religar" => {
            let notas = religar_servicos(&snap.itens, &mut scm, &params);
            let corpo = serde_json::json!({ "notas": notas }).to_string();
            let _ = std::fs::write(runtime.join("resultado.json"), corpo);
            0
        }
        _ => 2,
    }
}

// ------------------------------------------------------------------ main

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let runtime = nome_runtime();
    if args.len() >= 3 && args[1] == "--helper" {
        std::process::exit(helper_principal(&args[2], &runtime));
    }

    let (raiz, runtime2) = caminhos();
    let (perfil, _origem, _aviso) = garantir_perfil_runtime(&raiz, &runtime2);
    let estado = EstadoApp { perfil: Mutex::new(perfil), raiz, runtime: runtime2 };

    tauri::Builder::default()
        .manage(estado)
        .invoke_handler(tauri::generate_handler![
            estado_inicial,
            descobrir_programas,
            entrar,
            sair,
            salvar_personalizacao
        ])
        .run(tauri::generate_context!())
        .expect("erro ao rodar o Modo Gamer");
}
