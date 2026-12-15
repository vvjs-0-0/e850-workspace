param(
    [Parameter(Mandatory=$true)][ValidatePattern('^COM[0-9]+$')][string]$Port,
    [ValidateRange(1,300)][int]$Seconds=15,
    [string]$Command,
    [string]$SaveTo
)
$ErrorActionPreference='Stop'
$serial=[System.IO.Ports.SerialPort]::new($Port,115200)
$serial.Encoding=[System.Text.Encoding]::UTF8
$buffer=[System.Text.StringBuilder]::new()
try {
    $serial.Open()
    if($Command) { $serial.Write($Command+"`r`n") }
    $timer=[System.Diagnostics.Stopwatch]::StartNew()
    while($timer.Elapsed.TotalSeconds -lt $Seconds) {
        $chunk=$serial.ReadExisting()
        if($chunk) { [void]$buffer.Append($chunk); Write-Host -NoNewline $chunk }
        Start-Sleep -Milliseconds 50
    }
    $chunk=$serial.ReadExisting()
    if($chunk) { [void]$buffer.Append($chunk); Write-Host -NoNewline $chunk }
} finally {
    $serial.Dispose()
    if($SaveTo) { [System.IO.File]::WriteAllText($SaveTo,$buffer.ToString(),[System.Text.UTF8Encoding]::new($false)) }
}
