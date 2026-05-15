@echo off
REM Build core_engine.dll usando MSVC.
REM Auto-detecta vcvarsall.bat (Visual Studio Build Tools).
REM Funciona em qualquer cmd — nao precisa abrir Developer Command Prompt.

setlocal

REM Procura vcvarsall.bat nos caminhos conhecidos das versoes mais recentes
set "VCVARS="
for %%V in (18 17 16 15) do (
    for %%E in (BuildTools Community Professional Enterprise) do (
        if exist "C:\Program Files (x86)\Microsoft Visual Studio\%%V\%%E\VC\Auxiliary\Build\vcvarsall.bat" (
            set "VCVARS=C:\Program Files (x86)\Microsoft Visual Studio\%%V\%%E\VC\Auxiliary\Build\vcvarsall.bat"
            goto :found
        )
        if exist "C:\Program Files\Microsoft Visual Studio\%%V\%%E\VC\Auxiliary\Build\vcvarsall.bat" (
            set "VCVARS=C:\Program Files\Microsoft Visual Studio\%%V\%%E\VC\Auxiliary\Build\vcvarsall.bat"
            goto :found
        )
    )
)

echo ERRO: vcvarsall.bat nao encontrado.
echo Instale Visual Studio Build Tools (Workload "Desenvolvimento desktop com C++"):
echo   https://visualstudio.microsoft.com/visual-cpp-build-tools/
exit /b 1

:found
echo Usando: %VCVARS%
call "%VCVARS%" x64
if errorlevel 1 (
    echo ERRO carregando vcvarsall
    exit /b 1
)

echo Compilando core_engine.dll...
cl /LD /O2 /MD /EHsc /nologo core_engine.cpp /Fe:core_engine.dll
if errorlevel 1 (
    echo Build FALHOU
    exit /b 1
)

REM Limpa arquivos intermediarios (mantem so .dll)
del /q core_engine.obj core_engine.exp core_engine.lib 2>nul

echo.
echo Build OK: core_engine.dll
echo Test: python core_wrapper.py
endlocal
