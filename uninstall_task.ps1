$ErrorActionPreference = "Stop"

$TaskName = "AutoWifi Portal Login"
Write-Host "Deleting scheduled task: $TaskName"

schtasks /Delete /TN "$TaskName" /F | Out-Host

Write-Host "Done."

