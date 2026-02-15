# Adaptive Machine Learning Based Noise Filtering for EEG Signals for BCI Applications

This project provides a live EEG monitoring UI with two synchronized plots and a vitals panel. The top plot shows the raw/noisy signal in real time, and the bottom plot shows a delayed filtered signal (DL model output when available). You can stream real data over USB serial from an ESP32 that generates synthetic EEG values.

## UI Map

Top Status Bar
- ID badge: demo subject identifier.
- Title: application name.
- LAB DEMO: environment label.
- 256 Hz: sampling rate of incoming signal.
- NOTCH: powerline notch reference.
- LIVE REC: live acquisition indicator.
- Clock: system time.

Left Panel (Waveform)
- LIVE SIGNAL (RAW + NOISE): real-time noisy EEG (minimal latency).
- Latency: round-trip update time for the live stream.
- FILTERED SIGNAL (DL / SMOOTHED): denoised output with an intentional delay.
- Latency: round-trip update time for the filtered pipeline.

Right Panel (Vitals)
- SIGNAL QUAL: signal-to-noise ratio (SNR) in dB. Higher is cleaner.
- NOISE RATIO: noise-to-signal ratio (N/S), derived from SNR.
- DOM BAND: dominant EEG band from mock spectrum.
- STATE: heuristic label based on SNR and band.
- BAND/PWR table: per-band power values (mocked).

Controls
- EVENT MARK: drops a vertical marker line on both plots.
- TEST SIGNAL: injects a noise burst to simulate artifacts.

## ESP32 Serial Streaming

The backend listens for a serial stream on `COM9` (default). You can change this by setting:

- `EEG_SERIAL_PORT` (example: `COM9`)
- `EEG_SERIAL_BAUD` (default `115200`)
- `EEG_SERIAL_FS` (default `256`)

The ESP32 should send **one sample per line** (a single float or int). Example:

```
0.123
0.156
-0.091
```

When the UI sends `TEST SIGNAL`, the backend sends the command `NOISE` over serial. The ESP32 code below responds by injecting noise for ~2 seconds.

## ESP32 Code (Arduino)

```cpp
// ESP32 Synthetic EEG Streamer (USB Serial)
// Sends one sample per line at 256 Hz

#include <Arduino.h>

const int FS = 256;
const unsigned long SAMPLE_US = 1000000UL / FS;

bool noiseActive = false;
unsigned long noiseUntilMs = 0;

void setup() {
  Serial.begin(115200);
  while (!Serial) { delay(10); }
}

float eegSample(float t) {
  float delta = 0.3f * sinf(2.0f * PI * 2.0f * t);
  float theta = 0.4f * sinf(2.0f * PI * 6.0f * t);
  float alpha = 0.8f * sinf(2.0f * PI * 10.0f * t);
  float beta  = 0.3f * sinf(2.0f * PI * 20.0f * t);
  float gamma = 0.1f * sinf(2.0f * PI * 40.0f * t);
  float base = delta + theta + alpha + beta + gamma;
  float jitter = 0.05f * ((float)random(-1000, 1000) / 1000.0f);
  return base + jitter;
}

void loop() {
  static unsigned long lastUs = 0;
  static unsigned long sampleIndex = 0;

  // Handle incoming commands
  if (Serial.available()) {
    String cmd = Serial.readStringUntil('\n');
    cmd.trim();
    if (cmd == "NOISE") {
      noiseActive = true;
      noiseUntilMs = millis() + 2000;
    }
  }

  unsigned long nowUs = micros();
  if (nowUs - lastUs >= SAMPLE_US) {
    lastUs = nowUs;
    float t = (float)sampleIndex / (float)FS;
    float v = eegSample(t);
    if (noiseActive) {
      v += 0.8f * ((float)random(-1000, 1000) / 1000.0f);
      if (millis() > noiseUntilMs) {
        noiseActive = false;
      }
    }
    Serial.println(v, 5);
    sampleIndex++;
  }
}
```

## Notes
- The filtered plot uses the DL model when available; otherwise it falls back to a smoothing filter so the UI always renders.
- The filtered plot is intentionally delayed to mimic real processing latency.
