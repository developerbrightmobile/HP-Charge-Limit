; HP Charge Limit - Inno Setup script (Inno Setup 6.3+)

#define MyAppName "HP Charge Limit"
#define MyAppVersion "5.3.1"
#define MyAppPublisher "HP Charge Limit"
#define MyAppExeName "HP Charge Limit.exe"

[Setup]
AppId={{35C9AA2D-AF67-4473-9252-75FD8AE4FD8C}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
VersionInfoVersion=5.3.1.0
VersionInfoDescription=HP Charge Limit Setup
VersionInfoProductName={#MyAppName}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..
OutputBaseFilename=HP Charge Limit Setup {#MyAppVersion}
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "uninstall_cleanup.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "preinstall_stop.ps1"; Flags: dontcopy

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\uninstall_cleanup.ps1"" ""{app}\{#MyAppExeName}"""; Flags: runhidden; RunOnceId: "StopAppAndResetCharge"

[UninstallDelete]
Type: files; Name: "{app}\settings.json"
Type: files; Name: "{app}\history.csv"
Type: dirifempty; Name: "{app}"

[Code]
function SetEnvironmentVariableW(lpName: string; lpValue: string): BOOL;
  external 'SetEnvironmentVariableW@kernel32.dll stdcall';

procedure ClearPyInstallerEnv();
var
  Dirty: Boolean;
begin
  { When the running app launches setup for auto-update, setup inherits the
    app's PyInstaller onefile variables (_PYI_*). The new exe started at the end
    of setup would take itself for a child of the old (already dead) process and
    abort with "invalid originating onefile parent process". Clear them here so
    that everything setup launches gets a clean environment. }
  Dirty := (GetEnv('_PYI_APPLICATION_HOME_DIR') <> '') or
           (GetEnv('_PYI_PARENT_PROCESS_LEVEL') <> '') or
           (GetEnv('_PYI_ARCHIVE_FILE') <> '') or
           (GetEnv('_PYI_SPLASH_IPC') <> '');
  if not Dirty then
    Exit;
  SetEnvironmentVariableW('_PYI_APPLICATION_HOME_DIR', '');
  SetEnvironmentVariableW('_PYI_PARENT_PROCESS_LEVEL', '');
  SetEnvironmentVariableW('_PYI_ARCHIVE_FILE', '');
  SetEnvironmentVariableW('_PYI_SPLASH_IPC', '');
  SetEnvironmentVariableW('PYINSTALLER_RESET_ENVIRONMENT', '1');
end;

function InitializeSetup(): Boolean;
begin
  ClearPyInstallerEnv();
  Result := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  { The app minimizes to tray on WM_CLOSE, so Restart Manager cannot close it.
    Stop instances running from the install dir before files are replaced. }
  Result := '';
  ExtractTemporaryFile('preinstall_stop.ps1');
  Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
       '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{tmp}\preinstall_stop.ps1') +
       '" "' + ExpandConstant('{app}\HP Charge Limit.exe') + '"',
       '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

function TaskExists(): Boolean;
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{sys}\schtasks.exe'), '/Query /TN "HP Charge Limit"', '', SW_HIDE,
       ewWaitUntilTerminated, ResultCode);
  Result := ResultCode = 0;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  Target: String;
begin
  if CurStep = ssPostInstall then
  begin
    { If autostart was already enabled for another copy, repoint the task here. }
    if TaskExists() then
    begin
      Target := '\"' + ExpandConstant('{app}\HP Charge Limit.exe') + '\" --minimized';
      Exec(ExpandConstant('{sys}\schtasks.exe'),
           '/Create /F /TN "HP Charge Limit" /SC ONLOGON /RL HIGHEST /TR "' + Target + '"',
           '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    end;
  end;
end;
