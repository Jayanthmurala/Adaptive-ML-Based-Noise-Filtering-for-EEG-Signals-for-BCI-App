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
  randomSeed(esp_random());
}

float eegSample(float t) {
  // Dominant alpha with realistic mixed bands + colored noise
  float delta = 0.25f * sinf(2.0f * PI * 2.0f * t);
  float theta = 0.35f * sinf(2.0f * PI * 6.0f * t);
  float alpha = 0.80f * sinf(2.0f * PI * 10.0f * t);
  float beta  = 0.25f * sinf(2.0f * PI * 18.0f * t);
  float gamma = 0.08f * sinf(2.0f * PI * 35.0f * t);
  float drift = 0.04f * sinf(2.0f * PI * 0.3f * t);

  // Simple colored noise (low-pass IIR)
  static float lp = 0.0f;
  float white = ((float)random(-1000, 1000) / 1000.0f);
  lp = lp + 0.02f * (white - lp);

  float base = delta + theta + alpha + beta + gamma + drift;
  return base + 0.12f * lp;
}

void loop() {
  static unsigned long lastUs = 0;
  static unsigned long sampleIndex = 0;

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
