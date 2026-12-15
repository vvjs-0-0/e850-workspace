param(
    [ValidatePattern('^[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9_][A-Za-z0-9_.:-]*$')]
    [string]$Board,
    [ValidatePattern('^COM[1-9][0-9]*$')][string]$Port = 'COM6',
    [ValidateRange(1, 32)][int]$Threads = 8,
    [string]$ModelPath = (Join-Path $PSScriptRoot 'Qwen3.5-4B-Q4_K_M.gguf'),
    [switch]$CheckOnly,
    [switch]$CheckSerial,
    [switch]$VoiceDemo,
    [switch]$VoiceBenchmark,
    [switch]$SpeakerDemo,
    [switch]$InstallTextShell,
    [switch]$NaturalShell
)
$ErrorActionPreference = 'Stop'
$boardAnalysisPort = 18088
$boardPlanPort = 18089

function Connect-BoardSerial {
    $available = [IO.Ports.SerialPort]::GetPortNames()
    if ($Port -notin $available) {
        $listed = ($available | Sort-Object) -join ', '
        throw "$Port is not listed in Windows. Check the board USB connection and the port in Device Manager. Listed ports: $listed"
    }
    $connection = [IO.Ports.SerialPort]::new($Port, 115200)
    try {
        $connection.Encoding = [Text.Encoding]::ASCII
        $connection.WriteTimeout = 3000
        $connection.DtrEnable = $true
        $connection.Open()
        return $connection
    } catch {
        $cause = $_.Exception.GetBaseException()
        $connection.Dispose()
        if ($cause -is [UnauthorizedAccessException]) {
            $candidates = Get-Process -Name putty,plink,ttermpro -ErrorAction SilentlyContinue |
                Select-Object -ExpandProperty ProcessName -Unique
            $hint = if ($candidates) { " Running serial terminal candidates: $($candidates -join ', ')." } else { '' }
            throw "Windows denied access to $Port. Close the PuTTY connection window and any other serial console using $Port, then run this command again.$hint"
        }
        throw "Could not open ${Port}: $($cause.Message)"
    }
}

function Read-BoardLine($serial, $state, [int]$timeoutSeconds) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    do {
        $match = [regex]::Match($state.Buffer, '[\r\n]+')
        if ($match.Success) {
            $line = $state.Buffer.Substring(0, $match.Index)
            $state.Buffer = $state.Buffer.Substring($match.Index + $match.Length)
            if ($line) { return $line }
            continue
        }
        $chunk = $serial.ReadExisting()
        if ($chunk) { $state.Buffer += $chunk } else { Start-Sleep -Milliseconds 15 }
    } while ($timer.Elapsed.TotalSeconds -lt $timeoutSeconds)
    throw [TimeoutException]::new("No response on $Port.")
}

function Read-BoardMarker($serial, $state, [string]$marker, [int]$timeoutSeconds, [string]$failure) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $recent = [Collections.Generic.Queue[string]]::new()
    try {
        while ($timer.Elapsed.TotalSeconds -lt $timeoutSeconds) {
            $line = Read-BoardLine $serial $state ([Math]::Max(1, $timeoutSeconds - [int]$timer.Elapsed.TotalSeconds))
            $line = [regex]::Replace($line, '\x1B\[[0-?]*[ -/]*[@-~]', '').Trim()
            if ($line.StartsWith("$marker ", [StringComparison]::Ordinal)) {
                return @{Reply = $line.Substring($marker.Length + 1); Recent = ($recent -join "`n")}
            }
            if ($line -and $line.Length -lt 240 -and $line -notmatch '^[A-Za-z0-9+/=]{30,}$') {
                if ($recent.Count -eq 4) { [void]$recent.Dequeue() }
                $recent.Enqueue($line)
            }
        }
    } catch [TimeoutException] { }
    $detail = if ($recent.Count) { "`nBoard output:`n" + ($recent -join "`n") } else { ' No text came back from the board.' }
    throw ($failure + $detail)
}

function Initialize-BoardConsole($serial, $state, [string]$bundlePath) {
    $installer = [IO.File]::ReadAllLines($bundlePath)
    $expected = [regex]::Match(($installer -join "`n"), "if hashlib\.sha256\(data\)\.hexdigest\(\) != '([0-9a-f]{64})':")
    if (-not $expected.Success -or $installer[0] -ne "python3 - <<'E850HYBRID'" -or
        $installer[-1] -ne 'E850HYBRID' -or ($installer | Where-Object { $_.Length -gt 500 })) {
        throw 'The hybrid install bundle is invalid. Regenerate it with prepare_hybrid.py.'
    }
    $wanted = $expected.Groups[1].Value
    $probe = 'E850P-' + [Guid]::NewGuid().ToString('N')
    $serial.Write("`n")
    Start-Sleep -Milliseconds 350
    $serial.Write(('printf "\n%s %s-%s %s\n" "{0}" "$(uname -m)" "$(id -u)" "$(if [ -x /usr/local/bin/e850-files-hybrid ]; then sha256sum /usr/local/bin/e850-files-hybrid | cut -c1-64; else printf missing; fi)"' -f $probe) + "`n")
    $reply = Read-BoardMarker $serial $state $probe 12 "No Linux shell reply on $Port. In PuTTY, return to the root prompt, then close PuTTY and run this launcher again."
    $identity = [regex]::Match($reply.Reply, '^aarch64-0 (missing|[0-9a-f]{64})$')
    if (-not $identity.Success) { throw "Expected an aarch64 root shell. Board reported: $($reply.Reply)" }
    Write-Host 'Board Linux root shell confirmed.'
    if ($identity.Groups[1].Value -eq $wanted) { return }

    Write-Host 'Installing the hybrid client on the board...'
    $install = 'E850I-' + [Guid]::NewGuid().ToString('N')
    foreach ($line in $installer) {
        $serial.Write($line + "`n")
        Start-Sleep -Milliseconds 20
        $state.Buffer += $serial.ReadExisting()
    }
    $serial.Write(('printf "\n%s %s\n" "{0}" "$?"' -f $install) + "`n")
    $reply = Read-BoardMarker $serial $state $install 20 'The board did not finish installing the hybrid client.'
    if ($reply.Reply -ne '0') {
        throw "Hybrid client installation failed (exit $($reply.Reply)).`n$($reply.Recent)"
    }
    Write-Host 'Board hybrid client installed.'
}

function Write-BoardFrame($serial, [string]$token, [string]$kind, $value) {
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $value -Depth 16 -Compress)))
    for ($offset = 0; $offset -lt $encoded.Length; $offset += 384) {
        $chunk = $encoded.Substring($offset, [Math]::Min(384, $encoded.Length - $offset))
        $serial.Write("$token $kind $chunk`n")
    }
    $serial.Write("$token $kind .`n")
}

function Get-TextShellInstallCommand([string]$folder) {
    $source = Join-Path $folder 'e850-text-shell.bash'
    $payload = [Convert]::ToBase64String([IO.File]::ReadAllBytes($source))
    $digest = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash.ToLowerInvariant()
    $installer = @'
import base64, hashlib, os, pathlib, subprocess, tempfile

source = base64.b64decode("""
__PAYLOAD__
""")
if hashlib.sha256(source).hexdigest() != "__DIGEST__":
    raise SystemExit("Text shell upload was incomplete")

home = pathlib.Path.home()
target = home / ".local/share/e850/text-shell.bash"
target.parent.mkdir(parents=True, exist_ok=True)
staged = None
try:
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        staged = pathlib.Path(stream.name)
        stream.write(source.replace(b"\r\n", b"\n"))
    subprocess.run(["bash", "-n", str(staged)], check=True)
    move_root = "\ucd5c\uc0c1\uc704 \ud3f4\ub354\ub85c \uc774\ub3d9\ud574 \uc918"
    move_home = "\ud648\uc73c\ub85c \uc774\ub3d9\ud574 \uc918"
    subprocess.run(["bash", "--noprofile", "--norc", "-ec",
                    'source "$1"; e850 "$2"; test "$PWD" = /; e850 "$3"; test "$PWD" = "$HOME"',
                    "e850-check", str(staged), move_root, move_home], check=True, stdout=subprocess.DEVNULL)
    os.replace(staged, target)
finally:
    if staged is not None:
        staged.unlink(missing_ok=True)

rc = home / ".bashrc"
hook = b'[ ! -r "$HOME/.local/share/e850/text-shell.bash" ] || . "$HOME/.local/share/e850/text-shell.bash"'
if not rc.exists() or hook not in rc.read_bytes().splitlines():
    with rc.open("ab") as stream:
        stream.write(b"\n" + hook + b"\n")
'@
    $installer = $installer.Replace('__PAYLOAD__', $payload).Replace('__DIGEST__', $digest).Replace("`r`n", "`n")
    $program = 'python3 -c ''import base64,gzip; exec(gzip.decompress(base64.b64decode("{0}")))''' -f (Compress-BoardPayload ([Text.Encoding]::UTF8.GetBytes($installer)))
    return $program + ' && . "$HOME/.local/share/e850/text-shell.bash" && test "$(type -t e850)" = function'
}

function Install-BoardTextShell($serial, $state, [string]$folder) {
    $probe = 'E850P-' + [guid]::NewGuid().ToString('N')
    $serial.Write("`n")
    $serial.Write(('printf "\n%s %s\n" "{0}" "$(uname -m)"' -f $probe) + "`n")
    $reply = Read-BoardMarker $serial $state $probe 12 'No Linux shell response. Return to the Bash prompt in PuTTY, then close PuTTY.'
    if ($reply.Reply -ne 'aarch64') { throw "Expected E850 Linux. Board reported: $($reply.Reply)" }

    $marker = 'E850T-' + [guid]::NewGuid().ToString('N')
    $installer = Get-TextShellInstallCommand $folder
    $status = 'printf "\n%s %s\n" "{0}" "$?"' -f $marker
    $command = "$installer; $status"
    if ($command.Length -gt 3800) { throw 'The installer is too long for the board terminal.' }
    $serial.Write($command + "`n")
    $result = Read-BoardMarker $serial $state $marker 16 'The text shell installer did not finish.'
    if ($result.Reply -ne '0') { throw "Text shell installation failed.`n$($result.Recent)" }
    Write-Host 'E850 text shell installed and loaded. Reopen PuTTY and type: e850'
}

function Get-VoiceTranscript([string]$folder, [string]$audioFile) {
    $audio = (Resolve-Path -LiteralPath $audioFile).Path
    $whisper = (Resolve-Path -LiteralPath (Join-Path $folder '../../work/stt-reference/Release/whisper-cli.exe')).Path
    $weights = (Resolve-Path -LiteralPath (Join-Path $folder '../e850-stt/ggml-base-q5_1.bin')).Path
    $scratch = Join-Path ([IO.Path]::GetTempPath()) ('e850-voice-' + [guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($scratch)
    $output = Join-Path $scratch 'transcript'
    $log = Join-Path $scratch 'whisper-stderr.log'
    $arguments = @('-m', ('"{0}"' -f $weights), '-f', ('"{0}"' -f $audio), '-l', 'ko', '-t', '4', '-ng',
                   '-nt', '-otxt', '-of', ('"{0}"' -f $output))
    Write-Host "Transcribing $([IO.Path]::GetFileName($audio)) with Whisper (Korean)..."
    $watch = [Diagnostics.Stopwatch]::StartNew()
    $process = Start-Process -FilePath $whisper -ArgumentList $arguments -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $scratch 'whisper-stdout.log') -RedirectStandardError $log
    try {
        # Windows PowerShell 5.1 needs the process handle cached to read ExitCode after a timed wait.
        [void]$process.Handle
        if (-not $process.WaitForExit(45000)) {
            Stop-Process -InputObject $process -ErrorAction SilentlyContinue
            throw "Speech recognition timed out. See $log"
        }
        $exitCode = $process.ExitCode
        if ($null -eq $exitCode) { throw "Whisper exit code was unavailable. See $log" }
        if ($exitCode -ne 0) { throw "Whisper exited with code $exitCode. See $log" }
        if (-not (Test-Path -LiteralPath "$output.txt" -PathType Leaf)) { throw "Whisper did not write a transcript. See $log" }
        $spoken = [IO.File]::ReadAllText("$output.txt", [Text.Encoding]::UTF8).Trim()
        if (-not $spoken) { throw 'Whisper did not detect speech in the WAV file.' }
        Write-Host ('Speech -> text ({0:N3} s): {1}' -f $watch.Elapsed.TotalSeconds, $spoken)
        return $spoken
    } finally { $process.Dispose() }
}

function Compress-BoardPayload([byte[]]$source) {
    $buffer = [IO.MemoryStream]::new()
    try {
        $gzip = [IO.Compression.GZipStream]::new($buffer, [IO.Compression.CompressionMode]::Compress, $true)
        try { $gzip.Write($source, 0, $source.Length) } finally { $gzip.Dispose() }
        return [Convert]::ToBase64String($buffer.ToArray())
    } finally { $buffer.Dispose() }
}

function Invoke-SpeakerCapture($serial, $state, [string]$folder, [string]$audio) {
    $source = [IO.File]::ReadAllBytes((Join-Path $folder 'capture_headset_sample.py'))
    $encoded = Compress-BoardPayload $source
    $marker = 'E850MIC-' + [guid]::NewGuid().ToString('N')
    $command = 'python3 -W ignore::DeprecationWarning -c ''import base64,gzip; exec(gzip.decompress(base64.b64decode("{0}")))'' {1}' -f $encoded, $marker
    if ($command.Length -gt 3800) { throw 'Microphone capture command is too long for the board terminal.' }

    $player = [System.Media.SoundPlayer]::new((Resolve-Path -LiteralPath $audio).Path)
    $started = $false
    $finished = $false
    $recording = [IO.MemoryStream]::new()
    $hash = [Security.Cryptography.SHA256]::Create()
    try {
        $player.Load()
        Write-Host 'Starting the board microphone. Hold the headset microphone near the PC speaker.'
        $serial.Write($command + "`n")
        $started = $true
        $reply = Read-BoardMarker $serial $state $marker 6 'The board microphone did not start.'
        if ($reply.Reply -ne 'READY') {
            $finished = $true
            throw "Board microphone: $($reply.Reply)"
        }
        Write-Host 'Microphone recording. Playing the test phrase through the PC speaker...'
        $player.PlaySync()

        Write-Host 'Receiving the recording from COM port with per-block verification...'
        $timer = [Diagnostics.Stopwatch]::StartNew()
        $nextBlock = 0
        $digest = $null
        $expectedSize = 0
        while ($timer.Elapsed.TotalSeconds -lt 60) {
            $line = Read-BoardLine $serial $state 12
            if ($line -cmatch "^$marker DATA ([0-9]{1,3}) ([a-f0-9]{64}) ([A-Za-z0-9+/]{2,1024}={0,2})$") {
                $index = [int]$Matches[1]
                $checksum = $Matches[2]
                if ($index -ne $nextBlock -and $index -ne ($nextBlock - 1)) { continue }
                try { $chunk = [Convert]::FromBase64String($Matches[3]) }
                catch { continue }
                $actual = [BitConverter]::ToString($hash.ComputeHash($chunk)).Replace('-', '')
                if ($actual -ne $checksum) { continue }
                if ($index -eq $nextBlock) {
                    if ($recording.Length + $chunk.Length -gt 256044) { throw 'The microphone reply was larger than expected.' }
                    $recording.Write($chunk, 0, $chunk.Length)
                    $nextBlock++
                }
                $serial.Write("$marker ACK $index`n")
            } elseif ($line -cmatch "^$marker DONE ([0-9]{1,6}) ([a-f0-9]{64})$") {
                $expectedSize = [int]$Matches[1]
                $digest = $Matches[2]
                $finished = $true
                break
            } elseif ($line.StartsWith("$marker ERROR ")) {
                $finished = $true
                throw "Board microphone: $($line.Substring($marker.Length + 7))"
            }
        }
        if (-not $digest) { throw 'Timed out receiving the board recording.' }
        $bytes = $recording.ToArray()
        $actual = [BitConverter]::ToString($hash.ComputeHash($bytes)).Replace('-', '')
        if ($bytes.Length -ne $expectedSize -or $actual -ne $digest) {
            throw "The recording failed final verification ($($bytes.Length)/$expectedSize bytes, $nextBlock verified blocks)."
        }
        $target = Join-Path ([IO.Path]::GetTempPath()) ('e850-speaker-' + [guid]::NewGuid().ToString('N') + '.wav')
        [IO.File]::WriteAllBytes($target, $bytes)
        Write-Host "Board microphone WAV: $target"
        return $target
    } finally {
        $hash.Dispose()
        $recording.Dispose()
        $player.Dispose()
        if ($started -and -not $finished) {
            try { $serial.Write([string][char]3) } catch { }
        }
    }
}

function Start-SerialConsole($serial, $state, [string]$initialPrompt, [object[]]$voiceCases) {
    $token = $null
    $ended = $false
    try {
        $startMarker = 'E850S-' + [Guid]::NewGuid().ToString('N')
        $serial.Write(('/usr/local/bin/e850-files-hybrid --serial-console; printf "\n%s %s\n" "{0}" "$?"' -f $startMarker) + "`n")
        $startup = [Diagnostics.Stopwatch]::StartNew()
        $detail = [Collections.Generic.Queue[string]]::new()
        try {
            while ($startup.Elapsed.TotalSeconds -lt 12) {
                $line = Read-BoardLine $serial $state ([Math]::Max(1, 12 - [int]$startup.Elapsed.TotalSeconds))
                if ($line -match '^(E850H-[a-f0-9]{16}) READY$') { $token = $Matches[1]; break }
                if ($line -match ('^{0} (\d+)$' -f $startMarker)) { throw "Board client exited (code $($Matches[1])).`n$($detail -join "`n")" }
                if ($detail.Count -eq 5) { [void]$detail.Dequeue() }
                $detail.Enqueue($line)
            }
        } catch [TimeoutException] { }
        if (-not $token) { throw "Board root shell replied, but the hybrid client did not start.`n$($detail -join "`n")" }
        Write-Host "Board ready on $Port.  /quit"
        $caseIndex = 0
        $passed = 0
        while ($true) {
            $voiceCase = $null
            if ($voiceCases) {
                if ($caseIndex -eq $voiceCases.Count) {
                    Write-Host "Voice benchmark: $passed/$($voiceCases.Count) board results matched."
                    Write-BoardFrame $serial $token INPUT '/quit'
                    $ended = $true
                    if ($passed -ne $voiceCases.Count) { throw 'See the transcription and board result for each failed case above.' }
                    break
                }
                $voiceCase = $voiceCases[$caseIndex]
                $caseIndex++
                Write-Host "[$caseIndex/$($voiceCases.Count)] $($voiceCase.name)"
                if ($voiceCase.error) { Write-Host "FAIL (speech recognition): $($voiceCase.error)"; continue }
                $prompt = $voiceCase.transcript
                Write-Host "E850 (voice): $prompt"
            } elseif ($initialPrompt) {
                $prompt = $initialPrompt
                $initialPrompt = ''
                Write-Host "E850 (voice): $prompt"
            } else {
                $prompt = Read-Host 'E850'
            }
            if (-not $prompt.Trim()) { continue }
            Write-BoardFrame $serial $token INPUT $prompt
            if ($prompt.Trim() -eq '/quit') { $ended = $true; break }
            $data = [Text.StringBuilder]::new()
            $readTimer = [Diagnostics.Stopwatch]::StartNew()
            $received = $false
            do {
                $line = Read-BoardLine $serial $state 8
                if ($line -notmatch ('^{0} (RESULT|MODEL|PROGRESS) ([A-Za-z0-9+/=]+|\.)$' -f $token)) { continue }
                $kind = $Matches[1]
                $chunk = $Matches[2]
                if ($chunk -ne '.') {
                    [void]$data.Append($chunk)
                    if ($data.Length -gt 90000) { throw 'Serial reply too large.' }
                    continue
                }
                $json = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($data.ToString()))
                [void]$data.Clear()
                if ($kind -eq 'MODEL') {
                    Write-Host '[PC model...]'
                    try {
                        $modelRequest = ConvertFrom-Json -InputObject $json
                        $modelPort = switch -CaseSensitive ($modelRequest.model) {
                            'e850-analysis' { $analysisPort }
                            'e850-file-plan' { $planPort }
                            default { throw 'Unknown PC model alias.' }
                        }
                        $response = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$modelPort/v1/chat/completions" `
                            -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($json)) -TimeoutSec 20
                        $answer = @{choices = @($response.choices[0]); usage = $response.usage}
                    } catch {
                        $answer = @{bridge_error = 'The PC model could not answer within its request limit (20 seconds).'}
                    }
                    Write-BoardFrame $serial $token ANSWER $answer
                    $readTimer.Restart()
                } elseif ($kind -eq 'PROGRESS') {
                    $progress = ConvertFrom-Json -InputObject $json
                    Write-Host $progress.text
                    $readTimer.Restart()
                } else {
                    $result = ConvertFrom-Json -InputObject $json
                    Write-Host $result.text
                    Write-Host ('[{0:N3} s]' -f $result.seconds)
                    if ($voiceCase) {
                        if ($result.ok -and $result.text -cmatch $voiceCase.expected) {
                            $passed++
                            Write-Host 'PASS (board result)'
                        } else { Write-Host "FAIL (board result): expected $($voiceCase.proof)" }
                    }
                    $received = $true
                }
            } until ($received -or $readTimer.Elapsed.TotalSeconds -gt 30)
            if (-not $received) { throw 'The board did not finish the request.' }
        }
    } finally {
        if ($serial.IsOpen -and $token -and -not $ended) {
            try { $serial.Write([string][char]3) } catch { }
        }
    }
}

function Find-LocalModelPort([int]$preferredPort) {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $preferredPort)
    try {
        $listener.ExclusiveAddressUse = $true
        $listener.Start()
        return $preferredPort
    } catch {
        $cause = $_.Exception.GetBaseException()
        if ($cause -isnot [Net.Sockets.SocketException] -or
            $cause.SocketErrorCode -notin @([Net.Sockets.SocketError]::AddressAlreadyInUse, [Net.Sockets.SocketError]::AccessDenied)) {
            throw
        }
    } finally { $listener.Stop() }

    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
    try {
        $listener.ExclusiveAddressUse = $true
        $listener.Start()
        $available = $listener.LocalEndpoint.Port
        Write-Host "PC port $preferredPort is unavailable. Using $available."
        return $available
    } finally { $listener.Stop() }
}

function Start-LocalModel([string]$server, [string]$weights, [string]$alias, [int]$preferredPort, [string]$logs) {
    $model = (Resolve-Path -LiteralPath $weights).Path
    $listenPort = Find-LocalModelPort $preferredPort
    $outputLog = Join-Path $logs "$alias-stdout.log"
    $errorLog = Join-Path $logs "$alias-stderr.log"
    $arguments = @('-m', ('"{0}"' -f $model), '--alias', $alias, '--host', '127.0.0.1',
                   '--port', $listenPort, '-c', 4096, '-b', 256, '-ub', 128, '-t', $Threads,
                   '-np', 1, '-ngl', 0, '--jinja', '--reasoning', 'off')
    $process = Start-Process -FilePath $server -ArgumentList $arguments -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput $outputLog -RedirectStandardError $errorLog
    try {
        $timer = [Diagnostics.Stopwatch]::StartNew()
        do {
            if ($process.HasExited) { throw "Model failed to start. See $errorLog" }
            $health = $null
            try { $health = Invoke-RestMethod -Uri "http://127.0.0.1:$listenPort/health" -TimeoutSec 2 } catch { }
            if ($health.status -eq 'ok') {
                Write-Host "PC model ready ($alias): $([IO.Path]::GetFileName($model))"
                return [pscustomobject]@{Process = $process; Port = $listenPort}
            }
            Start-Sleep -Milliseconds 350
        } while ($timer.Elapsed.TotalSeconds -lt 45)
        throw "Model startup timed out. See $errorLog"
    } catch {
        if (-not $process.HasExited) { Stop-Process -InputObject $process -ErrorAction SilentlyContinue }
        throw
    }
}

$serial = $null
$models = @()
$serialState = @{Buffer = ''}
try {
    $voiceCommand = ''
    $voiceCases = @()
    $voiceModeCount = @($VoiceDemo, $VoiceBenchmark, $SpeakerDemo).Where({ $_ }).Count
    if ($InstallTextShell -and ($CheckOnly -or $CheckSerial -or $Board -or $voiceModeCount)) {
        throw '-InstallTextShell is a standalone COM-port mode.'
    }
    if ($NaturalShell -and ($CheckOnly -or $CheckSerial -or $Board -or $InstallTextShell -or $voiceModeCount)) {
        throw '-NaturalShell is a standalone COM-port mode.'
    }
    if ($voiceModeCount) {
        if ($CheckOnly -or $CheckSerial -or $Board -or $voiceModeCount -gt 1) {
            throw 'Choose one voice mode in COM mode.'
        }
        if ($VoiceDemo) {
            $voiceCommand = Get-VoiceTranscript $PSScriptRoot (Join-Path $PSScriptRoot 'voice-demo.wav')
        } elseif ($VoiceBenchmark) {
            $manifest = Join-Path $PSScriptRoot 'voice-benchmark/cases.json'
            $voiceCases = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($manifest, [Text.Encoding]::UTF8))
            foreach ($case in $voiceCases) {
                try {
                    $spoken = Get-VoiceTranscript $PSScriptRoot (Join-Path $PSScriptRoot $case.audio)
                    $case | Add-Member -NotePropertyName transcript -NotePropertyValue $spoken
                } catch {
                    $case | Add-Member -NotePropertyName error -NotePropertyValue $_.Exception.Message
                }
            }
        }
    }
    if ($CheckSerial -or (-not $CheckOnly -and -not $Board)) {
        $serial = Connect-BoardSerial
        Write-Host "Board port opened: $Port"
        if ($CheckSerial) { return }
        if ($InstallTextShell) {
            Install-BoardTextShell $serial $serialState $PSScriptRoot
            return
        }
        if (-not $NaturalShell) {
            Initialize-BoardConsole $serial $serialState (Join-Path $PSScriptRoot 'Install-E850FilesHybrid.txt')
        }
        if ($SpeakerDemo) {
            $manifest = Join-Path $PSScriptRoot 'voice-benchmark/cases.json'
            $speakerCase = (ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($manifest, [Text.Encoding]::UTF8)))[0]
            $captured = Invoke-SpeakerCapture $serial $serialState $PSScriptRoot (Join-Path $PSScriptRoot $speakerCase.audio)
            $spoken = Get-VoiceTranscript $PSScriptRoot $captured
            $normalize = { param([string]$value) $value -replace '[\s\p{P}]', '' }
            if ((& $normalize $spoken) -ne (& $normalize $speakerCase.spoken)) {
                throw 'The board microphone recording did not match the spoken test phrase. Check the recording shown above.'
            }
            $speakerCase | Add-Member -NotePropertyName transcript -NotePropertyValue $spoken
            $voiceCases = @($speakerCase)
        }
    }
    if ($Board) { $ssh = (Get-Command ssh.exe -ErrorAction Stop).Source }
    $server = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot 'windows-runtime/llama-server.exe')).Path
    $logs = Join-Path ([IO.Path]::GetTempPath()) ('e850-pc-models-' + [guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($logs)
    $analysis = Start-LocalModel $server $ModelPath 'e850-analysis' $boardAnalysisPort $logs
    $models += $analysis.Process
    $analysisPort = $analysis.Port
    if ($NaturalShell) {
        $implementation = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'E850-NaturalShell.ps1'), [Text.Encoding]::UTF8)
        . ([scriptblock]::Create($implementation))
        Start-E850NaturalShell $serial $serialState $analysisPort $PSScriptRoot
        return
    }
    $plan = Start-LocalModel $server (Join-Path $PSScriptRoot 'Qwen3-1.7B-Q4_K_M.gguf') 'e850-file-plan' $boardPlanPort $logs
    $models += $plan.Process
    $planPort = $plan.Port
    if (-not $CheckOnly -and $Board) {
        Write-Host 'Keep this window open. Then run e850-files-hybrid on the board.'
        & $ssh -N -o ExitOnForwardFailure=yes -o ConnectTimeout=8 -o ServerAliveInterval=15 `
            -R "127.0.0.1:${boardAnalysisPort}:127.0.0.1:$analysisPort" `
            -R "127.0.0.1:${boardPlanPort}:127.0.0.1:$planPort" $Board
        if ($LASTEXITCODE -ne 0) { throw 'The board SSH connection or port forwarding failed.' }
    } elseif ($serial) {
        Start-SerialConsole $serial $serialState $voiceCommand $voiceCases
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    if ($serial) { $serial.Dispose() }
    foreach ($modelProcess in $models) {
        if (-not $modelProcess.HasExited) { Stop-Process -InputObject $modelProcess -ErrorAction SilentlyContinue }
    }
}
