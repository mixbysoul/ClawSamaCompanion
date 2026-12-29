; ClawSamaCompanion by SoUL ver 1.0 - one-click installer
#define MyAppName "ClawSamaCompanion by SoUL"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "SoUL"
#define MyAppExeName "ClawSamaCompanion.exe"
#define StageDir "C:\Users\Public\ClawSamaCompanion-Installer\staging"

[Setup]
AppId={{8F3A2C41-6B7D-4E9A-A1C5-20261229C1A0}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} ver 1.0
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://www.instagram.com/mixbysoul/
AppSupportURL=https://www.threads.com/@mixbysoul
DefaultDirName={localappdata}\ClawSamaCompanion
DefaultGroupName=ClawSamaCompanion
DisableProgramGroupPage=yes
LicenseFile={#StageDir}\EULA.txt
InfoBeforeFile={#StageDir}\README.md
OutputDir=C:\Users\Public\ClawSamaCompanion-Installer\output
OutputBaseFilename=ClawSamaCompanion-Setup-1.0.0
SetupIconFile={#StageDir}\claw-sama.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\claw-sama.ico
CloseApplications=yes

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "japanese"; MessagesFile: "compiler:Languages\Japanese.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "autostart"; Description: "로그인 시 자동 시작 / Start on login"; GroupDescription: "자동 시작 / Auto-start"

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "claw_sama_settings.json,IDENTITY.md,SOUL.md,to_muse_queue.json,claw_sama_window_state.json,claw_sama_camera_state.json,logs\*"
Source: "{#StageDir}\claw_sama_settings.json"; DestDir: "{app}"; Flags: onlyifdoesntexist
Source: "{#StageDir}\IDENTITY.md"; DestDir: "{app}"; Flags: onlyifdoesntexist
Source: "{#StageDir}\SOUL.md"; DestDir: "{app}"; Flags: onlyifdoesntexist

[Dirs]
Name: "{app}\logs"
Name: "{app}\downloads"

[Icons]
Name: "{group}\ClawSamaCompanion by SoUL ver 1.0"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{group}\README"; Filename: "{app}\README.md"
Name: "{autodesktop}\ClawSamaCompanion"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{userstartup}\ClawSamaCompanion"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "지금 실행 / Launch now"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\logs"
Type: files; Name: "{app}\to_muse_queue.json"
Type: files; Name: "{app}\claw_sama_window_state.json"
Type: files; Name: "{app}\claw_sama_camera_state.json"

[Code]

{ 동의 강제: 기본값은 "동의하지 않습니다". "동의합니다"를 직접 선택해야만 다음 단계로 진행 가능.
  Inno Setup LicenseFile 화면은 동의 라디오 선택 전 Next 버튼이 비활성화됨. }
procedure InitializeWizard;
begin
  WizardForm.LicenseAcceptedRadio.Caption :=
    '동의합니다 - 위 SSH 주의사항과 배포자 책임 없음 조항을 이해하고 동의합니다 / I agree';
  WizardForm.LicenseNotAcceptedRadio.Caption :=
    '동의하지 않습니다 - 설치를 취소합니다 / I do not agree';
  WizardForm.LicenseNotAcceptedRadio.Checked := True;
  WizardForm.LicenseAcceptedRadio.Checked := False;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpLicense then
  begin
    if not WizardForm.LicenseAcceptedRadio.Checked then
    begin
      MsgBox('동의 문구에 동의해야만 설치할 수 있습니다.' + #13#10 +
             '배포자는 어떠한 책임도 지지 않으며, 모든 책임은 사용자에게 있습니다.' + #13#10 +
             '동의하시면 "동의합니다"를 선택해 주세요.' + #13#10#13#10 +
             'You must agree to continue. The distributor bears no liability whatsoever; ' +
             'all responsibility is yours. Select "I agree" to proceed.',
             mbInformation, MB_OK);
      Result := False;
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    if MsgBox('설정·페르소나 등 사용자 데이터도 함께 삭제할까요?' + #13#10 +
              'Delete user data (settings, persona) as well?',
              mbConfirmation, MB_YESNO) = IDYES then
    begin
      DeleteFile(ExpandConstant('{app}\claw_sama_settings.json'));
      DeleteFile(ExpandConstant('{app}\IDENTITY.md'));
      DeleteFile(ExpandConstant('{app}\SOUL.md'));
    end;
  end;
end;
