; whatever.log 설치 프로그램(Inno Setup 6). 직접 컴파일하지 않고 `uv run python scripts/build_release.py --setup`이 번들 폴더를 만든 뒤
; 아래 값을 넘겨 컴파일한다(docs/install-and-run.md의 "설치 프로그램").
;
;   AppVersion      VERSION 그대로(1.0.0-beta.5)         NumericVersion  파일 정보용 숫자 버전(1.0.0.0)
;   BundleDir       번들 폴더(zip과 같은 내용)            OutputDir       setup.exe를 둘 폴더
;
; 설치·업데이트·삭제의 실제 일은 앱의 launcher가 한다(`install`, `stop --with-window`, `uninstall [--remove-data]`) — 등록 규칙을 여기 다시 쓰지 않는다.
; 사용자 단위(관리자 권한 없음) 설치이고, 설치 폴더는 고정이다(옮기면 자동 시작 등록이 깨진다).

#ifndef AppVersion
  #error "AppVersion이 없어요 — scripts/build_release.py --setup으로 컴파일하세요"
#endif
#ifndef NumericVersion
  #error "NumericVersion이 없어요"
#endif
#ifndef BundleDir
  #error "BundleDir이 없어요"
#endif
#ifndef OutputDir
  #error "OutputDir이 없어요"
#endif

; "설정 → 앱"의 항목과 업데이트를 잇는 고유 값. 이미 배포한 뒤에는 바꾸지 않는다(바꾸면 업데이트가 새 앱으로 따로 설치된다).
#define AppGuid "DB2FA643-8F50-44D2-A27F-54BDDE3898D2"
#define CliExe "runtime\whatever-log-cli.exe"

[Setup]
AppId={{{#AppGuid}}
AppName=whatever.log
AppVersion={#AppVersion}
AppVerName=whatever.log {#AppVersion}
AppPublisher=FlashingFuture
AppPublisherURL=https://github.com/FlashingFuture/whatever-log
AppSupportURL=https://github.com/FlashingFuture/whatever-log/issues
AppUpdatesURL=https://github.com/FlashingFuture/whatever-log/releases
PrivilegesRequired=lowest
DefaultDirName={autopf}\whatever.log
DisableDirPage=yes
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=whatever-log-{#AppVersion}-setup
SetupIconFile={#BundleDir}\apps\desktop\src\desktop\assets\icon.ico
UninstallDisplayIcon={app}\apps\desktop\src\desktop\assets\icon.ico
UninstallDisplayName=whatever.log
InfoBeforeFile=installer-notice.txt
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
; 떠 있는 프로세스는 PrepareToInstall에서 launcher가 순서대로(supervisor 먼저) 끈다. 그래도 파일을 잡은 것이 남았을 때만 Windows가 닫게 하고, 다시 띄우지는 않는다.
CloseApplications=yes
RestartApplications=no
; 서명 요건: 제품 이름은 프로젝트 이름, 버전은 VERSION(docs/versions/1.0.0-beta.5.md의 "서명")
VersionInfoProductName=whatever.log
VersionInfoDescription=whatever.log 설치 프로그램
VersionInfoCompany=FlashingFuture
VersionInfoVersion={#NumericVersion}
VersionInfoProductVersion={#NumericVersion}
VersionInfoTextVersion={#AppVersion}
VersionInfoProductTextVersion={#AppVersion}

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[InstallDelete]
; 업데이트할 때 이전 버전의 소스·런타임을 먼저 지운다 — 덮어쓰기만 하면 새 버전에서 지운 모듈이 남아 import될 수 있다.
Type: filesandordirs; Name: "{app}\apps"
Type: filesandordirs; Name: "{app}\packages"
Type: filesandordirs; Name: "{app}\runtime"

[Files]
; install.cmd는 zip용이다(설치 프로그램으로 설치하면 쓰지 않는다).
Source: "{#BundleDir}\*"; DestDir: "{app}"; Excludes: "install.cmd"; Flags: recursesubdirs createallsubdirs ignoreversion

[Run]
Filename: "{app}\runtime\whatever-log.exe"; Parameters: "-m launcher start"; WorkingDir: "{app}"; Description: "whatever.log 열기"; Flags: postinstall nowait skipifsilent

[Code]
var
  RemoveData: Boolean;

{ launcher 명령을 이 설치본의 파이썬으로 실행한다. 종료 코드를 돌려주고(실행하지 못했으면 -1), 출력은 Output에 담는다. }
function RunLauncher(const Args: String; var Output: String): Integer;
var
  ResultCode: Integer;
  Captured: TExecOutput;
  I: Integer;
begin
  Output := '';
  if not ExecAndCaptureOutput(ExpandConstant('{app}\{#CliExe}'), '-m launcher ' + Args, ExpandConstant('{app}'),
                              SW_HIDE, ewWaitUntilTerminated, ResultCode, Captured) then
  begin
    Output := SysErrorMessage(ResultCode);
    Result := -1;
    exit;
  end;
  for I := 0 to GetArrayLength(Captured.StdOut) - 1 do
    Output := Output + Captured.StdOut[I] + #13#10;
  for I := 0 to GetArrayLength(Captured.StdErr) - 1 do
    Output := Output + Captured.StdErr[I] + #13#10;
  Log('launcher ' + Args + ' → ' + IntToStr(ResultCode) + #13#10 + Output);
  Result := ResultCode;
end;

{ --- SemVer 비교(더 낮은 버전으로 덮어쓰기 막기). 1.0.0-beta.3 < 1.0.0-beta.3.1 < 1.0.0-beta.4 < 1.0.0 --- }

function NextPart(var S: String; const Separator: String): String;
var
  At: Integer;
begin
  At := Pos(Separator, S);
  if At = 0 then
  begin
    Result := S;
    S := '';
  end
  else
  begin
    Result := Copy(S, 1, At - 1);
    S := Copy(S, At + 1, Length(S));
  end;
end;

function IsNumber(const S: String): Boolean;
var
  I: Integer;
begin
  Result := S <> '';
  for I := 1 to Length(S) do
    if (S[I] < '0') or (S[I] > '9') then
      Result := False;
end;

{ 점으로 나뉜 식별자 하나: 둘 다 숫자면 수로, 숫자는 글자보다 앞, 둘 다 글자면 글자 순서. }
function CompareIdentifier(const A, B: String): Integer;
begin
  if IsNumber(A) and IsNumber(B) then
    Result := StrToInt(A) - StrToInt(B)
  else if IsNumber(A) then
    Result := -1
  else if IsNumber(B) then
    Result := 1
  else
    Result := CompareStr(A, B);
end;

{ 점으로 나뉜 목록을 앞에서부터 견준다. 앞이 모두 같으면 짧은 쪽이 앞이다. }
function CompareDotted(A, B: String): Integer;
begin
  Result := 0;
  while (Result = 0) and ((A <> '') or (B <> '')) do
  begin
    if A = '' then
      Result := -1
    else if B = '' then
      Result := 1
    else
      Result := CompareIdentifier(NextPart(A, '.'), NextPart(B, '.'));
  end;
end;

function CompareSemVer(A, B: String): Integer;
var
  CoreA, CoreB: String;
begin
  CoreA := NextPart(A, '-');
  CoreB := NextPart(B, '-');
  Result := CompareDotted(CoreA, CoreB);
  if Result <> 0 then
    exit;
  { 하이픈 뒤가 없는 정식 버전이 같은 숫자의 시험 버전보다 높다. }
  if (A = '') and (B = '') then
    Result := 0
  else if A = '' then
    Result := 1
  else if B = '' then
    Result := -1
  else
    Result := CompareDotted(A, B);
end;

function InstalledVersion(): String;
begin
  if not RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{#AppGuid}}_is1', 'DisplayVersion', Result) then
    Result := '';
end;

function InitializeSetup(): Boolean;
var
  Installed: String;
begin
  Result := True;
  Installed := InstalledVersion();
  if (Installed <> '') and (CompareSemVer('{#AppVersion}', Installed) < 0) then
  begin
    SuppressibleMsgBox('이미 더 새 버전(' + Installed + ')이 설치되어 있어요. 더 낮은 버전({#AppVersion})으로 덮어쓰면 새 버전이 만든 데이터를 ' +
                       '읽지 못할 수 있어서 설치하지 않을게요.' + #13#10#13#10 +
                       '낮은 버전이 꼭 필요하면 "설정 → 앱"에서 먼저 제거한 뒤 설치해 주세요.', mbError, MB_OK, IDOK);
    Result := False;
  end;
end;

{ 앱이 쓰는 데이터 폴더가 설치 폴더 안에 있는지. common.paths.data_dir과 같은 규칙이다: 환경 변수 WHATEVER_LOG_DATA_DIR이 있으면 그 폴더
  (상대 경로는 설치 폴더 기준), 없으면 설치 폴더 밖의 %LOCALAPPDATA%\whatever.log. 설치 폴더 안이면 업데이트·제거가 설치 파일과 함께 지울 수 있다. }
function DataDirInsideApp(var DataDir: String): Boolean;
var
  App: String;
begin
  DataDir := GetEnv('WHATEVER_LOG_DATA_DIR');
  Result := False;
  if DataDir = '' then
    exit;
  App := AddBackslash(ExpandConstant('{app}'));
  if (Length(DataDir) < 2) or ((DataDir[2] <> ':') and (Copy(DataDir, 1, 2) <> '\')) then
    DataDir := App + DataDir;
  DataDir := ExpandFileName(DataDir);
  Result := Pos(Lowercase(App), Lowercase(AddBackslash(DataDir))) = 1;
end;

{ 업데이트: 덮어쓰기 전에 떠 있는 것(기록기·에이전트·창)을 끈다. 끄지 못하면 파일을 지우기 전에 멈춘다 — 잡힌 파일은 지워지지 않아
  이전 모듈이 섞인 채로 끝날 수 있다. 처음 설치면 끌 것이 없다(zip 설치본은 다른 폴더이고, 그 자동 시작은 설치 뒤 `install`이 넘겨받는다). }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  DataDir, Output: String;
begin
  Result := '';
  if DataDirInsideApp(DataDir) then
  begin
    Result := '데이터 폴더(WHATEVER_LOG_DATA_DIR: ' + DataDir + ')가 설치 폴더 안에 있어요. 업데이트·제거 때 함께 지워질 수 있어서 설치하지 않을게요. ' +
              '데이터를 설치 폴더 밖으로 옮기고 환경 변수를 고친 뒤 다시 실행해 주세요.';
    exit;
  end;
  if FileExists(ExpandConstant('{app}\{#CliExe}')) and (RunLauncher('stop --with-window', Output) <> 0) then
    Result := '실행 중인 whatever.log를 끄지 못해 업데이트하지 않았어요. 창을 닫거나 작업 관리자에서 끝낸 뒤 다시 실행해 주세요.' + #13#10#13#10 + Output;
end;

{ 파일을 다 놓은 뒤: 자동 시작·주소·바로가기를 등록하고 기록기·에이전트를 띄운다. zip으로 설치한 이전 설치본이 있으면 launcher가 넘겨받는다. }
procedure CurStepChanged(CurStep: TSetupStep);
var
  Output: String;
begin
  if CurStep <> ssPostInstall then
    exit;
  if RunLauncher('install', Output) <> 0 then
    SuppressibleMsgBox('설치는 끝났지만 등록·시작 중 문제가 있었어요. 시작 메뉴의 whatever.log를 열어 보고, 계속되면 이 내용을 알려 주세요.' + #13#10#13#10 + Output, mbError, MB_OK, IDOK);
end;

{ 명령줄에 이 스위치가 있는지(대소문자 무시). }
function HasSwitch(const Name: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), Name) = 0 then
      Result := True;
end;

{ 제거를 시작할 때 데이터를 지울지 묻는다. 기본(아니요)은 남긴다 — 다시 설치하면 이어진다.
  조용한 제거(/SILENT·/VERYSILENT)는 묻지 않고 남기고, /REMOVEDATA를 함께 주면 지운다(release 워크플로의 제거 시험이 쓴다). }
function InitializeUninstall(): Boolean;
var
  Answer: Integer;
begin
  Result := True;
  RemoveData := False;
  if UninstallSilent then
  begin
    RemoveData := HasSwitch('/REMOVEDATA');
    exit;
  end;
  Answer := MsgBox('기록 데이터도 지울까요?' + #13#10#13#10 +
                   '예: 이 PC의 기록·목표·보고서(%LOCALAPPDATA%\whatever.log)와 로그인 정보를 지워요. 되돌릴 수 없어요.' + #13#10 +
                   '아니요: 남겨 둬요. 다시 설치하면 그대로 이어져요.' + #13#10#13#10 +
                   '서버의 계정·동기화한 목표·메일 구독은 어느 쪽이든 지우지 않아요. 지우려면 [취소]를 누르고 앱의 계정 메뉴에서 계정을 먼저 삭제하세요.',
                   mbConfirmation, MB_YESNOCANCEL or MB_DEFBUTTON2);
  if Answer = IDCANCEL then
    Result := False
  else
    RemoveData := Answer = IDYES;
end;

{ 파일을 지우기 전에: launcher가 끄고 설치 폴더 밖의 등록(과 고르면 데이터)을 지운다(docs/install-and-run.md의 "설치 폴더 밖에 남기는 것"). }
procedure UnregisterWithLauncher();
var
  Args, Output: String;
begin
  if not FileExists(ExpandConstant('{app}\{#CliExe}')) then
    exit;
  Args := 'uninstall';
  if RemoveData then
    Args := Args + ' --remove-data';
  if RunLauncher(Args, Output) <> 0 then
    SuppressibleMsgBox('제거 중 일부를 정리하지 못했어요. 아래 내용을 확인해 주세요.' + #13#10#13#10 + Output, mbError, MB_OK, IDOK);
end;

{ 설치한 파일을 지운 뒤: 실행 중에 생긴 파일(__pycache__ 등)까지 설치 폴더를 통째로 지운다. 단, 데이터 폴더가 설치 폴더 안에 있으면(환경 변수로
  옮긴 경우) 어느 쪽을 골랐든 설치 폴더를 남긴다 — launcher도 표준 위치가 아닌 데이터 폴더는 지우지 않는다(지울지는 사용자가 정한다). }
procedure RemoveAppFolder();
var
  DataDir: String;
begin
  if DataDirInsideApp(DataDir) then
  begin
    SuppressibleMsgBox('데이터 폴더(' + DataDir + ')가 설치 폴더 안에 있어서 설치 폴더(' + ExpandConstant('{app}') + ')를 남겼어요. ' +
                       '필요 없으면 직접 지워 주세요.', mbInformation, MB_OK, IDOK);
    exit;
  end;
  DelTree(ExpandConstant('{app}'), True, True, True);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    UnregisterWithLauncher()
  else if CurUninstallStep = usPostUninstall then
    RemoveAppFolder();
end;
