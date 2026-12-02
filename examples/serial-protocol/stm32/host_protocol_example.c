/* SPDX-License-Identifier: MIT */
#include "host_protocol_example.h"
#include <inttypes.h>
#include <stdio.h>

static const uint32_t period_ms = 100;
static uint32_t last_sample_ms;

HAL_StatusTypeDef HostExample_Begin(UART_HandleTypeDef *uart) {
    static uint8_t header[] = "\r\nelapsed_ms,raw_counts,net_counts,force_N\r\n";
    last_sample_ms = HAL_GetTick();
    return HAL_UART_Transmit(uart, header, sizeof(header) - 1, 100);
}

HAL_StatusTypeDef HostExample_Poll(UART_HandleTypeDef *uart) {
    const uint32_t now = HAL_GetTick();
    if (now - last_sample_ms < period_ms) return HAL_OK;
    last_sample_ms = now;

    const int32_t phase = (int32_t)((now / period_ms) % 40U);
    const int32_t net = (phase < 20 ? phase : 40 - phase) * 50 - 500;
    const int32_t raw = 120000 + net;
    const int32_t millinewtons = net * 4;
    const uint32_t magnitude = (uint32_t)(millinewtons < 0 ? -millinewtons : millinewtons);
    const char *sign = millinewtons < 0 ? "-" : "";

    char line[64];
    const int length = snprintf(line, sizeof(line),
        "%" PRIu32 ",%" PRId32 ",%" PRId32 ",%s%" PRIu32 ".%03" PRIu32 "\r\n",
        now, raw, net, sign, magnitude / 1000U, magnitude % 1000U);
    if (length <= 0 || (size_t)length >= sizeof(line)) return HAL_ERROR;
    return HAL_UART_Transmit(uart, (uint8_t *)line, (uint16_t)length, 100);
}
