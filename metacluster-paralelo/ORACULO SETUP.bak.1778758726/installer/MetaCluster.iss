; MetaCluster — Inno Setup Script
; ================================
; Compila com Inno Setup (https://jrsoftware.org/isdl.php).
; Gera setup.exe que instala em "%LOCALAPPDATA%\MetaCluster".
;
; Pre-requisitos da maquina target:
;   - Python 3.10+ (instalado pelo usuario, ou bundled python_embed)
;   - MetaTrader5 (instalacao manual do usuario)
;
; Pra incluir Python embedded: baixe python embeddable zip da python.org,
; coloque em build/python_embed/ e descomente as linhas python_embed abaixo.

#define MyAppName "MetaCluster"
; MyAppVersion vem via /DMyAppVersion=X.Y.Z na linha de comando
; (passado pelo build_release.py). Default abaixo so se nao foi passado.
#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#define MyAppPublisher "MetaCluster"
#define MyAppURL "https://metacluster.example.com"
; Atalho usa VBS (silent, sem janela CMD). .bat fica como fallback de
; debug pra usuario rodar manualmente caso precise ver output.
#define MyAppExeName "MetaCluster_launcher.vbs"

[Setup]
AppId={{B2C3D4E5-F6A7-8901-2345-67890ABCDEF1}}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
DefaultDirName={localappdata}\MetaCluster
DefaultGroupName=MetaCluster
DisableProgramGroupPage=yes
LicenseFile=LICENSE.txt
OutputDir=..\build\installer_out
OutputBaseFilename=MetaCluster_Setup_{#MyAppVersion}
Compression=lzma
SolidCompression=yes
WizardStyle=modern
; Icone do setup.exe + logo da wizard — so usa se os arquivos existem
; (gere com: python installer/make_icon.py caminho/da/imagem.png)
#ifexist "icon.ico"
  SetupIconFile=icon.ico
#endif
#ifexist "icon_55.bmp"
  WizardSmallImageFile=icon_55.bmp
#endif
; Banner lateral grande (164x314 BMP) das paginas Welcome/Finish.
; Gere com: python installer/make_wizard_banner.py imagem.png
#ifexist "wizard_image.bmp"
  WizardImageFile=wizard_image.bmp
  ; alpha=desabilitado (BMP gerado e 24-bit sem canal alpha)
  WizardImageAlphaFormat=none
#endif
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Languages]
Name: "portuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho no desktop"; \
    GroupDescription: "Atalhos:"; Flags: unchecked

[Files]
; Arquivos principais — METACLUSTER SETUP/ e self-contained
; (Engine_master.py + deps moram aqui dentro). Server/, build/ e
; installer/ ficam de fora (sao do lado do desenvolvedor).
Source: "..\MetaCluster.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\Engine_master.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\super_terminal.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\order_executor.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\cluster_strategy.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\delta_ideal.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\migrations.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\copy_client.py"; DestDir: "{app}"; Flags: ignoreversion
; TradingAdapter (Fase 4 — abstracao MT5 vs NinjaTrader)
Source: "..\trading_adapter.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\mt5_adapter.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\nt_adapter.py"; DestDir: "{app}"; Flags: ignoreversion
; Icones do prompt de plataforma no boot (opcionais — sem eles vai texto fallback)
Source: "platform_mt5.png"; DestDir: "{app}\installer"; Flags: ignoreversion skipifsourcedoesntexist
Source: "platform_nt.png"; DestDir: "{app}\installer"; Flags: ignoreversion skipifsourcedoesntexist
Source: "..\config.json.example"; DestDir: "{app}"; \
    DestName: "config.json"; Flags: onlyifdoesntexist
Source: "..\public_key.pem"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\VERSION.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\requirements.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\strategies.json"; DestDir: "{app}"; Flags: ignoreversion onlyifdoesntexist skipifsourcedoesntexist
Source: "..\visual_settings.json"; DestDir: "{app}"; Flags: ignoreversion onlyifdoesntexist skipifsourcedoesntexist

Source: "..\license\*"; DestDir: "{app}\license"; Flags: ignoreversion recursesubdirs
Source: "..\telemetry\*"; DestDir: "{app}\telemetry"; Flags: ignoreversion recursesubdirs
Source: "..\updater\*"; DestDir: "{app}\updater"; Flags: ignoreversion recursesubdirs
Source: "..\native\core_engine.dll"; DestDir: "{app}\native"; Flags: ignoreversion skipifsourcedoesntexist
Source: "..\native\core_wrapper.py"; DestDir: "{app}\native"; Flags: ignoreversion
Source: "..\native\__init__.py"; DestDir: "{app}\native"; Flags: ignoreversion
; NinjaTrader 8 — AddOn + Indicator (.cs) que cliente copia manualmente
; pra Documents\NinjaTrader 8\bin\Custom\ caso escolha modo NT.
Source: "..\ninjatrader\*"; DestDir: "{app}\ninjatrader"; Flags: ignoreversion recursesubdirs

; Launchers — VBS (silent, usado nos atalhos) + BAT (debug fallback)
Source: "MetaCluster_launcher.vbs"; DestDir: "{app}"; Flags: ignoreversion
Source: "MetaCluster_launcher.bat"; DestDir: "{app}"; Flags: ignoreversion

; Icone do MetaCluster (atalhos do desktop e menu iniciar)
; skipifsourcedoesntexist: se icon.ico nao foi gerado, build prossegue
; sem icone customizado (os atalhos usam o icone padrao do Windows).
Source: "icon.ico"; DestDir: "{app}"; \
    Flags: ignoreversion skipifsourcedoesntexist

; Python embedded (3.13.1) com Tkinter + todas deps pre-instaladas.
; Gerado por bootstrap_embed.py. Cliente nao precisa Python no PATH.
; Launcher VBS detecta {app}\python\pythonw.exe automaticamente.
Source: "..\build\python_embed\*"; DestDir: "{app}\python"; \
    Flags: ignoreversion recursesubdirs

; VCL Styles plugin pra dark theme do wizard (RRUZ/vcl-styles-plugins).
; Flags: dontcopy = arquivos disponiveis durante o setup (carregados via
; ExtractTemporaryFile no [Code]), mas NAO sao instalados em {app}.
Source: "VclStylesinno.dll"; Flags: dontcopy
Source: "Carbon.vsf"; Flags: dontcopy

[Icons]
; Atalhos apontam DIRETO pro .vbs (Windows usa shell association ->
; wscript.exe automaticamente). Vantagem: clique direito -> "Abrir
; local do arquivo" abre a pasta de instalacao, nao system32.
; Desvantagem: se user tiver .vbs reassociado (raro), nao funciona.
;
; NOME DO ATALHO inclui a versao (ex: "MetaCluster 1.0.9") pra que o
; usuario veja a versao instalada direto no desktop. Cada nova versao
; recria atalhos via /SILENT do Inno e o atalho antigo (com versao
; anterior) fica obsoleto — pode dar 2 atalhos no menu por update.
; Pra evitar isso, o setup remove o group {#MyAppName} antigo via
; UninstallDelete (que ja roda no overwrite install).
Name: "{group}\{#MyAppName} {#MyAppVersion}"; Filename: "{app}\{#MyAppExeName}"; \
    WorkingDir: "{app}"; IconFilename: "{app}\icon.ico"
Name: "{group}\Configuracoes"; Filename: "notepad.exe"; \
    Parameters: """{app}\config.json"""
Name: "{group}\Desinstalar {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName} {#MyAppVersion}"; Filename: "{app}\{#MyAppExeName}"; \
    WorkingDir: "{app}"; IconFilename: "{app}\icon.ico"; \
    Tasks: desktopicon

[InstallDelete]
; Remove atalhos antigos antes de instalar os novos. Resolve o caso
; "MetaCluster 1.0.8" + "MetaCluster 1.0.9" ficarem lado a lado no
; desktop/menu quando user roda setup novo sobre instalacao previa.
; Tambem remove o atalho legado "MetaCluster" (sem versao) das
; instalacoes anteriores a 1.0.9.
Type: files; Name: "{autodesktop}\{#MyAppName}.lnk"
Type: files; Name: "{autodesktop}\{#MyAppName} *.lnk"
Type: files; Name: "{group}\{#MyAppName}.lnk"
Type: files; Name: "{group}\{#MyAppName} *.lnk"

; Limpa TODOS os __pycache__ antes de instalar arquivos novos.
; Razao: Inno copia .py com timestamp do compile (data antiga). Se
; existe .pyc da instalacao anterior com timestamp MAIS NOVO que o
; .py recem-instalado, Python usa o .pyc cacheado e ignora o source
; novo — bug visivel pelo cliente como "UI nao atualizou apesar de
; nova versao". Apagar __pycache__ no install garante recompilacao
; do bytecode na primeira execucao.
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\license\__pycache__"
Type: filesandordirs; Name: "{app}\telemetry\__pycache__"
Type: filesandordirs; Name: "{app}\native\__pycache__"
Type: filesandordirs; Name: "{app}\updater\__pycache__"

[Run]
; REFRESH GENTIL do icon cache. Voltamos pra ie4uinit.exe sozinho
; (sem matar explorer.exe) apos o cleanup agressivo do 1.0.11-1.0.13
; ter causado desktop preto em alguns sistemas: race condition entre
; o [Run] do Inno e a migration python pos-install (ambos matavam
; explorer praticamente ao mesmo tempo, e o restart competia).
;
; Trade-off: ie4uinit -show + -ClearIconCache resolve em ~70-80% dos
; casos. Pros 20-30% restantes, recomendamos REBOOT (instrucao na
; tela final do wizard). Bem menos invasivo que matar explorer.
Filename: "{sys}\ie4uinit.exe"; Parameters: "-show"; \
    Flags: runhidden skipifdoesntexist
Filename: "{sys}\ie4uinit.exe"; Parameters: "-ClearIconCache"; \
    Flags: runhidden skipifdoesntexist

; CreateProcess nao executa .vbs direto — usa wscript.exe como host.
; (Atalhos do desktop/menu funcionam com .vbs porque passam pelo shell.)
Filename: "wscript.exe"; \
    Parameters: """{app}\{#MyAppExeName}"""; \
    WorkingDir: "{app}"; \
    Description: "Iniciar {#MyAppName}"; \
    Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\logs"
; Limpa cache de licenca (token, .mt5_path, etc) — desinstalacao completa
Type: filesandordirs; Name: "{userappdata}\MetaCluster"
; Limpa nome legado tambem (versoes antigas usavam %APPDATA%\Oraculo)
Type: filesandordirs; Name: "{userappdata}\Oraculo"

[Code]
// VCL Styles for Inno Setup — aplica tema dark "Carbon" no wizard.
// Plugin: https://github.com/RRUZ/vcl-styles-plugins
// LoadVCLStyleW = versao Unicode (Inno Setup 6 e Unicode-only).
procedure LoadVCLStyle(VClStyleFile: String); \
    external 'LoadVCLStyleW@files:VclStylesinno.dll stdcall';
procedure UnLoadVCLStyles; \
    external 'UnLoadVCLStyles@files:VclStylesinno.dll stdcall';

// Flag pra unload defensivo: se LoadVCLStyle falhar e raise,
// bStyleLoaded fica False e DeinitializeSetup nao tenta unload
// (que poderia crashar com tema nao carregado).
var
  bStyleLoaded: Boolean;

function InitializeSetup(): Boolean;
begin
  bStyleLoaded := False;
  // Extrai o .vsf pra %TEMP% e carrega no plugin.
  // VclStylesinno.dll e auto-resolvida via @files:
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
