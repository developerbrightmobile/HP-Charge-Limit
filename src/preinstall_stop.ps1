param([Parameter(Mandatory = $true)][string]$AppExe)

$target = [System.IO.Path]::GetFullPath($AppExe)

function Get-Target {
    Get-Process -Name 'HP Charge Limit' -ErrorAction SilentlyContinue | Where-Object {
        try { $_.Path -and ([System.IO.Path]::GetFullPath($_.Path) -ieq $target) } catch { $false }
    }
}

foreach ($p in @(Get-Target)) {
    try { Stop-Process -Id $p.Id -Force -ErrorAction Stop } catch { }
}
for ($i = 0; $i -lt 20; $i++) {
    if (@(Get-Target).Count -eq 0) { break }
    Start-Sleep -Milliseconds 250
}
Write-Output "PRESTOP ok"
