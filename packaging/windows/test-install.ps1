$ErrorActionPreference = 'Stop'
$testDir = Join-Path $env:RUNNER_TEMP 'Guard installer smoke test'
New-Item -Type Directory -Path $testDir | Out-Null
$fake = Join-Path $testDir 'claude.exe'
Copy-Item (Get-Process -Id $PID).Path $fake
$installDir = Join-Path $testDir 'Installed guard'
$setup = Start-Process dist/Claude-Geo-Guard-Setup-x64.exe -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$installDir`" /CLAUDE=`"$fake`" /COUNTRY=DE" -Wait -PassThru
if ($setup.ExitCode) { throw "Installer returned $($setup.ExitCode)" }
$exe = Join-Path $installDir 'claude-geo-guard.exe'
& $exe --version
if ($LASTEXITCODE) { throw 'Installed executable failed' }
$link = Join-Path ([Environment]::GetFolderPath('Programs')) 'Claude Geo Guard\Open Claude Code.lnk'
if (!(Test-Path $link)) { throw 'Missing Start menu shortcut' }
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
if ($shortcut.TargetPath -ne $exe -or $shortcut.Arguments -ne "launch --wait-on-error --country DE `"$fake`"") { throw 'Incorrect shortcut target or policy' }
$uninstall = Start-Process "$installDir\unins000.exe" -ArgumentList '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART' -Wait -PassThru
if ($uninstall.ExitCode -or (Test-Path $exe) -or (Test-Path $link)) { throw 'Uninstall failed' }
