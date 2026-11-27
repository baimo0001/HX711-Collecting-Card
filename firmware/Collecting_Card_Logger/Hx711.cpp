// Adapted from Weihong Guan's Hx711.cpp, originally dated 2012-10-31.
#include "Hx711.h"

#include <util/atomic.h>

Hx711::Hx711(uint8_t doutPin, uint8_t clockPin)
    : doutPin_(doutPin), clockPin_(clockPin) {}

void Hx711::begin() {
  pinMode(doutPin_, INPUT_PULLUP);
  digitalWrite(clockPin_, LOW);
  pinMode(clockPin_, OUTPUT);

  // Reset the ADC and select the default channel A, gain 128.
  digitalWrite(clockPin_, HIGH);
  delayMicroseconds(100);
  digitalWrite(clockPin_, LOW);
}

bool Hx711::readIfReady(int32_t& counts) {
  if (digitalRead(doutPin_) == HIGH) return false;

  uint32_t bits = 0;
  // An interrupt must never extend PD_SCK high into the power-down interval.
  ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
    for (uint8_t i = 0; i < 24; ++i) {
      digitalWrite(clockPin_, HIGH);
      delayMicroseconds(1);
      bits = (bits << 1) | (digitalRead(doutPin_) == HIGH ? 1UL : 0UL);
      digitalWrite(clockPin_, LOW);
    }
    // The 25th pulse selects channel A, gain 128, for the next conversion.
    digitalWrite(clockPin_, HIGH);
    delayMicroseconds(1);
    digitalWrite(clockPin_, LOW);
  }

  counts = static_cast<int32_t>(bits);
  if (bits & 0x800000UL) counts -= 0x1000000L;
  return true;
}
