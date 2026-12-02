// SPDX-License-Identifier: MIT
// 选择 Arduino Uno、对应端口并上传。关闭 IDE 串口监视器后再连接上位机。

#include <Arduino.h>

constexpr unsigned long kPeriodMs = 100;
unsigned long lastSampleMs = 0;

void setup() {
  Serial.begin(115200);
  Serial.println();  // 提供一个完整的换行，便于接收端同步。
  Serial.println(F("elapsed_ms,raw_counts,net_counts,force_N"));
}

void loop() {
  const unsigned long now = millis();
  if (now - lastSampleMs < kPeriodMs) return;
  lastSampleMs = now;

  const long phase = (now / kPeriodMs) % 40;
  const long net = (phase < 20 ? phase : 40 - phase) * 50 - 500;
  const long raw = 120000L + net;
  const float forceN = net * 0.004f;

  Serial.print(now);
  Serial.print(',');
  Serial.print(raw);
  Serial.print(',');
  Serial.print(net);
  Serial.print(',');
  Serial.println(forceN, 3);
  // 如未标定，可改用 Serial.println()，保留上一行的最后一个逗号。
}
