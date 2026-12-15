package kr.e850.rps;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.ImageDecoder;
import android.graphics.Color;
import android.hardware.camera2.CameraAccessException;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CaptureRequest;
import android.media.Image;
import android.media.ImageReader;
import android.graphics.ImageFormat;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.util.Log;
import android.util.Size;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.nio.ByteBuffer;
import java.util.Arrays;
import java.util.Collections;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

public final class MainActivity extends Activity {
    private static final String TAG = "E850RPS";
    private static final int PICK_PHOTO = 10;
    private static final int CAMERA_PERMISSION = 20;
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final AtomicBoolean destroyed = new AtomicBoolean();
    private RpsClassifier classifier; // Access only on worker.
    private TextView status;
    private TextView result;
    private TextView cameraInfo;
    private ImageView picture;
    private Button selectButton;
    private Button captureButton;
    private HandlerThread cameraThread;
    private Handler cameraHandler;
    private CameraDevice camera;
    private CameraCaptureSession cameraSession;
    private ImageReader imageReader;
    private volatile boolean resumed;
    private volatile int cameraGeneration;
    private boolean modelReady;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        buildScreen();
        worker.execute(() -> {
            try {
                classifier = new RpsClassifier(getApplicationContext());
                Bitmap gray = Bitmap.createBitmap(64, 64, Bitmap.Config.ARGB_8888);
                gray.eraseColor(Color.rgb(128, 128, 128));
                RpsClassifier.Result smoke = classifier.classify(gray);
                gray.recycle();
                String details = String.format(Locale.US,
                    "모델 실행 준비 완료 · CPU 2 threads\n입력: 64×64 RGB / float32 / 0~255\n테스트 추론: %.1f ms\n합성 입력 테스트이며 인식 정확도를 뜻하지 않습니다.",
                    smoke.milliseconds);
                Log.i(TAG, "E850_RPS_SELF_TEST_OK scores=" + Arrays.toString(smoke.scores)
                    + " inference_ms=" + smoke.milliseconds);
                ui(() -> { modelReady = true; status.setText(details); selectButton.setEnabled(true); captureButton.setEnabled(true); });
            } catch (Throwable failure) {
                fail("모델 준비 실패", failure);
            }
        });
        inspectCameras();
    }

    private void buildScreen() {
        ScrollView scroll = new ScrollView(this);
        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        int padding = dp(20);
        body.setPadding(padding, padding, padding, padding);
        scroll.addView(body);
        TextView title = text(body, "E850 가위바위보", 28);
        title.setTextColor(Color.rgb(20, 50, 80));
        text(body, "Android " + Build.VERSION.RELEASE + " · " + Arrays.toString(Build.SUPPORTED_ABIS)
            + "\n보드 안에서 실행 · 네트워크 전송 없음", 15);
        status = text(body, "모델을 준비하는 중입니다. 첫 실행은 시간이 걸릴 수 있습니다.", 17);
        selectButton = button(body, "사진 선택 후 인식", () -> {
            Intent pick = new Intent(Intent.ACTION_OPEN_DOCUMENT);
            pick.setType("image/*");
            pick.addCategory(Intent.CATEGORY_OPENABLE);
            try { startActivityForResult(pick, PICK_PHOTO); }
            catch (Exception failure) { fail("사진 선택기를 열 수 없습니다", failure); }
        });
        selectButton.setEnabled(false);
        captureButton = button(body, "카메라에서 한 장 촬영", this::capturePhoto);
        captureButton.setEnabled(false);
        button(body, "Android 카메라 인식 확인", this::inspectCameras);
        cameraInfo = text(body, "카메라 정보를 조회하는 중입니다.", 15);
        picture = new ImageView(this);
        picture.setAdjustViewBounds(true);
        picture.setScaleType(ImageView.ScaleType.FIT_CENTER);
        body.addView(picture, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(250)));
        result = text(body, "손이 화면에 충분히 크게 보이는 사진을 선택해 주세요.\n결과 점수는 정확도를 보장하는 수치가 아닙니다.", 20);
        setContentView(scroll);
    }

    private TextView text(LinearLayout parent, String value, int size) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setPadding(0, dp(7), 0, dp(10));
        view.setTextIsSelectable(true);
        parent.addView(view);
        return view;
    }

    private Button button(LinearLayout parent, String label, Runnable action) {
        Button view = new Button(this);
        view.setText(label);
        view.setOnClickListener(ignored -> action.run());
        parent.addView(view, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(54)));
        return view;
    }

    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }
    private void ui(Runnable action) { if (!destroyed.get()) runOnUiThread(() -> { if (!destroyed.get()) action.run(); }); }
    private void fail(String message, Throwable failure) {
        Log.e(TAG, message, failure);
        ui(() -> result.setText(message + "\n" + failure.getClass().getSimpleName() + ": " + failure.getMessage()));
    }

    @Override protected void onActivityResult(int request, int response, Intent data) {
        super.onActivityResult(request, response, data);
        if (request != PICK_PHOTO || response != RESULT_OK || data == null || data.getData() == null) return;
        android.net.Uri uri = data.getData();
        setBusy(true);
        worker.execute(() -> {
            try {
                // ImageDecoder applies EXIF orientation and bounds memory before decoding.
                Bitmap bitmap = ImageDecoder.decodeBitmap(ImageDecoder.createSource(getContentResolver(), uri),
                    (decoder, info, source) -> {
                        decoder.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
                        Size size = info.getSize();
                        double scale = Math.min(1.0, 1024.0 / Math.max(size.getWidth(), size.getHeight()));
                        decoder.setTargetSize(Math.max(1, (int) (size.getWidth() * scale)),
                            Math.max(1, (int) (size.getHeight() * scale)));
                    });
                classify(bitmap, "선택한 사진");
            } catch (Throwable failure) { fail("사진 인식 실패", failure); }
            finally { ui(() -> setBusy(false)); }
        });
    }

    private void setBusy(boolean busy) {
        selectButton.setEnabled(!busy);
        captureButton.setEnabled(!busy);
        if (busy) result.setText("처리 중…");
    }

    private void classify(Bitmap bitmap, String source) throws Exception {
        if (classifier == null) throw new IllegalStateException("모델이 준비되지 않았습니다");
        RpsClassifier.Result prediction = classifier.classify(bitmap);
        StringBuilder description = new StringBuilder(source + "\n" + RpsClassifier.LABELS[prediction.best] + "\n");
        for (int i = 0; i < 3; i++) description.append(String.format(Locale.US,
            "%s: %.1f%%\n", RpsClassifier.LABELS[i], prediction.scores[i] * 100));
        description.append(String.format(Locale.US, "CPU 추론 %.1f ms · 전처리/화면 출력 제외", prediction.milliseconds));
        Log.i(TAG, "RPS_RESULT class=" + prediction.best + " scores=" + Arrays.toString(prediction.scores)
            + " inference_ms=" + prediction.milliseconds);
        ui(() -> { picture.setImageBitmap(bitmap); result.setText(description.toString()); });
    }

    private CameraManager cameraManager() { return (CameraManager) getSystemService(CAMERA_SERVICE); }

    private void inspectCameras() {
        try {
            CameraManager manager = cameraManager();
            String[] ids = manager.getCameraIdList();
            StringBuilder description = new StringBuilder("Android 카메라 ID: " + Arrays.toString(ids));
            for (String id : ids) {
                CameraCharacteristics characteristics = manager.getCameraCharacteristics(id);
                description.append("\nID ").append(id)
                    .append(" / hardware level ").append(characteristics.get(CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL));
            }
            if (ids.length == 0) description.append("\n카메라가 Android HAL에 등록되어 있지 않습니다. 보드 드라이버·센서 지원 확인이 필요합니다.");
            Log.i(TAG, "CAMERA_STATUS " + description);
            if (cameraInfo != null) cameraInfo.setText(description.toString());
        } catch (Exception failure) {
            if (cameraInfo != null) cameraInfo.setText("카메라 조회 실패: " + failure.getMessage());
            Log.e(TAG, "CAMERA_STATUS", failure);
        }
    }

    private void capturePhoto() {
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.CAMERA}, CAMERA_PERMISSION);
            return;
        }
        if (!resumed) return;
        closeCamera();
        final int generation = cameraGeneration;
        try {
            CameraManager manager = cameraManager();
            String selectedId = null;
            Size selectedSize = null;
            for (String id : manager.getCameraIdList()) {
                CameraCharacteristics metadata = manager.getCameraCharacteristics(id);
                android.hardware.camera2.params.StreamConfigurationMap map = metadata.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
                Size[] sizes = map == null ? null : map.getOutputSizes(ImageFormat.JPEG);
                if (sizes != null && sizes.length > 0) {
                    selectedId = id;
                    // Prefer the smallest useful JPEG; bound decoding below for large-only HALs.
                    for (Size size : sizes) if (size.getWidth() >= 320 && size.getHeight() >= 240
                        && (selectedSize == null || (long) size.getWidth() * size.getHeight()
                            < (long) selectedSize.getWidth() * selectedSize.getHeight())) selectedSize = size;
                    if (selectedSize == null) selectedSize = sizes[0];
                    break;
                }
            }
            if (selectedId == null) throw new IllegalStateException("Android가 제공하는 JPEG 카메라가 없습니다. 사진 선택 기능으로 모델을 먼저 확인할 수 있습니다.");
            CameraCharacteristics selectedMetadata = manager.getCameraCharacteristics(selectedId);
            Integer sensorOrientation = selectedMetadata.get(CameraCharacteristics.SENSOR_ORIENTATION);
            Integer facing = selectedMetadata.get(CameraCharacteristics.LENS_FACING);
            int displayDegrees = getWindowManager().getDefaultDisplay().getRotation() * 90;
            final int jpegOrientation = ((sensorOrientation == null ? 0 : sensorOrientation)
                + (facing != null && facing == CameraCharacteristics.LENS_FACING_FRONT ? displayDegrees : -displayDegrees)
                + 360) % 360;
            cameraThread = new HandlerThread("E850Camera");
            cameraThread.start();
            cameraHandler = new Handler(cameraThread.getLooper());
            imageReader = ImageReader.newInstance(selectedSize.getWidth(), selectedSize.getHeight(), ImageFormat.JPEG, 2);
            imageReader.setOnImageAvailableListener(reader -> {
                if (generation != cameraGeneration) return;
                try (Image image = reader.acquireLatestImage()) {
                    if (image == null) return;
                    ByteBuffer buffer = image.getPlanes()[0].getBuffer();
                    byte[] bytes = new byte[buffer.remaining()];
                    buffer.get(bytes);
                    worker.execute(() -> {
                        try {
                            Bitmap bitmap = ImageDecoder.decodeBitmap(ImageDecoder.createSource(ByteBuffer.wrap(bytes)),
                                (decoder, info, source) -> {
                                    decoder.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
                                    Size size = info.getSize();
                                    double scale = Math.min(1.0, 1024.0 / Math.max(size.getWidth(), size.getHeight()));
                                    decoder.setTargetSize(Math.max(1, (int) (size.getWidth() * scale)),
                                        Math.max(1, (int) (size.getHeight() * scale)));
                                });
                            if (bitmap == null) throw new IllegalStateException("JPEG 디코딩 실패");
                            classify(bitmap, "카메라 촬영");
                        } catch (Throwable failure) { fail("촬영 이미지 인식 실패", failure); }
                        finally { ui(() -> { if (generation == cameraGeneration) { closeCamera(); setBusy(false); } }); }
                    });
                } catch (Exception failure) { cameraFailure(generation, "프레임 수신 실패", failure); }
            }, cameraHandler);
            setBusy(true);
            result.setText("카메라를 여는 중…");
            manager.openCamera(selectedId, new CameraDevice.StateCallback() {
                @Override public void onOpened(CameraDevice opened) {
                    if (!resumed || destroyed.get() || generation != cameraGeneration) { opened.close(); return; }
                    camera = opened;
                    try {
                        opened.createCaptureSession(Collections.singletonList(imageReader.getSurface()),
                            new CameraCaptureSession.StateCallback() {
                                @Override public void onConfigured(CameraCaptureSession session) {
                                    if (!resumed || destroyed.get() || generation != cameraGeneration) { session.close(); return; }
                                    cameraSession = session;
                                    try {
                                        CaptureRequest.Builder request = opened.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE);
                                        request.addTarget(imageReader.getSurface());
                                        request.set(CaptureRequest.CONTROL_MODE, CaptureRequest.CONTROL_MODE_AUTO);
                                        request.set(CaptureRequest.JPEG_ORIENTATION, jpegOrientation);
                                        session.capture(request.build(), new CameraCaptureSession.CaptureCallback() {}, cameraHandler);
                                    } catch (Exception failure) { cameraFailure(generation, "촬영 요청 실패", failure); }
                                }
                                @Override public void onConfigureFailed(CameraCaptureSession session) {
                                    cameraFailure(generation, "카메라 구성 실패", new IllegalStateException("이 HAL이 JPEG 단독 캡처를 지원하는지 확인해 주세요"));
                                }
                            }, cameraHandler);
                    } catch (Exception failure) { cameraFailure(generation, "카메라 세션 실패", failure); }
                }
                @Override public void onDisconnected(CameraDevice device) { device.close(); cameraFailure(generation, "카메라 연결 끊김", new IllegalStateException("disconnected")); }
                @Override public void onError(CameraDevice device, int error) { device.close(); cameraFailure(generation, "카메라 오류", new IllegalStateException("Camera2 error " + error)); }
            }, cameraHandler);
            new Handler(getMainLooper()).postDelayed(() -> {
                if (generation == cameraGeneration && cameraThread != null && !captureButton.isEnabled())
                    cameraFailure(generation, "카메라 응답 시간 초과", new IllegalStateException("15초 안에 JPEG 프레임이 도착하지 않았습니다"));
            }, 15000);
        } catch (Exception failure) { cameraFailure(generation, "카메라를 사용할 수 없습니다", failure); }
    }

    private void cameraFailure(int generation, String message, Throwable failure) {
        if (generation != cameraGeneration) return;
        fail(message, failure);
        ui(() -> { if (generation == cameraGeneration) { closeCamera(); setBusy(false); } });
    }

    private void closeCamera() {
        cameraGeneration++;
        if (cameraSession != null) { cameraSession.close(); cameraSession = null; }
        if (camera != null) { camera.close(); camera = null; }
        if (imageReader != null) { imageReader.close(); imageReader = null; }
        if (cameraThread != null) { cameraThread.quitSafely(); cameraThread = null; cameraHandler = null; }
    }

    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(request, permissions, results);
        if (request == CAMERA_PERMISSION) {
            if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) capturePhoto();
            else result.setText("카메라 권한이 허용되지 않았습니다. 사진 선택은 계속 사용할 수 있습니다.");
        }
    }

    @Override protected void onResume() { super.onResume(); resumed = true; }
    @Override protected void onPause() {
        resumed = false;
        boolean capturing = cameraThread != null;
        closeCamera();
        if (capturing && modelReady) setBusy(false);
        super.onPause();
    }
    @Override protected void onDestroy() {
        destroyed.set(true);
        closeCamera();
        // Queue cleanup behind outstanding inference on the same owning thread.
        worker.execute(() -> { if (classifier != null) { classifier.close(); classifier = null; } });
        worker.shutdown();
        super.onDestroy();
    }
}
