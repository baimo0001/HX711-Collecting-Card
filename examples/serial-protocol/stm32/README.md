# STM32 发送示例

1. 在 STM32CubeMX 或 STM32CubeIDE 中，把一个 USART 配置成 **Asynchronous**。设为 **115200、8 Bits、None、1 Stop Bit、Hardware Flow Control None**，生成 HAL 工程。
2. 把 `host_protocol_example.h` 放到 `Core/Inc`，把 `host_protocol_example.c` 放到 `Core/Src`。在 `main.c` 的 `USER CODE BEGIN Includes` 区加入以下语句。

   ```c
   #include "host_protocol_example.h"
   ```

3. 串口初始化后，在 `USER CODE BEGIN 2` 区调用下面的代码。示例使用 USART2，如果你选了其他串口，把 `huart2` 换成 CubeMX 生成的句柄。

   ```c
   if (HostExample_Begin(&huart2) != HAL_OK) {
       Error_Handler();
   }
   ```

4. 在 `while (1)` 循环内的 `USER CODE BEGIN 3` 区加入以下代码。

   ```c
   if (HostExample_Poll(&huart2) != HAL_OK) {
       Error_Handler();
   }
   ```

5. 若开发板已配 ST-LINK 虚拟串口，选择原理图上连到 ST-LINK 的 USART。否则将 STM32 的 TX 接到 **3.3 V 逻辑电平** USB 转串口模块的 RX，将两端 GND 相连。把电脑连接到虚拟串口或 USB 转串口模块，在上位机选端口和 115200，再点「连接」。
6. 示例每 100 ms 发送一行三角波。联调成功后，可以把示例中的 `raw`、`net` 和 `millinewtons` 换成实际采样值。示例通过整数输出三位小数，无需启用 `printf` 浮点支持。需要发送未标定值时，保留第三个逗号并直接换行。

字段和接收细节见 [串口协议](../../../docs/serial-protocol.md)。
