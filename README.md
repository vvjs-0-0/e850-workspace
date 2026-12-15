# E850-96 개발 환경

Debian 12 ARM64와 5.10.157-e850-prep 커널에서 작업한 카메라, HDMI, USB, 오디오, 음성 인식과 자연어 Bash 도구를 보관한다. 기존 보드를 다른 PC에서 사용할 때는 플래시를 다시 할 필요가 없다.

## 다른 Windows PC에서 시작하기

1. 이 비공개 저장소를 짧은 경로에 복제한다. 예를 들어 `C:\e850`을 사용한다.
2. Releases의 PC 환경에서 e850-pc.7z.001부터 .007까지 모두 같은 폴더에 받는다. 복호화 키는 기존 PC에서 별도 경로로 가져온다. 키는 저장소와 릴리스에 포함되지 않는다.
3. PC-ASSETS.sha256으로 각 조각을 확인하고 7-Zip 또는 반디집에서 .001을 열어 저장소 루트에 푼다. 기존 파일은 건너뛰어 최신 소스를 유지한다. outputs와 work가 각각 한 단계만 있어야 한다.
4. Debian이 설치된 기존 보드를 USB 데이터 케이블로 연결한다. 장치 관리자에서 새 COM 번호를 확인한다. PuTTY 등 다른 직렬 콘솔을 닫은 뒤 저장소 루트 PowerShell에서 실행한다.

~~~powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\outputs\e850-agent\Start-E850Analysis.ps1 -NaturalShell -Port COM6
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
