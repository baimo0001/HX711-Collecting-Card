// SPDX-License-Identifier: MIT
// Copyright (c) 2026 baimo0001

#include <Arduino.h>
#include <SPI.h>
#include <SD.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#include <HX711.h>

// Collecting Card rev 1.0, ATmega328P at 16 MHz.
constexpr uint8_t kHxDoutPin = A0;
constexpr uint8_t kHxClockPin = A1;
constexpr uint8_t kSdCsPin = 10;
constexpr unsigned long kSerialBaud = 115200;

// Calibration: signed ADC counts per newton. Leave 0 until measured.
constexpr float kCountsPerNewton = 0.0f;
constexpr int32_t kAutoZero = INT32_MIN;
constexpr int32_t kFixedZeroCounts = kAutoZero;  // Or use the unloaded raw counts.
constexpr uint8_t kTareSamples = 16;

constexpr uint32_t kHxSilenceMs = 1000;
constexpr uint32_t kSdSyncMs = 1000;
constexpr uint8_t kMaxCsvBytes = 48;
// A UART byte takes 10 bits (8N1). Limit both CSV sinks to the same rows.
constexpr uint32_t kMinRowMs = (10000UL * kMaxCsvBytes + kSerialBaud - 1) / kSerialBaud;
const char kCsvHeader[] = "elapsed_ms,raw_counts,net_counts,force_N\r\n";

HX711 hx;
Sd2Card sdCard;
SdVolume sdVolume;
SdFile sdFile;
bool logging = false;
bool sdDirty = false;
uint32_t lastSyncMs = 0;
uint32_t lastHxMs = 0;
uint32_t lastRowMs = 0;
bool haveRow = false;
bool hxMissing = false;
int32_t zeroCounts = kFixedZeroCounts;
int32_t tareSum = 0;
uint8_t tareCount = 0;

static_assert(kFixedZeroCounts == kAutoZero ||
                  (kFixedZeroCounts >= -8388608L && kFixedZeroCounts <= 8388607L),
              "A fixed zero must be within the signed HX711 range.");

bool startLog() {
  SdFile root;
  if (!sdCard.init(SPI_QUARTER_SPEED, kSdCsPin) ||
      !sdVolume.init(&sdCard) || !root.openRoot(&sdVolume)) {
    Serial.println(F("# SD_INIT_FAILED"));
    return false;
  }

  for (unsigned int number = 0; number < 1000; ++number) {
    char name[13];
    snprintf(name, sizeof(name), "FOR%03u.CSV", number);
    SdFile existing;
    if (existing.open(&root, name, O_READ)) {
      existing.close();
      continue;
    }
    if (!sdFile.open(&root, name, O_WRITE | O_CREAT | O_EXCL)) {
      Serial.println(F("# SD_OPEN_FAILED"));
      return false;
    }
    if (sdFile.write(kCsvHeader, sizeof(kCsvHeader) - 1) != sizeof(kCsvHeader) - 1 ||
        !sdFile.sync()) {
      Serial.println(F("# SD_HEADER_FAILED"));
      sdFile.close();
      return false;
    }
    lastSyncMs = millis();
    Serial.print(F("# SD_FILE="));
    Serial.println(name);
    return true;
  }

  Serial.println(F("# SD_NO_FREE_FILENAME"));
  return false;
}

void serviceSdSync(uint32_t now) {
  if (!logging || !sdDirty || now - lastSyncMs < kSdSyncMs) return;

  sdDirty = false;
  lastSyncMs = now;
  if (!sdFile.sync()) {
    logging = false;
    Serial.println(F("# SD_SYNC_FAILED"));
    sdFile.close();
  }
}

void emitRow(uint32_t now, int32_t rawCounts) {
  const int32_t netCounts = rawCounts - zeroCounts;
  char forceText[18] = "";
  if (kCountsPerNewton != 0.0f) {
    const float force = netCounts / kCountsPerNewton;
    if (fabsf(force) < 1.0e9f) dtostrf(force, 0, 3, forceText);
  }

  char row[kMaxCsvBytes + 1];
  const int length = snprintf(row, sizeof(row), "%lu,%ld,%ld,%s\r\n",
                              static_cast<unsigned long>(now), static_cast<long>(rawCounts),
                              static_cast<long>(netCounts), forceText);
  if (length <= 0 || length >= static_cast<int>(sizeof(row))) return;

  Serial.write(reinterpret_cast<const uint8_t*>(row), length);
  if (!logging) return;
  if (sdFile.write(row, length) == static_cast<size_t>(length)) {
    sdDirty = true;
  } else {
    logging = false;
    Serial.println(F("# SD_WRITE_FAILED"));
    sdFile.close();
  }
}

void setup() {
  Serial.begin(kSerialBaud);
  hx.begin(kHxDoutPin, kHxClockPin, 128);
  pinMode(kHxDoutPin, INPUT_PULLUP);
  hx.power_down();
  delayMicroseconds(100);
  hx.power_up();
  logging = startLog();
  Serial.print(kCsvHeader);
  if (zeroCounts == kAutoZero) Serial.println(F("# TARE_UNLOADED"));
  lastHxMs = millis();
}

void loop() {
  const uint32_t now = millis();
  if (hx.is_ready()) {
    const int32_t rawCounts = static_cast<int32_t>(hx.read());
    lastHxMs = now;
    if (hxMissing) {
      hxMissing = false;
      Serial.println(F("# HX711_READY"));
    }

    if (zeroCounts == kAutoZero) {
      tareSum += rawCounts;
      if (++tareCount == kTareSamples) {
        zeroCounts = tareSum / kTareSamples;
        Serial.print(F("# ZERO_COUNTS="));
        Serial.println(static_cast<long>(zeroCounts));
      }
    } else if (!haveRow || now - lastRowMs >= kMinRowMs) {
      haveRow = true;
      lastRowMs = now;
      emitRow(now, rawCounts);
    }
  } else if (!hxMissing && now - lastHxMs >= kHxSilenceMs) {
    hxMissing = true;
    Serial.println(F("# HX711_NOT_READY"));
  }

  serviceSdSync(now);
}
