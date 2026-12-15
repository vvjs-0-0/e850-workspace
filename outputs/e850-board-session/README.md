# 이 보드의 전환 준비 상태 — 2026-11-05

## 확인 완료

- Android에서 USB 백업 스크립트가 `BACKUP_COMPLETE`로 종료했다.
- PC로 복사된 boot, recovery, dtbo, vbmeta, super, misc 6개 압축 파일을 전부 압축 해제하며 SHA-256을 대조했다. 모두 원본과 일치했다.
- 백업 위치: `../board-backups/e850-android-backup-20230114-005717/`.
- 원본 boot 전체 104,857,600 바이트를 복구용 `../board-backups/android-stock-boot-20230114-005717.img`로도 확보했다.
- 백업의 `by-name.txt`와 `partitions.txt`에서 boot=`mmcblk0p15`(100 MiB), userdata=`mmcblk0p24`를 확인했다.
- 사용자가 Windows에서 LK 장치에 WinUSB 설치를 완료했다.
- 사용자 제공 `fbmini getvar max-download-size` 결과는 `OKAY805306368`(768 MiB)다. LK와의 명령 통신이 성공했다.
- 실제 기록에 사용할 복구 포함 boot와 32 MiB FILL rootfs의 SHA-256을 2026-11-05에 다시 계산하여 위 검증값과 일치함을 확인했다.
- 2026-11-05 사용자 제공 기록: `rootfs-bookworm-lk32-candidate.simg` 458,335,972 바이트의 전송이 완료되고 `flash:userdata`가 `OKAY`로 종료했다. userdata의 Debian 기록은 성공 응답을 받았다. 실제 부팅 및 파일 시스템 확인은 아직 하지 않았다.
- 2026-11-05 사용자 제공 기록: `boot-linux510-with-restore-candidate.img` 64,927,744 바이트의 전송 및 `flash:boot`가 모두 `OKAY`로 종료했다.
- 첫 부팅 확인: 사용자 HDMI에 Linux 화면이 나타났으며, Windows에서 VID 1D6B/PID 0104 ACM 포트 COM6가 `usbser.inf`로 시작됐다. COM6의 root 자동 로그인 후 `uname -r`은 `5.10.157-e850-prep`, `/etc/os-release`는 Debian GNU/Linux 12 bookworm으로 확인됐다.
- 사용자가 COM6에서 `ignore_loglevel=N`, `dmesg -n 4`를 적용했다. 워치독 프로세스는 중지하지 않았다.
- Linux 실물 `e850-rps --self-test` 성공: 합성 회색 입력, 2스레드, 추론 45.973231 ms, 점수 scissors=0.2353820652 / rock=0.0139793949 / paper=0.7506385446. 이는 손 사진 정확도나 카메라 FPS 측정이 아니다.
- `modprobe fimc-is && modprobe is-cis-ov5647 && ov5647-cap.py -n 3`가 종료돼 `/tmp/ov5647_0.raw`~`_2.raw` 저장을 보고했다. 640x480 BG10, leader/VC0 노드 사용, 각 프레임 flags=0x4000, bytesused=0. helper의 `marker intact: no data` 경고는 없었다. 실제 영상 내용과 센서 칩 ID는 아직 직접 확인하지 않았다.
- 저장 프레임을 `raw10-view.py`로 HDMI 표시했다. RAW min=46, max=107, mean=82.5였고 사용자는 초기 정지 영상 식별이 어렵다고 보고했다. 이후 `ov5647-cap.py --live`로 움직이는 영상과 초점을 확인했으며 사용자가 "잘보임"으로 정상 가시성을 확인했다. 무제한 표시는 `--live -n 0 -b 8`, 종료는 Ctrl+C다. 카메라 실물 FPS 수치와 칩 ID 로그는 아직 받지 않았다.
- 최초 실제 손 시험: 주먹을 요청한 뒤 사용자가 `ov5647-cap.py -n 30 -o /tmp/rps`와 마지막 RAW 추론을 실행했다. 결과 scissors=0.9947339296, rock=0.0022504916, paper=0.0030156402, 추론 35.602731 ms. 사용자는 "가위라는데"라고 오분류를 보고했다. 인식 정확도는 아직 검증되지 않았다. 촬영 시각 860.55~861.03초로 30장은 약 0.5초에 저장됐으므로, 30장만으로 노출 안정화를 보장할 수 없다.
- 입력 처리 차이 확인: RPS RAW 경로는 고정 black=16/white=1023와 gamma를 쓰고, 미리보기/RAW viewer는 자동 밝기 및 grey-world 화이트밸런스를 쓴다. 강의 자료 추출본의 데이터 폴더는 0=scissors, 1=rock, 2=paper로 현재 라벨 순서와 일치한다. 다음 시험은 같은 RAW를 viewer로 표시하고 viewer가 저장한 보정 RGB PPM으로 추론해 입력 처리 차이를 비교한다.
- 후속 주먹 시험: 보정 PPM도 scissors=0.8879858851 / rock=0.0992505401 / paper=0.0127636222로 오분류했다(35.554924 ms). 사용자 HDMI 사진에서 팔이 위, 주먹이 아래로 향하는 장면을 확인했다. PPM을 180도 돌린 뒤에도 scissors=0.9841104746 / rock=0.0156101333 / paper=0.0002793182로 오분류했다(35.269423 ms). 밝기 보정과 180도 회전만으로는 해결되지 않았다.
- 제공된 `실습파일.zip`의 `EX_04_Board_RPS_PreTrained_DenseNet.py`를 다시 읽었다. `processImage`는 `img = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)` 직후 `img = cv2.resize(frame, (IMG_SIZE, IMG_SIZE))`로 덮어쓴다. 즉 원본 RP5 추론은 실제로 BGR을 입력하며 현재 E850 RGB 입력과 다르다. 이것이 학습 당시의 의도인지, 현재 오분류의 원인인지는 미확정이다. 다음 비교는 같은 보정·회전 사진의 R/B를 교환해 원본 RP5의 채널 순서를 재현한다. 라벨 순서는 원본 코드에서도 scissors/rock/paper로 확인됐다.
- 같은 주먹 사진의 180도 회전+BGR 비교도 scissors=0.8608469367 / rock=0.1377160996 / paper=0.0014370392로 실패했다(35.6845 ms). 방향 및 RGB/BGR 교환만으로 문제가 해결되지 않았으므로 전처리 변환을 추가 추측하지 않고 다른 실제 동작(보)의 통제 시험이 필요하다. 한 동작의 점수만으로 클래스 라벨 변경이나 모델 수정은 하지 않는다.

## 이 보드용 새 부트 후보

`boot-linux510-with-restore-candidate.img`

- 크기: 64,927,744 바이트. 100 MiB boot 파티션보다 작다.
- SHA-256: `a8f0387a20413ebc0a156d0863c3589922a6d3667bbb78f0a0fdb00199156d9a`.
- 기존 Linux 후보의 커널·DTB·initramfs 파일을 보존하고, 검증된 이 보드의 Android boot 백업을 `/restore/boot-android10.img.gz`에 추가했다.
- 압축을 푼 복구 이미지의 SHA-256이 원본 Android boot와 일치함을 재확인했다.
- Windows bsdtar로 새 CPIO 아카이브를 별도로 읽어 구조를 확인했다.
- `boot-with-restore-validation.json`에 검사 결과가 있다.

Debian 파일 시스템 후보는 `../e850-linux-kit/images/rootfs-bookworm-lk32-candidate.simg`다.
일반 준비 묶음의 기본 boot 후보는 복구 백업이 없는 최초 산출물이다. 실제 전환에는 이 폴더의 복구 포함 후보를 사용한다.

## 아직 수행하지 않은 작업

- 실제 손 이미지 모델 추론 및 정확도 확인, 센서 칩 ID 로그와 실물 FPS 수치 확보.
- Wi-Fi 펌웨어 추출 및 연결.

원본 Android boot를 복원하는 도구는 userdata까지 복원하지 않는다.
userdata 개인 파일과 boot0/boot1은 이번 백업 범위에 포함되지 않았다.
Debian을 userdata에 기록하면 그 영역의 Android 사용자 데이터가 덮어써진다.
보드 백업과 이 보드용 복구 포함 이미지는 로컬에 보관하며 공개 저장소에 올리지 않는다.

현재 보드는 Debian 12로 부팅됐으며 COM6 root 셸에 접속한 상태다. userdata에는 Debian, boot에는 복구 포함 Linux 이미지가 기록됐다. 카메라 HDMI 실시간 영상과 합성 입력 모델 추론을 확인했으며 실제 손 인식 검증이 남아 있다.
