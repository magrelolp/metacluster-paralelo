@echo off
REM Roda o MetaCluster direto do source (sem build) usando o Python
REM embedded que ja foi preparado pelo bootstrap_embed.py.
REM Util pra iterar rapido durante desenvolvimento.
cd /d "%~dp0"
"%~dp0build\python_embed\python.exe" "%~dp0MetaCluster.py"
echo.
echo App encerrado. Pressione qualquer tecla pra fechar...
pause >nul
