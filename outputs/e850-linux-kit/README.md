# E850-96 Linux 5.10 + Debian 12 준비 묶음

준비 시작: 2026-11-04 KST. 최종 검사: 2026-11-05 KST.
사용자가 Android 유지 방침을 바꾸고 제공한 강의 매뉴얼의 Linux 환경으로 진행하도록 요청하여 준비했다.

**보드를 분리한 상태에서 만든 후보 이미지와 도구다. 사용자 보드의 부팅·카메라 동작은 아직 시험하지 않았다.**
원래 Android 이미지의 백업도 아직 없다. 이 폴더를 실행하거나 열기만 해서 플래시되는 기능은 없다.

## 사용한 기준

- 수업 자료: `E850_Linux.Bringup.Realtime.Vision.v01.20261102 (2).html`, 4·22~27장.
- 공식 개발 기록: <https://github.com/philipdekim-OnD01/e85096-dvs-bringup/blob/main/docs/E85096-LINUX510-BOOT.md>
- 공식 상태: <https://github.com/philipdekim-OnD01/e85096-dvs-bringup/blob/main/docs/BRINGUP_STATUS.md>
- 공개 bring-up 소스: `97cdaf49ee364d7d524e89ec75cb83cd9b7a84c1`.
- Linaro 벤더 커널: `android-exynos-5.10-linaro`, `3b6b9ca5103485746684be1921bc01c0c04c8420`, Linux 5.10.157.
- 컴파일러: AOSP `clang-r450784e`, Clang 14.0.7.
- 사용자 공간: Debian 12 bookworm ARM64. Raspberry Pi용 OS 이미지를 쓰지 않는다.
- LK/BL31 부트로더는 기존 것을 유지한다. U-Boot 전환 방식은 이번 준비 범위에 넣지 않았다.

## 폴더

- `images/`: 빌드·검사 후 저장한 후보 이미지. 이름에 `candidate`가 붙는다.
- `validation/`: 빌드 기록, ARM64 모델 실행 결과, 이미지 구조와 파일 시스템 검사 결과.
- `rps/`: 수업 모델과 Linux용 가위바위보 실행 코드.
- `wheels/`: SHA-256을 확인한 TensorFlow Lite Runtime 2.14.0 ARM64/x86_64 휠.
- `windows/`: Windows 전용 `fbmini.exe`, libusb, 연결 조회·시리얼 도구.
- `scripts/`: 빌드·이미지 검사·Android 백업 도구.
- `sources/bringup-97cdaf49.tar`: 정확한 커밋의 공개 원본 소스. 쉘 파일의 CRLF는 준비 스크립트가 LF로 바꾼다.

큰 커널 소스·컴파일러 다운로드 캐시는 같은 작업 폴더의 `work/linux-prep/`에 있다.
실제 Linux 빌드 디렉터리는 Ubuntu의 `~/e850-linux-prep/`다.
기존 `~/e85096-dvs-bringup` Fork 작업 폴더는 수정하지 않았다.

## 다음에 보드를 연결하면 할 순서

### 1. Android 원본 백업

처음에는 Android로 부팅해서 백업한다. USB 메모리를 보드에서 쓰려면 이전에 확인한 대로
Micro-USB 데이터 선을 빼고 별도 전원과 UART를 연결한 상태로 부팅한다.
USB를 PC에 연결했을 때 `scripts/backup-android.sh`를 USB 루트에 복사한 뒤 보드에 꽂는다.
USB UUID는 다시 조회한다. 이전에 확인한 값은 `1C8A-2557`이지만 바뀔 수 있다.

Windows PowerShell 예시(USB UUID를 확인한 뒤):

```powershell
.\windows\Read-Serial.ps1 -Port COM5 -Seconds 120 -Command "su 0 sh /mnt/media_rw/1C8A-2557/backup-android.sh /mnt/media_rw/1C8A-2557" -SaveTo .\android-backup-progress.txt
```

백업이 120초 안에 끝나지 않아도 보드의 작업은 계속될 수 있다. 완료 여부와 USB 파일을 확인한다.
스크립트는 이름으로 찾은 boot, super, recovery, dtbo, vbmeta, misc를 USB로 읽어서 백업하고,
압축 해제한 내용의 SHA-256을 원본과 비교한다. 파일명은 `boot.img.gz`, `super.img.gz` 등이다.
**userdata는 포함하지 않으므로 개인 파일은 따로 복사해야 한다.**
이 구형 커널에서 장애가 보고된 boot0/boot1 읽기는 하지 않는다. 부트로더도 수정하지 않는다.

백업 폴더를 PC로 복사하고 다시 검사한다:

```bash
python3 scripts/verify-backup.py /path/to/e850-android-backup-DATE
```

검사가 통과하면 원래 boot 백업을 initramfs에 넣고 부트 이미지를 다시 만든다:

```bash
mkdir -p ~/e850-linux-prep/backup
cp /path/to/verified-backup/boot.img.gz ~/e850-linux-prep/backup/mmcblk0p15.img.gz
sudo bash ~/e850-linux-prep/scripts/build-bootimg.sh root=PARTLABEL=userdata
```

현재 후보 이미지에 원본 Android 복구 이미지가 들어 있는지는 `validation/images.json`에서
`android_restore_embedded` 항목으로 확인한다. 실제 전환 전에는 이 값을 true로 만들고 다시 검사한다.
`restore-android`는 boot 복원 도구이며, Debian으로 덮어쓴 userdata의 개인 파일까지 복원해 주지는 않는다.

### 2. LK fastboot 연결과 복구 경로 확인

이때는 보드 Micro-USB 데이터 선을 PC에 연결한다. 장치 관리자에서 부트로더 장치와 드라이버를 확인한다.
`windows/Show-Connections.ps1`은 연결 상태를 조회하기만 한다.

```powershell
.\windows\fbmini.exe getvar max-download-size
```

이 명령의 실제 성공은 아직 확인하지 않았다. Windows에서 libusb가 장치를 열려면 호환되는
USB 드라이버가 필요하다. 장치가 안 보일 때 다른 USB 장치의 드라이버를 임의로 바꾸지 않는다.
WSL의 Linux `fbmini`도 빌드되어 있지만, WSL에서 USB를 쓰려면 별도의 USB 전달 설정이 필요하다.

공식 기록에서 일반 fastboot의 추가 getvar 조회와 `fastboot boot`가 멈춘 사례가 있다.
이번 준비에는 보드가 연결되면 자동으로 플래시하는 기능이나 재시도 루프를 넣지 않았다.

### 3. 이미지 검사 후 전환

```bash
python3 scripts/verify-images.py --boot images/boot-linux510-candidate.img
python3 scripts/verify-images.py --sparse images/rootfs-bookworm-lk32-candidate.simg
```

실제 전환은 검증된 백업, boot/userdata 파티션 이름·크기, fastboot 연결을 확인한 뒤 진행한다.
userdata 기록은 Android 사용자 데이터를 덮어쓴다. 사용 파일은 **32 MiB FILL로 분할한**
`rootfs-bookworm-lk32-candidate.simg`다. 비교 검사한 분할 전 원본은 WSL의
`~/e850-linux-prep/images/rootfs.simg`에 보관했다.
실제 기록 명령은 연결 상태를 확인하는 다음 작업에서 확정한다.

### 4. Linux 첫 부팅과 카메라

매뉴얼의 현재 구성에서 UART는 커널 로그용이다. Linux 로그인은 Micro-USB의 **별도 ACM 시리얼 포트**다.
Windows가 새 COM 번호를 줄 수 있으므로 기존 UART COM5와 구별한다.
이 Linux 구성의 USB-A 키보드·마우스와 Windows USB 네트워크는 검증하지 않았다.
ACM 접속이 되면 다음을 확인한다:

```sh
uname -r
cat /sys/devices/system/cpu/online
systemctl status e850-hdmi --no-pager
modprobe fimc-is
modprobe is-cis-ov5647
dmesg | tail -60
ov5647-cap.py --live -n 200 -b 8
```

칩 ID `0x5647`, VC0 프레임 수신, HDMI 영상을 실제로 확인한다.
소스의 시험 기록에 있는 55~63 fps는 교수님 측 실측이며 이번 사용자 보드의 결과가 아니다.
`cpuidle.off=1`과 MCT/하드락업 모듈 제외는 공식 운영 조건을 유지했다.

첫 연결에서 기본 계정 `e850`의 실습 비밀번호를 `passwd e850`로 바꾼다.
Wi-Fi 펌웨어는 아직 없으며, 사용자 보드 Android super 백업에서 추출해야 한다.

## 가위바위보 실행

이미지에는 `/opt/e850-rps/`와 `e850-rps` 명령이 포함된다.

```sh
e850-rps --self-test
e850-rps --image /path/to/hand.jpg
e850-rps --raw /tmp/ov5647_0.raw --width 640 --height 480 --save-rgb /tmp/hand.png
e850-rps --capture --save-rgb /tmp/hand.png
```

RAW 파일은 CSI 전송의 10비트 packed 형식이 아니라, 매뉴얼의 DMA가 저장하는 **픽셀당 16비트 LE, BGGR** 형식이다.
전처리는 Bayer 2×2 셀을 RGB 한 픽셀로 바꾸고 블랙 레벨·감마를 적용한다.
학습 데이터와 실제 영상의 색·노출 차이가 있으므로 손 사진에 대한 정확도는 실물로 확인해야 한다.
`--capture`는 매뉴얼의 leader/VC0 도구를 이용해 한 장을 받은 뒤 인식한다. 연속 실시간 추론은 아직 구현하지 않았다.
모델 내부에 정규화가 있으므로 입력은 RGB float32 0~255를 넣고, 외부에서 다시 255로 나누지 않는다.

ARM64 에뮬레이션의 회색 입력 점수는 이전 Android 실물 결과와 일치했다.
에뮬레이션 실행 시간은 E850의 성능이나 실제 손 인식 정확도를 나타내지 않는다.

## 다시 빌드하기

Ubuntu 22.04에서 이 폴더로 이동한 뒤 실행한다:

```bash
bash scripts/bootstrap-host.sh
bash scripts/prepare-sources.sh
bash scripts/build-kernel.sh
python3 scripts/make-wsl-builders.py
sudo bash ~/e850-linux-prep/scripts/build-rootfs.sh
sudo bash ~/e850-linux-prep/scripts/build-bootimg.sh root=PARTLABEL=userdata
python3 ~/e850-linux-prep/bringup/tools/linux510/resparse.py ~/e850-linux-prep/images/rootfs.simg ~/e850-linux-prep/images/rootfs-lk32.simg
```

`make-wsl-builders.py`는 ARM64용 busybox 사용, 크로스 strip, ARM64 debootstrap/QEMU 실행,
가위바위보 패키지 설치를 반영한 로컬 빌드 스크립트를 생성한다.
`build-kernel.sh`는 커널 기본 설정과 벤더 설정을 병합하고 OV5647·bypass·HDMI 패치를 적용한다.
VT/fbcon, DEVTMPFS, SoC DPU include도 켠다. 외부 USB VBUS·CPU hotplug·HDMI 팔레트 모듈을 함께 빌드한다.
`finalize-rootfs.sh`는 이미 생성한 rootfs에 모듈·가위바위보 패키지를 다시 넣어 이미지로 만드는 용도다.

## 배포 범위

원본 Android 백업, Wi-Fi 펌웨어, 비밀번호·키, 수업 모델은 공개 GitHub에 업로드하지 않는다.
이번 작업에서는 GitHub push나 PR 제출을 하지 않았다. Windows libusb는 함께 둔 LGPL 문서와
`THIRD-PARTY.md`를 참고한다.
