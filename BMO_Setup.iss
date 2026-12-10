; Inno Setup script for BMO PDF Suite
; Build the one-folder dist first (python build.py), then compile this script
; with Inno Setup 6 (iscc BMO_Setup.iss) to produce the installer.
; Tip: `python build.py --installer` runs both steps in one go.

#define MyAppName "BMO PDF Suite"
#define MyAppVersion "1.5.0"
#define MyAppPublisher "BMO"
#define MyAppExeName "BMO.exe"

; Explorer's "Merge into PDF" right-click verb. The key name must be identical
; for every file type below, or Explorer hides the item as soon as the
; selection mixes PDFs, Word files and pictures — see app/utils/shell_merge.py.
#define MergeVerb "BMO.MergeToPDF"
#define MergeCaption "Merge into PDF with BMO"

; build.py passes the (off-OneDrive) dist path via /DSourceDir=...
; Fall back to the off-OneDrive build location for a manual `iscc BMO_Setup.iss` run.
#ifndef SourceDir
  #define SourceDir GetEnv("LOCALAPPDATA") + "\BMO_Build\dist\BMO"
#endif

[Setup]
AppName={#MyAppName}
AppVersion={#MyAppVersion}
VersionInfoVersion={#MyAppVersion}.0
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://github.com/CyberBigfoot/BMO
DefaultDirName={autopf}\BMO PDF Suite
DefaultGroupName=BMO PDF Suite
DisableProgramGroupPage=yes
LicenseFile=LICENSE.txt
OutputDir=installer
OutputBaseFilename=BMO_Setup_{#MyAppVersion}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
SetupIconFile=assets\bmo_icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=yes
RestartApplications=no
SetupMutex=BMO.PDF.Suite.Installer

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "NOTICE.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "licenses\*"; DestDir: "{app}\licenses"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\BMO PDF Suite"; Filename: "{app}\{#MyAppExeName}"
Name: "{commondesktop}\BMO PDF Suite"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{group}\Uninstall BMO"; Filename: "{uninstallexe}"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop icon"; GroupDescription: "Additional icons:"
Name: "associatepdf"; Description: "Register BMO as a handler for &PDF files"; GroupDescription: "File associations:"
Name: "mergemenu"; Description: "Add ""&Merge into PDF"" to the right-click menu for PDFs, Word documents and pictures"; GroupDescription: "File associations:"

[Registry]
; ProgID describing how BMO opens a PDF
Root: HKA; Subkey: "Software\Classes\BMO.PDF"; ValueType: string; ValueName: ""; ValueData: "PDF Document"; Flags: uninsdeletekey; Tasks: associatepdf
Root: HKA; Subkey: "Software\Classes\BMO.PDF\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"; Tasks: associatepdf
Root: HKA; Subkey: "Software\Classes\BMO.PDF\shell\open"; ValueType: string; ValueName: ""; ValueData: "Open with BMO"; Tasks: associatepdf
Root: HKA; Subkey: "Software\Classes\BMO.PDF\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: associatepdf

; Offer BMO in the .pdf "Open with" list (does not force the default)
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "BMO.PDF"; ValueData: ""; Flags: uninsdeletevalue; Tasks: associatepdf

; Application registration (FriendlyAppName + supported types)
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExeName}"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#MyAppName}"; Flags: uninsdeletekey; Tasks: associatepdf
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExeName}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: associatepdf
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExeName}\SupportedTypes"; ValueType: string; ValueName: ".pdf"; ValueData: ""; Tasks: associatepdf

; Capabilities — makes BMO selectable in Settings -> Default apps
Root: HKA; Subkey: "Software\BMO\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#MyAppName}"; Flags: uninsdeletekey; Tasks: associatepdf
Root: HKA; Subkey: "Software\BMO\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Your Digital Document Companion — view, edit and secure PDFs."; Tasks: associatepdf
Root: HKA; Subkey: "Software\BMO\Capabilities\FileAssociations"; ValueType: string; ValueName: ".pdf"; ValueData: "BMO.PDF"; Tasks: associatepdf
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "BMO"; ValueData: "Software\BMO\Capabilities"; Flags: uninsdeletevalue; Tasks: associatepdf

; Explorer right-click "Merge into PDF with BMO" — hung off SystemFileAssociations
; so it adds a menu item without claiming any file type from another app.
; MultiSelectModel=Player makes Windows pass the whole selection to one launch.
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.pdf\shell\{#MergeVerb}"; ValueType: string; ValueName: ""; ValueData: "{#MergeCaption}"; Flags: uninsdeletekey; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.pdf\shell\{#MergeVerb}"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.pdf\shell\{#MergeVerb}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.pdf\shell\{#MergeVerb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" --merge ""%1"""; Tasks: mergemenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.docx\shell\{#MergeVerb}"; ValueType: string; ValueName: ""; ValueData: "{#MergeCaption}"; Flags: uninsdeletekey; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.docx\shell\{#MergeVerb}"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.docx\shell\{#MergeVerb}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.docx\shell\{#MergeVerb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" --merge ""%1"""; Tasks: mergemenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.doc\shell\{#MergeVerb}"; ValueType: string; ValueName: ""; ValueData: "{#MergeCaption}"; Flags: uninsdeletekey; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.doc\shell\{#MergeVerb}"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.doc\shell\{#MergeVerb}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.doc\shell\{#MergeVerb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" --merge ""%1"""; Tasks: mergemenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.png\shell\{#MergeVerb}"; ValueType: string; ValueName: ""; ValueData: "{#MergeCaption}"; Flags: uninsdeletekey; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.png\shell\{#MergeVerb}"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.png\shell\{#MergeVerb}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.png\shell\{#MergeVerb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" --merge ""%1"""; Tasks: mergemenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpg\shell\{#MergeVerb}"; ValueType: string; ValueName: ""; ValueData: "{#MergeCaption}"; Flags: uninsdeletekey; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpg\shell\{#MergeVerb}"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpg\shell\{#MergeVerb}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpg\shell\{#MergeVerb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" --merge ""%1"""; Tasks: mergemenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpeg\shell\{#MergeVerb}"; ValueType: string; ValueName: ""; ValueData: "{#MergeCaption}"; Flags: uninsdeletekey; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpeg\shell\{#MergeVerb}"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpeg\shell\{#MergeVerb}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpeg\shell\{#MergeVerb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" --merge ""%1"""; Tasks: mergemenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jfif\shell\{#MergeVerb}"; ValueType: string; ValueName: ""; ValueData: "{#MergeCaption}"; Flags: uninsdeletekey; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jfif\shell\{#MergeVerb}"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jfif\shell\{#MergeVerb}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jfif\shell\{#MergeVerb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" --merge ""%1"""; Tasks: mergemenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.bmp\shell\{#MergeVerb}"; ValueType: string; ValueName: ""; ValueData: "{#MergeCaption}"; Flags: uninsdeletekey; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.bmp\shell\{#MergeVerb}"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.bmp\shell\{#MergeVerb}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.bmp\shell\{#MergeVerb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" --merge ""%1"""; Tasks: mergemenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.gif\shell\{#MergeVerb}"; ValueType: string; ValueName: ""; ValueData: "{#MergeCaption}"; Flags: uninsdeletekey; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.gif\shell\{#MergeVerb}"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.gif\shell\{#MergeVerb}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.gif\shell\{#MergeVerb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" --merge ""%1"""; Tasks: mergemenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tif\shell\{#MergeVerb}"; ValueType: string; ValueName: ""; ValueData: "{#MergeCaption}"; Flags: uninsdeletekey; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tif\shell\{#MergeVerb}"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tif\shell\{#MergeVerb}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tif\shell\{#MergeVerb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" --merge ""%1"""; Tasks: mergemenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tiff\shell\{#MergeVerb}"; ValueType: string; ValueName: ""; ValueData: "{#MergeCaption}"; Flags: uninsdeletekey; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tiff\shell\{#MergeVerb}"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tiff\shell\{#MergeVerb}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tiff\shell\{#MergeVerb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" --merge ""%1"""; Tasks: mergemenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.webp\shell\{#MergeVerb}"; ValueType: string; ValueName: ""; ValueData: "{#MergeCaption}"; Flags: uninsdeletekey; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.webp\shell\{#MergeVerb}"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.webp\shell\{#MergeVerb}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.webp\shell\{#MergeVerb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" --merge ""%1"""; Tasks: mergemenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\image\shell\{#MergeVerb}"; ValueType: string; ValueName: ""; ValueData: "{#MergeCaption}"; Flags: uninsdeletekey; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\image\shell\{#MergeVerb}"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Player"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\image\shell\{#MergeVerb}"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"; Tasks: mergemenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\image\shell\{#MergeVerb}\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" --merge ""%1"""; Tasks: mergemenu

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch BMO PDF Suite"; Flags: nowait postinstall skipifsilent
