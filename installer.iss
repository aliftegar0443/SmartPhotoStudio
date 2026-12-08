#define AppName "Smart Photo Studio"
#define AppVersion "1.0"

[Setup]
AppId={{C8634D33-AEF3-4E0E-BF59-B287D6CE7B92}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Smart Photo Studio
DefaultDirName={autopf}\Smart Photo Studio
DefaultGroupName={#AppName}
OutputDir=dist
OutputBaseFilename=SmartPhotoStudio-Setup-v1.0
SetupIconFile=assets\app_icon.ico
UninstallDisplayIcon={app}\Smart Photo Studio.exe
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
PrivilegesRequired=admin
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "dist\Smart Photo Studio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Smart Photo Studio"; Filename: "{app}\Smart Photo Studio.exe"
Name: "{autodesktop}\Smart Photo Studio"; Filename: "{app}\Smart Photo Studio.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Smart Photo Studio.exe"; Description: "Launch Smart Photo Studio"; Flags: nowait postinstall skipifsilent
