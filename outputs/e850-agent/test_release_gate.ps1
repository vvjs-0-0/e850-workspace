$ErrorActionPreference = 'Stop'
$parseErrors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot 'Install-E850Agent.ps1'), [ref]$null, [ref]$parseErrors)
if ($parseErrors) { throw 'Installer syntax error' }
$node = $ast.Find({ param($entry)
    $entry -is [Management.Automation.Language.IfStatementAst] -and
    $entry.Extent.Text.StartsWith("if (`$Model -eq 'accurate')") -and
    $entry.Extent.Text.Contains('release-validation.json')
}, $true)
if (-not $node) { throw 'Release gate missing' }
$gate = [scriptblock]::Create($node.Extent.Text)
$Model = 'accurate'
$modelName = 'Qwen3-1.7B-Q4_K_M.gguf'
$CheckOnly = $false
$Folder = $PSScriptRoot
$names = @()
$manifest = Get-Content -Raw -LiteralPath (Join-Path $Folder 'manifest.json') | ConvertFrom-Json
. $gate
if ($names.Count -ne 6) { throw 'Accurate modules not selected' }

$testFolder = Join-Path $PSScriptRoot ('test-artifacts/release-gate-' + [Guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($testFolder)
$record = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'release-validation.json') | ConvertFrom-Json
foreach ($entry in $record.source_hashes.PSObject.Properties) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $entry.Name) -Destination (Join-Path $testFolder $entry.Name)
}
$Folder = $testFolder
$record.qualified = $false
$record | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $Folder 'release-validation.json') -Encoding UTF8
try { . $gate; throw 'Unqualified release was accepted' } catch {
    if ($_.Exception.Message -notlike '*did not pass*') { throw }
}
$record.qualified = $true
$record | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $Folder 'release-validation.json') -Encoding UTF8
Add-Content -LiteralPath (Join-Path $Folder 'agent.py') -Value '# changed after QA'
try { . $gate; throw 'Stale release was accepted' } catch {
    if ($_.Exception.Message -notlike '*changed after release validation*') { throw }
}
Write-Host 'PASS: qualified profile accepted; failed and stale profiles rejected before serial access.'
