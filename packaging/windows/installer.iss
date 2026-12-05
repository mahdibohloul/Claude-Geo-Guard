#define AppName "Claude Geo Guard"
[Setup]
AppId=ClaudeGeoGuard.Windows
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\Claude Geo Guard
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
OutputDir=..\..\dist
OutputBaseFilename=Claude-Geo-Guard-Setup-x64
WizardStyle=modern
UninstallDisplayIcon={app}\claude-geo-guard.exe

[Files]
Source: "..\..\dist\claude-geo-guard.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\Claude Geo Guard\Open Claude Code"; Filename: "{app}\claude-geo-guard.exe"; Parameters: "launch --wait-on-error --country {code:Country} ""{code:ClaudePath}"""; WorkingDir: "{%USERPROFILE}"

[Code]
var
  CountryPage: TInputQueryWizardPage;
  FilePage: TInputFileWizardPage;

procedure InitializeWizard;
var
  Candidate: String;
begin
  CountryPage := CreateInputQueryPage(wpSelectDir, 'Allowed country',
    'Which country should Claude Code connect from?',
    'Enter the two-letter code for the public IP address you want to allow.');
  CountryPage.Add('Country code (for example GB or DE):', False);
  CountryPage.Values[0] := ExpandConstant('{param:COUNTRY|' + GetPreviousData('Country', 'GB') + '}');
  FilePage := CreateInputFilePage(CountryPage.ID, 'Claude Code',
    'Select your Claude Code program.',
    'The Start menu shortcut will check your connection before it opens this program.');
  FilePage.Add('Claude Code executable:', 'Claude Code (claude.exe)|claude.exe', '.exe');
  Candidate := GetPreviousData('ClaudePath', ExpandConstant('{%USERPROFILE}\.local\bin\claude.exe'));
  if not FileExists(Candidate) then Candidate := FileSearch('claude.exe', GetEnv('PATH'));
  FilePage.Values[0] := ExpandConstant('{param:CLAUDE|' + Candidate + '}');
end;

function Country(Param: String): String;
begin
  Result := Uppercase(Trim(CountryPage.Values[0]));
end;

function ClaudePath(Param: String): String;
begin
  Result := FilePage.Values[0];
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: String;
begin
  Code := Country('');
  if (Length(Code) <> 2) or (Pos(' ' + Code + ' ', '{#CountryCodes}') = 0) then
    Result := 'Enter a valid two-letter country code.'
  else if (CompareText(ExtractFileName(ClaudePath('')), 'claude.exe') <> 0)
    or not FileExists(ClaudePath('')) then
    Result := 'Select the installed claude.exe file. Install Claude Code first if needed.';
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'Country', Country(''));
  SetPreviousData(PreviousDataKey, 'ClaudePath', ClaudePath(''));
end;
