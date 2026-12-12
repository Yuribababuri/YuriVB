; Inno Setup script for YuriVB. build.bat compiles this automatically.
; Output: installer\YuriVB-Setup-<version>.exe  (one file to share with friends)

#define AppName "YuriVB"
#ifndef AppVersion
  #define AppVersion "1.9.0"
#endif
#define AppExe "YuriVB.exe"

[Setup]
AppId={{6B0E8D52-4C1A-4E7B-9F3A-59A1C2D7E0B4}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=YuriVB
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; YuriVB always runs as administrator, so it installs like other admin apps (Program Files)
PrivilegesRequired=admin
OutputDir=installer
OutputBaseFilename={#AppName}-Setup-{#AppVersion}
SetupIconFile=yurivb.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "startup"; Description: "Start {#AppName} when I sign in to Windows (no admin prompt)"; GroupDescription: "Options:"; Flags: unchecked

[Files]
Source: "dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName} now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Settings (including API keys) live in %APPDATA%\YuriVB - remove them on uninstall
Type: filesandordirs; Name: "{userappdata}\{#AppName}"

[Code]
// Windows won't auto-start admin apps from the Startup folder, so "start at sign-in" uses a
// Task Scheduler task with highest privileges. It also has no admin prompt and no 72-hour time limit.

function XmlEscape(S: String): String;
begin
  Result := S;
  StringChangeEx(Result, '&', '&amp;', True);
  StringChangeEx(Result, '<', '&lt;', True);
  StringChangeEx(Result, '>', '&gt;', True);
end;

procedure CreateStartupTask;
var
  User, Xml, XmlPath: String;
  Lines: TArrayOfString;
  Code: Integer;
begin
  User := XmlEscape(GetEnv('USERDOMAIN') + '\' + GetUserNameString);
  Xml :=
    '<?xml version="1.0" encoding="UTF-8"?>' + #13#10 +
    '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">' +
    '<RegistrationInfo><Description>Starts YuriVB with administrator rights at sign-in.</Description></RegistrationInfo>' +
    '<Triggers><LogonTrigger><Enabled>true</Enabled><UserId>' + User + '</UserId><Delay>PT10S</Delay></LogonTrigger></Triggers>' +
    '<Principals><Principal id="Author"><UserId>' + User + '</UserId><LogonType>InteractiveToken</LogonType>' +
    '<RunLevel>HighestAvailable</RunLevel></Principal></Principals>' +
    '<Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>' +
    '<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>' +
    '<ExecutionTimeLimit>PT0S</ExecutionTimeLimit><Priority>7</Priority>' +
    '<IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings></Settings>' +
    '<Actions Context="Author"><Exec><Command>' + XmlEscape(ExpandConstant('{app}\{#AppExe}')) + '</Command></Exec></Actions>' +
    '</Task>';
  XmlPath := ExpandConstant('{tmp}\yurivb-task.xml');
  SetArrayLength(Lines, 1);
  Lines[0] := Xml;
  SaveStringsToUTF8File(XmlPath, Lines, False);
  Exec(ExpandConstant('{sys}\schtasks.exe'), '/Create /F /TN "{#AppName}" /XML "' + XmlPath + '"',
       '', SW_HIDE, ewWaitUntilTerminated, Code);
  if Code <> 0 then
    MsgBox('Could not set {#AppName} to start with Windows (schtasks error ' + IntToStr(Code) + ').',
           mbInformation, MB_OK);
end;

procedure DeleteStartupTask;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\schtasks.exe'), '/Delete /F /TN "{#AppName}"', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    DeleteStartupTask;   // clean slate on reinstall/upgrade
    if WizardIsTaskSelected('startup') then
      CreateStartupTask;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    DeleteStartupTask;
end;
