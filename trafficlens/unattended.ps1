# Turns unattended running on or off. Use it through unattended.bat.
#   on      start TrafficLens with Windows, and keep the laptop awake with the lid closed
#   off     undo both, with the exact settings from before
#   status  show what is set, and change nothing
param(
    [string]$Action = 'status',
    [string]$User = [Security.Principal.WindowsIdentity]::GetCurrent().Name,
    [string]$Saved,   # where the old power settings are kept
    [string]$Scheme   # the Windows power plan to change. Empty means the one in use
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$TaskName = 'TrafficLens'
if (-not $Saved) { $Saved = Join-Path $Root 'data\power_before.json' }

# Name, group and setting, as powercfg knows them. 0 means never, or do nothing.
$PowerSettings = @(
    @('Sleep after', 'SUB_SLEEP', 'STANDBYIDLE'),
    @('Hibernate after', 'SUB_SLEEP', 'HIBERNATEIDLE'),
    @('When the lid is closed', 'SUB_BUTTONS', 'LIDACTION')
)

function Get-PlanId {
    if ($Scheme) { return $Scheme }
    if ("$(powercfg /getactivescheme)" -match '[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}') { return $Matches[0] }
    throw 'The Windows power plan could not be read.'
}

function Get-PowerValues([string]$Plan) {
    foreach ($Setting in $PowerSettings) {
        # The words differ by Windows language, but the last two numbers are always plugged in and battery.
        $Numbers = [regex]::Matches("$(powercfg /qh $Plan $Setting[1] $Setting[2])", '0x[0-9a-fA-F]{8}')
        if ($Numbers.Count -lt 2) { continue }  # this laptop does not have the setting
        [pscustomobject]@{
            Name = $Setting[0]; Group = $Setting[1]; Setting = $Setting[2]
            PluggedIn = [Convert]::ToUInt32($Numbers[$Numbers.Count - 2].Value, 16)
            Battery = [Convert]::ToUInt32($Numbers[$Numbers.Count - 1].Value, 16)
        }
    }
}

function Set-PowerValue([string]$Plan, $Value, [uint32]$PluggedIn, [uint32]$Battery) {
    powercfg /setacvalueindex $Plan $Value.Group $Value.Setting $PluggedIn
    if ($LASTEXITCODE -ne 0) { throw "Windows refused the setting '$($Value.Name)'." }
    powercfg /setdcvalueindex $Plan $Value.Group $Value.Setting $Battery
    if ($LASTEXITCODE -ne 0) { throw "Windows refused the setting '$($Value.Name)'." }
}

function Use-Plan([string]$Plan) {
    if (-not $Scheme) { powercfg /setactive $Plan }  # makes the new values count at once
}

function Set-StayAwake {
    $Plan = Get-PlanId
    $Values = @(Get-PowerValues $Plan)
    if (-not (Test-Path $Saved)) {  # a second "on" must not overwrite the real old settings
        New-Item -ItemType Directory -Force (Split-Path -Parent $Saved) | Out-Null
        [pscustomobject]@{ Plan = $Plan; Values = $Values } | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8 $Saved
    }
    foreach ($Value in $Values) { Set-PowerValue $Plan $Value 0 0 }
    Use-Plan $Plan
}

function Restore-Power {
    if (-not (Test-Path $Saved)) { return $false }
    $Before = Get-Content -Raw -Encoding utf8 $Saved | ConvertFrom-Json
    foreach ($Value in $Before.Values) { Set-PowerValue $Before.Plan $Value $Value.PluggedIn $Value.Battery }
    if ((Get-PlanId) -eq $Before.Plan) { Use-Plan $Before.Plan }
    Remove-Item $Saved
    return $true
}

function New-TrafficLensTask {
    $Python = Join-Path $Root '.venv\Scripts\python.exe'
    $Run = New-ScheduledTaskAction -Execute $Python -Argument '-m trafficlens.watchdog' -WorkingDirectory $Root
    $AtStart = New-ScheduledTaskTrigger -AtStartup
    $AtStart.Delay = 'PT1M'  # the graphics driver and Wi-Fi need a moment
    # Every 5 minutes, in case the watchdog itself was closed. A second copy is never started.
    $Again = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 5)
    # Without these, Windows does not start tasks on battery, and stops them after 3 days.
    $Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -StartWhenAvailable -Priority 4
    # S4U: runs before anyone signs in, without storing a password.
    $Account = New-ScheduledTaskPrincipal -UserId $User -LogonType S4U -RunLevel Limited
    New-ScheduledTask -Action $Run -Trigger $AtStart, $Again -Settings $Settings -Principal $Account `
        -Description 'Counts traffic with TrafficLens. Turn off with unattended.bat off'
}

function Show-Status {
    $Task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($Task) { Write-Host "Start with Windows:      on ($($Task.State))" } else { Write-Host 'Start with Windows:      off' }
    foreach ($Value in Get-PowerValues (Get-PlanId)) {
        $Words = foreach ($Number in $Value.PluggedIn, $Value.Battery) {
            if ($Value.Setting -eq 'LIDACTION') { @('do nothing', 'sleep', 'hibernate', 'shut down')[$Number] }
            elseif ($Number -eq 0 -or $Number -ge 2147483647) { 'never' }
            else { "$([math]::Round($Number / 60)) min" }
        }
        Write-Host ('{0,-24} {1} plugged in, {2} on battery' -f "$($Value.Name):", $Words[0], $Words[1])
    }
    if (Test-Path $Saved) { Write-Host 'The old power settings are saved, and "off" brings them back.' }
    try {
        Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 'http://127.0.0.1:8000/api/me' | Out-Null
        Write-Host 'Dashboard:               running at http://127.0.0.1:8000'
    } catch { Write-Host 'Dashboard:               not running' }
}

function Test-Admin {
    ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole('Administrators')
}

if ($Action -eq 'load') { return }  # only the functions, for the tests
if ($Action -notin 'on', 'off', 'status') {
    Write-Host 'Use one of these:  .\unattended.bat on   .\unattended.bat off   .\unattended.bat status'
    exit 2
}
if ($Action -eq 'status') { Show-Status; exit 0 }

if ($Action -eq 'on') {
    foreach ($Needed in @('.venv\Scripts\python.exe', 'Run .\setup.bat first.'),
                        @('.env', 'Set up the camera first: run .\start.bat, then notepad .env'),
                        @('scenes\live.json', 'Draw the counting line first: .\start.bat --setup')) {
        if (-not (Test-Path (Join-Path $Root $Needed[0]))) { Write-Host "[ERROR] $($Needed[1])"; exit 1 }
    }
}
if (-not (Test-Admin)) {
    Write-Host 'Windows now asks for permission. Press Yes.'
    $Words = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Action $Action -User `"$User`""
    try { $Done = Start-Process powershell.exe -Verb RunAs -ArgumentList $Words -Wait -PassThru }
    catch { Write-Host '[ERROR] Permission was not given, so nothing was changed.'; exit 1 }
    Show-Status
    exit $Done.ExitCode
}
try {
    if ($Action -eq 'on') {
        Register-ScheduledTask -TaskName $TaskName -InputObject (New-TrafficLensTask) -Force | Out-Null
        Set-StayAwake
        Start-ScheduledTask -TaskName $TaskName
        Write-Host 'Done. TrafficLens now starts with Windows and keeps running without a window.'
    } else {
        if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
            Stop-ScheduledTask -TaskName $TaskName
            Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        }
        if (Restore-Power) { Write-Host 'The old sleep and lid settings are back.' }
        Write-Host 'Done. TrafficLens no longer starts with Windows. Open it with .\start.bat'
    }
} catch {
    Write-Host "[ERROR] $($_.Exception.Message)"
    Start-Sleep -Seconds 8  # time to read it, because this window closes
    exit 1
}
Start-Sleep -Seconds 2
exit 0
