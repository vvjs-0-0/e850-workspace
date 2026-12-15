$ErrorActionPreference = 'Stop'
$errors = $null
$scriptPath = Join-Path $PSScriptRoot 'Start-E850Analysis.ps1'
$tree = [Management.Automation.Language.Parser]::ParseFile($scriptPath, [ref]$null, [ref]$errors)
if ($errors) { throw $errors[0] }
foreach ($function in $tree.FindAll({ param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] }, $true)) {
    if ($function.Name -in 'Find-LocalModelPort', 'Start-LocalModel') {
        . ([scriptblock]::Create($function.Extent.Text))
    }
}

function Start-Process {
    param($FilePath, $ArgumentList, [switch]$PassThru, $WindowStyle, $RedirectStandardOutput, $RedirectStandardError)
    $script:startedPort = [int]$ArgumentList[[array]::IndexOf($ArgumentList, '--port') + 1]
    return [pscustomobject]@{HasExited = $false}
}

function Invoke-RestMethod {
    param($Uri, $TimeoutSec)
    $script:checkedUri = $Uri
    return @{status = 'ok'}
}

$occupied = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
$occupied.ExclusiveAddressUse = $true
$fallback = $null
$Threads = 8
try {
    $occupied.Start()
    $preferred = $occupied.LocalEndpoint.Port
    $result = Start-LocalModel 'not-launched.exe' $scriptPath 'e850-analysis' $preferred $PSScriptRoot
    if ($result.Port -eq $preferred -or $result.Port -ne $startedPort) { throw 'The launcher did not use a free alternate port.' }
    if ($checkedUri -ne "http://127.0.0.1:$($result.Port)/health") { throw 'Health check used the old port.' }
    $fallback = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $result.Port)
    $fallback.ExclusiveAddressUse = $true
    $fallback.Start()
    $second = Find-LocalModelPort $preferred
    if ($second -in $preferred, $result.Port) { throw 'The second selection conflicted with a live listener.' }
    if ($occupied.LocalEndpoint.Port -ne $preferred) { throw 'The existing listener was changed.' }
} finally {
    if ($fallback) { $fallback.Stop() }
    $occupied.Stop()
}

if ((Find-LocalModelPort $preferred) -ne $preferred) { throw 'The launcher did not keep the free preferred port.' }
Write-Host 'Port test passed: free preference, two occupied listeners, alternate startup, matching health URL.'
