; Inno Setup script for AP: a per-user installer (no administrator rights needed).
; Built by .github/workflows/windows-installer.yml:
;   iscc /DAppVersion=1.0.0 /DSourceDir=dist\AP packaging\ap.iss
; Installs into %LOCALAPPDATA%\Programs\AP, adds a Start menu entry (and an optional
; desktop icon), and an uninstaller. It installs program files only: it never
; touches the AP data folders.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\AP"
#endif

[Setup]
; A fixed AppId keeps later versions installing over this one.
AppId={{6F1C2B7E-3A54-4E1D-9B0A-5C7D2E8F4A61}
AppName=AP
AppVersion={#AppVersion}
AppPublisher=Emovis NA Accounts Payable
DefaultDirName={localappdata}\Programs\AP
DefaultGroupName=AP
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\installer
OutputBaseFilename=AP-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\AP.exe
SetupIconFile=ap.ico
CloseApplications=yes
; AP holds these while it runs, so setup asks to close it before replacing files
AppMutex=AP,AP-demo

[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\AP"; Filename: "{app}\AP.exe"
Name: "{userprograms}\AP (Demo, Made-Up Data)"; Filename: "{app}\AP.exe"; Parameters: "--demo"
Name: "{userdesktop}\AP"; Filename: "{app}\AP.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\AP.exe"; Description: "Open AP"; Flags: nowait postinstall skipifsilent

[Code]
{ AP draws its window with Microsoft Edge WebView2. Windows 11 has it; warn if it is missing. }
const
  WebView2Key = 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  WebView2KeyUser = 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function WebView2Present(): Boolean;
var
  Version: String;
begin
  Result :=
    (RegQueryStringValue(HKLM, WebView2Key, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0')) or
    (RegQueryStringValue(HKCU, WebView2KeyUser, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0'));
end;

function InitializeSetup(): Boolean;
begin
  Result := True;
  if not WebView2Present() then
    Result := MsgBox('Microsoft Edge WebView2 Runtime was not found. AP needs it to draw its window.' + #13#10 +
      'Windows 11 normally has it. Install it from Microsoft (search "WebView2 Runtime"), or continue anyway.' + #13#10#13#10 +
      'Continue installing AP?', mbConfirmation, MB_YESNO) = IDYES;
end;
