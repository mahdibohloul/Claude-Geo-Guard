$ErrorActionPreference = 'Stop'
python -m PyInstaller --clean --noconfirm --onefile --name claude-geo-guard --paths src packaging/windows/bootstrap.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
$env:PYTHONPATH = 'src'
$version = python -c 'from claude_geo_guard import __version__; print(__version__)'
if ($LASTEXITCODE) { exit $LASTEXITCODE }
$countries = python -c "from claude_geo_guard.policy import COUNTRIES; print(' '.join(sorted(COUNTRIES)))"
if ($LASTEXITCODE) { exit $LASTEXITCODE }
$iscc = Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'
& $iscc "/DAppVersion=$version" "/DCountryCodes= $countries " packaging/windows/installer.iss
exit $LASTEXITCODE
