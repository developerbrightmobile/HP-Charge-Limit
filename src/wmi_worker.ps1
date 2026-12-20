$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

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

function Get-BatteryDetails {
    $d = [ordered]@{
        name = $null; vendor = $null; serial = $null; chemistry = $null
        design = $null; full = $null; remain = $null; voltage = $null
        charge_rate = $null; discharge_rate = $null
        charging = $false; discharging = $false; online = $false
        cycles = $null
    }
    try {
        $s = Get-WmiObject -Namespace root/WMI -Class BatteryStaticData -ErrorAction Stop | Select-Object -First 1
        if ($s) {
            if ($s.DesignedCapacity -gt 0) { $d.design = [int]$s.DesignedCapacity }
            if ($s.DeviceName) { $d.name = [string]$s.DeviceName }
            if ($s.ManufactureName) { $d.vendor = [string]$s.ManufactureName }
            if ($s.SerialNumber) { $d.serial = [string]$s.SerialNumber }
            $b = [System.BitConverter]::GetBytes([uint32]$s.Chemistry)
            $txt = ([System.Text.Encoding]::ASCII.GetString($b)).Trim([char]0)
            if ($txt -eq 'LION') { $d.chemistry = 'Li-ion' }
            elseif ($txt -match '^[A-Za-z0-9]+$') { $d.chemistry = $txt }
        }
    } catch {}
    try {
        $f = Get-WmiObject -Namespace root/WMI -Class BatteryFullChargedCapacity -ErrorAction Stop | Select-Object -First 1
        if ($f -and $f.FullChargedCapacity -gt 0) { $d.full = [int]$f.FullChargedCapacity }
    } catch {}
    try {
        $st = Get-WmiObject -Namespace root/WMI -Class BatteryStatus -ErrorAction Stop | Select-Object -First 1
        if ($st) {
            if ($st.RemainingCapacity -ge 0) { $d.remain = [int]$st.RemainingCapacity }
            if ($st.Voltage -gt 0) { $d.voltage = [int]$st.Voltage }
            $d.charging = [bool]$st.Charging
            $d.discharging = [bool]$st.Discharging
            $d.online = [bool]$st.PowerOnline
            if ($st.ChargeRate -ge 0) { $d.charge_rate = [int]$st.ChargeRate }
            if ($st.DischargeRate -ge 0) { $d.discharge_rate = [int]$st.DischargeRate }
        }
    } catch {}
    try {
        $cc = Get-WmiObject -Namespace root/WMI -Class BatteryCycleCount -ErrorAction Stop | Select-Object -First 1
        if ($cc -and $cc.CycleCount -ge 0) { $d.cycles = [int]$cc.CycleCount }
    } catch {}
    return $d
}

Write-Output 'READY'
while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    $cmd = $line.Trim()
    if ($cmd -eq '') { continue }
    try {
        switch ($cmd) {
            'GET' {
                $r = Invoke-BiosCall -Command 1 -Data ([byte[]](0, 0, 0, 0)) -Method 'hpqBIOSInt4'
                $o = $r.OutData
                $mode = -1
                if ($o.Data -and $o.Data.Length -ge 1) { $mode = [int]$o.Data[0] }
                Write-Output ("OK GET " + [int]$o.rwReturnCode + " " + $mode)
            }
            'AUTO' {
                $r = Invoke-BiosCall -Command 2 -Data ([byte[]](0, 0, 0, 0)) -Method 'hpqBIOSInt0'
                Write-Output ("OK SET " + [int]$r.OutData.rwReturnCode)
            }
            'INHIBIT' {
                $r = Invoke-BiosCall -Command 2 -Data ([byte[]](0x00, 0x05, 0x00, 0x00)) -Method 'hpqBIOSInt0'
                Write-Output ("OK SET " + [int]$r.OutData.rwReturnCode)
            }
            'HOLD' {
                $r = Invoke-BiosCall -Command 2 -Data ([byte[]](0x00, 0x03, 0x00, 0x00)) -Method 'hpqBIOSInt0'
                Write-Output ("OK SET " + [int]$r.OutData.rwReturnCode)
            }
            'DETAILS' {
                $d = Get-BatteryDetails
                Write-Output ("OK DETAILS " + ($d | ConvertTo-Json -Compress))
            }
            default { Write-Output 'ERR unknown command' }
        }
    } catch {
        $msg = $_.Exception.Message -replace "[\r\n]+", " "
        Write-Output ("ERR " + $msg)
    }
}
