// Adapted from the supplied Hx711 library by Weihong Guan (@aguegu).
#ifndef COLLECTING_CARD_HX711_H
#define COLLECTING_CARD_HX711_H

#include <Arduino.h>

class Hx711 {
 public:
  Hx711(uint8_t doutPin, uint8_t clockPin);
  void begin();
  bool readIfReady(int32_t& counts);

 private:
  const uint8_t doutPin_;
  const uint8_t clockPin_;
};

#endif
