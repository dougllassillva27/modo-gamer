//! lib do Modo Gamer (versao Rust).
//! Mesma semantica da versao Python (../python): snapshot atomico com
//! backup e txid no log, lista dura de nunca parar, ordem por dependencia,
//! identidade completa de processo, helper elevado efemero.
pub mod motor;
pub mod scm;
pub mod provider;
pub mod ui_texto;
