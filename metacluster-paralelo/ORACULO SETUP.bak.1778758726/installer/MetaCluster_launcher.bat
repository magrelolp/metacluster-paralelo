@echo off
REM Launcher do MetaCluster — silencioso (sem janela CMD).
REM Usa pythonw.exe (sem console) em vez de python.exe.
REM
REM Se algum dia precisar DEBUG (ver erros no terminal):
REM   trocar pythonw por python e rodar manualmente.
cd /d "%~dp0"

REM 1) Tenta python embedded primeiro (se incluido no instalador)
if exist "python\pythonw.exe" (
    start "" "python\pythonw.exe" MetaCluster.py
    exit /b 0
)
if exist "python\python.exe" (
    start "" "python\python.exe" MetaCluster.py
    exit /b 0
)

REM 2) Procura pythonw no PATH (sem janela CMD)
where pythonw >nul 2>&1
if not errorlevel 1 (
    start "" pythonw MetaCluster.py
    exit /b 0
)

REM 3) Fallback final: python (com janela CMD — pelo menos roda)
where python >nul 2>&1
if errorlevel 1 (
    REM Sem Python: mostra mensagem (esse caso ainda precisa de janela)
    echo ERRO: Python nao encontrado no PATH.
    echo Instale Python 3.10+ de python.org e marque "Add to PATH".
    pause
    exit /b 1
)
start "" python MetaCluster.py
