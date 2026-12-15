package kr.e850.rps;

import android.content.Context;
import android.graphics.Bitmap;
import android.os.SystemClock;
import com.google.ai.edge.litert.Accelerator;
import com.google.ai.edge.litert.CompiledModel;
import com.google.ai.edge.litert.Environment;
import com.google.ai.edge.litert.TensorBuffer;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.List;

/** Creation, inference and close must all run on the same worker thread. */
final class RpsClassifier implements AutoCloseable {
    static final int SIZE = 64;
    static final String ASSET = "RPS_PreTrained_DenseNet.tflite";
    static final String[] LABELS = {"가위", "바위", "보"};
    static final String MODEL_SHA256 = "cb82776a4f8fdadb9b40bfbac5e90e62756dde1d19a065bd60dae0da29b8dee7";
    private Environment environment;
    private CompiledModel model;
    private final List<TensorBuffer> inputs = new ArrayList<>();
    private final List<TensorBuffer> outputs = new ArrayList<>();

    RpsClassifier(Context context) throws Exception {
        try {
            File target = new File(context.getNoBackupFilesDir(), "rps-" + MODEL_SHA256 + ".tflite");
            if (!target.isFile()) {
                File temporary = new File(target.getPath() + ".tmp");
                try (InputStream in = context.getAssets().open(ASSET);
                     FileOutputStream out = new FileOutputStream(temporary)) {
                    byte[] block = new byte[65536];
                    int count;
                    while ((count = in.read(block)) != -1) out.write(block, 0, count);
                    out.getFD().sync();
                }
                if (!temporary.renameTo(target)) throw new IllegalStateException("모델 파일 준비 실패");
            }
            environment = Environment.create();
            CompiledModel.Options options = new CompiledModel.Options(Accelerator.CPU);
            options.setCpuOptions(new CompiledModel.CpuOptions(2, null, null));
            model = CompiledModel.create(target.getAbsolutePath(), options, environment);
            inputs.addAll(model.createInputBuffers());
            outputs.addAll(model.createOutputBuffers());
            if (inputs.size() != 1 || outputs.size() != 1)
                throw new IllegalStateException("예상하지 못한 모델 입출력 개수");
            infer(new float[SIZE * SIZE * 3]); // Warm-up; this does not measure accuracy.
        } catch (Exception | LinkageError failure) {
            close();
            throw failure;
        }
    }

    Result classify(Bitmap source) throws Exception {
        Bitmap scaled = Bitmap.createScaledBitmap(source, SIZE, SIZE, true);
        int[] pixels = new int[SIZE * SIZE];
        scaled.getPixels(pixels, 0, SIZE, 0, 0, SIZE, SIZE);
        if (scaled != source) scaled.recycle();
        float[] values = new float[pixels.length * 3];
        for (int i = 0; i < pixels.length; i++) {
            values[3 * i] = (pixels[i] >>> 16) & 255;
            values[3 * i + 1] = (pixels[i] >>> 8) & 255;
            values[3 * i + 2] = pixels[i] & 255;
        }
        // The original model already contains /255, mean subtraction and std scaling.
        // Feed RGB 0..255, not normalized RGB and not OpenCV's default BGR.
        return infer(values);
    }

    private Result infer(float[] values) throws Exception {
        if (values.length != SIZE * SIZE * 3) throw new IllegalArgumentException("입력 크기 오류");
        inputs.get(0).writeFloat(values);
        long started = SystemClock.elapsedRealtimeNanos();
        model.run(inputs, outputs);
        float[] scores = outputs.get(0).readFloat();
        double milliseconds = (SystemClock.elapsedRealtimeNanos() - started) / 1_000_000.0;
        if (scores.length != 3) throw new IllegalStateException("출력은 3개여야 합니다");
        for (float score : scores) if (!Float.isFinite(score))
            throw new IllegalStateException("모델이 유효하지 않은 점수를 반환했습니다");
        int best = 0;
        for (int i = 1; i < scores.length; i++) if (scores[i] > scores[best]) best = i;
        return new Result(best, scores, milliseconds);
    }

    @Override public void close() {
        for (TensorBuffer buffer : outputs) buffer.close();
        outputs.clear();
        for (TensorBuffer buffer : inputs) buffer.close();
        inputs.clear();
        if (model != null) { model.close(); model = null; }
        if (environment != null) { environment.close(); environment = null; }
    }

    static final class Result {
        final int best;
        final float[] scores;
        final double milliseconds;
        Result(int best, float[] scores, double milliseconds) {
            this.best = best; this.scores = scores; this.milliseconds = milliseconds;
        }
    }
}
