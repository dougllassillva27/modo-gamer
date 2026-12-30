//! SCM real (Windows): parar/religar servicos via crate `windows`.
//! Assinaturas com handles de 64 bits: sem isso o ponteiro trunca e a
//! chamada seguinte le handle 0 (mesma armadilha do ctypes na versao Python).

#[cfg(windows)]
mod imp {
    use crate::motor::ScmOps;
    use windows::core::PCWSTR;
    use windows::Win32::System::Services::{
        CloseServiceHandle, ControlService, EnumDependentServicesW, OpenSCManagerW,
        OpenServiceW, QueryServiceStatus, StartServiceW, ENUM_SERVICE_STATE,
        ENUM_SERVICE_STATUSW, QUERY_SERVICE_CONFIGW, SC_HANDLE, SC_MANAGER_ENUMERATE_SERVICE,
        SERVICE_CONTROL_STOP, SERVICE_QUERY_STATUS, SERVICE_START, SERVICE_STATUS,
        SERVICE_STOP, SERVICE_ENUMERATE_DEPENDENTS,
    };

    pub struct ScmReal;

    impl ScmReal {
        fn manager() -> windows::core::Result<SC_HANDLE> {
            unsafe { OpenSCManagerW(None, None, SC_MANAGER_ENUMERATE_SERVICE) }
        }
        fn servico(nome: &str, acesso: u32) -> windows::core::Result<SC_HANDLE> {
            let mgr = Self::manager()?;
            let wide = wide_sem_nulo(nome);
            let h = unsafe { OpenServiceW(mgr, PCWSTR(wide.as_ptr()), acesso) };
            let _ = unsafe { CloseServiceHandle(mgr) };
            h
        }
        fn status_de(h: SC_HANDLE) -> windows::core::Result<SERVICE_STATUS> {
            let mut st = SERVICE_STATUS::default();
            unsafe { QueryServiceStatus(h, &mut st) }?;
            Ok(st)
        }
        fn nome_estado(codigo: u32) -> String {
            match codigo {
                1 => "STOPPED",
                2 => "START_PENDING",
                3 => "STOP_PENDING",
                4 => "RUNNING",
                5 => "CONTINUE_PENDING",
                6 => "PAUSE_PENDING",
                7 => "PAUSED",
                outro => return format!("STATE_{outro}"),
            }
            .to_string()
        }
    }

    use windows::Win32::System::Services::SERVICE_STATUS_CURRENT_STATE;

    impl ScmOps for ScmReal {
        fn estado(&self, nome: &str) -> Option<String> {
            let h = Self::servico(nome, SERVICE_QUERY_STATUS).ok()?;
            let r = Self::status_de(h).map(|st| Self::nome_estado(st.dwCurrentState.0));
            let _ = unsafe { CloseServiceHandle(h) };
            r.ok()
        }

        fn dependentes_de(&self, nome: &str) -> Vec<String> {
            let Ok(h) = Self::servico(nome, SERVICE_ENUMERATE_DEPENDENTS) else {
                return vec![];
            };
            let mut precisa: u32 = 0;
            let mut retidos: u32 = 0;
            // primeira chamada com buffer nulo revela o tamanho
            let _ = unsafe {
                EnumDependentServicesW(h, ENUM_SERVICE_STATE(0), None, 0, &mut precisa, &mut retidos)
            };
            let mut saida = Vec::new();
            if precisa > 0 {
                let mut buf = vec![0u8; precisa as usize];
                let ok = unsafe {
                    EnumDependentServicesW(
                        h,
                        ENUM_SERVICE_STATE(0),
                        Some(buf.as_mut_ptr() as *mut ENUM_SERVICE_STATUSW),
                        precisa,
                        &mut precisa,
                        &mut retidos,
                    )
                };
                if ok.is_ok() {
                    let n = retidos as usize;
                    let entradas = unsafe {
                        std::slice::from_raw_parts(
                            buf.as_ptr() as *const ENUM_SERVICE_STATUSW, n)
                    };
                    for e in entradas {
                        if !e.lpServiceName.is_null() {
                            saida.push(lpwstr_para_string(PCWSTR(e.lpServiceName.0)));
                        }
                    }
                }
            }
            let _ = unsafe { CloseServiceHandle(h) };
            saida
        }

        fn parar(&mut self, nome: &str) -> (bool, u32, Option<String>) {
            parar_ou_iniciar(nome, false)
        }
        fn iniciar(&mut self, nome: &str) -> (bool, u32, Option<String>) {
            parar_ou_iniciar(nome, true)
        }
    }

    fn parar_ou_iniciar(nome: &str, iniciar: bool) -> (bool, u32, Option<String>) {
        let acesso = if iniciar {
            SERVICE_START | SERVICE_QUERY_STATUS
        } else {
            SERVICE_STOP | SERVICE_QUERY_STATUS
        };
        let Ok(h) = ScmReal::servico(nome, acesso) else {
            // servico nao existe neste Windows (1060) ou sem acesso
            return (false, 1060, None);
        };
        let r = if iniciar {
            match unsafe { StartServiceW(h, None) } {
                Ok(()) => (true, 0, Some("RUNNING".into())),
                Err(e) => {
                    let cod = e.code().0 as u32;
                    // 1056 = ja esta rodando: conta como sucesso
                    if cod == 1056 { (true, 0, Some("RUNNING".into())) }
                    else { (false, cod, None) }
                }
            }
        } else {
            let mut st = SERVICE_STATUS::default();
            match unsafe { ControlService(h, SERVICE_CONTROL_STOP, &mut st) } {
                Ok(()) => (true, 0, Some(ScmReal::nome_estado(st.dwCurrentState.0))),
                Err(e) => {
                    let cod = e.code().0 as u32;
                    // 1062 = nao esta ativo (ja parou)
                    if cod == 1062 { (true, 0, Some("STOPPED".into())) }
                    else { (false, cod, Some(ScmReal::nome_estado(st.dwCurrentState.0))) }
                }
            }
        };
        let _ = unsafe { CloseServiceHandle(h) };
        r
    }

    pub fn wide_sem_nulo(s: &str) -> Vec<u16> {
        use std::os::windows::ffi::OsStrExt;
        std::ffi::OsStr::new(s).encode_wide().chain(std::iter::once(0)).collect()
    }
    pub fn lpwstr_para_string(p: PCWSTR) -> String {
        unsafe {
            let mut len = 0;
            while *p.0.add(len) != 0 {
                len += 1;
            }
            let slice = std::slice::from_raw_parts(p.0, len);
            String::from_utf16_lossy(slice)
        }
    }

    pub fn bases_de(nome: &str) -> Vec<String> {
        // QUERY_SERVICE_CONFIGW: lpDependencies vem absoluto dentro do buffer.
        use windows::Win32::System::Services::QueryServiceConfigW;
        let Ok(h) = ScmReal::servico(nome, 0x0001) else { return vec![] }; // QUERY_CONFIG
        let mut precisa: u32 = 0;
        let _ = unsafe { QueryServiceConfigW(h, None, 0, &mut precisa) };
        let mut saida = Vec::new();
        if precisa > 0 {
            let mut buf = vec![0u8; precisa as usize];
            let ok = unsafe {
                QueryServiceConfigW(h, Some(buf.as_mut_ptr() as *mut QUERY_SERVICE_CONFIGW),
                                    precisa, &mut precisa)
            };
            if ok.is_ok() {
                let cfg = unsafe { &*(buf.as_ptr() as *const QUERY_SERVICE_CONFIGW) };
                if !cfg.lpDependencies.is_null() {
                    let texto = lpwstr_para_string(PCWSTR(cfg.lpDependencies.0));
                    saida = texto.split('\0').filter(|s| !s.is_empty())
                        .map(|s| s.to_string()).collect();
                }
            }
        }
        let _ = unsafe { CloseServiceHandle(h) };
        saida
    }
}

#[cfg(windows)]
pub use imp::{bases_de, ScmReal};

#[cfg(not(windows))]
pub struct ScmReal;

#[cfg(not(windows))]
impl crate::motor::ScmOps for ScmReal {
    fn estado(&self, _nome: &str) -> Option<String> { None }
    fn dependentes_de(&self, _nome: &str) -> Vec<String> { vec![] }
    fn parar(&mut self, _nome: &str) -> (bool, u32, Option<String>) { (false, 0, None) }
    fn iniciar(&mut self, _nome: &str) -> (bool, u32, Option<String>) { (false, 0, None) }
}

#[cfg(not(windows))]
pub fn bases_de(_nome: &str) -> Vec<String> { vec![] }
