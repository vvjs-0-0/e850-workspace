@echo off
setlocal
set "ADB=%~dp0platform-tools\adb.exe"
if not exist "%ADB%" (
  echo ERROR: platform-tools\adb.exe is missing. Extract the whole package first.
  pause
  exit /b 1
)
"%ADB%" devices -l
"%ADB%" get-state >nul 2>nul
if errorlevel 1 (
  echo ERROR: Connect exactly one authorized E850 ADB device before installation.
  pause
  exit /b 1
)
"%ADB%" shell getprop ro.hardware | findstr /i "exynos850" >nul
if errorlevel 1 (
  echo ERROR: The connected device has not been identified as exynos850. Nothing installed.
  pause
  exit /b 1
)
"%ADB%" install -r "%~dp0E850-RPS-Android.apk"
if errorlevel 1 (
  echo ERROR: APK installation failed.
  pause
  exit /b 1
)
"%ADB%" shell am start -n kr.e850.rps/.MainActivity
if errorlevel 1 (
  echo ERROR: Could not start the app.
  pause
  exit /b 1
)
timeout /t 12 /nobreak >nul
"%ADB%" logcat -d -s E850RPS:I AndroidRuntime:E
echo.
echo E850_RPS_SELF_TEST_OK means the model ran, not that its accuracy was validated.
pause
