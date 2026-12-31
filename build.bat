@echo off
REM Persua-like (Python) — gera o .exe empacotado (PyInstaller).
REM Uso:  build.bat   (a partir da pasta do projeto, com o .venv ativo)

setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [ERRO] .venv nao encontrado. Rode antes:  py -3.12 -m venv .venv
  exit /b 1
)

echo [1/3] Instalando dependencias de build...
".venv\Scripts\python.exe" -m pip install -q -r requirements-dev.txt

echo [2/3] Empacotando (isso pode demorar alguns minutos)...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm persua.spec
if errorlevel 1 (
  echo [ERRO] Falha no PyInstaller.
  exit /b 1
)

echo [3/3] Pronto! Executavel em:  dist\Persua\Persua.exe
endlocal
