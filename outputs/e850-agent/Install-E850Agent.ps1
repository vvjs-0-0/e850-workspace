param(
    [ValidatePattern('^COM[1-9][0-9]*$')][string]$Port = 'COM6',
    [string]$Folder = $PSScriptRoot,
    [switch]$CheckOnly,
    [switch]$UpdateClientOnly,
    [ValidateSet('small','2b','accurate')][string]$Model = 'small'
)
$ErrorActionPreference = 'Stop'
$Folder = (Resolve-Path -LiteralPath $Folder).Path
$manifest = Get-Content -Raw -LiteralPath (Join-Path $Folder 'manifest.json') | ConvertFrom-Json
$modelName = 'Qwen3-0.6B-Q4_K_M.gguf'
if ($Model -eq '2b') { $modelName = 'Qwen3.5-2B-Q4_K_M.gguf' }
if ($Model -eq 'accurate') { $modelName = 'Qwen3-1.7B-Q4_K_M.gguf' }
$names = @('agent.py', 'install.sh', 'arm64-runtime.tar.gz', $modelName)
if ($UpdateClientOnly) { $names = @('agent.py', 'install.sh') }
if ($Model -eq 'accurate') {
    $names += @('accurate_file_agent.py', 'file_operations.py', 'file_test_support.py', 'file_plan_holdout.py', 'file_plan_acceptance.py', 'file_agent_cli.py')
    if (-not $CheckOnly) {
        $validationPath = Join-Path $Folder 'release-validation.json'
        if (-not (Test-Path -LiteralPath $validationPath)) { throw 'Accurate profile has no PC release validation.' }
        $validation = Get-Content -Raw -LiteralPath $validationPath | ConvertFrom-Json
        if (-not $validation.qualified -or $validation.model_sha256 -ne $manifest.$modelName.sha256) {
            throw 'Accurate profile did not pass the PC release checks.'
        }
        foreach ($entry in $validation.source_hashes.PSObject.Properties) {
            $actual = (Get-FileHash -LiteralPath (Join-Path $Folder $entry.Name) -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($actual -ne $entry.Value) { throw "File changed after release validation: $($entry.Name)" }
        }
    }
}
$receiver = [Convert]::ToBase64String([IO.File]::ReadAllBytes((Join-Path $Folder 'receive.py')))
$serial = [IO.Ports.SerialPort]::new($Port, 115200)
$serial.Encoding = [Text.Encoding]::UTF8
$serial.ReadTimeout = 200
$serial.WriteTimeout = 60000
$serial.DtrEnable = $true
$serial.Handshake = [IO.Ports.Handshake]::None
$script:PendingSerialText = ''
$script:SerialTranscript = ''

function Receive-SerialText([switch]$Wait) {
    $chunk = $serial.ReadExisting()
    if (-not $chunk -and $Wait) {
        $chars = [char[]]::new(1024)
        try {
            $count = $serial.Read($chars, 0, $chars.Length)
            if ($count -gt 0) { $chunk = [string]::new($chars, 0, $count) }
        } catch [TimeoutException] { }
    }
    if ($chunk) {
        $script:PendingSerialText += $chunk
        $script:SerialTranscript += $chunk
        if ($script:SerialTranscript.Length -gt 16384) {
            $script:SerialTranscript = $script:SerialTranscript.Substring($script:SerialTranscript.Length - 16384)
        }
    }
}

function Send-Command([string]$Command) {
    # LF works even when a previous console program disabled CR-to-LF mapping.
    $serial.Write($Command + [char]10)
}

function New-Token { 'E850_' + [Guid]::NewGuid().ToString('N').Substring(0, 12) }
function Read-Reply([string]$Token, [int]$Seconds = 90) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt $Seconds) {
        while ($true) {
            $separator = [regex]::Match($script:PendingSerialText, '[\r\n]+')
            if (-not $separator.Success) { break }
            $line = $script:PendingSerialText.Substring(0, $separator.Index).Trim()
            $script:PendingSerialText = $script:PendingSerialText.Substring($separator.Index + $separator.Length)
            $line = [regex]::Replace($line, '\x1B\[[0-?]*[ -/]*[@-~]', '')
            if ($line.StartsWith("$Token ", [StringComparison]::Ordinal)) {
                $reply = $line.Substring($Token.Length + 1)
                if ($reply.StartsWith('ERROR')) { throw $reply }
                return $reply
            }
        }
        Receive-SerialText -Wait
    }
    $log = Join-Path $Folder 'serial-last.log'
    [IO.File]::WriteAllText($log, $script:SerialTranscript, [Text.UTF8Encoding]::new($false))
    $tail = $script:SerialTranscript
    if ($tail.Length -gt 2000) { $tail = $tail.Substring($tail.Length - 2000) }
    if (-not $tail) { $tail = '(No characters received from the board.)' }
    throw "No matching reply on $Port. Raw output saved to $log`n--- Board output ---`n$tail`n--- End ---`nUse PuTTY to check the root prompt. If the agent is active, enter /quit first. If another command is running, finish it or press Ctrl+C. Then close PuTTY and retry."
}

function Send-File([string]$Name) {
    $file = Join-Path $Folder $Name
    $hash = $manifest.$Name.sha256
    $length = [long]$manifest.$Name.size
    $token = New-Token
    $check = 'if [ "$(sha256sum "$HOME/e850-agent/{0}" 2>/dev/null | cut -d" " -f1)" = "{1}" ]; then printf "\n%s HAVE\n" "{2}"; else printf "\n%s SEND\n" "{2}"; fi' -f $Name, $hash, $token
    Send-Command $check
    if ((Read-Reply $token 180) -eq 'HAVE') { Write-Host "Already verified on board: $Name"; return }
    $token = New-Token
    $space = 'python3 -c ''import os; s=os.statvfs(os.path.expanduser("~")); print("{0} "+("OK" if s.f_bavail*s.f_frsize>{1} else "ERROR insufficient disk space"))''' -f $token, ($length + 256MB)
    Send-Command $space
    if ((Read-Reply $token) -ne 'OK') { throw 'Disk check failed' }
    $token = New-Token
    $command = 'python3 -c ''import base64;exec(base64.b64decode("{0}"))'' {1} {2} {3} {4}' -f $receiver, $Name, $length, $hash, $token
    if ($command.Length -ge 4000) { throw 'Receiver bootstrap exceeds console line limit' }
    Send-Command $command
    if ((Read-Reply $token) -ne 'READY') { throw 'Receiver failed to start' }
    Write-Host "Sending $Name ($([math]::Round($length / 1MB)) MiB)..."
    $stream = [IO.File]::OpenRead($file)
    $sent = 0L
    $buffer = [byte[]]::new(65536)
    try {
        while ($sent -lt $length) {
            $wanted = [int][Math]::Min($buffer.Length, $length - $sent)
            $filled = 0
            while ($filled -lt $wanted) {
                $count = $stream.Read($buffer, $filled, $wanted - $filled)
                if ($count -eq 0) { throw 'Unexpected local EOF' }
                $filled += $count
            }
            $serial.Write($buffer, 0, $wanted)
            $sent += $wanted
            if ((Read-Reply $token) -ne "ACK $sent") { throw "Transfer stopped at $sent" }
            Write-Progress -Activity "E850 upload: $Name" -PercentComplete (100 * $sent / $length)
        }
        if ((Read-Reply $token 180) -ne 'DONE') { throw 'Board SHA256 verification failed' }
    } finally { $stream.Dispose(); Write-Progress -Activity "E850 upload: $Name" -Completed }
}

try {
    $serial.Open()
    # Preserve boot/login output for diagnostics and let the console settle.
    Send-Command ''
    $warmup = [Diagnostics.Stopwatch]::StartNew()
    while ($warmup.Elapsed.TotalMilliseconds -lt 600) {
        Receive-SerialText
        Start-Sleep -Milliseconds 20
    }
    $token = New-Token
    Send-Command ('printf "\n%s %s-%s\n" "{0}" "$(uname -m)" "$(id -u)"' -f $token)
    $identity = Read-Reply $token 15
    if ($identity -ne 'aarch64-0') { throw "Expected root shell on aarch64 Linux; received: $identity" }
    Write-Host "Connected: $Port, aarch64 Linux, root."
    if ($CheckOnly) { return }
    if ($UpdateClientOnly) {
        $token = New-Token
        Send-Command ('if [ -s /root/e850-agent/{1} ] && [ -x /root/e850-agent/arm64-runtime/lib/ld-linux-aarch64.so.1 ]; then state=OK; else state="ERROR existing model or runtime missing"; fi; printf "\n%s %s\n" "{0}" "$state"' -f $token, $modelName)
        if ((Read-Reply $token) -ne 'OK') { throw 'Existing model/runtime check failed' }
    }
    foreach ($name in ($names + 'receive.py')) {
        $file = Join-Path $Folder $name
        if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() -ne $manifest.$name.sha256) {
            throw "SHA256 mismatch: $name. Regenerate manifest using prepare.py."
        }
    }
    foreach ($name in $names) { Send-File $name }
    $token = New-Token
    $installArgument = '--full'
    if ($UpdateClientOnly) { $installArgument = '--client-only' }
    Write-Host "Selected model: $modelName"
    $command = ': >/var/tmp/e850-agent-install.log; systemd-run --collect --unit=e850-agent-install /bin/sh -c ''exec >/var/tmp/e850-agent-install.log 2>&1; /bin/sh /root/e850-agent/install.sh {1} {2}; install_rc=$?; echo E850_INSTALL_EXIT=$install_rc; exit "$install_rc"'' >/dev/null 2>&1; printf "\n%s STATUS-%s\n" "{0}" "$?"' -f $token, $installArgument, $modelName
    Send-Command $command
    if ((Read-Reply $token) -ne 'STATUS-0') { throw 'Could not start install service; inspect systemctl status e850-agent-install' }
    Write-Host 'Upload verified. Waiting for the board model to start and answer...'
    $installTimer = [Diagnostics.Stopwatch]::StartNew()
    $ready = $false
    $lastReport = 0
    while ($installTimer.Elapsed.TotalSeconds -lt 600) {
        $token = New-Token
        $poll = 'last=$(tail -n 1 /var/tmp/e850-agent-install.log 2>/dev/null); case "$last" in E850_INSTALL_EXIT=0) state=READY;; E850_INSTALL_EXIT=*) state=FAILED;; *) state=RUNNING;; esac; printf "\n%s %s\n" "{0}" "$state"' -f $token
        Send-Command $poll
        $reply = Read-Reply $token
        if ($reply -eq 'READY') { $ready = $true; break }
        if ($reply -eq 'FAILED') {
            $token = New-Token
            Send-Command ('python3 -c ''import base64; from pathlib import Path; print("{0} LOG " + base64.b64encode(Path("/var/tmp/e850-agent-install.log").read_bytes()[-3000:]).decode())''' -f $token)
            $logReply = Read-Reply $token
            if ($logReply.StartsWith('LOG ')) {
                Write-Host ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($logReply.Substring(4))))
            }
            throw 'Board install failed. See the log above.'
        }
        if ($installTimer.Elapsed.TotalSeconds -ge ($lastReport + 15)) {
            $lastReport = [int]$installTimer.Elapsed.TotalSeconds
            Write-Host "Waiting for board model check: $lastReport seconds..."
        }
        Start-Sleep -Seconds 2
    }
    if (-not $ready) { throw 'Install is still running. Open PuTTY and run: tail -f /var/tmp/e850-agent-install.log' }
    if ($Model -eq 'accurate') {
        Write-Host 'READY. Open PuTTY and run: e850-agent-start --benchmark-files && e850-files'
    } else {
        Write-Host 'READY. Open PuTTY and run: e850-agent-start'
    }
} finally { $serial.Dispose() }
