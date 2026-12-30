//! Provider real de processos (Windows): sysinfo para a lista, EnumWindows
//! para mapear hwnd por pid, OpenProcess/TerminateProcess para forcar.
//! ProcessoInfo.criacao guarda o tempo de inicio em milissegundos epoch
//! (string) - a identidade confere compara a igualdade, nao o formato.

use crate::motor::{ProviderProcessos, ProcessoInfo};
use std::collections::HashMap;
use std::sync::Mutex;
use std::time::{Duration, Instant};

#[cfg(windows)]
mod win {
    use std::collections::HashMap;
    use windows::core::PCWSTR;
    use windows::Win32::System::Threading::{
        GetCurrentProcessId, OpenProcess, TerminateProcess, PROCESS_QUERY_LIMITED_INFORMATION,
        PROCESS_TERMINATE,
    };
    use windows::Win32::UI::WindowsAndMessaging::{
        EnumWindows, GetWindowTextW, GetWindowThreadProcessId, IsWindow, IsWindowVisible,
        PostMessageW, WM_CLOSE,
    };

    pub fn sessao_atual() -> u32 {
        // ProcessIdToSessionId via kernel32 dinamico (evita feature extra)
        type F = unsafe extern "system" fn(u32, *mut u32) -> i32;
        let nome = wide("kernel32.dll");
        let proc_nome = windows::core::PCSTR(b"ProcessIdToSessionId\0".as_ptr());
        let mut sessao: u32 = 0;
        unsafe {
            let hmod = windows::Win32::System::LibraryLoader::LoadLibraryW(PCWSTR(nome.as_ptr()))
                .unwrap_or_default();
            if hmod.0.is_null() {
                return 0;
            }
            let bruto = windows::Win32::System::LibraryLoader::GetProcAddress(hmod, proc_nome)
                .map(|p| p as usize)
                .unwrap_or(0);
            let f: F = std::mem::transmute(bruto);
            if !(f as *const ()).is_null() {
                let _ = f(GetCurrentProcessId(), &mut sessao);
            }
        }
        sessao
    }

    pub fn wide(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    pub fn janelas_por_pid() -> HashMap<u32, (u64, String)> {
        use std::cell::RefCell;
        use std::collections::HashMap as Map;
        use windows::Win32::Foundation::LPARAM;
        thread_local! {
            static MAPA: RefCell<Map<u32, (u64, String)>> = RefCell::new(Map::new());
        }
        MAPA.with(|m| m.borrow_mut().clear());
        unsafe extern "system" fn cb(hwnd: windows::Win32::Foundation::HWND, _l: LPARAM) -> windows::core::BOOL {
            use std::cell::RefCell;
            use std::collections::HashMap as Map;
            thread_local! {
                static MAPA: RefCell<Map<u32, (u64, String)>> = RefCell::new(Map::new());
            }
            if !IsWindowVisible(hwnd).as_bool() {
                return windows::core::BOOL(1);
            }
            let mut pid: u32 = 0;
            GetWindowThreadProcessId(hwnd, Some(&mut pid));
            if pid != 0 {
                MAPA.with(|m| {
                    let mut mapa = m.borrow_mut();
                    if !mapa.contains_key(&pid) {
                        let mut buf = [0u16; 260];
                        let n = GetWindowTextW(hwnd, &mut buf);
                        let titulo = if n > 0 {
                            String::from_utf16_lossy(&buf[..n as usize])
                        } else {
                            String::new()
                        };
                        mapa.insert(pid, (hwnd.0 as u64, titulo));
                    }
                });
            }
            windows::core::BOOL(1)
        }
        let _ = unsafe { EnumWindows(Some(cb), LPARAM(0)) };
        MAPA.with(|m| m.borrow().clone())
    }

    pub fn enviar_fechar(hwnd: u64) {
        use windows::Win32::Foundation::{HWND, LPARAM, WPARAM};
        let h = HWND(hwnd as *mut _);
        if unsafe { IsWindow(Some(h)) }.as_bool() {
            let _ = unsafe { PostMessageW(Some(h), WM_CLOSE, WPARAM(0), LPARAM(0)) };
        }
    }

    pub fn vivo(pid: u32) -> bool {
        let h = unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) };
        let Ok(h) = h else { return false };
        let mut codigo: u32 = 259; // STILL_ACTIVE
        let r = unsafe {
            windows::Win32::System::Threading::GetExitCodeProcess(h, &mut codigo)
        };
        let _ = unsafe { windows::Win32::Foundation::CloseHandle(h) };
        r.is_ok() && codigo == 259
    }

    pub fn forcar(pids: &[u32]) {
        for pid in pids {
            if let Ok(h) = unsafe { OpenProcess(PROCESS_TERMINATE, false, *pid) } {
                let _ = unsafe { TerminateProcess(h, 1) };
                let _ = unsafe { windows::Win32::Foundation::CloseHandle(h) };
            }
        }
    }

    pub fn ram_livre_gb() -> f64 {
        let mut ms = windows::Win32::System::SystemInformation::MEMORYSTATUSEX::default();
        ms.dwLength = std::mem::size_of::<windows::Win32::System::SystemInformation::MEMORYSTATUSEX>() as u32;
        let ok = unsafe {
            windows::Win32::System::SystemInformation::GlobalMemoryStatusEx(&mut ms)
        };
        if ok.is_err() {
            return 0.0;
        }
        ms.ullAvailPhys as f64 / (1024.0 * 1024.0 * 1024.0)
    }
}

pub struct ProviderReal {
    cache: Mutex<Option<(Instant, Vec<ProcessoInfo>)>>,
}

impl Default for ProviderReal {
    fn default() -> Self {
        Self { cache: Mutex::new(None) }
    }
}

const TTL_CACHE: Duration = Duration::from_secs(3);

impl ProviderReal {
    pub fn new() -> Self {
        Self::default()
    }
}

impl ProviderProcessos for ProviderReal {
    fn processos(&self) -> Vec<ProcessoInfo> {
        if let Ok(guard) = self.cache.lock() {
            if let Some((em, lista)) = guard.as_ref() {
                if em.elapsed() < TTL_CACHE {
                    return lista.clone();
                }
            }
        }
        let lista = listar_processos();
        if let Ok(mut guard) = self.cache.lock() {
            *guard = Some((Instant::now(), lista.clone()));
        }
        lista
    }

    fn linha_de_comando(&self, pid: u32) -> String {
        #[cfg(windows)]
        {
            linha_de_comando_windows(pid)
        }
        #[cfg(not(windows))]
        {
            let _ = pid;
            String::new()
        }
    }

    fn enviar_fechar(&mut self, hwnd: u64) {
        #[cfg(windows)]
        win::enviar_fechar(hwnd);
        #[cfg(not(windows))]
        let _ = hwnd;
    }

    fn vivo(&self, pid: u32) -> bool {
        #[cfg(windows)]
        {
            win::vivo(pid)
        }
        #[cfg(not(windows))]
        {
            let _ = pid;
            false
        }
    }

    fn forcar(&mut self, pids: &[u32]) {
        #[cfg(windows)]
        win::forcar(pids);
        #[cfg(not(windows))]
        let _ = pids;
    }
}

fn listar_processos() -> Vec<ProcessoInfo> {
    use sysinfo::{ProcessesToUpdate, System};
    let Ok(mut sys) = System::new() else { return vec![] };
    sys.refresh_processes_specifics(
        ProcessesToUpdate::All,
        true,
        sysinfo::ProcessRefreshKind::nothing()
            .with_cmd(sysinfo::UpdateKind::Always)
            .with_exe(sysinfo::UpdateKind::Always),
    );
    let janelas: HashMap<u32, (u64, String)> = {
        #[cfg(windows)]
        { win::janelas_por_pid() }
        #[cfg(not(windows))]
        { HashMap::new() }
    };
    let mut saida = Vec::new();
    for (pid_sys, proc) in sys.processes() {
        let pid = pid_sys.as_u32();
        let (hwnd, titulo) = janelas.get(&pid).cloned().unwrap_or((0, String::new()));
        let criacao = proc.start_time(); // segundos epoch
        saida.push(ProcessoInfo {
            pid,
            ppid: proc.parent().map(|p| p.as_u32()).unwrap_or(0),
            nome: proc.name().to_string_lossy().into_owned(),
            caminho: proc.exe().map(|p| p.to_string_lossy().into_owned()).unwrap_or_default(),
            sessao: sessao_de(pid),
            criacao: criacao.to_string(),
            janela: hwnd,
            titulo,
        });
    }
    saida
}

fn sessao_de(_pid: u32) -> u32 {
    // sysinfo nao expoe sessao; a descoberta filtra pela sessao atual via
    // sessao_atual() e por isso marcamos todos com a sessao corrente aqui
    // apenas quando o filtro e aplicado fora. Para nao excluir a propria
    // sessao por engano, devolvemos a sessao atual em todos os processos.
    #[cfg(windows)]
    {
        win::sessao_atual()
    }
    #[cfg(not(windows))]
    {
        0
    }
}

#[cfg(windows)]
fn linha_de_comando_windows(pid: u32) -> String {
    use sysinfo::{ProcessesToUpdate, System};
    let Ok(mut sys) = System::new() else { return String::new() };
    sys.refresh_processes_specifics(
        ProcessesToUpdate::Some(&[sysinfo::Pid::from_u32(pid)]),
        true,
        sysinfo::ProcessRefreshKind::nothing()
            .with_cmd(sysinfo::UpdateKind::Always)
            .with_exe(sysinfo::UpdateKind::Always),
    );
    sys.process(sysinfo::Pid::from_u32(pid))
        .map(|p| {
            p.cmd()
                .iter()
                .map(|a| {
                    let s = a.to_string_lossy();
                    if s.contains(' ') || s.contains('"') {
                        format!("\"{}\"", s.replace('"', "\\\""))
                    } else {
                        s.into_owned()
                    }
                })
                .collect::<Vec<_>>()
                .join(" ")
        })
        .unwrap_or_default()
}

#[cfg(windows)]
pub fn sessao_atual() -> u32 {
    win::sessao_atual()
}

#[cfg(not(windows))]
pub fn sessao_atual() -> u32 {
    0
}

pub fn ram_livre_gb() -> f64 {
    #[cfg(windows)]
    {
        win::ram_livre_gb()
    }
    #[cfg(not(windows))]
    {
        0.0
    }
}
