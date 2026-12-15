"""Switch the E850-96 to USB-A host mode for a test or until stopped."""

import fcntl
import os
from pathlib import Path
import signal
import struct
import sys
import time


CONTROLLER = Path("/sys/bus/platform/devices/13600000.usb")
UDC_STATE = Path("/sys/class/udc/13600000.dwc3/state")
USB_DEVICES = Path("/sys/bus/usb/devices")
GET_CHIPINFO = 0x8044B401
GET_LINEHANDLE = 0xC16CB403
SET_LINE_VALUES = 0xC040B409
OUTPUT_ACTIVE_LOW = 0x06


def request_line(bank, offset, flags):
    for chip in sorted(Path("/dev").glob("gpiochip*")):
        with chip.open("rb", buffering=0) as device:
            info = bytearray(68)
            fcntl.ioctl(device, GET_CHIPINFO, info)
            _, label, line_count = struct.unpack("<32s32sI", info)
            if label.rstrip(b"\0") != bank.encode():
                continue
            if line_count <= offset:
                raise RuntimeError(f"{chip} has no {bank}-{offset} line")
            # The initial logical value is zero, so output requests start off.
            request = bytearray(364)
            struct.pack_into("<I", request, 0, offset)
            # The flags follow the full array of 64 GPIO offsets.
            struct.pack_into("<I", request, 256, flags)
            struct.pack_into("<32sI", request, 324, b"e850-usb-mode", 1)
            fcntl.ioctl(device, GET_LINEHANDLE, request)
            return struct.unpack_from("<i", request, 360)[0]
    raise RuntimeError(f"GPIO bank {bank} was not found")


def usb_pc_detected(wait_seconds):
    deadline = time.monotonic() + wait_seconds
    while True:
        state = UDC_STATE.read_text().strip()
        if state in {"addressed", "configured", "suspended"}:
            print(f"USB device state: {state}. Keeping COM6 mode.")
            return True
        if time.monotonic() >= deadline:
            print(f"USB device state after {wait_seconds}s: {state}. No PC enumeration detected.")
            return False
        time.sleep(0.5)


def set_vbus(fd, enabled):
    fcntl.ioctl(fd, SET_LINE_VALUES, struct.pack("<B63x", enabled))


def stop_host(signum, frame):
    raise SystemExit(0)


def main(hold=False):
    role = CONTROLLER / "id"
    session = CONTROLLER / "b_sess"
    state = CONTROLLER / "state"
    original_id = role.read_text().strip()
    original_session = session.read_text().strip()
    print(f"Original role: {state.read_text().strip()}, id={original_id}, b_sess={original_session}")
    if original_id != "1" or original_session not in {"0", "1"}:
        raise RuntimeError("Expected the controller to start in device mode")

    vbus = request_line("gpa3", 5, OUTPUT_ACTIVE_LOW)
    try:
        session.write_text("0\n")
        role.write_text("0\n")
        host_state = state.read_text().strip()
        print(f"USB role: {host_state}")
        if host_state != "a_host":
            raise RuntimeError("Controller did not enter host mode")

        set_vbus(vbus, 1)
        print("USB-A VBUS enabled")
        time.sleep(6)
        for device in sorted(USB_DEVICES.iterdir()):
            if (device / "idVendor").is_file():
                vendor = (device / "idVendor").read_text().strip()
                product = (device / "idProduct").read_text().strip()
                print(f"{device.name} {vendor}:{product}")
        for line in Path("/proc/bus/input/devices").read_text().splitlines():
            if "kbd" in line or "keyboard" in line.lower():
                print(line)
        if hold:
            print("USB-A host mode will stay active until the service stops")
            while True:
                signal.pause()
        time.sleep(34)
    finally:
        try:
            set_vbus(vbus, 0)
        finally:
            os.close(vbus)
            role.write_text(original_id + "\n")
            session.write_text(original_session + "\n")
            print(f"Restored USB role: {state.read_text().strip()}")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop_host)
    option = sys.argv[1:]
    if option == ["--check-connected"]:
        if not usb_pc_detected(wait_seconds=0):
            raise SystemExit("Install from an active COM6 session.")
    elif option == ["--auto"]:
        if not usb_pc_detected(wait_seconds=10):
            main(hold=True)
    else:
        main(hold=option == ["--hold"])
