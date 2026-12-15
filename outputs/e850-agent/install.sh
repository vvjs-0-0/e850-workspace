#!/bin/sh
# The private loader/library tree does not replace Debian's system libraries.
set -eu
cd "$(dirname "$0")"
root=$(pwd)
[ "$(id -u)" = 0 ] || { echo 'Run as root'; exit 1; }
[ "$(uname -m)" = aarch64 ] || { echo 'Expected aarch64 Linux'; exit 1; }
command -v python3 >/dev/null || { echo 'python3 is required'; exit 1; }
model=${2:-Qwen3-0.6B-Q4_K_M.gguf}
case "$model" in
    Qwen3-0.6B-Q4_K_M.gguf) model_sha=ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a ;;
    Qwen3.5-2B-Q4_K_M.gguf) model_sha=aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223 ;;
    Qwen3-1.7B-Q4_K_M.gguf) model_sha=b139949c5bd74937ad8ed8c8cf3d9ffb1e99c866c823204dc42c0d91fa181897 ;;
    *) echo 'Unknown model'; exit 1 ;;
esac
systemctl stop e850-agent-model.service 2>/dev/null || :
if [ "${1:-}" = --client-only ]; then
    [ -s "$model" ] && [ -x arm64-runtime/lib/ld-linux-aarch64.so.1 ] || {
        echo 'Existing model/runtime missing'; exit 1;
    }
else
    printf '%s  %s\n' "$model_sha" "$model" | sha256sum -c -
    tar -xzf arm64-runtime.tar.gz
fi
runtime=$root/arm64-runtime/lib
"$runtime/ld-linux-aarch64.so.1" --library-path "$runtime" "$runtime/llama-server" --version
install -m 755 agent.py /usr/local/bin/e850-agent
mkdir -p /var/lib/e850-agent
cat > /usr/local/bin/e850-agent-start <<'SH'
#!/bin/sh
set -eu
systemctl start e850-agent-model.service
python3 - <<'PY'
import time, urllib.error, urllib.request
for _ in range(180):
    try:
        with urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=2) as r:
            if r.status == 200:
                break
    except (OSError, urllib.error.URLError):
        time.sleep(1)
else:
    raise SystemExit('Model did not start. Run: journalctl -u e850-agent-model -n 30 --no-pager')
PY
exec e850-agent "$@"
SH
chmod 755 /usr/local/bin/e850-agent-start
if [ "$model" = Qwen3-1.7B-Q4_K_M.gguf ]; then
    for module in accurate_file_agent.py file_operations.py file_test_support.py file_plan_holdout.py file_plan_acceptance.py file_agent_cli.py; do
        [ -s "$module" ] || { echo "Missing file module: $module"; exit 1; }
    done
    python3 -m py_compile accurate_file_agent.py file_operations.py file_test_support.py file_plan_holdout.py file_plan_acceptance.py file_agent_cli.py
    cat > /usr/local/bin/e850-files <<'SH'
#!/bin/sh
exec e850-agent-start --files "$@"
SH
    chmod 755 /usr/local/bin/e850-files
fi
cat > /etc/systemd/system/e850-agent-model.service <<UNIT
[Unit]
Description=E850 text agent - $model
After=local-fs.target
[Service]
Type=simple
WorkingDirectory=$root
ExecStart=$runtime/ld-linux-aarch64.so.1 --library-path $runtime $runtime/llama-server -m $root/$model --alias e850-qwen --host 127.0.0.1 --port 8080 -c 4096 -b 128 -ub 32 -t 4 -np 1 -ngl 0 --jinja --reasoning off --cors-origins http://127.0.0.1:8080
Restart=on-failure
RestartSec=5
Nice=5
Environment=LC_ALL=C.UTF-8
UNIT
systemctl daemon-reload
# On-demand service: the recorder and desktop retain memory until this is used.
e850-agent-start --check
if [ "$model" = Qwen3-1.7B-Q4_K_M.gguf ]; then
    e850-agent-start --warm-files
fi
sync
if [ "$model" = Qwen3-1.7B-Q4_K_M.gguf ]; then
    echo 'READY: e850-files | verification: e850-agent-start --benchmark-files'
else
    echo 'READY: e850-agent-start'
fi
