# Run once, in PowerShell opened as Administrator, from the folder holding jarvis.py
$ErrorActionPreference = "Stop"

python -m pip install edge-tts pyttsx3 psutil

$pythonw = Join-Path (Split-Path (python -c "import sys; print(sys.executable)")) "pythonw.exe"
$script  = Join-Path $PSScriptRoot "greeting.py"
$user    = "$env:USERDOMAIN\$env:USERNAME"

$action = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$script`"" -WorkingDirectory $PSScriptRoot

# Trigger 1: sign-in. Trigger 2: unlocking the screen (state 8).
$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
$class = Get-CimClass -Namespace Root/Microsoft/Windows/TaskScheduler -ClassName MSFT_TaskSessionStateChangeTrigger
$unlock = New-CimInstance -CimClass $class -ClientOnly -Property @{ StateChange = 8; UserId = $user }

$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive
$settings  = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName "Jarvis" -Action $action -Trigger $logon, $unlock `
    -Principal $principal -Settings $settings -Force

$voiceAction = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$script`" --listen" -WorkingDirectory $PSScriptRoot
Register-ScheduledTask -TaskName "Jarvis Voice" -Action $voiceAction -Trigger $logon `
    -Principal $principal -Settings $settings -Force

Write-Host "Done. Jarvis listens for the allowlisted voice commands while you are signed in."
Write-Host "Test the briefing with:  python `"$script`""