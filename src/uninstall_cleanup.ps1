param(
    [Parameter(Position = 0)][string]$AppExe = ''
)
$ErrorActionPreference = 'SilentlyContinue'
$TASK_NAME = 'HP Charge Limit'

function Stop-AppProcesses {
    param([string]$ExePath)
    if (-not $ExePath) { return }
    $target = $ExePath.Trim().Trim('"')
    try { $target = [System.IO.Path]::GetFullPath($target) } catch {}
    Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -eq 'HP Charge Limit' } | ForEach-Object {
        $kill = $false
        try {
            $p = $_.Path
            if ($p) {
                $p = [System.IO.Path]::GetFullPath($p)
                if ([string]::Equals($p, $target, [System.StringComparison]::OrdinalIgnoreCase)) { $kill = $true }
            }
        } catch { $kill = $true }
        if ($kill) {
            try { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue } catch {}
        }
    }
}

function Remove-AutostartTask {
    try { schtasks /Delete /TN $TASK_NAME /F 2>$null | Out-Null } catch {}
    try {
        $t = Get-ScheduledTask -TaskName $TASK_NAME -ErrorAction SilentlyContinue
        if ($t) { Unregister-ScheduledTask -TaskName $TASK_NAME -Confirm:$false -ErrorAction SilentlyContinue }
    } catch {}
}

function Invoke-BiosCall {
    param([uint32]$Command, [byte[]]$Data, [string]$Method)
    $inst = Get-CimInstance -Namespace root/WMI -ClassName hpqBIntM -ErrorAction Stop | Select-Object -First 1
    if (-not $inst) { throw 'hpqBIntM instance not found' }
    $props = @{
        Sign        = [byte[]](0x53, 0x45, 0x43, 0x55)
        Command     = $Command
        CommandType = [uint32]0x2B
        Size        = [uint32]$Data.Length
    }
    if ($Data.Length -gt 0) { $props.hpqBData = $Data }
    $in = New-CimInstance -Namespace root/WMI -ClassName hpqBDataIn -ClientOnly -Property $props
    $r = Invoke-CimMethod -InputObject $inst -MethodName $Method -Arguments @{ InData = $in } -ErrorAction Stop
    if (-not $r -or -not $r.OutData) { throw 'empty BIOS reply' }
    return $r
}

function Reset-ChargeMode {
    # Auto (00 00 00 00) releases any Inhibit hold and returns to normal charging.
    try {
        $r = Invoke-BiosCall -Command 2 -Data ([byte[]](0, 0, 0, 0)) -Method 'hpqBIOSInt0'
        return [int]$r.OutData.rwReturnCode
    } catch {
        return -1
    }
}

function Read-ChargeMode {
    try {
        $r = Invoke-BiosCall -Command 1 -Data ([byte[]](0, 0, 0, 0)) -Method 'hpqBIOSInt4'
        if ($r.OutData.Data -and $r.OutData.Data.Length -ge 1) { return [int]$r.OutData.Data[0] }
        return -1
    } catch {
        return -2
    }
}

Stop-AppProcesses -ExePath $AppExe
Remove-AutostartTask
$rc = Reset-ChargeMode
$mode = Read-ChargeMode
Write-Output ("CLEANUP reset_rc=" + $rc + " mode=" + $mode)
exit 0
