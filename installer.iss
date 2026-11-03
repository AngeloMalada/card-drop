; Inno Setup script for CardDrop. Built by build.ps1.
#define AppName "CardDrop"
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppExe "CardDrop.exe"

[Setup]
AppId={{6C1E3B8E-6A3F-4D7B-9B57-0F1D7E2A9C41}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=angelo
DefaultDirName={localappdata}\Programs\CardDrop
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=installer
OutputBaseFilename=CardDrop-Setup
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional shortcuts:"

[Files]
Source: "dist\CardDrop\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; 1.x updaters relaunch <install dir>\YugiohVintedLister.exe after installing; keep that name working (same _internal).
Source: "dist\CardDrop\CardDrop.exe"; DestDir: "{app}"; DestName: "YugiohVintedLister.exe"; Flags: ignoreversion; Check: LegacyExeExists

[InstallDelete]
Type: files; Name: "{autoprograms}\Yu-Gi-Oh! Vinted Lister.lnk"
Type: files; Name: "{autodesktop}\Yu-Gi-Oh! Vinted Lister.lnk"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent

[Code]
function LegacyExeExists: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\YugiohVintedLister.exe'));
end;
