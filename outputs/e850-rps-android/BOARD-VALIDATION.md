# E850 Android 실물 보드 검증 기록

확인일: 2026년 11월 4일 KST. 사용자가 UART를 통해 실행하고 제공한 실제 출력에 근거한다.
보드 로그의 `01-14` 시각은 보드 자체 시계이므로 확인일로 해석하지 않는다.

## 확인한 결과

| 항목 | 결과 |
| --- | --- |
| 보드 OS | Android 10 유지 |
| 커널 | 4.14.113-07642-gb9bd6460f267 |
| ABI | arm64-v8a, armeabi-v7a, armeabi |
| APK 원본 해시 대조 | HASH_OK |
| APK 설치 | pm install: Success |
| 앱 실행 | Status: ok, LaunchState: COLD |
| 카메라 등록 정보 조회 | ID 0, Camera2 hardware level 1 |
| 모델 실행 | E850_RPS_SELF_TEST_OK |
| 합성 입력 1장 CPU 추론 | 33.317615 ms |

## 실행 로그 발췌

```text
HASH_OK
Success
INSTALL_DONE

Starting: Intent { cmp=kr.e850.rps/.MainActivity }
Status: ok
LaunchState: COLD
Activity: kr.e850.rps/.MainActivity
TotalTime: 1531
WaitTime: 1534
Complete

I E850RPS : ID 0 / hardware level 1
I E850RPS : E850_RPS_SELF_TEST_OK scores=[0.23538211, 0.013979391, 0.7506385] inference_ms=33.317615
RUN_DONE
```

## 해석 범위

회색 합성 이미지를 입력하여 모델이 보드의 CPU에서 실행되고 유효한 점수를 반환함을 확인했다.
출력 점수는 가위/바위/보 라벨 순서다. 회색 입력에서 가장 큰 값이 보였다는 사실을
실제 손 모양 인식 성공이나 75% 정확도로 해석하지 않는다.

33.3 ms는 해당 입력 한 번의 추론 시간이다. 첫 초기화·카메라 캡처·전처리·화면 출력을
포함하지 않는다. 장시간 평균·최악 지연 시간·실시간 FPS·온도 변화는 측정하지 않았다.

카메라 HAL에 장치가 등록된 사실은 확인했지만, 실제 센서 모델 식별·사진 수신·분류 정확도는
아직 검증하지 않았다. 아래 실제 촬영 시도는 시간 초과로 실패했다.

## 실제 촬영 실패 조사

같은 확인일에 앱의 JPEG 단독 촬영을 시도했으나 15초 안에 프레임이 도착하지 않았다.
사용자가 제공한 UART 로그에서 다음 Android 카메라 HAL/서비스 오류를 확인했다.

```text
ExynosCameraBufferSupplier: Failed to getBuffer. ret -22
ExynosCamera: m_setSrcBuffer fail, pipeId(0), ret(-38)
ExynosCameraMCPipe: [PIPE_FLITE] inputFrameQ wait timeout
ExynosCameraMCPipe: m_putbuffer fail, ret(-110)
ExynosCamera: m_waitShotDone: wait timeout
Camera3-Stream: getBuffer: wait for output buffer return timed out after 8000ms (max_buffers 8)
```

이 로그는 앱이 JPEG를 받지 못했으며 HAL 내부의 버퍼 처리와 대기가 실패했음을 보여 준다.
다만 커널 드라이버, 센서 연결, HAL 구성, 앱의 촬영 방식 중 무엇이 최초 원인인지는
이 출력만으로 확정할 수 없다. 모델의 합성 입력 추론 성공과 구분해서 평가한다.
다음 단계는 기본 카메라 앱의 미리보기도 같은 방식으로 실패하는지 확인하는 것이다.

## USB 전송에서 확인한 조건

실행 중 Device Tree의 USB `dr_mode`는 `host`였으며 `/sys/class/udc`는 비어 있었다.
Micro-USB 데이터 케이블을 뺀 상태로 보드를 완전히 껐다 켜자 USB 허브와 USB 메모리가 나타났다.
Android의 public 볼륨으로 마운트된 USB 메모리에서 APK를 읽어 `/data/local/tmp`로 복사하고,
원본 SHA-256과 일치할 때만 설치했다. Android OS·커널·부트로더 이미지는 교체하지 않았다.
