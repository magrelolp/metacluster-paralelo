@echo off
REM Build core_engine.dll usando MinGW (g++).
REM Pre-req: MinGW-w64 instalado e g++ no PATH.

echo Building core_engine.dll (MinGW)...
where g++ >nul 2>&1
if errorlevel 1 (
    echo ERRO: g++ nao encontrado no PATH.
    echo Instale MinGW-w64 e adicione ao PATH.
    exit /b 1
)

g++ -shared -O2 -static-libgcc -static-libstdc++ ^
    -o core_engine.dll core_engine.cpp ^
    -Wl,--out-implib,core_engine.lib

if errorlevel 1 (
    echo Build FALHOU
    exit /b 1
)

echo Build OK: core_engine.dll
echo Test: python core_wrapper.py
