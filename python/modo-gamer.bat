@echo off
rem Modo Gamer - abre a janela sem console (pyw). Se nao achar, cai para python.
setlocal
set "DIR=%~dp0"
where pyw >nul 2>&1
if %ERRORLEVEL%==0 (
  start "" pyw -3.11 "%DIR%modo_gamer.py"
) else (
  start "" python "%DIR%modo_gamer.py"
)
endlocal
