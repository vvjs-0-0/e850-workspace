param(
 [string]$Parts=(Join-Path $PSScriptRoot '..\..\migration\assets'),
 [string]$Unpacked,
 [switch]$Download
)
$ErrorActionPreference='Stop'
$root=(Resolve-Path "$PSScriptRoot\..").Path
$Parts=[IO.Path]::GetFullPath($Parts)
if($Download) {
 [void][IO.Directory]::CreateDirectory($Parts)
 & gh release download pc-20261215 --repo vvjs-0-0/e850-workspace --pattern 'e850-pc.7z.*' --dir $Parts --skip-existing
 if($LASTEXITCODE){throw 'Download failed. Verify GitHub CLI login for the private repository.'}
}
function Check-Hashes($manifest,$relativeTo) {
 foreach ($line in (Get-Content -LiteralPath $manifest)) {
    if ($line -notmatch '^([a-f0-9]{64})  (.+)$'){throw "Bad checksum line"}
    $expected=$Matches[1]
    $path=Join-Path $relativeTo $Matches[2]
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash -ne $expected){throw "Mismatch: $path"}
    Write-Host "OK $($Matches[2])"
 }
}
Check-Hashes "$root\PC-ASSETS.sha256" $Parts
if(!$Unpacked) {
 Write-Host "Extract e850-pc.7z.001 into a NEW empty folder, then rerun with -Unpacked pointing to that folder."
 return
}
$src=(Resolve-Path -LiteralPath $Unpacked).Path
if ($src -eq $root -or $src.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Unpack outside the repository.' }
Check-Hashes "$root\IMAGES.sha256" $src
foreach ($tree in @('work','outputs')) {
 & robocopy (Join-Path $src $tree) (Join-Path $root $tree) /E /XJ /XC /XN /XO /R:1 /W:1 /NFL /NDL /NP
 if($LASTEXITCODE -ge 8){throw 'Copy failed'}
}
Check-Hashes "$root\IMAGES.sha256" $root
Write-Host 'PC files restored. Existing files were left untouched.'
exit 0
