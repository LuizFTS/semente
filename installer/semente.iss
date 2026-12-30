; Built by build.py, twice: with Runtime defined it is the full installer; without it, the small
; update that only replaces the app.
;
; The app runs the update by itself with:
;   /SILENT /SUPPRESSMSGBOXES /NORESTART /DIR=<folder> /WAITPID=<pid> /RELAUNCH=<exe>

#ifndef AppName
  #define AppName "Semente"
#endif
#ifndef AppGuid
  #define AppGuid "82015BBE-FD7F-4C76-8A46-C6443F30D654"
#endif
#ifndef Compression
  #define Compression "lzma2/ultra64"
#endif

[Setup]
AppId={{{#AppGuid}}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Semente
AppPublisherURL=https://github.com/LuizFTS/semente
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
; Per user: no administrator prompt, neither to install nor to update.
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
SetupIconFile=..\desktop\build\windows\icon.ico
UninstallDisplayIcon={app}\semente.exe
UninstallDisplayName={#AppName}
CloseApplications=force
RestartApplications=no
Compression={#Compression}
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMADictionarySize=262144
OutputDir={#Output}
OutputBaseFilename={#OutputName}

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
; Files removed from a version must not linger from the previous one.
Type: filesandordirs; Name: "{app}\engine"
Type: filesandordirs; Name: "{app}\vendor"
Type: filesandordirs; Name: "{app}\licenses"
#ifdef Runtime
Type: filesandordirs; Name: "{app}\runtime"
#endif

[Files]
Source: "{#App}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#ifdef Runtime
Source: "{#Runtime}\*"; DestDir: "{app}\runtime"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\semente.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\semente.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\semente.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Only the program and downloaded updates. Projects and settings (~\.semente) are the user's.
Type: filesandordirs; Name: "{app}\engine"
Type: filesandordirs; Name: "{app}\vendor"
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{localappdata}\Semente\updates"
Type: dirifempty; Name: "{localappdata}\Semente"

[Code]
const
  SYNCHRONIZE = $00100000;

function OpenProcess(Access: DWORD; Inherit: BOOL; Pid: DWORD): THandle; external 'OpenProcess@kernel32.dll stdcall';
function WaitForSingleObject(Handle: THandle; Milliseconds: DWORD): DWORD; external 'WaitForSingleObject@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): BOOL; external 'CloseHandle@kernel32.dll stdcall';

{ The app starts the update and then quits: wait for it before touching its files. }
function InitializeSetup(): Boolean;
var
  Process: THandle;
  Pid: Integer;
begin
  Pid := StrToIntDef(ExpandConstant('{param:WAITPID|0}'), 0);
  if Pid > 0 then begin
    Process := OpenProcess(SYNCHRONIZE, False, Pid);
    if Process <> 0 then begin
      WaitForSingleObject(Process, 20000);
      CloseHandle(Process);
    end;
  end;
  Result := True;
end;

#ifndef Runtime
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Installed: AnsiString;
begin
  Result := '';
  if not LoadStringFromFile(ExpandConstant('{app}\runtime\id.txt'), Installed) or (Trim(String(Installed)) <> '{#RuntimeId}') then
    Result := 'Este arquivo só atualiza uma instalação existente do {#AppName}. Baixe o "Semente-Instalador".';
end;
#endif

{ Reopen the app after an update. Also when it fails: the previous version is still there. }
procedure DeinitializeSetup();
var
  App: String;
  Code: Integer;
begin
  App := ExpandConstant('{param:RELAUNCH|}');
  if (App <> '') and FileExists(App) then
    Exec(App, '', ExtractFileDir(App), SW_SHOWNORMAL, ewNoWait, Code);
end;
