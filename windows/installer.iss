; Inno Setup script — builds a proper ecomSetu installer (ecomSetu-Setup-x.y.z.exe)
; from the PyInstaller output in dist\ecomSetu. Creates Start-Menu + Desktop
; shortcuts with the app icon, and an uninstaller. Per-user install (no admin).
;
; Build (on Windows, after windows\build-exe.bat):
;   1. Install Inno Setup 6:  https://jrsoftware.org/isdl.php
;   2. Open this file in Inno Setup and click Build (or run: ISCC.exe windows\installer.iss)
;   3. Output: dist\ecomSetu-Setup-1.0.0.exe   — that's the file you distribute.

#define MyAppName "ecomSetu"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "MVNK Group"
#define MyAppExeName "ecomSetu.exe"

[Setup]
; Keep this AppId STABLE across versions so upgrades replace in place.
AppId={{51170757-E626-4CFC-A410-8D61924EC618}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=ecomSetu-Setup-{#MyAppVersion}
SetupIconFile=..\assets\icons\ecomsetu.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; Per-user install → no administrator prompt; data stays in %LOCALAPPDATA%.
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"

[Files]
; The whole PyInstaller onedir folder.
Source: "..\dist\{#MyAppName}\*"; DestDir: "{app}"; \
    Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName} now"; \
    Flags: nowait postinstall skipifsilent

; NB: the user's data (item master, licence, export log) lives in
; %LOCALAPPDATA%\ecomSetu and is intentionally NOT removed on uninstall.
