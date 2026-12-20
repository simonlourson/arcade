# Prints what the Mega sends. Stops at the first READY (-Releases 0),
# after the given number of button releases, or at the timeout.
param([string]$Port = 'COM8', [int]$Releases = 0, [int]$TimeoutSec = 10)

$serial = New-Object System.IO.Ports.SerialPort $Port, 115200
$serial.DtrEnable = $true   # resets the board, so it announces READY
$serial.NewLine = "`r`n"
$serial.ReadTimeout = 500
$deadline = (Get-Date).AddSeconds($TimeoutSec)
$count = 0
$code = 1
try {
    $serial.Open()
    while ((Get-Date) -lt $deadline) {
        try { $line = $serial.ReadLine() } catch [TimeoutException] { continue }
        [Console]::WriteLine("$(Get-Date -Format 'HH:mm:ss.fff')  $line")
        if ($Releases -eq 0 -and $line -match 'READY') { $code = 0; break }
        if ($line -match '^RELEASED') { $count++ }
        if ($Releases -gt 0 -and $count -ge $Releases) { $code = 0; break }
    }
    if ($code -ne 0) { [Console]::WriteLine('TIMEOUT') }
} finally {
    if ($serial.IsOpen) { $serial.Close() }
}
exit $code
