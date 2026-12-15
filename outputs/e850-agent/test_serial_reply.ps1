$ErrorActionPreference = 'Stop'
$errorsFound = $null
$installer = Join-Path $PSScriptRoot 'Install-E850Agent.ps1'
$ast = [Management.Automation.Language.Parser]::ParseFile($installer, [ref]$null, [ref]$errorsFound)
if ($errorsFound) { throw 'Installer syntax error' }
foreach ($functionName in @('Receive-SerialText', 'Read-Reply', 'Send-Command')) {
    $definition = $ast.Find({ param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $functionName }, $true)
    . ([scriptblock]::Create($definition.Extent.Text))
}

function New-FakeSerial([string[]]$Chunks) {
    $fake = [pscustomobject]@{ Chunks = [Collections.Generic.Queue[string]]::new(); Written = '' }
    foreach ($chunk in $Chunks) { $fake.Chunks.Enqueue($chunk) }
    $fake | Add-Member ScriptMethod ReadExisting {
        if ($this.Chunks.Count) { return $this.Chunks.Dequeue() }
        return ''
    }
    $fake | Add-Member ScriptMethod Read { return 0 }
    $fake | Add-Member ScriptMethod Write { param($text) $this.Written += $text }
    return $fake
}

$Port = 'TEST'
$cases = @(
    @{ Chunks = @("root@e850:~# echo test`r`n", 'E850_ab', "c aarch64-0`r", "`n"); Expected = 'aarch64-0' },
    @{ Chunks = @("noise`rE850_abc READY`r"); Expected = 'READY' },
    @{ Chunks = @("E850_abc ACK 65536`nE850_abc DONE`n"); Expected = 'ACK 65536'; Next = 'DONE' },
    @{ Chunks = @(([char]27 + "[32mE850_abc READY" + [char]27 + "[0m`n")); Expected = 'READY' }
)
foreach ($case in $cases) {
    $script:PendingSerialText = ''
    $script:SerialTranscript = ''
    $serial = New-FakeSerial $case.Chunks
    $reply = Read-Reply 'E850_abc' 2
    if ($reply -ne $case.Expected) { throw "Incorrect reply: $reply" }
    if ($case.Next -and (Read-Reply 'E850_abc' 2) -ne $case.Next) { throw 'Buffered reply was lost' }
}
$serial = New-FakeSerial @()
Send-Command 'echo test'
if ($serial.Written -ne "echo test`n") { throw 'Expected LF command terminator' }

$Folder = Join-Path $PSScriptRoot 'test-artifacts'
[void][IO.Directory]::CreateDirectory($Folder)
$script:SerialTranscript = 'Foreground program is still printing logs'
try {
    Read-Reply 'E850_abc' 0
    throw 'Expected timeout'
} catch {
    if ($_.Exception.Message -notlike '*Foreground program*') { throw }
}
Write-Host 'PASS: fragmented replies, CR-only, buffered ACK/DONE, ANSI, LF command, timeout diagnostics.'
