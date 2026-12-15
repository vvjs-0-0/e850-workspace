# E850-96 개발 환경

Debian 12 ARM64와 5.10.157-e850-prep 커널에서 작업한 카메라, HDMI, USB, 오디오, 음성 인식과 자연어 Bash 도구를 보관한다. 기존 보드를 다른 PC에서 사용할 때는 플래시를 다시 할 필요가 없다.

## 다른 Windows PC에서 시작하기

1. 이 비공개 저장소를 짧은 경로에 복제한다. 예를 들어 `C:\e850`을 사용한다.
2. PC 환경 릴리스에서 e850-pc.7z.001부터 .007까지 모두 같은 폴더에 받는다. 복호화 키는 기존 PC에서 별도 경로로 가져온다. 키는 저장소와 릴리스에 포함되지 않는다. [PC 환경 릴리스](https://github.com/vvjs-0-0/e850-workspace/releases/tag/pc-20261215)
3. PC-ASSETS.sha256으로 각 조각을 확인하고 7-Zip 또는 반디집에서 .001을 열어 빈 폴더에 푼다. 아래 복원 도구가 해시를 검사하고 누락된 파일만 채운다. 압축을 푼 폴더 바로 아래에 outputs와 work가 있어야 한다.
4. Debian이 설치된 기존 보드를 USB 데이터 케이블로 연결한다. 장치 관리자에서 새 COM 번호를 확인한다. PuTTY 등 다른 직렬 콘솔을 닫은 뒤 저장소 루트 PowerShell에서 실행한다.

~~~powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\transfer\Restore-PC.ps1 -Parts C:\parts -Unpacked C:\unpacked
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\outputs\e850-agent\Start-E850Analysis.ps1 -NaturalShell -Port COM6
~~~

첫 명령은 최초 복원 시 한 번만 실행한다. C:\parts는 분할 파일 7개를 내려받은 폴더, C:\unpacked는 압축을 푼 폴더로 바꾼다. GitHub CLI로 로그인했다면 아래 명령으로 분할 파일 다운로드와 무결성 확인을 먼저 진행할 수 있다.

~~~powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\transfer\Restore-PC.ps1 -Download -Parts C:\parts
~~~

Qwen3.5-4B는 Windows에서 구동하고 보드의 실제 Bash에서 명령을 실행한다. 직접 입력한 명령은 root로 실행되므로 내용을 확인한다. 종료는 /quit이다. PC만 바뀌는 경우 USB UART 어댑터와 OS 재설치는 필요 없다.

## 구성

- outputs/e850-linux-kit에는 커널 빌드, 이미지 검증, 원본 출처와 설정이 있다. work/e850-linux-upstream의 모듈, 장치 트리와 도구는 philipdekim-OnD01/e85096-dvs-bringup 커밋 97cdaf49ee364d7d524e89ec75cb83cd9b7a84c1 기준이다. 원본의 대용량 자료와 과거 문서는 암호화 묶음의 sources/bringup-97cdaf49.tar에서 확인할 수 있다.
- work의 ABOX 패치와 빌드 스크립트는 초기화 순서, 메모리, IPC, 절전 문제를 다룬다. outputs/e850-board-session에는 카메라와 헤드셋 녹음 도구가 있다. 이어폰 버튼 코드 226을 눌렀다 떼면 녹음을 시작하고 다음에 떼면 저장한다.
- outputs/e850-xfce, e850-audio, e850-tools에는 보드 설치 스크립트가 있다. e850-stt는 인식 도구, e850-agent는 PC 및 보드 에이전트, e850-rps-android는 초기 Android 앱이다.
- 하위 README는 시점별 실험 기록이다. 초기 Debian sparse 이미지와 여러 실험 부팅 이미지를 보관한다. IMAGES.sha256은 PC에 저장된 파일 기준이다. 부팅 이미지에는 보드 고유 Android 복구 사본이 포함될 수 있다. 다른 보드에 그대로 쓰지 않는다.
- 빌드용 원본 커널과 Clang 다운로드 캐시는 암호화 묶음에 보존한다. WSL 홈과 out 빌드 트리 자체는 포함하지 않는다. 재빌드 시 outputs/e850-linux-kit/scripts의 prepare-sources.sh와 build-kernel.sh를 확인한다. 커널 패치별 빌드의 전제 조건은 work/build-e850-abox-32m.sh에 있다.

## 백업의 범위

PC 묶음은 보드 최초 설치 이미지와 PC에 남은 개발 자료다. 보드에서 설치 후 바뀐 사용자 영역은 별도로 확보해야 한다. 부팅 중인 Debian 파일 백업은 동일 시점의 전체 eMMC 복제본이 아니다. Git에 키, 디스크 이미지나 개인 파일을 직접 커밋하지 않는다. 암호화된 자료도 외부에 공개하지 않는다.

## 현재 보드 별도 백업

녹음과 패키지 설치 등 쓰기 작업을 마친 뒤 Debian 루트 셸에서 다른 프로그램을 종료하고 PuTTY를 닫는다. Windows PowerShell에서 실행한다.

~~~powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\transfer\Backup-Board.ps1 -Port COM6
~~~

부팅 파티션 mmcblk0p15와 루트 mmcblk0p24의 위치를 확인한 뒤 보드의 /var/tmp 아래에 임시 보관한다. PACK은 압축 진행량(MiB)이다. PC에서 각 파일의 SHA-256이 일치한 뒤에만 보드에 생성한 스테이징 파일을 지운다. 전송 단계에서 끊기면 기존 프로세스가 종료된 후 같은 명령에 -Id와 출력된 20자리 ID를 추가한다. 압축 자체가 실패하면 해당 폴더의 tar.log를 확인하고 새 ID로 시작한다.

기본 결과는 저장소 상위 폴더의 migration/private/board-ID에 저장된다. VERIFIED.txt와 boot.img, debian.tar.gz, 설치 패키지, 서비스와 커널 목록을 확인한다. 이 폴더의 평문 자료에는 시스템 설정이 포함되므로 Git에 추가하지 않는다.

부팅 파티션과 루트 파일시스템만 대상으로 한다. 마운트된 외장 저장소, 가상 파일시스템, 임시 파일, 시스템 로그, SSH 키, 네트워크 연결 프로필, 개인 녹음 등은 제외한다. 실제 제외 목록은 transfer/board.py에 있다. debian.tar.gz는 파일 단위 백업이므로 fastboot flash userdata에 입력하면 안 된다.

2026-12-15 실물에서 부팅 파티션 100 MiB와 Debian 루트 파일을 복사하고 SHA-256을 확인했다. Debian 백업에 5.10.157-e850-prep 모듈 144개, Calliope 펌웨어 4개, E850 서비스·설정 파일 6개가 들어 있다. 보드 릴리스의 세 조각을 내려받아 BOARD-ASSETS.sha256과 대조한 뒤 PC 환경과 같은 키로 압축을 푼다. Debian 아카이브는 Linux에서 권한, 소유자, 심볼릭 링크와 확장 속성을 보존해 다룬다. [보드 백업 릴리스](https://github.com/vvjs-0-0/e850-workspace/releases/tag/board-83b19a0520b84e45930a)
