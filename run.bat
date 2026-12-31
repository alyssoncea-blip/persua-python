@echo off
rem Persua-like — atalho para rodar (usa o .venv do projeto)
cd /d "%~dp0"
.venv\Scripts\python.exe main.py
pause
