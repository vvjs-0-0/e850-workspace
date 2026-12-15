from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import zipfile

workspace = Path(__file__).resolve().parents[2]
kit = workspace / "outputs/e850-linux-kit"
for cache in kit.rglob("__pycache__"):
    if cache.resolve().is_relative_to(kit.resolve()):
        for p in cache.glob("*.pyc"):
            p.unlink()
        if not any(cache.iterdir()):
            cache.rmdir()

def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        while b := f.read(4 * 1024 * 1024):
            h.update(b)
    return h.hexdigest()

expected = {
    "boot-linux510-candidate.img": "9e1ca39d0c92b015aec098bec871f2ed822f64d6b83acd27c89d88cf21ecaef8",
    "rootfs-bookworm-lk32-candidate.simg": "1e8528b5300f59107c5136a7ac9281c7525a7d12aef8cce56a579cf535bff1dc",
}
for name, digest in expected.items():
    assert sha(kit / "images" / name) == digest, f"Copy mismatch: {name}"

run = json.loads((kit / "validation/rps-arm64-self-test.json").read_text(encoding="utf-8"))
baseline = (0.23538211, 0.013979391, 0.7506385)
delta = max(abs(run["scores"][name] - value) for name, value in zip(("scissors", "rock", "paper"), baseline))
assert delta < 1e-6
manifest = {
    "checked_at_kst": datetime.now(timezone(timedelta(hours=9))).isoformat(),
    "scope": "Offline Linux preparation; board disconnected; no flashing",
    "bringup_commit": "97cdaf49ee364d7d524e89ec75cb83cd9b7a84c1",
    "kernel_commit": "3b6b9ca5103485746684be1921bc01c0c04c8420",
    "kernel_release": "5.10.157-e850-prep",
    "clang_prebuilts_commit": "9f759dee5cdc5f85d076c642a192f6a9232f7058",
    "clang_version": "r450784e / 14.0.7",
    "debian_version": "12.15 bookworm arm64",
    "arm64_modules_checked": 144,
    "unit_tests_passed": 12,
    "image_files": {name: {"bytes": (kit / "images" / name).stat().st_size, "sha256": digest} for name, digest in expected.items()},
    "expanded_rootfs_sha256": "c95a0e8f608285549adc1be4e1ddf9568001df3cb45897eee052b4de03d1ccf1",
    "rootfs_fsck_passed": True,
    "sparse_max_fill_bytes": 33554432,
    "rps_arm64_emulation_passed": True,
    "rps_gray_score_max_difference_from_android_board": delta,
    "physical_boot_tested": False,
    "physical_camera_tested": False,
    "windows_usb_transport_tested": False,
    "android_backup_obtained": False,
    "android_restore_embedded": False,
    "wifi_firmware_included": False,
    "files_flushed_to_board": False,
}
(kit / "validation/manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
files = sorted(p for p in kit.rglob("*") if p.is_file() and p.name != "SHA256SUMS.txt")
(kit / "SHA256SUMS.txt").write_text("".join(f"{sha(p)}  {p.relative_to(kit).as_posix()}\n" for p in files), encoding="utf-8")
archive = workspace / "outputs/E850-Linux-Preparation.zip"
with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=5) as z:
    for p in sorted(kit.rglob("*")):
        if p.is_file():
            z.write(p, p.relative_to(kit.parent).as_posix())
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
print(json.dumps({"archive": str(archive), "archive_bytes": archive.stat().st_size,
                  "archive_sha256": sha(archive), "kit_files": len(files) + 1,
                  "physical_boot_tested": False}, indent=2))
