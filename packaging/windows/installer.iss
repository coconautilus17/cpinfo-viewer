; Inno Setup script: per-user installer for the desktop app (no admin rights needed).
; Built by .github/workflows/windows.yml after PyInstaller: iscc /DAppVersion=x.y.z packaging\windows\installer.iss
#ifndef AppVersion
  #define AppVersion "0.3.0"
#endif

[Setup]
AppId={{69993557-CA22-4A4F-B43D-7F13D5FCCCEC}
AppName=cpinfo-viewer
AppVersion={#AppVersion}
AppPublisher=cpinfo-viewer contributors
AppPublisherURL=https://github.com/coconautilus17/cpinfo-viewer
DefaultDirName={localappdata}\Programs\cpinfo-viewer
DefaultGroupName=cpinfo-viewer
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
OutputDir=..\..\dist
OutputBaseFilename=cpinfo-viewer-setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=cpinfo-viewer

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Files]
Source: "..\..\dist\cpinfo-viewer\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\cpinfo-viewer"; Filename: "{app}\cpinfo-viewer.exe"; Comment: "Open cpinfo-viewer in your browser"
Name: "{group}\cpinfo-viewer data folder"; Filename: "{localappdata}\cpinfo-viewer"
Name: "{group}\Uninstall cpinfo-viewer"; Filename: "{uninstallexe}"
Name: "{userdesktop}\cpinfo-viewer"; Filename: "{app}\cpinfo-viewer.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\cpinfo-viewer.exe"; Description: "Start cpinfo-viewer now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{cmd}"; Parameters: "/C taskkill /IM cpinfo-viewer.exe /F"; Flags: runhidden; RunOnceId: "StopApp"

; The library (%LOCALAPPDATA%\cpinfo-viewer) is left in place on uninstall, so cpinfos are never lost by accident.
