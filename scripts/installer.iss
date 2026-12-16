; Talib Video Studio - Inno Setup 6 installer script
; Packages the PyInstaller build in dist\TalibVideoStudio\ (TalibVideoStudio.exe
; plus the entire _internal\ folder, including the bundled FFmpeg/ffprobe) into
; a single Setup.exe. No Python or FFmpeg installation is required by the user.
;
; Build the app first (scripts\build_exe.py), then compile this script with:
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" scripts\installer.iss
; (ISCC resolves the relative paths below against this script's folder, hence
; the leading "..\" to reach the repository root.)
; Output: dist\installer\TalibVideoStudio_Setup_v1.0.0.exe

[Setup]
AppId={{A1C79A42-E427-4724-88DD-2CC26F0E06CC}
AppName=Talib Video Studio
AppVersion=1.0.0
AppPublisher=Talib Video Studio
AppPublisherURL=https://github.com/fk05061786-ops/Talib-Video-Studio/releases/latest
AppSupportURL=https://github.com/fk05061786-ops/Talib-Video-Studio/releases/latest
DefaultDirName={autopf}\Talib Video Studio
DisableProgramGroupPage=yes
DefaultGroupName=Talib Video Studio
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\installer
OutputBaseFilename=TalibVideoStudio_Setup_v1.0.0
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=Talib Video Studio
UninstallDisplayIcon={app}\TalibVideoStudio.exe

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\TalibVideoStudio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Talib Video Studio"; Filename: "{app}\TalibVideoStudio.exe"
Name: "{group}\{cm:UninstallProgram,Talib Video Studio}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Talib Video Studio"; Filename: "{app}\TalibVideoStudio.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\TalibVideoStudio.exe"; Description: "{cm:LaunchProgram,Talib Video Studio}"; Flags: nowait postinstall skipifsilent
