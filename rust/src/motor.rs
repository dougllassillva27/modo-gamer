//! Motor puro do Modo Gamer: perfil, snapshot, servicos (logica) e programas.
//! Sem Win32 aqui dentro exceto tipos: SCM e processos entram por traits
//! injetaveis (scm.rs / provider.rs) para os testes usarem fakes.

use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};

// ------------------------------------------------------------------ perfil

pub const SCHEMA_PERFIL: u32 = 2;
pub const SCHEMA_SNAPSHOT: u32 = 1;

pub const NUNCA_PARAR: &[&str] = &[
    "rpcss", "dcomlaunch", "plugplay", "power", "lsm", "eventlog", "bfe",
    "mpssvc", "dhcp", "dnscache", "wcmsvc", "nsi", "schedule", "profsvc",
    "usermanager", "audiosrv", "audioendpointbuilder", "winmgmt", "samss",
    "gpsvc", "cryptsvc", "coremessagingregistrar", "brokerinfrastructure",
    "appinfo", "fontcache", "themes", "staterepository", "camsvc", "cdpsvc",
    "installservice", "vaultsvc", "hidserv", "shellhwetection",
    "securityhealthservice", "wscsvc", "mdcoresvc", "windefend", "sense",
    "wdnissvc",
    // cluster de rede/virtualizacao: parar aqui derruba o Default Switch
    // e pode pendurar o entrar (medido em 30/12/2026)
    "hns", "vmcompute", "vmms", "vmsp", "wslservice", "lxssmanager",
    "hvhost", "vmickvpexchange", "vmicguestinterface", "vmicshutdown",
    "vmictimesync", "vmicvss", "vmicrdv", "vmicvmsession",
];

pub const KEEP_LIST_EXES: &[&str] = &[
    "hydra neo.exe", "autohotkey.exe", "autohotkey64.exe", "autohotkeyu64.exe",
    "msiafterburner.exe", "rtss.exe", "ghelper.exe", "tailscale.exe",
    "tailscale-ipn.exe",
];

pub const PROTEGIDOS_EXTRA: &[&str] = &[
    "idle", "system", "registry", "smss.exe", "csrss.exe", "wininit.exe",
    "winlogon.exe", "services.exe", "lsass.exe", "svchost.exe", "dwm.exe",
    "explorer.exe", "conhost.exe", "fontdrvhost.exe", "sihost.exe",
    "ctfmon.exe", "runtimebroker.exe", "searchhost.exe",
    "searchprotocolhost.exe", "searchfilterhost.exe", "startmenuexperiencehost.exe",
    "shellexperiencehost.exe", "textinputhost.exe", "applicationframehost.exe",
    "systemsettings.exe", "sppsvc.exe", "trustedinstaller.exe",
    "vssvc.exe", "mpcmdrun.exe", "nissrv.exe", "securityhealthservice.exe",
    "securityhealthsystray.exe", "msascuil.exe",
    // contrapartidas em exe de servicos parados pelo helper: o servico para
    // primeiro e o processo sai junto; fechar por programa so gera
    // identidade divergente (medido em 30/12/2026)
    "anydesk.exe", "filesynchelper.exe", "officeclicktorun.exe",
    "googlechromecredentialprovider.exe",
    // Credential Guard / processos isolados criticos: terminar qualquer um
    // destes derruba o Windows com BSOD 0xEF (medido em 30/12/2026)
    "lsaiso.exe", "ngciso.exe",
    // contrapartidas em exe de servicos que ja estao na lista dura
    "mpdefendercoreservice.exe", "msmpeng.exe",
    // sessao de entrada e overlay: fechar quebra ponteiro/teclado/sessao
    // grafica (medido em 30/12/2026: ponteiro sumiu com o overlay Intel fora)
    "taskmgr.exe", "quicklook.exe", "wscript.exe", "cscript.exe",
    "igfxem.exe", "igfxcuiservice.exe", "igfxtray.exe", "igfxpersist.exe",
    "intelgraphicssoftware.service.exe", "ashotplugctrl.exe",
    "asmonitorcontrol.exe",
    "dllhost.exe", "rundll32.exe", "consent.exe", "credentialuibroker.exe",
    "logonui.exe", "fontdrvhost.exe", "audiodg.exe", "spoolss.exe",
    "searchindexer.exe", "searchprotocolhost.exe", "searchfilterhost.exe",
    // cluster WSL/Hyper-V: fora da lista de programas tambem (parar derruba
    // o Default Switch e pode pendurar o entrar; medido em 30/12/2026)
    "vmcompute.exe", "vmms.exe", "vmsp.exe", "vmwp.exe", "vmspvss.exe",
    "wslservice.exe", "wslhost.exe", "wsl.exe", "bash.exe", "lxssmanager.exe",
    "console.exe", "hvhost.exe", "vmicsvc.exe", "vmictimesync.exe",
    "vmicguestinterface.exe", "vmickvpexchange.exe", "vmicshutdown.exe",
    "vmicvss.exe", "vmicrdv.exe", "hnssvc.exe", "hns.exe",
];

pub fn protegido_exe(exe_lower: &str) -> bool {
    KEEP_LIST_EXES.contains(&exe_lower) || PROTEGIDOS_EXTRA.contains(&exe_lower)
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ServicoPerfil {
    pub nome: String,
    pub amigavel: String,
    #[serde(default)]
    pub consequencia: String,
    pub grupo: String,
    #[serde(default)]
    pub padrao: bool,
    #[serde(rename = "revisadoEm", default)]
    pub revisado_em: String,
    #[serde(rename = "preCheck", default)]
    pub pre_check: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ProgramaPerfil {
    pub nome: String,
    #[serde(default)]
    pub amigavel: String,
    pub exe: String,
    #[serde(default)]
    pub padrao: bool,
    #[serde(rename = "foraV1", default)]
    pub fora_v1: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Perfil {
    pub schema: u32,
    #[serde(default)]
    pub servicos: Vec<ServicoPerfil>,
    #[serde(default)]
    pub programas: Vec<ProgramaPerfil>,
    #[serde(rename = "selecao_programas", default)]
    pub selecao_programas: Vec<String>,
}

fn revisao_ok(valor: &str) -> bool {
    let partes: Vec<&str> = valor.split('-').collect();
    if partes.len() != 2 {
        return false;
    }
    let (Ok(ano), Ok(mes)) = (partes[0].parse::<i32>(), partes[1].parse::<i32>()) else {
        return false;
    };
    (2000..=2100).contains(&ano) && (1..=12).contains(&mes)
}

pub fn item_vencido(revisado_em: &str, hoje: (i32, u32)) -> bool {
    if !revisao_ok(revisado_em) {
        return true;
    }
    let ano: i32 = revisado_em[..4].parse().unwrap_or(2000);
    let mes: u32 = revisado_em[5..7].parse().unwrap_or(1);
    let idade = (hoje.0 - ano) * 12 + hoje.1 as i32 - mes as i32;
    idade > 6
}

/// Exes (lower) que o dono marcou para fechar. Aceita a selecao nova
/// (`selecao_programas`) e a lista antiga (`programas` com padrao).
pub fn selecao_de(perfil: &Perfil) -> HashSet<String> {
    let mut sel = HashSet::new();
    if !perfil.selecao_programas.is_empty() || perfil.schema >= 2 {
        for exe in &perfil.selecao_programas {
            let e = exe.trim().to_lowercase();
            if !e.is_empty() {
                sel.insert(e);
            }
        }
        return sel;
    }
    for p in &perfil.programas {
        if p.padrao && !p.fora_v1 {
            let e = p.exe.trim().to_lowercase();
            if !e.is_empty() {
                sel.insert(e);
            }
        }
    }
    sel
}

/// Valida e normaliza. Servico da lista dura ou programa protegido derruba
/// o perfil inteiro (design sec. 4 e 5 RS8). Schema 1 migra para schema 2.
pub fn validar_perfil(bruto: &serde_json::Value) -> (bool, Vec<String>, Option<Perfil>) {
    let mut erros: Vec<String> = Vec::new();
    let Ok(perfil) = serde_json::from_value::<Perfil>(bruto.clone()) else {
        return (false, vec!["perfil nao e um objeto JSON valido".into()], None);
    };
    if perfil.schema != 1 && perfil.schema != SCHEMA_PERFIL {
        erros.push(format!("schema do perfil invalido: {}", perfil.schema));
    }
    if perfil.servicos.is_empty() {
        erros.push("lista 'servicos' ausente ou vazia".into());
    }
    let mut vistos: HashSet<String> = HashSet::new();
    let mut limpos: Vec<ServicoPerfil> = Vec::new();
    for s in &perfil.servicos {
        let nome = s.nome.trim().to_string();
        let chave = nome.to_lowercase();
        if nome.is_empty() {
            erros.push("servico sem nome".into());
            continue;
        }
        if !vistos.insert(chave.clone()) {
            erros.push(format!("servico duplicado: {nome}"));
            continue;
        }
        if NUNCA_PARAR.contains(&chave.as_str()) {
            erros.push(format!("servico na lista dura de nunca parar: {nome}"));
        }
        if !matches!(s.grupo.as_str(), "A" | "B" | "C") {
            erros.push(format!("grupo invalido em {nome}: {}", s.grupo));
        }
        if !revisao_ok(&s.revisado_em) {
            erros.push(format!("revisadoEm invalido em {nome}: {}", s.revisado_em));
        }
        if s.amigavel.trim().is_empty() {
            erros.push(format!("sem nome amigavel: {nome}"));
        }
        limpos.push(ServicoPerfil {
            nome,
            amigavel: s.amigavel.clone(),
            consequencia: s.consequencia.clone(),
            grupo: s.grupo.clone(),
            padrao: s.padrao,
            revisado_em: s.revisado_em.clone(),
            pre_check: s.pre_check.clone(),
        });
    }
    let selecao = selecao_de(&perfil);
    let mut limpos_prog: Vec<ProgramaPerfil> = Vec::new();
    let mut ordenada: Vec<String> = selecao.iter().cloned().collect();
    ordenada.sort();
    for exe in &ordenada {
        if exe.contains('\\') || exe.contains('/') || exe.contains(':') {
            erros.push(format!("exe invalido na selecao (so nome, sem caminho): {exe:?}"));
            continue;
        }
        if protegido_exe(exe) {
            erros.push(format!("programa protegido nao pode fechar: {exe}"));
            continue;
        }
        let mut rotulo = exe.clone();
        for p in &perfil.programas {
            if p.exe.to_lowercase() == *exe {
                if !p.amigavel.trim().is_empty() {
                    rotulo = p.amigavel.clone();
                } else if !p.nome.trim().is_empty() {
                    rotulo = p.nome.clone();
                }
                break;
            }
        }
        limpos_prog.push(ProgramaPerfil {
            nome: exe.strip_suffix(".exe").unwrap_or(exe).to_string(),
            amigavel: rotulo,
            exe: exe.clone(),
            padrao: true,
            fora_v1: false,
        });
    }
    if !erros.is_empty() {
        return (false, erros, None);
    }
    (true, vec![], Some(Perfil {
        schema: SCHEMA_PERFIL,
        servicos: limpos,
        programas: limpos_prog,
        selecao_programas: ordenada,
    }))
}

fn ler_json_seguro(caminho: &Path) -> Option<serde_json::Value> {
    let txt = std::fs::read_to_string(caminho).ok()?;
    serde_json::from_str(&txt).ok()
}

/// Devolve (perfil, origem, aviso). Runtime valido manda; invalido cai para
/// a seed do repo com aviso; seed invalida e erro duro.
pub fn garantir_perfil_runtime(raiz: &Path, runtime: &Path) -> (Perfil, String, String) {
    std::fs::create_dir_all(runtime).expect("criar runtime");
    let destino = runtime.join("perfis.json");
    let mut aviso = String::new();
    if destino.exists() {
        if let Some(dados) = ler_json_seguro(&destino) {
            let (ok, _, limpo) = validar_perfil(&dados);
            if let Some(limpo) = limpo.filter(|_| ok) {
                return (limpo, "runtime".into(), String::new());
            }
        }
        aviso = "perfil de runtime invalido, voltando para a copia do projeto".into();
    }
    let seed = ler_json_seguro(&raiz.join("perfis.json"))
        .expect("perfis.json do projeto nao encontrado");
    let (ok, erros, limpo) = validar_perfil(&seed);
    assert!(ok, "perfis.json do projeto invalido: {erros:?}");
    let limpo = limpo.unwrap();
    std::fs::write(&destino, serde_json::to_string_pretty(&limpo).unwrap())
        .expect("gravar perfil de runtime");
    (limpo, "seed".into(), aviso)
}

// ---------------------------------------------------------------- snapshot

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct DependenteSnap {
    pub nome: String,
    #[serde(rename = "estadoAnterior", default)]
    pub estado_anterior: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct ItemSnapshot {
    #[serde(rename = "tipo", default)]
    pub tipo: String,
    #[serde(rename = "nome", default)]
    pub nome: String,
    #[serde(rename = "amigavel", default)]
    pub amigavel: String,
    #[serde(rename = "exe", default)]
    pub exe: String,
    #[serde(rename = "estadoAnterior", default)]
    pub estado_anterior: Option<String>,
    #[serde(rename = "resultado", default)]
    pub resultado: String,
    #[serde(rename = "dependentes", default)]
    pub dependentes: Vec<DependenteSnap>,
    #[serde(rename = "ultimoEstado", default)]
    pub ultimo_estado: Option<String>,
    #[serde(rename = "erro", default)]
    pub erro: Option<String>,
    #[serde(rename = "nota", default)]
    pub nota: Option<String>,
    #[serde(rename = "pid", default)]
    pub pid: Option<u32>,
    #[serde(rename = "caminho", default)]
    pub caminho: String,
    #[serde(rename = "sessao", default)]
    pub sessao: u32,
    #[serde(rename = "criacao", default)]
    pub criacao: Option<String>,
    #[serde(rename = "janela", default)]
    pub janela: u64,
    #[serde(rename = "titulo", default)]
    pub titulo: String,
    #[serde(rename = "semJanela", default)]
    pub sem_janela: bool,
    #[serde(rename = "arvore", default)]
    pub arvore: Vec<u32>,
    #[serde(rename = "args", default)]
    pub args: Vec<String>,
    #[serde(rename = "marcador", skip_serializing_if = "Option::is_none")]
    pub marcador: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Snapshot {
    pub schema: u32,
    pub txid: String,
    #[serde(rename = "criadoEm")]
    pub criado_em: String,
    #[serde(default)]
    pub modo: Option<String>,
    #[serde(default)]
    pub itens: Vec<ItemSnapshot>,
    #[serde(rename = "marcador", default, skip_serializing_if = "Option::is_none")]
    pub marcador: Option<String>,
}

fn novo_txid() -> String {
    // 8 bytes de entropia do sistema + tempo; suficiente para casar log<->disco
    let nanos = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    let mut x = (nanos as u64) ^ (std::process::id() as u64).wrapping_mul(0x9E37_79B9);
    let mut s = String::with_capacity(16);
    for _ in 0..16 {
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        s.push_str(&format!("{:x}", (x & 0xf) as u8));
    }
    s
}

pub fn novo_snapshot() -> Snapshot {
    Snapshot {
        schema: SCHEMA_SNAPSHOT,
        txid: novo_txid(),
        criado_em: chrono_agora(),
        modo: None,
        itens: vec![],
        marcador: None,
    }
}

fn chrono_agora() -> String {
    // Sem crate de data: formato ISO local via segundos epoch nao serve para
    // exibicao; usamos o relogio do sistema em UTC bruto e a UI formata.
    let secs = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    format_iso_utc(secs)
}

fn format_iso_utc(secs: u64) -> String {
    let dias = (secs / 86_400) as i64;
    let resto = secs % 86_400;
    let (h, mi, s) = (resto / 3600, (resto % 3600) / 60, resto % 60);
    // algoritmo civil de Howard Hinnant
    let z = dias + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let ano = if m <= 2 { y + 1 } else { y };
    format!("{ano:04}-{m:02}-{d:02}T{h:02}:{mi:02}:{s:02}")
}

pub fn nome_runtime() -> PathBuf {
    let base = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|| std::env::home_dir().unwrap_or_default().join("AppData").join("Local"));
    base.join("ModoGamer")
}

fn escrever_atomico(dados: &Snapshot, destino: &Path) {
    let tmp = destino.with_extension("tmp.json");
    std::fs::write(&tmp, serde_json::to_string_pretty(dados).unwrap())
        .expect("gravar snapshot temporario");
    std::fs::rename(&tmp, destino).expect("substituir snapshot");
}

/// Grava com backup: a copia guarda a mesma gravacao boa (mesmo txid).
pub fn salvar_snapshot(snap: &Snapshot, runtime: &Path) {
    std::fs::create_dir_all(runtime).expect("criar runtime");
    escrever_atomico(snap, &runtime.join("estado.json"));
    escrever_atomico(snap, &runtime.join("estado.bak.json"));
    registrar_log(runtime, &format!("snapshot salvo txid={} modo={}",
                                     snap.txid, snap.modo.as_deref().unwrap_or("null")));
}

pub fn registrar_log(runtime: &Path, mensagem: &str) {
    std::fs::create_dir_all(runtime).ok();
    let carimbo = chrono_agora();
    let linha = format!("{carimbo} {mensagem}\n");
    use std::io::Write;
    let _ = std::fs::OpenOptions::new()
        .create(true).append(true)
        .open(runtime.join("modo-gamer.log"))
        .and_then(|mut f| f.write_all(linha.as_bytes()));
}

pub fn txids_do_log(runtime: &Path) -> Vec<String> {
    let Ok(txt) = std::fs::read_to_string(runtime.join("modo-gamer.log")) else {
        return vec![];
    };
    let mut achados = Vec::new();
    for linha in txt.lines() {
        if let Some(pos) = linha.find("txid=") {
            let resto = &linha[pos + 5..];
            let txid: String = resto.chars().take_while(|c| c.is_ascii_alphanumeric()).collect();
            if !txid.is_empty() {
                achados.push(txid);
            }
        }
    }
    achados
}

pub fn ultimo_txid_log(runtime: &Path) -> Option<String> {
    txids_do_log(runtime).into_iter().last()
}

fn snapshot_valido(dados: &serde_json::Value) -> bool {
    dados.get("schema").and_then(|v| v.as_u64()) == Some(SCHEMA_SNAPSHOT as u64)
        && dados.get("txid").and_then(|v| v.as_str()).is_some()
        && dados.get("itens").and_then(|v| v.as_array()).is_some()
}

pub fn carregar_snapshot(runtime: &Path) -> Option<Snapshot> {
    let dados = ler_json_seguro(&runtime.join("estado.json"))?;
    if !snapshot_valido(&dados) {
        return None;
    }
    serde_json::from_value(dados).ok()
}

/// Principal valido -> "principal". Corrompido -> backup so se o txid estiver
/// entre os ultimos dois do log (design sec. 9 item 7).
pub fn carregar_com_recuperacao(runtime: &Path) -> (Option<Snapshot>, String, String) {
    if let Some(snap) = carregar_snapshot(runtime) {
        return (Some(snap), "principal".into(), String::new());
    }
    let principal = runtime.join("estado.json");
    let bak = runtime.join("estado.bak.json");
    if !principal.exists() && !bak.exists() {
        return (None, "nenhum".into(), "nenhum snapshot encontrado".into());
    }
    if bak.exists() {
        if let Some(dados) = ler_json_seguro(&bak) {
            if snapshot_valido(&dados) {
                if let Ok(snap) = serde_json::from_value::<Snapshot>(dados.clone()) {
                    let txids = txids_do_log(runtime);
                    let recentes: HashSet<&str> =
                        txids.iter().rev().take(2).map(|s| s.as_str()).collect();
                    if recentes.contains(snap.txid.as_str()) {
                        return (Some(snap), "backup".into(),
                                "arquivo principal corrompido, usando a copia de seguranca".into());
                    }
                }
            }
        }
    }
    (None, "nenhum".into(),
     "snapshot corrompido e copia de seguranca nao confere com o log".into())
}

pub fn snapshot_ativo(runtime: &Path) -> bool {
    carregar_snapshot(runtime).is_some()
}

pub fn apagar_snapshot(runtime: &Path) {
    let _ = std::fs::remove_file(runtime.join("estado.json"));
    let _ = std::fs::remove_file(runtime.join("estado.bak.json"));
}

// ---------------------------------------------------------------- memoria

#[cfg(windows)]
pub fn ram_livre_gb() -> f64 {
    crate::provider::ram_livre_gb()
}

#[cfg(not(windows))]
pub fn ram_livre_gb() -> f64 {
    0.0
}

// ---------------------------------------------------------------- servicos (logica)

#[derive(Debug, Clone, Copy)]
pub struct PararParams {
    pub espera_ms: u64,
    pub intervalo_ms: u64,
}

impl Default for PararParams {
    fn default() -> Self {
        Self { espera_ms: 10_000, intervalo_ms: 500 }
    }
}

pub trait ScmOps {
    fn estado(&self, nome: &str) -> Option<String>;
    fn dependentes_de(&self, nome: &str) -> Vec<String>;
    fn parar(&mut self, nome: &str) -> (bool, u32, Option<String>);
    fn iniciar(&mut self, nome: &str) -> (bool, u32, Option<String>);
}

fn esperar_estado<S: ScmOps>(scm: &S, nome: &str, alvo: &str, params: &PararParams) -> (bool, Option<String>) {
    let fim = Instant::now() + Duration::from_millis(params.espera_ms);
    let mut ultimo = None;
    loop {
        ultimo = scm.estado(nome);
        if ultimo.as_deref() == Some(alvo) {
            return (true, ultimo);
        }
        if Instant::now() >= fim {
            return (false, ultimo);
        }
        std::thread::sleep(Duration::from_millis(params.intervalo_ms.max(1)));
    }
}

fn aresta<S: ScmOps>(scm: &S, raiz: &str) -> HashMap<String, Option<String>> {
    let mut todos: HashMap<String, Option<String>> = HashMap::new();
    let mut fila = vec![raiz.to_string()];
    let mut vistos: HashSet<String> = HashSet::new();
    while let Some(atual) = fila.first().cloned() {
        fila.remove(0);
        if !vistos.insert(atual.clone()) {
            continue;
        }
        todos.insert(atual.clone(), scm.estado(&atual));
        for d in scm.dependentes_de(&atual) {
            if !vistos.contains(&d) {
                fila.push(d);
            }
        }
    }
    todos
}

fn ordem_parada<S: ScmOps>(scm: &S, grupo: &[String]) -> Vec<String> {
    fn visita<S: ScmOps>(scm: &S, n: &str, vistos: &mut HashSet<String>, ordem: &mut Vec<String>) {
        if !vistos.insert(n.to_string()) {
            return;
        }
        for d in scm.dependentes_de(n) {
            visita(scm, &d, vistos, ordem);
        }
        ordem.push(n.to_string());
    }
    let mut ordem = Vec::new();
    let mut vistos = HashSet::new();
    for n in grupo {
        visita(scm, n, &mut vistos, &mut ordem);
    }
    ordem
}

/// Para os servicos nomeados atualizando snap.itens in-place (design sec. 3.3).
/// Devolve mapa nome -> ok.
pub fn parar_servicos<S: ScmOps>(
    snap: &mut Snapshot,
    nomes: &[String],
    scm: &mut S,
    params: &PararParams,
) -> HashMap<String, bool> {
    let mut resultado: HashMap<String, bool> = HashMap::new();
    for nome in nomes {
        let idx = snap.itens.iter().position(|i| i.tipo == "servico" && &i.nome == nome);
        if NUNCA_PARAR.contains(&nome.to_lowercase().as_str()) {
            if let Some(i) = idx {
                snap.itens[i].resultado = "recusado".into();
                snap.itens[i].nota = Some("servico protegido pelo motor".into());
            }
            resultado.insert(nome.clone(), false);
            continue;
        }
        let estado_atual = scm.estado(nome);
        match estado_atual.as_deref() {
            Some("STOPPED") => {
                if let Some(i) = idx {
                    snap.itens[i].estado_anterior = Some("STOPPED".into());
                    snap.itens[i].resultado = "feito".into();
                    snap.itens[i].nota = Some("ja estava parado".into());
                }
                resultado.insert(nome.clone(), true);
                continue;
            }
            None => {
                if let Some(i) = idx {
                    snap.itens[i].resultado = "falhou".into();
                    snap.itens[i].erro = Some("servico nao encontrado".into());
                }
                resultado.insert(nome.clone(), false);
                continue;
            }
            _ => {}
        }
        // ramo: dependentes transitivos lidos do SCM vivo agora
        let deps = aresta(scm, nome);
        let ordem = ordem_parada(scm, &[nome.clone()]);
        let lista_deps: Vec<DependenteSnap> = ordem.iter()
            .filter(|d| *d != nome)
            .map(|d| DependenteSnap {
                nome: d.clone(),
                estado_anterior: deps.get(d).cloned().flatten().unwrap_or_default(),
            })
            .collect();
        if let Some(i) = idx {
            snap.itens[i].dependentes = lista_deps;
        }
        let mut ok_ramo = true;
        for alvo in &ordem {
            if scm.estado(alvo).as_deref() == Some("STOPPED") {
                continue;
            }
            let (ok, cod, _) = scm.parar(alvo);
            let ok = ok || cod == 1062; // ERROR_SERVICE_NOT_ACTIVE = ja parou
            if !ok {
                ok_ramo = false;
                if let Some(i) = idx {
                    if alvo == nome {
                        snap.itens[i].erro = Some(format!("ControlService devolveu {cod}"));
                    }
                }
                break;
            }
            let (atingiu, ultimo) = esperar_estado(scm, alvo, "STOPPED", params);
            if !atingiu {
                ok_ramo = false;
                if let Some(i) = idx {
                    if alvo == nome {
                        snap.itens[i].ultimo_estado =
                            Some(ultimo.unwrap_or_else(|| "DESCONHECIDO".into()));
                    }
                }
                break;
            }
        }
        if let Some(i) = idx {
            snap.itens[i].resultado = if ok_ramo { "feito" } else { "falhou" }.into();
            if !ok_ramo && snap.itens[i].ultimo_estado.is_none() {
                snap.itens[i].ultimo_estado = scm.estado(nome).or(Some("DESCONHECIDO".into()));
            }
        }
        resultado.insert(nome.clone(), ok_ramo);
    }
    resultado
}

/// Religa servicos parados pelo app. So quem estava rodando quando o ramo
/// comecou; ja ativo por gatilho proprio vira nota (design sec. 3.6).
pub fn religar_servicos<S: ScmOps>(
    itens: &[ItemSnapshot],
    scm: &mut S,
    params: &PararParams,
) -> Vec<String> {
    let mut notas = Vec::new();
    for item in itens {
        if item.tipo != "servico" {
            continue;
        }
        if !matches!(item.resultado.as_str(), "feito" | "falhou") {
            continue;
        }
        let mut ramo: Vec<String> = item.dependentes.iter()
            .filter(|d| d.estado_anterior != "STOPPED")
            .map(|d| d.nome.clone())
            .collect();
        if item.estado_anterior.as_deref() == Some("RUNNING") {
            ramo.push(item.nome.clone());
        }
        for alvo in ramo.iter().rev() {
            match scm.estado(alvo).as_deref() {
                Some("RUNNING") => {
                    notas.push(format!("{alvo}: ja estava ativo"));
                    continue;
                }
                _ => {}
            }
            let (ok, cod, _) = scm.iniciar(alvo);
            if !ok {
                notas.push(format!("{alvo}: falhou ao religar (erro {cod})"));
                continue;
            }
            let (atingiu, _) = esperar_estado(scm, alvo, "RUNNING", params);
            notas.push(if atingiu {
                format!("{alvo}: religado")
            } else {
                format!("{alvo}: nao confirmou RUNNING em {}s", params.espera_ms / 1000)
            });
        }
    }
    notas
}

// ---------------------------------------------------------------- programas

#[derive(Debug, Clone, PartialEq)]
pub struct ProcessoInfo {
    pub pid: u32,
    pub ppid: u32,
    pub nome: String,      // exe
    pub caminho: String,   // ExecutablePath completo
    pub sessao: u32,
    pub criacao: String,   // CreationDate (string WMI)
    pub janela: u64,       // hwnd principal visivel, 0 se nao houver
    pub titulo: String,
}

pub trait ProviderProcessos {
    fn processos(&self) -> Vec<ProcessoInfo>;
    fn linha_de_comando(&self, pid: u32) -> String;
    fn enviar_fechar(&mut self, hwnd: u64);
    fn vivo(&self, pid: u32) -> bool;
    fn forcar(&mut self, pids: &[u32]);
}

/// Politica de fechamento a forca (design D4 + opcao "forcar fechamento").
pub enum ForcaPolitica<'a> {
    /// Pergunta item a item (padrao seguro).
    Perguntar(&'a dyn Fn(&ItemSnapshot) -> bool),
    /// O dono ligou "forcar fechamento": forca sem perguntar.
    Sempre,
    /// Nunca forca (so gracioso).
    Nunca,
}

impl<'a> ForcaPolitica<'a> {
    pub fn permite(&self, item: &ItemSnapshot) -> bool {
        match self {
            ForcaPolitica::Perguntar(f) => f(item),
            ForcaPolitica::Sempre => true,
            ForcaPolitica::Nunca => false,
        }
    }
}

pub fn rotulo_programa(proc: &ProcessoInfo) -> String {
    let titulo = proc.titulo.trim();
    if !titulo.is_empty() {
        titulo.to_string()
    } else {
        proc.nome.clone()
    }
}

/// Divide a linha de comando Windows (regra CommandLineToArgvW).
pub fn dividir_comando(cmdline: &str) -> Vec<String> {
    let mut tokens = Vec::new();
    let mut atual = String::new();
    let mut dentro = false;
    let chars: Vec<char> = cmdline.chars().collect();
    let mut i = 0;
    while i < chars.len() {
        let ch = chars[i];
        if ch == '\\' && i + 1 < chars.len() && chars[i + 1] == '"' {
            atual.push('\\');
            i += 2;
            continue;
        }
        if ch == '"' {
            dentro = !dentro;
            i += 1;
            continue;
        }
        if (ch == ' ' || ch == '\t') && !dentro {
            if !atual.is_empty() {
                tokens.push(std::mem::take(&mut atual));
            }
            i += 1;
            continue;
        }
        atual.push(ch);
        i += 1;
    }
    if !atual.is_empty() {
        tokens.push(atual);
    }
    tokens
}

fn arvore_de(processos: &[ProcessoInfo], raiz_pid: u32) -> Vec<u32> {
    let mut filhos: HashMap<u32, Vec<u32>> = HashMap::new();
    for p in processos {
        filhos.entry(p.ppid).or_default().push(p.pid);
    }
    let mut vistos = Vec::new();
    let mut marca: HashSet<u32> = HashSet::new();
    let mut pilha = vec![raiz_pid];
    while let Some(atual) = pilha.first().cloned() {
        pilha.remove(0);
        if !marca.insert(atual) {
            continue;
        }
        vistos.push(atual);
        if let Some(f) = filhos.get(&atual) {
            pilha.extend(f.iter().cloned());
        }
    }
    vistos
}

/// Lista o que o dono pode marcar: processos da propria sessao com caminho,
/// fora da lista protegida. Um item por exe (representante com janela).
pub fn descobrir_programas(provider: &dyn ProviderProcessos, sessao_atual: Option<u32>) -> Vec<ProgramaDescoberto> {
    let sessao = sessao_atual.or_else(|| {
        #[cfg(windows)]
        { Some(crate::provider::sessao_atual()) }
        #[cfg(not(windows))]
        { None }
    });
    let mut por_exe: HashMap<String, ProcessoInfo> = HashMap::new();
    for p in provider.processos() {
        let chave = p.nome.trim().to_lowercase();
        if chave.is_empty() || p.caminho.trim().is_empty() {
            continue;
        }
        if protegido_exe(&chave) {
            continue;
        }
        if let Some(s) = sessao {
            if p.sessao != s {
                continue;
            }
        }
        match por_exe.get(&chave) {
            None => {
                por_exe.insert(chave, p);
            }
            Some(atual) => {
                if p.janela != 0 && atual.janela == 0 {
                    por_exe.insert(chave, p);
                }
            }
        }
    }
    let mut chaves: Vec<String> = por_exe.keys().cloned().collect();
    chaves.sort();
    chaves.iter().map(|chave| {
        let p = &por_exe[chave];
        ProgramaDescoberto {
            exe: chave.clone(),
            nome: p.nome.clone(),
            amigavel: rotulo_programa(p),
            caminho: p.caminho.clone(),
            janela: p.janela,
            titulo: p.titulo.clone(),
            pid: p.pid,
        }
    }).collect()
}

#[derive(Debug, Clone)]
pub struct ProgramaDescoberto {
    pub exe: String,
    pub nome: String,
    pub amigavel: String,
    pub caminho: String,
    pub janela: u64,
    pub titulo: String,
    pub pid: u32,
}

/// Captura a identidade de cada exe marcado na selecao do dono.
pub fn capturar_programas(perfil: &Perfil, provider: &dyn ProviderProcessos) -> Vec<ItemSnapshot> {
    let selecao = selecao_de(perfil);
    let vivos = provider.processos();
    let mut por_exe: HashMap<String, Vec<ProcessoInfo>> = HashMap::new();
    for p in &vivos {
        por_exe.entry(p.nome.trim().to_lowercase()).or_default().push(p.clone());
    }
    let mut ordenada: Vec<String> = selecao.iter().cloned().collect();
    ordenada.sort();
    let mut itens = Vec::new();
    for exe in ordenada {
        let mut item = ItemSnapshot {
            tipo: "programa".into(),
            nome: exe.strip_suffix(".exe").unwrap_or(&exe).to_string(),
            amigavel: exe.clone(),
            exe: exe.clone(),
            resultado: "planejado".into(),
            ..Default::default()
        };
        let Some(achados) = por_exe.get(&exe) else {
            item.resultado = "feito".into();
            item.nota = Some("nao estava aberto".into());
            itens.push(item);
            continue;
        };
        // Dono = raiz do exe (mestre), NAO o primeiro com janela: apps
        // multi-processo (Chrome etc.) tem a janela num filho; capturar o
        // filho faz a identidade divergir quando ele sai e o mestre fica.
        let pids: HashSet<u32> = achados.iter().map(|p| p.pid).collect();
        let raiz = achados.iter()
            .find(|p| !pids.contains(&p.ppid))
            .unwrap_or(&achados[0]);
        let dono = raiz;
        item.amigavel = {
            // rotulo pela janela visivel do grupo, se houver
            let com_janela = achados.iter().find(|p| p.janela != 0);
            match com_janela {
                Some(cj) => rotulo_programa(cj),
                None => rotulo_programa(dono),
            }
        };
        item.pid = Some(dono.pid);
        item.caminho = dono.caminho.clone();
        item.sessao = dono.sessao;
        item.criacao = Some(dono.criacao.clone()).filter(|s| !s.is_empty());
        item.janela = dono.janela;
        item.titulo = dono.titulo.clone();
        item.sem_janela = dono.janela == 0;
        item.arvore = arvore_de(&vivos, dono.pid);
        let partes = dividir_comando(&provider.linha_de_comando(dono.pid));
        item.args = if partes.len() > 1 { partes[1..].to_vec() } else { vec![] };
        itens.push(item);
    }
    itens
}

fn identidade_confere(item: &ItemSnapshot, provider: &dyn ProviderProcessos) -> bool {
    let Some(pid) = item.pid else { return false };
    for p in provider.processos() {
        if p.pid != pid {
            continue;
        }
        if p.caminho.to_lowercase() != item.caminho.to_lowercase() {
            return false;
        }
        if p.sessao != item.sessao {
            return false;
        }
        if let Some(criacao) = &item.criacao {
            if &p.criacao != criacao {
                return false;
            }
        }
        return true;
    }
    false
}

/// Fecha programas do snapshot. Com janela: WM_CLOSE primeiro, /F so com a
/// politica permitir. Sem janela: direto para a politica (perguntar/sempre).
pub fn fechar_programas<P: ProviderProcessos>(
    snap: &mut Snapshot,
    provider: &mut P,
    politica: ForcaPolitica,
    espera_ms: u64,
    intervalo_ms: u64,
) {
    for item in snap.itens.iter_mut() {
        if item.tipo != "programa" {
            continue;
        }
        let Some(pid) = item.pid else { continue };
        if !identidade_confere(item, &*provider) {
            item.resultado = "falhou".into();
            item.nota = Some("identidade mudou antes de fechar (protegido)".into());
            item.erro = Some("identidade divergente".into());
            continue;
        }
        if item.sem_janela {
            item.resultado = "falhou".into();
            item.nota = Some("sem janela: continua aberto (forca nao confirmada)".into());
            if politica.permite(item) {
                let mut pids: Vec<u32> = item.arvore.iter().cloned()
                    .filter(|p| provider.vivo(*p)).collect();
                if !pids.contains(&pid) {
                    pids.insert(0, pid);
                }
                provider.forcar(&pids);
                item.resultado = "feito".into();
                item.nota = Some("fechado a forca com confirmacao (sem janela)".into());
            }
            continue;
        }
        item.resultado = "falhou".into();
        item.nota = Some("nao fechou".into());
        if item.janela != 0 {
            provider.enviar_fechar(item.janela);
        }
        let fim = Instant::now() + Duration::from_millis(espera_ms);
        loop {
            if !provider.vivo(pid) {
                item.resultado = "feito".into();
                item.nota = Some("fechado com educacao".into());
                break;
            }
            if Instant::now() >= fim {
                break;
            }
            std::thread::sleep(Duration::from_millis(intervalo_ms.max(1)));
        }
        if item.resultado == "feito" {
            continue;
        }
        if politica.permite(item) {
            let mut pids: Vec<u32> = item.arvore.iter().cloned()
                .filter(|p| provider.vivo(*p)).collect();
            if !pids.contains(&pid) {
                pids.insert(0, pid);
            }
            provider.forcar(&pids);
            item.resultado = "feito".into();
            item.nota = Some("fechado a forca com confirmacao".into());
        } else {
            item.nota = Some("continua aberto (forca nao confirmada)".into());
        }
    }
}

/// Relanca o dono e confere: janela visivel, ou processo vivo (bandeja).
pub fn reabrir_programas<P: ProviderProcessos>(
    itens: &[ItemSnapshot],
    provider: &P,
    lancador: &dyn Fn(&str, &[String]),
    espera_ms: u64,
    intervalo_ms: u64,
) -> Vec<String> {
    let mut notas = Vec::new();
    for item in itens {
        if item.tipo != "programa" || item.resultado != "feito" {
            continue;
        }
        if item.pid.is_none() {
            continue;
        }
        if item.caminho.is_empty() {
            notas.push(format!("{}: sem caminho para reabrir",
                               if item.amigavel.is_empty() { &item.nome } else { &item.amigavel }));
            continue;
        }
        lancador(&item.caminho, &item.args);
        let exe = item.exe.to_lowercase();
        let amigavel = if item.amigavel.is_empty() { item.nome.clone() } else { item.amigavel.clone() };
        let mut achou_janela = false;
        let mut achou_processo = false;
        let fim = Instant::now() + Duration::from_millis(espera_ms);
        loop {
            for p in provider.processos() {
                if p.nome.trim().to_lowercase() == exe {
                    achou_processo = true;
                    if p.janela != 0 {
                        achou_janela = true;
                        break;
                    }
                }
            }
            if achou_janela || achou_processo || Instant::now() >= fim {
                break;
            }
            std::thread::sleep(Duration::from_millis(intervalo_ms.max(1)));
        }
        notas.push(if achou_janela {
            format!("{amigavel}: reaberto")
        } else if achou_processo {
            format!("{amigavel}: reabriu em segundo plano")
        } else {
            format!("{amigavel}: nao voltou")
        });
    }
    notas
}

/// Lanca programa pela janela (token normal, nunca elevado).
pub fn lancador_padrao(caminho: &str, args: &[String]) {
    #[cfg(windows)]
    {
        use std::process::Command;
        let _ = Command::new(caminho).args(args).spawn();
    }
    #[cfg(not(windows))]
    {
        let _ = (caminho, args);
    }
}
