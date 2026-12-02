/* SPDX-License-Identifier: MIT */
#ifndef HOST_PROTOCOL_EXAMPLE_H
#define HOST_PROTOCOL_EXAMPLE_H

#include "main.h"

HAL_StatusTypeDef HostExample_Begin(UART_HandleTypeDef *uart);
HAL_StatusTypeDef HostExample_Poll(UART_HandleTypeDef *uart);

#endif
