# 현재 준비 상태 — 2026-11-05 KST

추가 진행: 이후 이 보드의 Android 백업 6개를 PC에서 검증하고 복구 포함 boot 후보를 별도로 만들었다.
개별 보드의 최신 상태는 `../e850-board-session/README.md`와 그 폴더의 검증 결과를 참고한다.
아래 표와 기본 이미지 파일 설명은 보드 없이 만든 최초 준비 묶음의 기록이다.

**Linux 전환에 필요한 후보 이미지 생성과 PC 검사를 마쳤다. 보드에는 아직 적용하지 않았다.**

| 항목 | 확인 결과 |
| --- | --- |
| 커널 | Linux 5.10.157-e850-prep, Image 46,926,148 바이트 |
| 컴파일러 | 매뉴얼과 같은 Android Clang r450784e / 14.0.7 |
| 모듈 | ARM64 144개, 커널 릴리스 일치 검사 통과 |
| OV5647 | 센서·bypass·CSI/DMA 경로 패치 적용 및 컴파일 |
| HDMI / 콘솔 | DPU 패치, VT/fbcon, Terminus 16×32 폰트 반영 |
| 촬영 도구 ABI | 실제 fimc-is.ko의 DWARF로 메타데이터 오프셋 일치 확인 |
| Debian | 12.15 bookworm ARM64, 3 GiB ext4 생성 |
| 파일 시스템 | e2fsck -fn 검사 통과 |
| boot.img | Android header v2, 섹션 해시·DTB·ARM64 busybox 검사 통과 |
| LK 대응 | sparse FILL 최대 32 MiB, 분할 전후 내용 및 원본 ext4 SHA-256 일치 |
| 가위바위보 | ARM64 에뮬레이션에서 회색 입력 실행, 기존 Android 실물 점수와 일치 |
| 코드 테스트 | RAW 처리·sparse 이미지·백업 검증 12개 통과 |
| Windows 도구 | fbmini.exe 빌드 및 실행 확인, libusb DLL 포함 |

## 후보 파일

- `images/boot-linux510-candidate.img`: 55,435,264 바이트.
- `images/rootfs-bookworm-lk32-candidate.simg`: 458,335,972 바이트. 실제로 펼쳐지는 크기는 3 GiB다.
- 파일별 SHA-256은 `SHA256SUMS.txt`, 근거 검사는 `validation/`에 있다.

## 남은 실제 보드 작업

1. 원래 Android boot·super 등 백업 후 PC에서 해시 확인.
2. 본인 보드의 Android boot 백업을 복구용 initramfs에 넣고 boot 후보를 다시 생성.
3. Windows에서 LK fastboot 장치·드라이버·다운로드 한도 확인.
4. 파티션 이름과 크기를 확인한 뒤 Linux 전환.
5. USB ACM 로그인, HDMI, OV5647 칩 ID·영상 수신 확인.
6. 실제 손 사진 인식과 속도·색상 확인. Wi-Fi는 원본 vendor 펌웨어 추출 후 별도 설정.

현재 `android_restore_embedded=false`다. 원본 Android 백업을 확보하기 전 단계의 후보 이미지이며
복구용 Android 이미지가 들어 있다고 오해하면 안 된다.
실물 부팅·카메라·인식 정확도·Windows USB 전송은 이번 검사로 검증된 항목이 아니다.

WSL 검사 도구 `modinfo`가 `fb` 등 6개 이름에 대해 호스트 커널의 내장 모듈 정보를 우선 읽는 현상이 있었다.
대상 커널 릴리스를 명시한 검사에서는 144개 모두 버전 정보가 정상으로 확인됐다.
