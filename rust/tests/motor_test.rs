//! Testes do motor (sem janela, sem tocar no sistema real exceto smoke explicito).
//! Os fakes reproduzem os erros reais do SCM/Windows (dependente rodando,
//! nao aceita stop, pendurado em STOP_PENDING, janela que nao responde).

use std::collections::HashMap;
use std::path::PathBuf;

use modo_gamer::motor::{
    capturar_programas, descobrir_programas, fechar_programas, reabrir_programas,
    salvar_snapshot, carregar_snapshot, carregar_com_recuperacao, snapshot_ativo,
    apagar_snapshot, ultimo_txid_log, txids_do_log, novo_snapshot, validar_perfil,
    garantir_perfil_runtime, item_vencido, ItemSnapshot, PararParams, parar_servicos,
    religar_servicos, ProviderProcessos, ProcessoInfo, ForcaPolitica, ScmOps,
};

// ---------------------------------------------------------------- perfil

fn perfil_valido_minimo() -> serde_json::Value {
    serde_json::json!({
        "schema": 2,
        "servicos": [
            {"nome": "DiagTrack", "amigavel": "Telemetria do Windows",
             "consequencia": "coleta de diagnostico adiada", "grupo": "A",
             "padrao": true, "revisadoEm": "2026-12", "preCheck": null},
            {"nome": "UsoSvc", "amigavel": "Atualizacoes do Windows",
             "consequencia": "adiar atualizacoes durante a sessao", "grupo": "B",
             "padrao": false, "revisadoEm": "2026-12", "preCheck": null},
        ],
        "programas": [],
        "selecao_programas": ["chrome.exe"],
    })
}

#[test]
fn perfil_valido_passa() {
    let p = perfil_valido_minimo();
    let (ok, erros, limpo) = validar_perfil(&p);
    assert!(ok, "{erros:?}");
    let limpo = limpo.unwrap();
    assert_eq!(limpo.servicos.len(), 2);
    assert_eq!(limpo.selecao_programas, vec!["chrome.exe".to_string()]);
}

#[test]
fn perfil_rejeita_servico_nunca_parar() {
    let mut p = perfil_valido_minimo();
    p["servicos"].as_array_mut().unwrap().push(serde_json::json!({
        "nome": "RpcSs", "amigavel": "RPC", "consequencia": "", "grupo": "A",
        "padrao": true, "revisadoEm": "2026-12", "preCheck": null}));
    let (ok, erros, _) = validar_perfil(&p);
    assert!(!ok);
    assert!(erros.iter().any(|e| e.contains("RpcSs")));
}

#[test]
fn perfil_rejeita_servico_de_seguranca() {
    let mut p = perfil_valido_minimo();
    p["servicos"].as_array_mut().unwrap().push(serde_json::json!({
        "nome": "SecurityHealthService", "amigavel": "X", "consequencia": "",
        "grupo": "A", "padrao": true, "revisadoEm": "2026-12", "preCheck": null}));
    let (ok, _, _) = validar_perfil(&p);
    assert!(!ok);
}

#[test]
fn perfil_rejeita_programa_protegido() {
    let mut p = perfil_valido_minimo();
    p["selecao_programas"] = serde_json::json!(["rtss.exe"]);
    let (ok, erros, _) = validar_perfil(&p);
    assert!(!ok);
    assert!(erros.iter().any(|e| e.to_lowercase().contains("protegid")));
}

#[test]
fn perfil_rejeita_exe_com_caminho() {
    let mut p = perfil_valido_minimo();
    p["selecao_programas"] = serde_json::json!([r"C:\x\chrome.exe"]);
    let (ok, _, _) = validar_perfil(&p);
    assert!(!ok);
}

#[test]
fn perfil_rejeita_grupo_invalido_e_revisao_ruim() {
    let mut p = perfil_valido_minimo();
    p["servicos"][0]["grupo"] = serde_json::json!("Z");
    p["servicos"][0]["revisadoEm"] = serde_json::json!("2026-13");
    let (ok, erros, _) = validar_perfil(&p);
    assert!(!ok);
    assert!(erros.len() >= 2, "{erros:?}");
}

#[test]
fn item_vencido_mais_de_6_meses() {
    assert!(item_vencido("2026-01", (2026, 9)));
    assert!(!item_vencido("2026-06", (2026, 9)));
    assert!(!item_vencido("2026-12", (2026, 9)));
}

#[test]
fn garantir_perfil_copia_seed_e_reseta_invalido() {
    let tmp = tempfile_dir("mg-perfil");
    let raiz = tmp.join("raiz");
    let runtime = tmp.join("runtime");
    std::fs::create_dir_all(&raiz).unwrap();
    std::fs::write(
        raiz.join("perfis.json"),
        serde_json::to_string_pretty(&perfil_valido_minimo()).unwrap(),
    )
    .unwrap();
    let (perfil, origem, _aviso) = garantir_perfil_runtime(&raiz, &runtime);
    assert_eq!(origem, "seed");
    assert_eq!(perfil.schema, 2);
    assert!(runtime.join("perfis.json").exists());
    std::fs::write(runtime.join("perfis.json"), "{quebrado").unwrap();
    let (_p2, origem2, aviso2) = garantir_perfil_runtime(&raiz, &runtime);
    assert_eq!(origem2, "seed");
    assert!(aviso2.to_lowercase().contains("invalido"), "{aviso2}");
}

#[test]
fn perfil_schema1_migra_para_selecao() {
    let p = serde_json::json!({
        "schema": 1,
        "servicos": [
            {"nome": "DiagTrack", "amigavel": "Telemetria", "consequencia": "",
             "grupo": "A", "padrao": true, "revisadoEm": "2026-12", "preCheck": null}],
        "programas": [
            {"nome": "chrome", "amigavel": "Google Chrome", "exe": "chrome.exe",
             "padrao": true, "foraV1": false},
            {"nome": "onedrive", "amigavel": "OneDrive", "exe": "OneDrive.exe",
             "padrao": true, "foraV1": true},
        ],
    });
    let (ok, erros, limpo) = validar_perfil(&p);
    assert!(ok, "{erros:?}");
    let limpo = limpo.unwrap();
    assert_eq!(limpo.schema, 2);
    assert_eq!(limpo.selecao_programas, vec!["chrome.exe".to_string()]);
}

// ---------------------------------------------------------------- snapshot

fn tempfile_dir(tag: &str) -> PathBuf {
    let base = std::env::temp_dir().join(format!(
        "{}-{}-{}",
        tag,
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    ));
    std::fs::create_dir_all(&base).unwrap();
    base
}

#[test]
fn salvar_e_carregar_atomico_com_backup() {
    let d = tempfile_dir("mg-snap1");
    let mut s1 = novo_snapshot();
    s1.marcador = Some("primeiro".into());
    salvar_snapshot(&s1, &d);
    let carregado = carregar_snapshot(&d).unwrap();
    assert_eq!(carregado.marcador.as_deref(), Some("primeiro"));
    assert!(!carregado.txid.is_empty());
    let mut s2 = novo_snapshot();
    s2.marcador = Some("segundo".into());
    salvar_snapshot(&s2, &d);
    let bak: serde_json::Value =
        serde_json::from_str(&std::fs::read_to_string(d.join("estado.bak.json")).unwrap()).unwrap();
    assert_eq!(bak["marcador"], "segundo");
    assert_eq!(bak["txid"], s2.txid);
    assert_eq!(carregar_snapshot(&d).unwrap().marcador.as_deref(), Some("segundo"));
}

#[test]
fn recuperacao_usa_bak_quando_principal_corrompe() {
    let d = tempfile_dir("mg-snap2");
    salvar_snapshot(&novo_snapshot(), &d);
    salvar_snapshot(&novo_snapshot(), &d);
    let s3 = novo_snapshot();
    salvar_snapshot(&s3, &d);
    std::fs::write(d.join("estado.json"), "{truncado").unwrap();
    let (snap, origem, aviso) = carregar_com_recuperacao(&d);
    assert!(snap.is_some(), "{aviso}");
    assert_eq!(origem, "backup");
    assert_eq!(snap.unwrap().txid, s3.txid);
}

#[test]
fn snapshot_ativo_e_guarda_de_reentrada() {
    let d = tempfile_dir("mg-snap3");
    assert!(!snapshot_ativo(&d));
    salvar_snapshot(&novo_snapshot(), &d);
    assert!(snapshot_ativo(&d));
    apagar_snapshot(&d);
    assert!(!snapshot_ativo(&d));
    assert!(!d.join("estado.json").exists());
}

#[test]
fn log_guarda_txid() {
    let d = tempfile_dir("mg-snap4");
    let s = novo_snapshot();
    salvar_snapshot(&s, &d);
    assert_eq!(ultimo_txid_log(&d).as_deref(), Some(s.txid.as_str()));
    assert!(txids_do_log(&d).contains(&s.txid));
}

// ---------------------------------------------------------------- servicos fake

#[derive(Clone)]
struct SvcFake {
    estado: String, // RUNNING | STOPPED | STOP_PENDING
    aceita_stop: bool,
}

#[derive(Default)]
struct FakeScm {
    servicos: HashMap<String, SvcFake>,
    bases: HashMap<String, Vec<String>>, // servico -> bases das quais depende
    log: Vec<(String, String)>,
    pendura: bool,
}

impl FakeScm {
    fn novo(servicos: &[(&str, &str, bool)], deps: &[(&str, &str)]) -> Self {
        let mut f = FakeScm::default();
        for (nome, estado, aceita) in servicos {
            f.servicos.insert(
                nome.to_string(),
                SvcFake { estado: estado.to_string(), aceita_stop: *aceita },
            );
        }
        for (svc, base) in deps {
            f.bases.entry(svc.to_string()).or_default().push(base.to_string());
        }
        f
    }
}

impl ScmOps for FakeScm {
    fn dependentes_de(&self, nome: &str) -> Vec<String> {
        self.bases
            .iter()
            .filter(|(_, bases)| bases.iter().any(|b| b == nome))
            .map(|(svc, _)| svc.clone())
            .collect()
    }
    fn estado(&self, nome: &str) -> Option<String> {
        self.servicos.get(nome).map(|s| s.estado.clone())
    }
    fn parar(&mut self, nome: &str) -> (bool, u32, Option<String>) {
        {
            let Some(s) = self.servicos.get(nome) else {
                return (false, 1060, None);
            };
            if s.estado == "STOPPED" {
                return (true, 0, Some("STOPPED".into()));
            }
            if !s.aceita_stop {
                return (false, 1052, Some(s.estado.clone()));
            }
        }
        if self.pendura {
            self.servicos.get_mut(nome).unwrap().estado = "STOP_PENDING".into();
            return (true, 0, Some("STOP_PENDING".into()));
        }
        // dependente rodando bloqueia (erro real 1056)
        let deps = self.dependentes_de(nome);
        let estado_atual = self.servicos.get(nome).unwrap().estado.clone();
        for dep in deps {
            if self.servicos.get(&dep).map(|d| d.estado.as_str()) == Some("RUNNING") {
                return (false, 1056, Some(estado_atual));
            }
        }
        self.servicos.get_mut(nome).unwrap().estado = "STOPPED".into();
        self.log.push(("STOP".into(), nome.to_string()));
        (true, 0, Some("STOPPED".into()))
    }
    fn iniciar(&mut self, nome: &str) -> (bool, u32, Option<String>) {
        let Some(s) = self.servicos.get_mut(nome) else {
            return (false, 1060, None);
        };
        s.estado = "RUNNING".into();
        self.log.push(("START".into(), nome.to_string()));
        (true, 0, Some("RUNNING".into()))
    }
}

fn item_svc(nome: &str, anterior: &str) -> ItemSnapshot {
    ItemSnapshot {
        tipo: "servico".into(),
        nome: nome.into(),
        estado_anterior: Some(anterior.into()),
        resultado: "planejado".into(),
        dependentes: vec![],
        ..Default::default()
    }
}

fn scm_base() -> FakeScm {
    FakeScm::novo(
        &[
            ("DiagTrack", "RUNNING", true),
            ("SysMain", "RUNNING", true),
            ("DepFilho", "RUNNING", true),
            ("DepNeto", "RUNNING", true),
            ("DepParado", "STOPPED", true),
        ],
        &[
            ("DepFilho", "DiagTrack"),
            ("DepNeto", "DepFilho"),
            ("DepParado", "DiagTrack"),
        ],
    )
}

#[test]
fn parar_simples() {
    let mut scm = scm_base();
    let mut snap = novo_snapshot();
    snap.itens = vec![item_svc("SysMain", "RUNNING")];
    let r = parar_servicos(&mut snap, &["SysMain".to_string()], &mut scm,
                            &PararParams { espera_ms: 1000, intervalo_ms: 50 });
    assert!(r["SysMain"]);
    assert_eq!(scm.estado("SysMain").as_deref(), Some("STOPPED"));
    assert_eq!(snap.itens[0].resultado, "feito");
}

#[test]
fn ordem_dependente_antes_da_base() {
    let mut scm = scm_base();
    let mut snap = novo_snapshot();
    snap.itens = vec![item_svc("DiagTrack", "RUNNING")];
    parar_servicos(&mut snap, &["DiagTrack".to_string()], &mut scm,
                    &PararParams { espera_ms: 1000, intervalo_ms: 50 });
    let ordem: Vec<String> = scm.log.iter().filter(|(a, _)| a == "STOP").map(|(_, n)| n.clone()).collect();
    let pos = |n: &str| ordem.iter().position(|x| x == n).unwrap();
    assert!(pos("DepNeto") < pos("DepFilho"));
    assert!(pos("DepFilho") < pos("DiagTrack"));
    let deps: HashMap<&str, &str> = snap.itens[0].dependentes.iter()
        .map(|d| (d.nome.as_str(), d.estado_anterior.as_str())).collect();
    assert_eq!(deps["DepFilho"], "RUNNING");
    assert_eq!(deps["DepParado"], "STOPPED");
}

#[test]
fn sem_aceitar_stop_vira_falhou_e_lote_segue() {
    let mut scm = scm_base();
    scm.servicos.get_mut("SysMain").unwrap().aceita_stop = false;
    let mut snap = novo_snapshot();
    snap.itens = vec![item_svc("SysMain", "RUNNING"), item_svc("DiagTrack", "RUNNING")];
    let nomes = vec!["SysMain".to_string(), "DiagTrack".to_string()];
    parar_servicos(&mut snap, &nomes, &mut scm,
                    &PararParams { espera_ms: 1000, intervalo_ms: 50 });
    let por_nome: HashMap<&str, &str> = snap.itens.iter().map(|i| (i.nome.as_str(), i.resultado.as_str())).collect();
    assert_eq!(por_nome["SysMain"], "falhou");
    assert_eq!(por_nome["DiagTrack"], "feito");
}

#[test]
fn timeout_pending_vira_falhou() {
    let mut scm = FakeScm::novo(&[("SysMain", "RUNNING", true)], &[]);
    scm.pendura = true;
    let mut snap = novo_snapshot();
    snap.itens = vec![item_svc("SysMain", "RUNNING")];
    parar_servicos(&mut snap, &["SysMain".to_string()], &mut scm,
                    &PararParams { espera_ms: 300, intervalo_ms: 50 });
    assert_eq!(snap.itens[0].resultado, "falhou");
    assert!(snap.itens[0].ultimo_estado.as_deref().unwrap_or("").contains("STOP_PENDING"));
}

#[test]
fn religar_so_quem_estava_rodando() {
    let mut scm = scm_base();
    let mut snap = novo_snapshot();
    snap.itens = vec![item_svc("DiagTrack", "RUNNING")];
    parar_servicos(&mut snap, &["DiagTrack".to_string()], &mut scm,
                    &PararParams { espera_ms: 1000, intervalo_ms: 50 });
    let notas = religar_servicos(&snap.itens, &mut scm,
                                  &PararParams { espera_ms: 1000, intervalo_ms: 50 });
    let ordem: Vec<String> = scm.log.iter().filter(|(a, _)| a == "START").map(|(_, n)| n.clone()).collect();
    assert!(ordem.contains(&"DiagTrack".to_string()), "{notas:?}");
    assert!(ordem.contains(&"DepFilho".to_string()));
    assert!(!ordem.contains(&"DepParado".to_string()));
}

#[test]
fn servico_ja_parado_nao_entra_no_lote() {
    let mut scm = scm_base();
    scm.servicos.get_mut("SysMain").unwrap().estado = "STOPPED".into();
    let mut snap = novo_snapshot();
    snap.itens = vec![item_svc("SysMain", "STOPPED")];
    parar_servicos(&mut snap, &["SysMain".to_string()], &mut scm,
                    &PararParams { espera_ms: 1000, intervalo_ms: 50 });
    assert_eq!(snap.itens[0].resultado, "feito");
    assert_eq!(snap.itens[0].nota.as_deref(), Some("ja estava parado"));
}

#[test]
fn nunca_parar_recusa_mesmo_com_item() {
    let mut scm = FakeScm::novo(&[("RpcSs", "RUNNING", true)], &[]);
    let mut snap = novo_snapshot();
    snap.itens = vec![item_svc("RpcSs", "RUNNING")];
    parar_servicos(&mut snap, &["RpcSs".to_string()], &mut scm,
                    &PararParams { espera_ms: 1000, intervalo_ms: 50 });
    assert_eq!(scm.estado("RpcSs").as_deref(), Some("RUNNING"));
    assert_eq!(snap.itens[0].resultado, "recusado");
}

// ---------------------------------------------------------------- programas fake

fn proc(pid: u32, ppid: u32, nome: &str, caminho: &str, janela: u64,
        sessao: u32, criacao: i64) -> ProcessoInfo {
    ProcessoInfo {
        pid, ppid, nome: nome.into(), caminho: caminho.into(),
        sessao, criacao: criacao.to_string(), janela, titulo: String::new(),
    }
}

#[derive(Clone)]
struct ProcFake {
    info: ProcessoInfo,
    vivo: bool,
    responde_wmclose: bool,
    titulo: String,
    comando: String,
}

#[derive(Default)]
struct FakeProvider {
    procs: HashMap<u32, ProcFake>,
    forcados: Vec<u32>,
    fechamentos: Vec<u64>,
}

impl FakeProvider {
    fn padrao() -> Self {
        let mut f = FakeProvider::default();
        let mut add = |p: ProcFake| { f.procs.insert(p.info.pid, p); };
        add(ProcFake {
            info: proc(100, 4, "chrome.exe", r"C:\Chrome\chrome.exe", 55, 1, 1000),
            vivo: true, responde_wmclose: true, titulo: "Nova guia".into(),
            comando: r#""C:\Chrome\chrome.exe" --profile-dir="C:\Perfil X""#.into(),
        });
        add(ProcFake {
            info: proc(101, 100, "chrome.exe", r"C:\Chrome\chrome.exe", 0, 1, 1001),
            vivo: true, responde_wmclose: true, titulo: String::new(), comando: String::new(),
        });
        add(ProcFake {
            info: proc(200, 4, "Discord.exe", r"C:\Discord\Discord.exe", 0, 1, 1002),
            vivo: true, responde_wmclose: true, titulo: String::new(), comando: String::new(),
        });
        add(ProcFake {
            info: proc(300, 4, "OneDrive.exe", r"C:\OneDrive\OneDrive.exe", 0, 1, 1003),
            vivo: true, responde_wmclose: true, titulo: String::new(), comando: String::new(),
        });
        add(ProcFake {
            info: proc(400, 4, "RTSS.exe", r"C:\RTSS\RTSS.exe", 77, 1, 1004),
            vivo: true, responde_wmclose: true, titulo: String::new(), comando: String::new(),
        });
        add(ProcFake {
            info: proc(500, 4, "svchost.exe", r"C:\Windows\System32\svchost.exe", 0, 0, 1005),
            vivo: true, responde_wmclose: true, titulo: String::new(), comando: String::new(),
        });
        f
    }
}

impl ProviderProcessos for FakeProvider {
    fn processos(&self) -> Vec<ProcessoInfo> {
        self.procs.values().filter(|p| p.vivo).map(|p| {
            let mut info = p.info.clone();
            info.titulo = p.titulo.clone();
            info
        }).collect()
    }
    fn linha_de_comando(&self, pid: u32) -> String {
        self.procs.get(&pid).map(|p| p.comando.clone()).unwrap_or_default()
    }
    fn enviar_fechar(&mut self, hwnd: u64) {
        self.fechamentos.push(hwnd);
        for p in self.procs.values_mut() {
            if p.info.janela == hwnd && p.responde_wmclose {
                p.vivo = false;
            }
        }
    }
    fn vivo(&self, pid: u32) -> bool {
        self.procs.get(&pid).map(|p| p.vivo).unwrap_or(false)
    }
    fn forcar(&mut self, pids: &[u32]) {
        for pid in pids {
            self.forcados.push(*pid);
            if let Some(p) = self.procs.get_mut(pid) {
                p.vivo = false;
            }
        }
    }
}

fn perfil_prog() -> modo_gamer::motor::Perfil {
    let v = serde_json::json!({
        "schema": 2,
        "servicos": [
            {"nome": "DiagTrack", "amigavel": "Telemetria do Windows",
             "consequencia": "", "grupo": "A", "padrao": true,
             "revisadoEm": "2026-12", "preCheck": null}],
        "programas": [],
        "selecao_programas": ["chrome.exe", "discord.exe", "onedrive.exe"],
    });
    let (ok, erros, limpo) = validar_perfil(&v);
    assert!(ok, "{erros:?}");
    limpo.unwrap()
}

#[test]
fn descobrir_exclui_protegidos_e_outra_sessao() {
    let prov = FakeProvider::padrao();
    let itens = descobrir_programas(&prov, Some(1));
    let exes: Vec<&str> = itens.iter().map(|i| i.exe.as_str()).collect();
    assert!(exes.contains(&"onedrive.exe"), "{exes:?}");
    assert!(exes.contains(&"discord.exe"));
    assert!(!exes.contains(&"rtss.exe"), "keep-list nao aparece: {exes:?}");
    assert!(!exes.contains(&"svchost.exe"), "sistema nao aparece: {exes:?}");
}

#[test]
fn capturar_usa_raiz_quando_filho_tem_janela() {
    // Cenario Chrome real: mestre sem janela, renderer com a janela.
    // O dono capturado tem que ser o mestre (100), nao o filho (102).
    let mut f = FakeProvider::padrao();
    f.procs.insert(102, ProcFake {
        info: proc(102, 100, "chrome.exe", r"C:\Chrome\chrome.exe", 66, 1, 1002),
        vivo: true, responde_wmclose: false, titulo: "Janela do filho".into(),
        comando: String::new(),
    });
    // mestre perde a janela neste cenario
    f.procs.get_mut(&100).unwrap().info.janela = 0;
    let itens = capturar_programas(&perfil_prog(), &f);
    let chrome = itens.iter().find(|i| i.nome == "chrome").unwrap();
    assert_eq!(chrome.pid, Some(100), "dono tem que ser a raiz: {chrome:?}");
    assert!(chrome.arvore.contains(&102), "arvore tem que incluir o filho: {:?}", chrome.arvore);
    assert_eq!(chrome.amigavel, "Janela do filho");
}

#[test]
fn capturar_selecao_inclui_bandeja() {
    let prov = FakeProvider::padrao();
    let itens = capturar_programas(&perfil_prog(), &prov);
    let por_nome: HashMap<&str, &ItemSnapshot> =
        itens.iter().map(|i| (i.nome.as_str(), i)).collect();
    assert!(por_nome.contains_key("onedrive"));
    assert!(por_nome["onedrive"].sem_janela);
    assert!(por_nome["discord"].sem_janela);
    assert_eq!(por_nome["discord"].resultado, "planejado");
    let chrome = por_nome["chrome"];
    assert_eq!(chrome.pid, Some(100));
    assert!(chrome.arvore.contains(&101));
    assert_eq!(chrome.args, vec![r"--profile-dir=C:\Perfil X".to_string()]);
}

#[test]
fn fechar_gracioso() {
    let mut prov = FakeProvider::padrao();
    let mut snap = novo_snapshot();
    snap.itens = capturar_programas(&perfil_prog(), &prov);
    fechar_programas(&mut snap, &mut prov, ForcaPolitica::Perguntar(&|_| false),
                     500, 50);
    let chrome = snap.itens.iter().find(|i| i.nome == "chrome").unwrap();
    assert_eq!(chrome.resultado, "feito");
    assert!(!prov.vivo(100));
    assert!(prov.forcados.is_empty());
}

#[test]
fn identidade_trocada_bloqueia() {
    let mut prov = FakeProvider::padrao();
    let mut snap = novo_snapshot();
    snap.itens = capturar_programas(&perfil_prog(), &prov);
    prov.procs.get_mut(&100).unwrap().info.caminho = r"C:\Outro\chrome.exe".into();
    let perguntou_chrome = std::cell::Cell::new(false);
    fechar_programas(&mut snap, &mut prov,
                     ForcaPolitica::Perguntar(&|item| {
                         if item.nome == "chrome" { perguntou_chrome.set(true); }
                         false
                     }),
                     500, 50);
    let chrome = snap.itens.iter().find(|i| i.nome == "chrome").unwrap();
    assert_eq!(chrome.resultado, "falhou");
    assert!(prov.vivo(100));
    assert!(prov.fechamentos.is_empty());
    assert!(!perguntou_chrome.get(), "identidade trocada nao chega na confirmacao");
}

#[test]
fn forca_so_com_sim() {
    // sem sim: nada forcado
    let mut prov = FakeProvider::padrao();
    prov.procs.get_mut(&100).unwrap().responde_wmclose = false;
    let mut snap = novo_snapshot();
    snap.itens = capturar_programas(&perfil_prog(), &prov);
    fechar_programas(&mut snap, &mut prov, ForcaPolitica::Perguntar(&|_| false), 400, 50);
    let chrome = snap.itens.iter().find(|i| i.nome == "chrome").unwrap();
    assert_eq!(chrome.resultado, "falhou");
    assert!(prov.forcados.is_empty());

    // com sim global (nova opcao "forcar fechamento"): forca sem perguntar
    let mut prov2 = FakeProvider::padrao();
    prov2.procs.get_mut(&100).unwrap().responde_wmclose = false;
    let mut snap2 = novo_snapshot();
    snap2.itens = capturar_programas(&perfil_prog(), &prov2);
    fechar_programas(&mut snap2, &mut prov2, ForcaPolitica::Sempre, 400, 50);
    let chrome2 = snap2.itens.iter().find(|i| i.nome == "chrome").unwrap();
    assert_eq!(chrome2.resultado, "feito");
    assert!(prov2.forcados.contains(&100));
    assert!(prov2.forcados.contains(&101));
    // bandeja (Discord/OneDrive) tambem cai na politica global
    let discord = snap2.itens.iter().find(|i| i.nome == "discord").unwrap();
    assert_eq!(discord.resultado, "feito");
}

#[test]
fn nao_estava_aberto_nao_relanca() {
    let prov = FakeProvider::padrao();
    let mut p = perfil_prog();
    p.selecao_programas = vec!["firefox.exe".to_string()];
    let itens = capturar_programas(&p, &prov);
    assert_eq!(itens[0].resultado, "feito");
    assert_eq!(itens[0].nota.as_deref(), Some("nao estava aberto"));
    let lancados: std::cell::RefCell<Vec<String>> = Default::default();
    let notas = reabrir_programas(&itens, &prov,
                                  &|caminho: &str, _args: &[String]| {
                                      lancados.borrow_mut().push(caminho.to_string());
                                  }, 300, 50);
    assert!(lancados.borrow().is_empty());
    assert!(notas.is_empty());
}
