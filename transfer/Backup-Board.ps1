param(
 [ValidatePattern('^COM[1-9][0-9]*$')][string]$Port='COM6',
 [ValidatePattern('^[0-9a-f]{20}$')][string]$Id=([Guid]::NewGuid().ToString('N').Substring(0,20)),
 [string]$Destination=(Join-Path $PSScriptRoot '..\..\migration\private')
)
$ErrorActionPreference='Stop'
function Write-ProgressLine([string]$text) {
 Write-Host $text
 Add-Content -LiteralPath $log -Value ("{0} {1}" -f (Get-Date -Format T),$text) -Encoding UTF8
}
function Read-Frame([int]$Seconds=180) {
 $clock=[Diagnostics.Stopwatch]::StartNew()
 while ($clock.Elapsed.TotalSeconds -lt $Seconds) {
    $chunk=$serial.ReadExisting()
    if ($chunk) { $script:buffer += $chunk } else { Start-Sleep -Milliseconds 3 }
    while (($end=$script:buffer.IndexOf("`n")) -ge 0) {
        $line=$script:buffer.Substring(0,$end).TrimEnd([char]13)
        $script:buffer=$script:buffer.Substring($end+1)
        if (!$line.StartsWith("$marker ")) {
            if ($line -match '^(Traceback|\w+Error:|(-?bash|sh|stty|python3):)' -and $line.Length -lt 250) {Write-ProgressLine $line}
            continue
        }
        if ($line.StartsWith("$marker ERROR ")) {throw $line}
        return $line.Substring($marker.Length+1)
    }
    if ($script:buffer.Length -gt 300000) { $script:buffer='' }
 }
 throw [TimeoutException]::new("No complete frame on $Port")
}
function Get-Digest([byte[]]$data) {
 return [BitConverter]::ToString($hash.ComputeHash($data)).Replace('-','').ToLowerInvariant()
}
function Receive-File($name,[long]$size,$digest) {
 $path=Join-Path $folder $name
 if ((Test-Path -LiteralPath $path) -and ((Get-FileHash -LiteralPath $path).Hash -eq $digest)) {
    $serial.Write("$marker OK`n")
    return
 }
 if(Test-Path -LiteralPath $path){throw "Mismatch with previous file: $name"}
 $file=[IO.File]::Open("$path.part",'OpenOrCreate','ReadWrite','None')
 try {
    $file.Position=$file.Length
    if ($file.Position -gt $size){throw 'Invalid resume size'}
    $watch=[Diagnostics.Stopwatch]::StartNew()
    while ($file.Position -lt $size) {
        $pos=$file.Position
        $ok=$false
        for ($try=0;$try -lt 8;$try++) {
            $serial.Write("$marker GET $pos`n")
            try { $reply=Read-Frame 6 } catch [TimeoutException] { $script:buffer=''; continue }
            if (!$reply.StartsWith("DATA $pos ")) {continue}
            $parts=$reply.Split(' ')
            if ($parts.Count -ne 4){continue}
            try { $data=[Convert]::FromBase64String($parts[3]) } catch {continue}
            if ($data.Length -ne [math]::Min([long]98304,($size-$pos)) -or (Get-Digest $data) -ne $parts[2]) {continue}
            $file.Write($data,0,$data.Length)
            $ok=$true
            break
        }
        if (!$ok){throw "Retry limit at $pos"}
        if ($watch.Elapsed.TotalSeconds -ge 5) {
            Write-ProgressLine ("Receiving {0}: {1:N1} / {2:N1} MiB" -f $name,($file.Position/1MB),($size/1MB))
            $watch.Restart()
        }
    }
    $file.Flush()
    $file.Position=0
    $actual=[BitConverter]::ToString($hash.ComputeHash($file)).Replace('-','')
 } finally { $file.Dispose() }
 if ($actual -ne $digest) {throw "SHA-256 mismatch: $name"}
 [IO.File]::Move("$path.part",$path)
 Write-ProgressLine "Verified $name $digest"
 $serial.Write("$marker OK`n")
}
$folder=[IO.Path]::GetFullPath((Join-Path $Destination "board-$Id"))
[void][IO.Directory]::CreateDirectory($folder)
if(Test-Path (Join-Path $folder 'VERIFIED.txt')) {throw 'Already backed up. Omit -Id for a new snapshot.'}
$log=Join-Path $folder 'transfer.log'
Write-ProgressLine "Board snapshot ID: $Id - save this ID for resume."
$marker='EZ'+$Id
$buffer=''
$serial=[IO.Ports.SerialPort]::new($Port,115200)
$hash=[Security.Cryptography.SHA256]::Create()
try {
 $serial.DtrEnable=$true
 $serial.ReadBufferSize=1048576
 $serial.WriteTimeout=4000
 $serial.Open()
 $serial.Write("`n")
 Start-Sleep -Milliseconds 500
 $serial.Write(('printf "\n%s %s-%s-%s\n" "{0}" "$(uname -m)" "$(id -u)" "$(hostname)"' -f $marker)+"`n")
 if ((Read-Frame 12) -ne 'aarch64-0-e850-96'){throw 'Expected e850-96 Debian root prompt'}
 $payload=[IO.File]::ReadAllBytes((Join-Path $PSScriptRoot 'board.py'))
 Write-ProgressLine 'USB connected. Debian root prompt confirmed.'
 $compressed=New-Object IO.MemoryStream
 $gzip=[IO.Compression.GzipStream]::new($compressed,[IO.Compression.CompressionMode]::Compress,$true)
 $gzip.Write($payload,0,$payload.Length)
 $gzip.Dispose()
 $encoded=[Convert]::ToBase64String($compressed.ToArray())
 $compressed.Dispose()
 $sha=Get-Digest $payload
 $payloadCommand='e850_backup_payload="{0}"; printf "\n%s PAYLOAD\n" "{1}"' -f $encoded,$marker
 if ($payloadCommand.Length -gt 4050) {throw 'Command too long'}
 $serial.Write($payloadCommand+"`n")
 if((Read-Frame 15) -ne 'PAYLOAD'){throw 'Board did not receive the backup program'}
 $remote='( old=$(stty -g) || exit; trap ''stty "$old"'' EXIT; stty -echo; printf "\n%s LOADING\n" "{0}"; python3 -u -c ''import base64,sys,gzip,hashlib; b=gzip.decompress(base64.b64decode(sys.argv.pop(1))); assert hashlib.sha256(b).hexdigest()=="{1}"; exec(compile(b,"board.py","exec"))'' "$e850_backup_payload" {0} {2} || printf "\n%s ERROR python failed\n" "{0}" ); unset e850_backup_payload' -f $marker,$sha,$Id
 $serial.Write($remote+"`n")
 if((Read-Frame 15) -ne 'LOADING'){throw 'Board setup failed'}
 Write-ProgressLine 'Checking boot partition and free space...'
 $required=@('boot.img','debian.tar.gz','storage.txt','kernel.txt','packages.tsv','services.txt','tar.log')
 $seen=@()
 while ($true) {
    $frame=Read-Frame
    if ($frame -eq "DONE $Id") {break}
    if ($frame -match '^(STAGE|BOOT|PACK|TAR|CHECK) ') {Write-ProgressLine $frame; continue}
    if ($frame -notmatch '^FILE ([a-z.]+) ([0-9]+) ([a-f0-9]{64})$'){throw "Bad reply"}
    $name=$Matches[1]
    if ($name -cnotin $required -or $name -in $seen) {throw 'Unexpected file'}
    Receive-File $name ([long]$Matches[2]) $Matches[3]
    $seen+=$name
 }
 if ($seen.Count -ne $required.Count) {throw 'Missing files'}
 $serial.Write("$marker VERIFIED`n")
 if ((Read-Frame 30) -ne "CLEAN $Id") {throw 'Staging cleanup unconfirmed'}
 $seen | ForEach-Object { (Get-FileHash -LiteralPath (Join-Path $folder $_)).Hash+'  '+$_ } | Set-Content (Join-Path $folder 'VERIFIED.txt') -Encoding ASCII
 Write-ProgressLine "Verified local snapshot: $folder"
} catch {
 Write-ProgressLine $_.Exception.Message
 throw
} finally {
 $serial.Dispose()
 $hash.Dispose()
}
