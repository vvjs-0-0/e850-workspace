# 외부 소프트웨어

- E850 bring-up 소스와 fbmini: https://github.com/philipdekim-OnD01/e85096-dvs-bringup/tree/97cdaf49ee364d7d524e89ec75cb83cd9b7a84c1 . 원본 주석과 라이선스 표기를 `sources/` 아카이브에 보존했다.
- Linux 벤더 커널: https://gitlab.com/Linaro/96boards/e850-96/kernel/-/tree/3b6b9ca5103485746684be1921bc01c0c04c8420 . 소스 캐시는 작업 폴더 `work/linux-prep/kernel-3b6b9ca51034.tar.gz`에 있다. 커널 COPYING/SPDX 표기를 따른다.
- AOSP Clang: https://android.googlesource.com/platform/prebuilts/clang/host/linux-x86/+/refs/heads/master-kernel-build-2022/clang-r450784e/ . 컴파일러와 라이선스는 WSL `~/e850-linux-prep/clang-r450784e/`, 다운로드 캐시는 `work/linux-prep/`에 있다.
- libusb 1.0.30 Windows DLL: https://github.com/libusb/libusb/releases/tag/v1.0.30 . LGPL-2.1-or-later. 라이선스는 `windows/LIBUSB-COPYING.txt`, 소스는 https://github.com/libusb/libusb/archive/refs/tags/v1.0.30.tar.gz 에서 받을 수 있다.
- TensorFlow Lite Runtime 2.14.0: https://pypi.org/project/tflite-runtime/2.14.0/ . Apache-2.0 표기는 원본 휠의 dist-info에 보존되어 있다. 원본 소스는 https://github.com/tensorflow/tensorflow/tree/v2.14.0 이다.
- Debian 12 패키지: 이미지의 `/usr/share/doc/*/copyright`에 패키지별 라이선스가 있다.
- RPS_PreTrained_DenseNet.tflite: 사용자가 제공한 수업 파일에서 가져왔다. 모델을 공개 재배포할 권한은 확인하지 않았으며, 이 묶음은 사용자의 로컬 실습용이다.
