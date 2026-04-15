$ErrorActionPreference = "Stop"

$TaskName = "AutoWifi Portal Login"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Config = Join-Path $Root "config.json"

$Exe = Join-Path $Root "dist\\AutoWifi.exe"
$PythonW = Join-Path $Root ".venv\\Scripts\\pythonw.exe"
$PyScript = Join-Path $Root "app_main.py"

$UseExe = Test-Path $Exe
if ($UseExe) {
  $Tr = "`"$Exe`" --run"
} else {
  if (!(Test-Path $PyScript)) { throw "Missing: $PyScript" }

  if (!(Test-Path $PythonW)) {
    $PythonW = "pythonw.exe"
  }
  $Args = @("`"$PyScript`"", "--run", "--config", "`"$Config`"")
  $Tr = "`"$PythonW`" " + ($Args -join " ")
}

Write-Host "Creating scheduled task: $TaskName"
Write-Host "Command: $Tr"

schtasks /Create `
  /TN "$TaskName" `
  /TR "$Tr" `
  /SC ONLOGON `
  /DELAY 0000:10 `
  /RL LIMITED `
  /F | Out-Host

Write-Host "Done. The task runs after you log in."
if ($UseExe) {
  Write-Host "Tip: Launch GUI: dist\\AutoWifi.exe"
} else {
  Write-Host "Tip: Launch GUI: python app_main.py --gui"
}
