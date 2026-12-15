#!/bin/sh
set -eu

if [ "$(id -u)" != 0 ] || ! systemctl is-active --quiet e850-onboard-audio.service; then
    echo "Run as root on the E850-96 with onboard audio active." >&2
    exit 1
fi

scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
cat >"$scratch/recorder" <<'PYTHON'
#!/usr/bin/python3
import datetime
import json
import os
from pathlib import Path
import select
import signal
import socket
import struct
import subprocess
import tempfile
import time
import wave


HEADSET_INPUT = "AUD3004X Headset Input"
EVENT = struct.Struct("@llHHi")
EV_KEY = 1
KEY_MEDIA = 226
MICROPHONE = "hw:ExynosMadera,110"
RECORDINGS = Path("/var/lib/e850-headset-recorder")
RUNTIME = Path("/run/e850-headset-recorder")
MIC_CONTROLS = (
    ("INP_SEL_L", "AMIC_L ADC_L"),
    ("INP_SEL_R", "AMIC_L ADC_R"),
    ("DMIC Bias", "0"),
    ("DMIC1 DMIC1 On", "0"),
    ("DMIC2 DMIC2 On", "0"),
    ("ADCL Mixer MIC3L Switch", "1"),
    ("ADCR Mixer MIC3R Switch", "1"),
    ("MIC3 MIC3 On", "1"),
    ("ADC Left Gain", "200"),
    ("ADC Right Gain", "200"),
    ("ABOX NSRC4", "UAIF0"),
    ("ABOX SIFM4", "WDMA"),
    ("ABOX VPCMIN_DAI0_A", "WDMA4"),
)


def headset_device():
    for entry in sorted(Path("/sys/class/input").glob("event*")):
        try:
            name = (entry / "device/name").read_text().strip()
        except FileNotFoundError:
            continue
        if name == HEADSET_INPUT:
            return Path("/dev/input") / entry.name
    raise FileNotFoundError(f"{HEADSET_INPUT} is unavailable")


def start_recording():
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    fd, name = tempfile.mkstemp(prefix=f"headset-{timestamp}-", suffix=".wav.part", dir=RECORDINGS)
    os.close(fd)
    pending = Path(name)
    try:
        child = subprocess.Popen(
            ["arecord", "-N", "-q", "-D", MICROPHONE, "-t", "wav", "-f", "S16_LE",
             "-r", "48000", "-c", "2", "--period-size=960", "--buffer-size=3840", name],
            stdin=subprocess.DEVNULL,
        )
    except OSError:
        pending.unlink()
        raise
    print(f"Recording started: {pending.name}")
    return child, pending


def has_complete_audio(path):
    try:
        with wave.open(str(path), "rb") as recording:
            frames = recording.getnframes()
            if frames == 0:
                return False
            recording.setpos(frames - 1)
            return len(recording.readframes(1)) == recording.getnchannels() * recording.getsampwidth()
    except (EOFError, OSError, wave.Error):
        return False


def finish_recording(child, pending):
    if child.poll() is None:
        child.send_signal(signal.SIGINT)
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
    if has_complete_audio(pending):
        output = pending.with_suffix("")
        pending.rename(output)
        print(f"Recording saved: {output}")
        return output
    elif not pending.exists() or pending.stat().st_size <= 44:
        pending.unlink(missing_ok=True)
        print("Recording ended without audio")
    else:
        print(f"Incomplete recording: {pending}")


def publish_state(state, started=None, message=""):
    temporary = RUNTIME / "status.tmp"
    temporary.write_text(json.dumps({"state": state, "started": started, "message": message}))
    temporary.replace(RUNTIME / "status.json")


def finish_and_publish(recording):
    output = finish_recording(*recording)
    if output is None:
        publish_state("error", message="저장할 녹음이 없어요.")
    else:
        publish_state("idle", message=f"저장됨 · {output.name}")


def monitor(device):
    running = True

    def stop(_signum, _frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    pressed = False
    recording = None
    with device.open("rb", buffering=0) as stream, socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as control:
        socket_path = RUNTIME / "control.sock"
        socket_path.unlink(missing_ok=True)
        control.bind(str(socket_path))
        publish_state("idle")
        print(f"Waiting for headset button on {device}")
        try:
            while running:
                if recording and recording[0].poll() is not None:
                    finish_and_publish(recording)
                    recording = None
                ready, _, _ = select.select([stream, control], [], [], 0.25)
                if not running or not ready:
                    continue
                action = control.recv(16) if control in ready else None
                if stream in ready:
                    data = stream.read(EVENT.size)
                    if len(data) != EVENT.size:
                        raise OSError("Headset input disconnected")
                    _, _, event_type, code, value = EVENT.unpack(data)
                    if (event_type, code) == (EV_KEY, KEY_MEDIA):
                        if value == 1:
                            pressed = True
                        elif value == 0 and pressed:
                            pressed = False
                            if action is None:
                                action = b"stop" if recording else b"start"
                if action == b"stop" and recording:
                    finish_and_publish(recording)
                    recording = None
                elif action == b"start" and recording is None:
                    try:
                        recording = start_recording()
                    except OSError as error:
                        print(f"Could not start recording: {error}")
                        publish_state("error", message="녹음을 시작하지 못했어요.")
                    else:
                        publish_state("recording", started=time.monotonic())
        finally:
            socket_path.unlink(missing_ok=True)
            (RUNTIME / "status.json").unlink(missing_ok=True)
            if recording:
                finish_recording(*recording)


def main():
    device = headset_device()
    for name, value in MIC_CONTROLS:
        subprocess.run(["amixer", "-q", "-D", "hw:ExynosMadera", "cset", f"name='{name}'", value],
                       check=True)
    monitor(device)


if __name__ == "__main__":
    main()
PYTHON

cat >"$scratch/gui" <<'GUI'
#!/usr/bin/python3
import ctypes
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time


RUNTIME = Path("/run/e850-headset-recorder")
RECORDINGS = Path("/var/lib/e850-headset-recorder")
UI = """<interface>
  <requires lib="gtk+" version="3.20"/>
  <object class="GtkWindow" id="window">
    <property name="title">이어셋 녹음기</property>
    <property name="icon-name">audio-input-microphone</property>
    <property name="default-width">500</property>
    <child>
      <object class="GtkBox">
        <property name="orientation">vertical</property>
        <property name="spacing">16</property>
        <property name="margin">24</property>
        <child>
          <object class="GtkLabel" id="state">
            <property name="xalign">0</property>
            <attributes><attribute name="scale" value="1.35"/><attribute name="weight" value="bold"/></attributes>
          </object>
        </child>
        <child>
          <object class="GtkBox">
            <property name="spacing">8</property>
            <child>
              <object class="GtkButton" id="start">
                <property name="label">녹음 시작</property>
                <style><class name="suggested-action"/></style>
              </object>
            </child>
            <child>
              <object class="GtkButton" id="stop">
                <property name="label">녹음 중지</property>
              </object>
            </child>
          </object>
        </child>
        <child><object class="GtkSeparator"/></child>
        <child>
          <object class="GtkLabel">
            <property name="label">저장된 녹음</property>
            <property name="xalign">0</property>
          </object>
        </child>
        <child>
          <object class="GtkBox">
            <property name="spacing">8</property>
            <child>
              <object class="GtkComboBoxText" id="files">
                <property name="hexpand">True</property>
              </object>
            </child>
            <child>
              <object class="GtkButton" id="play"><property name="label">재생</property></object>
            </child>
          </object>
        </child>
        <child>
          <object class="GtkLabel" id="notice">
            <property name="xalign">0</property>
            <property name="wrap">True</property>
            <style><class name="dim-label"/></style>
          </object>
        </child>
      </object>
    </child>
  </object>
</interface>"""

Pointer = ctypes.c_void_p
String = ctypes.c_char_p
Integer = ctypes.c_int
WidgetCallback = ctypes.CFUNCTYPE(None, Pointer, Pointer)
TimerCallback = ctypes.CFUNCTYPE(Integer, Pointer)


def bind(library, name, result, *args):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = args
    return function


class RecorderWindow:
    def __init__(self):
        gtk = ctypes.CDLL("libgtk-3.so.0")
        gobject = ctypes.CDLL("libgobject-2.0.so.0")
        glib = ctypes.CDLL("libglib-2.0.so.0")
        if not bind(gtk, "gtk_init_check", Integer, Pointer, Pointer)(None, None):
            raise RuntimeError("XFCE 화면에 연결할 수 없어요.")
        builder = bind(gtk, "gtk_builder_new_from_string", Pointer, String, ctypes.c_ssize_t)(UI.encode(), -1)
        get_widget = bind(gtk, "gtk_builder_get_object", Pointer, Pointer, String)
        self.widgets = {name: get_widget(builder, name.encode())
                        for name in ("window", "state", "notice", "start", "stop", "files", "play")}
        if not all(self.widgets.values()):
            raise RuntimeError("녹음기 화면을 불러오지 못했어요.")
        self.set_text = bind(gtk, "gtk_label_set_text", None, Pointer, String)
        self.set_button = bind(gtk, "gtk_button_set_label", None, Pointer, String)
        self.set_sensitive = bind(gtk, "gtk_widget_set_sensitive", None, Pointer, Integer)
        self.clear_files = bind(gtk, "gtk_combo_box_text_remove_all", None, Pointer)
        self.add_file = bind(gtk, "gtk_combo_box_text_append_text", None, Pointer, String)
        self.select_file = bind(gtk, "gtk_combo_box_set_active", None, Pointer, Integer)
        self.selected_file = bind(gtk, "gtk_combo_box_get_active", Integer, Pointer)
        self.main = bind(gtk, "gtk_main", None)
        self.quit = bind(gtk, "gtk_main_quit", None)
        self.player = None
        self.files = []
        self.directory_stamp = None
        self.message = ""
        self.callbacks = []

        connect = bind(gobject, "g_signal_connect_data", ctypes.c_ulong,
                       Pointer, String, WidgetCallback, Pointer, Pointer, Integer)
        for name, event, handler in (
            ("window", b"destroy", self.close),
            ("start", b"clicked", self.start),
            ("stop", b"clicked", self.stop),
            ("play", b"clicked", self.play),
            ("files", b"changed", self.selection_changed),
        ):
            callback = WidgetCallback(handler)
            self.callbacks.append(callback)
            connect(self.widgets[name], event, callback, None, None, 0)
        self.timer = TimerCallback(self.refresh)
        bind(glib, "g_timeout_add", ctypes.c_uint, ctypes.c_uint, TimerCallback, Pointer)(
            250, self.timer, None)
        bind(gtk, "gtk_widget_show_all", None, Pointer)(self.widgets["window"])
        self.refresh(None)

    def send(self, action):
        self.message = ""
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as control:
                control.settimeout(0.2)
                control.sendto(action, str(RUNTIME / "control.sock"))
        except OSError:
            self.message = "녹음 서비스에 연결할 수 없어요."

    def start(self, *_):
        self.send(b"start")

    def stop(self, *_):
        self.send(b"stop")

    def play(self, *_):
        if self.player is not None:
            self.stop_player()
            return
        index = self.selected_file(self.widgets["files"])
        if 0 <= index < len(self.files):
            self.message = ""
            try:
                self.player = subprocess.Popen(
                    ["aplay", "-q", "-D", "hw:ExynosMadera,1", "--period-size=960",
                     "--buffer-size=3840", str(self.files[index])],
                    stdin=subprocess.DEVNULL,
                )
            except OSError:
                self.message = "WAV 재생을 시작하지 못했어요."

    def stop_player(self):
        if self.player is None:
            return
        if self.player.poll() is None:
            self.player.terminate()
            try:
                self.player.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.player.kill()
                self.player.wait()
        self.player = None

    def close(self, *_):
        self.stop_player()
        self.quit()

    def selection_changed(self, *_):
        self.message = ""

    def refresh_files(self):
        try:
            stamp = RECORDINGS.stat().st_mtime_ns
            if stamp == self.directory_stamp:
                return
            dated_files = [(path.stat().st_mtime_ns, path) for path in RECORDINGS.glob("headset-*.wav")]
        except OSError:
            return
        self.directory_stamp = stamp
        files = [path for _, path in sorted(dated_files, reverse=True)]
        if files == self.files:
            return
        combo = self.widgets["files"]
        index = self.selected_file(combo)
        selected = self.files[index] if 0 <= index < len(self.files) else None
        newest_changed = files[:1] != self.files[:1]
        self.files = files
        self.clear_files(combo)
        for path in self.files:
            self.add_file(combo, path.name.encode())
        index = self.files.index(selected) if selected in self.files and not newest_changed else 0
        self.select_file(combo, index if self.files else -1)

    def refresh(self, _):
        try:
            status = json.loads((RUNTIME / "status.json").read_text())
        except (OSError, ValueError):
            status = None
        if self.player is not None:
            result = self.player.poll()
            if result is not None:
                self.player = None
                if result:
                    self.message = "재생에 실패했어요. 이어셋 출력을 확인해 주세요."
        self.refresh_files()
        recording = status is not None and status["state"] == "recording"
        if recording:
            self.stop_player()
            elapsed = max(0, int(time.monotonic() - status["started"]))
            heading = f"녹음 중   {elapsed // 60:02d}:{elapsed % 60:02d}"
        elif status is not None:
            heading = "재생 중" if self.player else "녹음 대기"
        else:
            heading = "녹음 서비스 연결 대기"
        message = self.message or (status or {}).get("message", "")
        if status is None and not message:
            message = "보드의 root XFCE 세션에서 실행해 주세요." if os.geteuid() else "녹음 서비스가 준비되면 시작할 수 있어요."
        self.set_text(self.widgets["state"], heading.encode())
        self.set_text(self.widgets["notice"], message.encode())
        self.set_sensitive(self.widgets["start"], status is not None and not recording and self.player is None)
        self.set_sensitive(self.widgets["stop"], recording)
        self.set_sensitive(self.widgets["files"], bool(self.files) and self.player is None)
        self.set_sensitive(self.widgets["play"], not recording and self.selected_file(self.widgets["files"]) >= 0)
        self.set_button(self.widgets["play"], ("재생 중지" if self.player else "재생").encode())
        return 1


if __name__ == "__main__":
    try:
        RecorderWindow().main()
    except (OSError, RuntimeError) as error:
        sys.exit(str(error))
GUI

cat >"$scratch/desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Headset Recorder
Name[ko]=이어셋 녹음기
Exec=/usr/local/bin/e850-headset-recorder-gui
Icon=audio-input-microphone
Terminal=false
Categories=AudioVideo;Audio;Recorder;
DESKTOP

cat >"$scratch/service" <<'SYSTEMD'
[Unit]
Description=E850-96 headset button recorder
Requires=e850-onboard-audio.service
After=e850-onboard-audio.service

[Service]
Type=simple
ExecStart=/usr/bin/python3 -u /usr/local/bin/e850-headset-recorder
StateDirectory=e850-headset-recorder
StateDirectoryMode=0700
RuntimeDirectory=e850-headset-recorder
RuntimeDirectoryMode=0700
UMask=0077
Restart=on-failure
RestartSec=2s
KillMode=mixed

[Install]
WantedBy=multi-user.target
SYSTEMD

python3 -c 'import pathlib,sys; [compile(p.read_bytes(), str(p), "exec") for p in map(pathlib.Path, sys.argv[1:])]' "$scratch/recorder" "$scratch/gui"
install -m 0755 "$scratch/recorder" /usr/local/bin/e850-headset-recorder
install -m 0755 "$scratch/gui" /usr/local/bin/e850-headset-recorder-gui
install -m 0644 "$scratch/service" /etc/systemd/system/e850-headset-recorder.service
install -d /usr/local/share/applications
install -m 0644 "$scratch/desktop" /usr/local/share/applications/e850-headset-recorder.desktop
systemctl daemon-reload
systemctl enable e850-headset-recorder.service
systemctl restart e850-headset-recorder.service
journalctl -u e850-headset-recorder.service -n 5 --no-pager
