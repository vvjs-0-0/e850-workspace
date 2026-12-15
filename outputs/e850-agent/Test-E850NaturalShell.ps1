param(
    [switch]$SkipModel,
    [switch]$Board,
    [ValidatePattern('^COM[1-9][0-9]*$')][string]$Port = 'COM6',
    [ValidateRange(1, 32)][int]$Threads = 8,
    [string]$ReportPath = (Join-Path $PSScriptRoot 'test-artifacts/natural-shell-report.json')
)

$ErrorActionPreference = 'Stop'
$errors = $null
$launcher = [Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot 'Start-E850Analysis.ps1'), [ref]$null, [ref]$errors)
if ($errors) { throw $errors[0] }
foreach ($function in $launcher.FindAll({ param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] }, $false)) {
    if ($function.Name -in 'Connect-BoardSerial', 'Read-BoardLine', 'Find-LocalModelPort', 'Start-LocalModel') {
        . ([scriptblock]::Create($function.Extent.Text))
    }
}
$implementationPath = Join-Path $PSScriptRoot 'E850-NaturalShell.ps1'
. ([scriptblock]::Create([IO.File]::ReadAllText($implementationPath, [Text.Encoding]::UTF8)))
$casesPath = Join-Path $PSScriptRoot 'natural-shell-cases.json'
$cases = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($casesPath, [Text.Encoding]::UTF8))

# These only test byte-for-byte forwarding. Commands are not run by the mock.
$literalCases = @(
    'pwd', 'cd ..', 'cd -', 'ls', 'ls -lh', 'ls -la', 'stat file', 'file file',
    'find . -name "*.log"', 'locate report.csv', 'command -v python3', 'cat file', 'less file',
    'head -n 5 file', 'tail -n 30 file', 'tail -f file', 'grep -nR timeout logs', 'rg timeout logs',
    'sort names', 'uniq -c names', 'wc -l file', 'cut -d , -f 2 report.csv', 'awk ''{print $1}'' file',
    "sed -n '1,5p' file", 'printf "%s\n" one two | xargs echo', 'touch file', 'mkdir -p reports/week',
    'ln -s report.csv link.csv', 'cp report.csv backup/', 'mv old.csv new.csv', 'rm -- test.txt',
    'rmdir temp', 'rsync -a source/ backup/', 'df -h /', 'du -sh .', 'free -h', 'lsblk', 'findmnt /',
    'ps -ef', 'pgrep -a arecord', 'top', 'kill -TERM "$pid"', 'jobs -l', 'bg %1', 'fg %1',
    'nohup sleep 20 &', 'wait "$pid"', 'systemctl is-active ssh', 'systemctl status ssh',
    'systemctl start example.service', 'systemctl stop example.service', 'systemctl restart example.service',
    'journalctl -k -b -n 20', 'dmesg | tail -20', 'lsusb', 'lspci', 'lscpu', 'v4l2-ctl --list-devices',
    'arecord -l', 'aplay -l', 'ip -br address', 'ss -lntp', 'ping -c 1 127.0.0.1',
    'curl --head http://localhost:8080', 'wget -O sample http://localhost:8080/sample',
    'ssh localhost', 'scp report.csv localhost:/tmp/', 'whoami', 'id', 'chmod u+x test.sh',
    'chown user:group test.sh', 'sudo -n true', 'tar -czf logs.tar.gz logs', 'gzip log', 'zip out.zip log',
    'unzip -l out.zip', 'sha256sum report.csv', 'apt policy v4l-utils', 'dpkg -s v4l-utils', 'uname -a',
    'hostname', 'uptime', 'date', 'grep ERROR audio-check.log > errors.txt', 'echo hello >> note.txt',
    'cat missing 2> error.log', 'cd /tmp && pwd', 'test -e file || touch file', 'echo "$(pwd)"',
    'value=first; printf "%s\n" "$value" # comment'
)

$fake = [pscustomobject]@{ Pending = [Collections.Generic.Queue[string]]::new(); Written = '' }
$fake | Add-Member ScriptMethod Write {
    param([string]$line)
    $this.Written = $line
    $marker = [regex]::Match($line, 'E850B-[a-f0-9]{32}').Value
    if (-not $marker) { throw 'Command was not framed.' }
    $this.Pending.Enqueue($line + "`r`n$marker BE")
    $this.Pending.Enqueue("GIN`r`n$marker END 0`r`n")
}
$fake | Add-Member ScriptMethod ReadExisting {
    if ($this.Pending.Count) { return $this.Pending.Dequeue() }
    return ''
}

$literalResults = foreach ($source in $literalCases) {
    try {
        $parsed = Get-E850ShellInput $source
        if ($parsed.Mode -ne 'bash' -or $parsed.Text -cne $source) { throw 'Input was rewritten or misrouted.' }
        $result = Invoke-E850TypedBash $fake @{Buffer = ''} $parsed.Text 6>$null
        $wire = [regex]::Match($fake.Written, "printf %s '([A-Za-z0-9+/=]+)'")
        $received = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($wire.Groups[1].Value))
        if ($received -cne $source -or $result.Code -ne 0) { throw 'Bash source changed during transfer.' }
        @{command = $source; passed = $true}
    } catch { @{command = $source; passed = $false; error = $_.Exception.Message} }
}
$literalPassed = @($literalResults | Where-Object { $_.passed }).Count
Write-Host "Literal forwarding: $literalPassed/$($literalResults.Count)"

$report = [ordered]@{
    date_utc = [DateTime]::UtcNow.ToString('o')
    implementation_sha256 = (Get-FileHash -LiteralPath $implementationPath).Hash
    cases_sha256 = (Get-FileHash -LiteralPath $casesPath).Hash
    literal_forwarding = $literalResults
    natural_planning = @()
    board_fixture = @{status = 'not_run'}
}
$failed = $literalPassed -ne $literalResults.Count
$model = $null
$serial = $null
try {
    if (-not $SkipModel) {
        $logs = Join-Path ([IO.Path]::GetTempPath()) ('e850-shell-benchmark-' + [guid]::NewGuid().ToString('N'))
        [void][IO.Directory]::CreateDirectory($logs)
        $model = Start-LocalModel (Join-Path $PSScriptRoot 'windows-runtime/llama-server.exe') `
            (Join-Path $PSScriptRoot 'Qwen3.5-4B-Q4_K_M.gguf') 'e850-analysis' 18088 $logs
        foreach ($case in $cases.natural) {
            $timer = [Diagnostics.Stopwatch]::StartNew()
            $row = @{id = $case.id; prompt = $case.prompt; passed = $false; plan = $null; output = ''}
            try {
                $plan = Get-E850NaturalPlan $case.prompt $cases.context $model.Port
                $row.plan = $plan
                $mapped = ConvertTo-E850BashCommand $plan
                $row.output = if ($mapped.Draft) { $mapped.Draft } else { $mapped.Message }
                if ($plan.action -cnotin $case.actions) { throw "Unexpected action: $($plan.action)" }
                if ($plan.action -eq 'clarify' -and -not $mapped.Message) { throw 'No clarification question was produced.' }
                foreach ($pattern in $case.requires) {
                    if ($row.output -cnotmatch $pattern) { throw "Missing expected argument or behavior: $pattern" }
                }
                foreach ($pattern in $case.forbids) {
                    if ($row.output -cmatch $pattern) { throw "Unexpected argument or behavior: $pattern" }
                }
                $row.passed = $true
            } catch { $row.error = $_.Exception.Message; $failed = $true }
            $row.seconds = [Math]::Round($timer.Elapsed.TotalSeconds, 3)
            $report.natural_planning += $row
            if ($row.passed) { Write-Host "PASS $($case.id) ($($row.seconds) s)" }
            else { Write-Host "FAIL $($case.id) ($($row.seconds) s): $($row.error) | $($row.output)" }
        }
        $naturalPassed = @($report.natural_planning | Where-Object { $_.passed }).Count
        Write-Host "Natural planning: $naturalPassed/$($cases.natural.Count)"
    }
    if ($Board) {
        try {
            $serial = Connect-BoardSerial
            $serial.Encoding = [Text.Encoding]::UTF8
            $state = @{Buffer = ''}
            $null = Get-E850ShellContext $serial $state
            $syntaxFailures = 0
            $syntaxChecked = 0
            foreach ($row in $report.natural_planning) {
                if ($row.plan.action -ne 'shell' -or -not $row.plan.command) { continue }
                $source = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($row.plan.command))
                $syntax = Invoke-E850Bash $serial $state ('command bash -n -c "$(builtin printf %s ''{0}'' | command base64 -d)"' -f $source)
                $syntaxChecked++
                $row.bash_syntax = @{passed = $syntax.Code -eq 0; output = $syntax.Output}
                if ($syntax.Code -ne 0) { $syntaxFailures++; $failed = $true }
            }
            $report.board_fixture.syntax_checked = $syntaxChecked
            $report.board_fixture.syntax_failed = $syntaxFailures
            if ($syntaxChecked) { Write-Host "Board Bash syntax: $($syntaxChecked - $syntaxFailures)/$syntaxChecked" }
            $fixture = @'
(
set -eu
fixture=$(mktemp -d /tmp/e850-bash-check.XXXXXX)
trap 'rm -rf -- "$fixture"' EXIT
cd -- "$fixture"
test "$(pwd)" = "$fixture"
mkdir -p logs backup unpacked
printf '%s\n' first ERROR last > logs/input.log
ls -a | grep -qx logs
test "$(find . -type f -name '*.log')" = './logs/input.log'
test "$(tail -n 2 logs/input.log | grep ERROR)" = ERROR
test "$(printf '%s\n' a b a | sort | uniq -c | awk '/a$/ { print $1 }')" = 2
cp -- logs/input.log backup/copy.log
mv -- backup/copy.log backup/renamed.log
cmp -- logs/input.log backup/renamed.log
touch -- test.sh
chmod 600 test.sh
chmod u+x test.sh
test "$(stat -c %a test.sh)" = 700
tar -czf fixture.tar.gz logs
tar -xzf fixture.tar.gz -C unpacked
cmp -- logs/input.log unpacked/logs/input.log
rm -- backup/renamed.log
test ! -e backup/renamed.log
printf '%s\n' 'Board fixture passed: cd, pwd, ls, find, tail, grep, sort, uniq, awk, cp, mv, chmod, tar, pipeline, redirection.'
)
'@
            $status = Invoke-E850TypedBash $serial $state $fixture
            if ($status.Code -ne 0) { throw "Board fixture exited with status $($status.Code)." }
            $report.board_fixture.status = 'passed'
        } catch {
            $report.board_fixture.status = 'failed'
            $report.board_fixture.error = $_.Exception.Message
            $failed = $true
            Write-Host "Board fixture: $($_.Exception.Message)"
        }
    }
} finally {
    if ($serial) { $serial.Dispose() }
    if ($model -and -not $model.Process.HasExited) { Stop-Process -InputObject $model.Process }
    [void][IO.Directory]::CreateDirectory((Split-Path -Parent ([IO.Path]::GetFullPath($ReportPath))))
    [IO.File]::WriteAllText($ReportPath, (ConvertTo-Json $report -Depth 10), [Text.UTF8Encoding]::new($false))
    Write-Host "Report: $ReportPath"
}
if ($failed) { exit 1 }
