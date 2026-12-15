param(
    [Parameter(Mandatory = $true)][string]$Folder,
    [ValidatePattern('^COM[1-9][0-9]*$')][string]$Port = 'COM6',
    [string]$AudioPath,
    [ValidateSet('tiny', 'base', 'zipformer', 'sensevoice')][string]$Model = 'tiny',
    [ValidateRange(2, 15)][int]$RecordSeconds = 5
)

$ErrorActionPreference = 'Stop'
$Folder = (Resolve-Path -LiteralPath $Folder).Path
$archiveName = 'whisper-bin-ubuntu-arm64.tar.gz'
$modelName = "ggml-$Model-q5_1.bin"
$outputName = 'transcript'
$modelHash = '818710568da3ca15689e31a743197b520007872ff9576237bda97bd1b469c3d7'
if ($Model -eq 'base') {
    $outputName = 'transcript-base'
    $modelHash = '422f1ae452ade6f30a004d7e5c6a43195e4433bc370bf23fac9cc591f01a8898'
}
$runtimeName = 'libgomp1-arm64.deb'
$verified = [ordered]@{
    $archiveName = '93532a0e3777f26f041ffa358ee77dd88b1a33a86847c1990745327ff335a5d6'
    $modelName = $modelHash
    $runtimeName = 'a48b70dd1a95585466b40bd94564bce56ebcb2566e49ccdb6441e996aaab2098'
}
if ($Model -in @('zipformer', 'sensevoice')) {
    $sherpaDir = 'sherpa-onnx-v2.0.1-linux-aarch64-shared-cpu'
    $archiveName = "$sherpaDir.tar.gz"
    $outputName = "transcript-$Model.log"
    $verified = [ordered]@{
        $archiveName = '75fce5567a75fc70797a1c9f30184384af896e88731277a0df533cb87f8bc1ab'
    }
    if ($Model -eq 'zipformer') {
        $sherpaBin = 'sherpa-onnx'
        $sherpaArgs = '--tokens=zipformer-tokens.txt --encoder=zipformer-encoder.int8.onnx --decoder=zipformer-decoder.onnx --joiner=zipformer-joiner.int8.onnx'
        $verified['zipformer-encoder.int8.onnx'] = '8d0b1aa24fbedd4e3948564ab7facd151b8ce9b0c48fc987c541de2de3af5697'
        $verified['zipformer-decoder.onnx'] = 'b29cfb4575141e50a30a22b2c4579934f3d4f45b83c9c8c08c3aef5a3fa7abfc'
        $verified['zipformer-joiner.int8.onnx'] = '128b80a66a1f718488af8560f9d15895109b99ff3e573f0a0130e03774ef1ced'
        $verified['zipformer-tokens.txt'] = '016bdf0965029263b7ad01b742366ee542ef0bef38261510e8176ff6f2e9e668'
    }
    else {
        $sherpaBin = 'sherpa-onnx-offline'
        $sherpaArgs = '--tokens=sensevoice-tokens.txt --sense-voice-model=sensevoice-model.int8.onnx --sense-voice-language=ko --sense-voice-use-itn=true'
        $verified['sensevoice-model.int8.onnx'] = 'c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51'
        $verified['sensevoice-tokens.txt'] = 'f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc'
    }
}
foreach ($name in $verified.Keys) {
    $actual = (Get-FileHash -LiteralPath (Join-Path $Folder $name)).Hash
    if ($actual -ne $verified[$name]) { throw "SHA-256 mismatch: $name" }
}
$receiver = [Convert]::ToBase64String([IO.File]::ReadAllBytes((Join-Path $Folder 'receive.py')))

function New-Token {
    'E850_' + [Guid]::NewGuid().ToString('N').Substring(0, 12)
}

function Read-Reply([string]$Token, [int]$Seconds = 30, [switch]$ShowOutput) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt $Seconds) {
        try { $line = $serial.ReadLine().Trim() }
        catch [TimeoutException] { continue }
        if ($line.StartsWith("$Token ", [StringComparison]::Ordinal)) {
            $reply = $line.Substring($Token.Length + 1)
            if ($reply.StartsWith('ERROR ')) { throw $reply }
            return $reply
        }
        if ($ShowOutput -and $line -and -not $line.Contains($Token)) {
            Write-Host $line
        }
    }
    throw "No reply from E850 on $Port. Check that the Debian shell is idle and PuTTY is closed."
}

function Send-File([string]$LocalPath, [string]$Name) {
    $sha = (Get-FileHash -LiteralPath $LocalPath).Hash.ToLowerInvariant()
    $length = (Get-Item -LiteralPath $LocalPath).Length
    $limit = 64MB
    if ($Name -eq 'zipformer-encoder.int8.onnx') { $limit = 128MB }
    if ($Name -eq 'sensevoice-model.int8.onnx') { $limit = 256MB }
    if ($length -le 0 -or $length -gt $limit) { throw "Unsupported file size: $LocalPath" }
    $token = New-Token
    $check = 'if [ "$(sha256sum "$HOME/e850-stt/{0}" 2>/dev/null | cut -d" " -f1)" = "{1}" ]; then printf "\n%s HAVE\n" "{2}"; else printf "\n%s SEND\n" "{2}"; fi' -f $Name, $sha, $token
    $serial.Write($check + [char]13)
    if ((Read-Reply $token) -eq 'HAVE') {
        Write-Host "On E850: $Name"
        return
    }
    Write-Host "Sending $Name to E850..."
    $token = New-Token
    $command = 'python3 -c ''import base64;exec(base64.b64decode("{0}"))'' {1} {2} {3} {4}' -f $receiver, $Name, $length, $sha, $token
    if ($command.Length -ge 4000) { throw 'Receiver bootstrap is too long for the board console.' }
    $serial.Write($command + [char]13)
    if ((Read-Reply $token) -ne 'READY') { throw 'Receiver did not start.' }
    $buffer = New-Object byte[] 65536
    $sent = 0L
    $file = [IO.File]::OpenRead($LocalPath)
    try {
        while ($sent -lt $length) {
            $count = [int][Math]::Min($buffer.Length, $length - $sent)
            $filled = 0
            while ($filled -lt $count) {
                $read = $file.Read($buffer, $filled, $count - $filled)
                if ($read -eq 0) { throw "File ended early: $LocalPath" }
                $filled += $read
            }
            $serial.Write($buffer, 0, $count)
            $sent += $count
            if ((Read-Reply $token) -ne "ACK $sent") { throw "Transfer stopped at byte $sent." }
            Write-Progress -Activity "Sending $Name" -PercentComplete (100 * $sent / $length)
        }
        if ((Read-Reply $token) -ne 'DONE') { throw "Could not verify $Name on the board." }
    }
    finally {
        $file.Dispose()
        Write-Progress -Activity "Sending $Name" -Completed
    }
}

function Invoke-Mci([string]$Command) {
    $code = [E850.Audio]::Send($Command, $null, 0, [IntPtr]::Zero)
    if ($code -ne 0) {
        $message = New-Object Text.StringBuilder 256
        [void][E850.Audio]::ErrorText($code, $message, $message.Capacity)
        throw "Windows microphone: $message (MCI $code)"
    }
}

function Record-Sample {
    if (-not ('E850.Audio' -as [type])) {
        Add-Type -Namespace E850 -Name Audio -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("winmm.dll", EntryPoint="mciSendStringW", CharSet=System.Runtime.InteropServices.CharSet.Unicode)]
public static extern uint Send(string command, System.Text.StringBuilder result, uint resultSize, System.IntPtr callback);
[System.Runtime.InteropServices.DllImport("winmm.dll", EntryPoint="mciGetErrorStringW", CharSet=System.Runtime.InteropServices.CharSet.Unicode)]
public static extern bool ErrorText(uint code, System.Text.StringBuilder text, int length);
'@
    }
    $destination = Join-Path $Folder ("voice-" + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.wav')
    Invoke-Mci 'open new type waveaudio alias e850mic'
    try {
        [void](Read-Host "Press Enter when ready to record for $RecordSeconds seconds")
        Invoke-Mci 'record e850mic'
        Write-Host 'Recording now...'
        Start-Sleep -Seconds $RecordSeconds
        Invoke-Mci 'stop e850mic'
        Invoke-Mci ('save e850mic "{0}"' -f $destination)
    }
    finally {
        [void][E850.Audio]::Send('close e850mic', $null, 0, [IntPtr]::Zero)
    }
    return $destination
}

$serial = [IO.Ports.SerialPort]::new($Port, 115200)
$serial.Encoding = [Text.Encoding]::UTF8
$serial.ReadTimeout = 1000
$serial.WriteTimeout = 25000
$serial.DtrEnable = $true
try {
    $serial.Open()
    $serial.DiscardInBuffer()
    $token = New-Token
    $check = 'printf "\n%s %s\n" "{0}" "$(uname -m)"' -f $token
    $serial.Write([string][char]13 + $check + [char]13)
    if ((Read-Reply $token 10) -ne 'aarch64') { throw 'Expected an ARM64 Linux shell.' }
    foreach ($name in $verified.Keys) {
        Send-File (Join-Path $Folder $name) $name
    }

    if ($AudioPath) { $sample = (Resolve-Path -LiteralPath $AudioPath).Path }
    else { $sample = Record-Sample }
    if ([IO.Path]::GetExtension($sample) -ne '.wav') { throw 'Select a WAV file with -AudioPath.' }
    Send-File $sample 'sample.wav'

    Write-Host "Transcribing on E850 with $Model..."
    $token = New-Token
    if ($Model -in @('zipformer', 'sensevoice')) {
        $command = 'cd "$HOME/e850-stt" && ([ -x "./{1}/bin/{2}" ] && [ -r "./{1}/lib/libonnxruntime.so" ] || tar -xmzf "{0}") && (set -o pipefail; time env LD_LIBRARY_PATH="$PWD/{1}/lib" "./{1}/bin/{2}" --num-threads=4 {3} sample.wav 2>&1 | tee "{4}"); printf "\n%s %s\n" "{5}" "$?"' -f $archiveName, $sherpaDir, $sherpaBin, $sherpaArgs, $outputName, $token
        $outputFile = $outputName
    }
    else {
        $command = 'cd "$HOME/e850-stt" && tar -xmzf whisper-bin-ubuntu-arm64.tar.gz && dpkg-deb -x libgomp1-arm64.deb deps && time env LD_LIBRARY_PATH="$PWD/whisper-bin-ubuntu-arm64:$PWD/deps/usr/lib/aarch64-linux-gnu" ./whisper-bin-ubuntu-arm64/whisper-cli -m "{0}" -f sample.wav -l ko -t 4 -ng -nt -otxt -of "{1}"; printf "\n%s %s\n" "{2}" "$?"' -f $modelName, $outputName, $token
        $outputFile = "$outputName.txt"
    }
    $serial.Write($command + [char]13)
    if ((Read-Reply $token 180 -ShowOutput) -ne '0') { throw 'The board could not transcribe the recording.' }
    Write-Host "Saved on E850: ~/e850-stt/$outputFile"
}
finally {
    $serial.Dispose()
}
