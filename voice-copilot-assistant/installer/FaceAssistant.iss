#ifndef AppVersion
  #error AppVersion must be passed by build-update.ps1
#endif
#ifndef AppNumericVersion
  #error AppNumericVersion must be passed by build-update.ps1
#endif

#define AppName "face-assistant"
#define AppExeName "face-assistant.exe"
#define AppId "{{57E22376-CF06-44D5-88E2-31BECD83AF21}"

[Setup]
AppId={#AppId}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=FaceHelper
DefaultDirName={localappdata}\Programs\FaceAssistant
DefaultGroupName=face-assistant
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\installer
OutputBaseFilename=FaceAssistant_{#AppVersion}_x64-setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
UninstallDisplayIcon={app}\{#AppExeName}
VersionInfoVersion={#AppNumericVersion}
VersionInfoProductVersion={#AppNumericVersion}
VersionInfoProductName={#AppName}

[InstallDelete]
; 防止升级后旧 Python 模块或 DLL 残留。用户模型和配置不在安装目录内。
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\face-assistant\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\face-assistant"; Filename: "{app}\{#AppExeName}"
Name: "{userdesktop}\face-assistant"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加快捷方式："; Flags: unchecked

[Run]
Filename: "{app}\{#AppExeName}"; Description: "启动 face-assistant"; Flags: nowait postinstall skipifsilent
Filename: "{app}\{#AppExeName}"; Flags: nowait; Check: WizardSilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
