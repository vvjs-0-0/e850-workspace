# E850 Android 가위바위보 실습

Android 10을 유지한 E850-96에서 받은 DenseNet 모델을 CPU로 실행하는 실습 앱이다.
OS, 커널, 부트로더, 파티션을 변경하지 않는다. Google Play 서비스가 필요하지 않으며,
앱에 INTERNET 권한이 없어 사진을 네트워크로 전송하지 않는다.

## 확인한 환경과 검증 범위

- 보드 UART: Android 10, 커널 `4.14.113-07642-gb9bd6460f267`, 부팅 완료.
- Android ABI: `arm64-v8a,armeabi-v7a,armeabi`.
- APK는 확인된 ARM64 환경만 대상으로 하여 불필요한 다른 ABI 라이브러리를 제외했다.
- Android 카메라 HAL에 ID 0이 등록됨. 실제 센서 식별과 프레임 수신은 아직 미검증.
- APK 빌드와 APK 서명을 PC에서 확인함. USB 전송 후 보드에서 원본 해시 일치와 `pm install`의 `Success`를 확인함.
- 실물 보드 앱에서 `E850_RPS_SELF_TEST_OK`를 확인함. 회색 합성 입력 한 장의 CPU 추론은 33.317615 ms.
  이는 인식 정확도나 카메라 포함 실시간 FPS의 측정 결과가 아니다.
- 현재 ADB 장치 목록이 비어 있고 보드의 `/sys/class/udc`도 비어 있음.
  컨트롤러 `13600000.dwc3`의 Device Tree `dr_mode`는 `host`임을 UART로 확인했다.
  Micro-USB 데이터 케이블을 뺀 상태로 보드를 완전히 껐다 켠 뒤 USB 허브·메모리를 인식했다.
  USB 메모리로 APK를 전송하여 설치했으며, 컨트롤러 이름을 임의로 `setprop`에 넣지 않았다.

## 모델

모델은 사용자가 제공한 `실습파일.zip`의 `RPS_PreTrained_DenseNet.tflite` 그대로다.
모델과 원래 예제의 권리는 원 작성자에게 있으며 외부 공개나 재배포 권한은 별도 확인한다.

- 크기: 27,915,552 bytes
- SHA-256: `cb82776a4f8fdadb9b40bfbac5e90e62756dde1d19a065bd60dae0da29b8dee7`
- 입력: float32 `[1,64,64,3]`, RGB, 픽셀값 0~255.
- 출력: float32 `[1,3]`, 예제 기준 라벨 순서는 가위/바위/보.
- 모델 내부에서 `/255`, mean `[0.485,0.456,0.406]` 차감,
  std `[0.229,0.224,0.225]` 나눗셈을 수행한다. 앱에서 중복 정규화하지 않는다.
- 원래 Python 예제는 `cvtColor` 결과를 `resize(frame, ...)`로 덮어써 BGR을 전달했다.
  이 앱은 RGB를 전달한다. 실제 학습의 채널 순서와 라벨 정확성은 실물 사진으로 검증해야 한다.
- 이 파일을 QAT/INT8 모델이라고 가정하지 않는다. 현재 입출력은 float32이다.

## 설치

ADB로 설치하는 경우 USB–UART 선과 별도로 보드 Micro-USB 데이터 연결과 Windows ADB 드라이버가 필요하다.
압축을 푼 폴더에서 `install-and-check.cmd`를 실행하면 ADB 연결과 E850 하드웨어 이름을
확인한 뒤 APK를 설치하고 실행 로그를 표시한다. 여러 Android 기기가 연결돼 있으면 중단한다.
`platform-tools`는 Google 공식 배포본이며 포함된 NOTICE를 유지한다.

ADB가 인식되지 않으면 이 스크립트는 설치하지 않고 종료한다. UART는 OS 확인에 계속 쓸 수 있다.
다른 전송 방법으로 APK를 보드에 복사한 경우 패키지 설치는 Android의 설치 화면 또는
권한이 허용된 Android 셸에서 수행할 수 있다. 임의의 플래시나 파티션 쓰기는 필요하지 않다.

현재 확인한 host 설정을 유지하면서 USB 메모리로 설치할 수도 있다. PC에서
`E850-RPS-Android.apk`를 USB 메모리에 복사한 뒤 보드 USB-A 포트에 꽂는다.
UART의 `ls /storage`로 실제 마운트 위치를 확인한 후 아래 경로의 `<볼륨ID>`를 바꾼다.
기존 USB 메모리를 포맷할 필요는 없다.

```text
cp /storage/<볼륨ID>/E850-RPS-Android.apk /data/local/tmp/E850-RPS-Android.apk
pm install -r /data/local/tmp/E850-RPS-Android.apk
am start -n kr.e850.rps/.MainActivity
logcat -d -s E850RPS:I AndroidRuntime:E
```

위 명령은 Android 보드 셸에서 실행한다. PC PowerShell 명령이 아니다.
경로나 접근 권한 오류가 나면 실제 결과를 확인하고 다음 단계를 결정한다.

## 사용

1. 앱 시작 시 회색 합성 이미지로 모델 로딩과 CPU 추론을 시험한다.
   `E850_RPS_SELF_TEST_OK`는 런타임 동작 확인이며 인식 정확도 확인이 아니다.
2. `사진 선택 후 인식`에서 손 사진을 고른다. 사진은 길이가 최대 1024픽셀이 되도록
   제한해서 읽고, EXIF 방향을 적용한 뒤 64×64 RGB로 줄인다.
3. `Android 카메라 인식 확인`은 HAL에 등록된 카메라 ID를 표시한다.
4. `카메라에서 한 장 촬영`은 사용자 카메라 권한 허용 후 Camera2 JPEG 캡처를 시도한다.
   HAL에 ID가 있어도 실제 센서 전원·초기화·MIPI 수신이 실패하면 촬영은 실패할 수 있다.
   촬영 시 미리보기는 제공하지 않는다. 연속 실시간 추론은 다음 개발 단계다.
   DVS 센서와 일반 RGB 카메라는 입력 형식이 다르며, DVS 이벤트를 RGB 모델에 바로 넣을 수 없다.

앱은 모델 생성·추론·해제를 같은 백그라운드 스레드에서 수행한다. 모델 버퍼는 재사용하며,
CPU 스레드는 우선 2개로 고정했다. 추론 시간은 입력 준비와 화면 출력 시간을 제외한다.
카메라가 없는 상황에도 사진 파일 추론은 사용할 수 있다.

HDMI/입력 장치가 없어도 ADB에서 앱을 실행하고 초기 자가검사 로그를 읽을 수 있다.
사진 선택과 카메라 권한 승인은 실제 Android 화면 및 입력 장치가 필요하다.

## 소스 빌드

Android Studio에서 이 폴더를 연다. JDK 17, Gradle 8.13, Android Gradle Plugin 8.13.2,
Android SDK Platform 36, Build Tools 35.0.0을 사용한다. 실행 최소 OS는 Android 10(API 29)이다.
별도로 `.local` 폴더에 실습용 debug keystore를 생성한다:

```text
keytool -genkeypair -keystore .local/debug.keystore -storepass android -alias androiddebugkey -keypass android -dname "CN=E850 RPS Debug" -keyalg RSA -keysize 2048 -validity 3650
```

`.local` 폴더는 먼저 만들고, `gradlew.bat :app:assembleDebug`로 빌드한다.
공개 배포용 앱이 아닌 로컬 실습용 debug APK다. 소스에 포함된 모델은 공개 저장소에 올리지 않는다.

## 기술 근거

- https://developers.google.com/edge/litert/android
- https://developer.android.com/build/releases/agp-8-13-0-release-notes
- 모델 FlatBuffer 자체의 입출력 정보와 첫 3개 연산을 확인함.
