# Agente: VCL Styles Dark Wizard

> Wizard do setup.exe (Inno Setup) com tema dark "Carbon" via plugin
> RRUZ/vcl-styles-plugins. Substitui o tema light padrao do Inno.

## Componentes

- `installer/VclStylesinno.dll` — plugin RRUZ v1.5.4.1 (~2.4 MB)
- `installer/Carbon.vsf` — tema Carbon dark (~50 KB)
- `installer/MetaCluster.iss` `[Code]` block

## MetaCluster.iss [Files]

```ini
; Plugin + tema com Flag dontcopy: arquivos disponiveis durante setup
; (carregados via ExtractTemporaryFile no [Code]), NAO instalados em {app}.
Source: "VclStylesinno.dll"; Flags: dontcopy
Source: "Carbon.vsf"; Flags: dontcopy
```

## MetaCluster.iss [Code]

```pascal
procedure LoadVCLStyle(VClStyleFile: String); \
    external 'LoadVCLStyleW@files:VclStylesinno.dll stdcall';
procedure UnLoadVCLStyles; \
    external 'UnLoadVCLStyles@files:VclStylesinno.dll stdcall';

var
  bStyleLoaded: Boolean;

function InitializeSetup(): Boolean;
begin
  bStyleLoaded := False;
  ExtractTemporaryFile('Carbon.vsf');
  LoadVCLStyle(ExpandConstant('{tmp}\Carbon.vsf'));
  bStyleLoaded := True;
  Result := True;
end;

procedure DeinitializeSetup();
begin
  if bStyleLoaded then
    UnLoadVCLStyles;
end;
```

## Regras

### 1. `LoadVCLStyleW` (Unicode)

Inno Setup 6 e Unicode-only. Sempre usar `LoadVCLStyleW@`, NUNCA
`LoadVCLStyleA@` (ANSI). Em Inno 5 era diferente.

### 2. ExtractTemporaryFile no `InitializeSetup()`

`Carbon.vsf` precisa estar disponivel em `{tmp}` ANTES do wizard
montar (em `InitializeSetup`). Senao o style nao aplica.

### 3. `bStyleLoaded` guard no `DeinitializeSetup`

Se `LoadVCLStyle` falhar (DLL ausente, file corrompido, raro), o
unload pode crashar. Variavel global `bStyleLoaded` so seta True
APOS LoadVCLStyle retornar — `DeinitializeSetup` checa antes de
unload.

Defensivo. Pegado pelo audit do 1.0.7.

### 4. Apenas style do wizard, NAO toca app

VCL Styles afeta APENAS as janelas do wizard do setup.exe (durante
instalacao). NAO afeta o app rodando depois — Tk tem seu proprio
sistema de cores.

### 5. Arquivos so vao via setup.exe (NAO via auto-update)

VclStylesinno.dll + Carbon.vsf sao ~2.5 MB. NAO inclusos no zip
do auto-update (so usados durante instalacao).

`build_release.py SETUP_INCLUDE_FILES` NAO inclui esses arquivos.
Esta correto — eles ficam APENAS no setup.exe via Inno.

### 6. Mudanca de tema = trocar .vsf

Pra trocar pra outro tema (Charcoal, Amethyst, etc):
1. Baixar `<NomeTema>.vsf` do release RRUZ.
2. Copiar pra `installer/`.
3. Editar `MetaCluster.iss [Files]` e `[Code]` pra novo nome:
   ```ini
   Source: "<NomeTema>.vsf"; Flags: dontcopy
   ```
   ```pascal
   ExtractTemporaryFile('<NomeTema>.vsf');
   LoadVCLStyle(ExpandConstant('{tmp}\<NomeTema>.vsf'));
   ```
4. Rebuild.

Plugin vem com 30+ temas inclusos no `SetupVCLStylesInno_Lite.exe`
em `Styles/*.vsf`.

## Como obter os arquivos

```powershell
# Baixar release v1.5.4.1
$url = "https://github.com/RRUZ/vcl-styles-plugins/releases/download/1.5.4.1/SetupVCLStylesInno_Lite.exe"
Invoke-WebRequest $url -OutFile "$env:TEMP\vcl_setup.exe"

# Install silent num temp dir
& "$env:TEMP\vcl_setup.exe" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART

# Procurar dll + vsf
Get-ChildItem "$env:TEMP\vcl_extract" -Recurse -Include "VclStylesinno.dll", "*.vsf"
```

Copiar `VclStylesinno.dll` (~2.4 MB) e `Carbon.vsf` (~49 KB) pra
`ORACULO SETUP/installer/`.

## Historico

- 1.0.7: Tema dark introduzido
- 1.0.7+ (audit): adicionado `bStyleLoaded` guard pro DeinitializeSetup
