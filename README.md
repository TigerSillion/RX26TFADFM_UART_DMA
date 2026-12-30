# RX26T UART + DMA 串口通信与速率验证平台

[English](README.en.md) · [上位机工具](tools/UartRateTester/README.md) · [变更记录](docs/CHANGE_RECORDS.md)

## 1. 背景与目标

本工程用于观察 RX26T 串口 SCI5 与 DMAC 结合后的连续收发行为，逐步测试收发路径、运行时切换波特率、数据完整性与异常恢复。它是独立的通信实验，不是 FOC 电机控制工程（目录/工程名仍带 Motor，当前 main() 只运行 UART demo）。核心目标是把硬件串口的位速率、DMA 传输、应用处理能力、PC 端实际有效吞吐率分开验证。

- RX：SCI5 收到一字节，由 DMAC0 搬运到单字节暂存，完成中断将其放入软件环形缓冲并重新启动 DMAC0。
- TX：每字节软件触发 DMAC1，送 SCI5.TDR，等待完成回调、有超时保护，再发送下一字节。
- PC：Python GUI/CLI 完成握手、切换 baud、回显数据比较、CSV 导出；高波特率候选并不等于已验证稳定速率。

## 2. 硬件连接

以下为依据当前 SMC 配置绘制的逻辑连接，不是开发板原理图。板卡排针号、USB-UART 型号与实际 I/O 电压需按所用板卡确认。

```mermaid
flowchart LR
  PC["PC / Python + pyserial"] <--> U["USB-UART adapter / 匹配逻辑电平"]
  U -->|"TX → PB6 / RXD5 (pin 17)"| MCU["RX26T R5F526TFCxFM"]
  MCU -->|"PB5 / TXD5 (pin 18) → RX"| U
  U ---|"GND / 共地"| MCU
  DBG["兼容 RX 的调试器"] --- MCU
```

| 项目 | 当前工程记录 |
|---|---|
| 器件 | .cproject/.scfg 均配置 R5F526TFCxFM（仓库名 FADFM 不作为实际器件依据）|
| SCI5 RXD | PB6，封装 pin 17，MPC.PB6PFS=0x0A |
| SCI5 TXD | PB5，封装 pin 18，MPC.PB5PFS=0x0A |
| 接线 | USB-UART TX → MCU RX，RX ← MCU TX，GND 共地 |
| 物理接口 | MCU 逻辑电平 UART，不直接连接 RS-232 电平或 RS-485 A/B；根据实测 I/O 电压选适配器，避免两个电源相互回灌 |
| 调试 | 使用匹配目标板和 RX26T 的调试器；只给通信实验所需电路供电，高压/功率驱动不参与 |

先确认 TX/RX 连通、信号电平、空闲高电平和共地，再做高速实验。长线、转换器或 USB 串口驱动都可能影响结果；本仓库未提供实际线长、探头和转换器的完整规格。

## 3. 软件工程与关键配置

| 项目 | 源文件记录 |
|---|---|
| IDE/编译器 | e² studio 工程 .project/.cproject；CC-RX v3.07.00（.cproject）；IDE 具体发行号不从目录推断 |
| SMC | RX26TFADFM_UART_DMA_Motor.scfg；r_bsp 7.70、SCI 1.12.0、DMAC 1.8.0 |
| 时钟 | SMC ICLK=120 MHz，PCLKA=120 MHz，PCLKB=60 MHz；SCI5 配置 CountingClockB=60 MHz |
| UART | 8 data bits、no parity、1 stop bit (8N1)，LSB first，内时钟；RXI5/TXI5 优先级 10 |
| 当前生成初始速率 | .scfg Bitrate FreeValue=2000000，SCI5 生成代码 BRR=0x00、MDDR=0x89、调制使能 |
| DMAC0 | SCI5 RXI5，normal mode、8-bit、源/目标固定、count=1、传输完成中断优先级 10 |
| DMAC1 | software trigger，normal mode、8-bit、源/目标固定、count=1 |
| 软件缓冲 | 256 字节数组，head/tail 保留一槽，实际容量 255 字节，满时增加 rx_overrun_count |

**重要：当前启动配置与历史工具默认值不一致。** 应用将 g_uart_baud 初始化为 115200，启动打印 ready@115200，GUI 也从 115200 发 @PING；但当前生成器设定为 2 Mbps，init() 只绑定 DMA 地址和变量，并没有调用 set_baud(115200)。因此不能只凭启动文本或 @GETBAUD 断言实际线上速率。先核对当前烧录镜像、SCI5.SMR/SEMR/BRR/MDDR 并用逻辑分析仪量位宽；不要盲目执行整段高低速扫描。历史记录的镜像与当前 Git HEAD 未完全绑定。

## 4. 工作原理与源码导览

```mermaid
flowchart TB
  R["SCI5.RDR — RXI5"] --> D0["DMAC0: 1 byte, fixed addresses"]
  D0 --> S["g_sci5_rx_byte"]
  S --> ISR["DMAC0 ISR: enqueue / drop if full"]
  ISR -->|"reload DMCRA = 1; start"| D0
  ISR --> F["RX ring: effective 255 bytes"]
  F --> A["main / demo: poll, parse or echo"]
  A --> D1["DMAC1: software trigger per byte"]
  D1 --> T["SCI5.TDR → TXD5"]
  T --> E["TXI5 or TEI5 callback sets tx_done"]
  E --> A
```

| 路径 | 作用 |
|---|---|
| [main](src/RX26TFADFM_UART_DMA_Motor.c) | 调用 uart_dma_demo_run_forever() |
| [demo](src/app/uart_dma/uart_dma_demo.c) | 字符回显、命令解析、统计与 autosweep |
| [port](src/app/uart_dma/uart_dma_port.c) | start/stop、DMA 地址绑定、ring、baud 搜索与计数 |
| [SCI5](src/smc_gen/Config_SCI5/Config_SCI5.c) / [回调](src/smc_gen/Config_SCI5/Config_SCI5_user.c) | 生成寄存器配置与应用回调 |
| [DMAC0](src/smc_gen/Config_DMAC0/Config_DMAC0.c) / [DMAC1](src/smc_gen/Config_DMAC1/Config_DMAC1.c) | 触发、搬运和重新使能 |
| [工具](tools/UartRateTester/uart_rate_tester.py) | GUI、握手、速率扫描、CSV |

现有 port 中 tx_async() 实际上逐字节轮询等待，不是非阻塞整块 DMA；2,000,000 是循环次数而非毫秒。当前 TXI5 和 TEI5 ISR 均调用相同完成回调；不能把 tx_done 直接当作最后一个停止位物理完成，尤其波特率切换前应实测最后沿/TEI。同时 RX 硬件 DMA 每字节须由 ISR 重装计数，不是无 CPU 干预的连续循环 DMA。既有 [SMC 流程历史文档](docs/MIDDLEWARE_FLOW_UART_DMA.md) 记载早期单字节 mailbox；当前代码以环形缓冲为准。

### Baud 候选的计算边界

port 的软件算法使用 BSP_PCLKA_HZ，表中的 divisor 搜索 SMR/SEMR/BRR，舍入 N，理论 baud=clock/(divisor×N)，BRR=N−1；误差按整数千分数截断、大于 25‰ 拒绝，搜索范围 9600～4000000。运行时关位速率调制，和 SMC 初始使能调制不同。

以 .scfg 中 PCLKA=120 MHz **仅按现有候选算法算术复算**，不是 SCI5 实际位速率（需核对 PCLKB 的 60 MHz、有效分频及芯片手册）：

| 目标 bps | 选中 divisor / BRR | 算术 actual bps | 算法结论 |
|---:|---:|---:|---|
| 115200 | 16 / 64 | 115384 | 通过门限 |
| 2000000 | 12 / 4 | 2000000 | 通过门限 |
| 2100000 | 12 / 4 | 2000000 | 拒绝（47‰） |
| 2400000 | 16 / 2 | 2500000 | 拒绝（41‰） |
| 2500000 | 16 / 2 | 2500000 | 通过门限 |
| 4000000 | 16 / 1 | 3750000 | 拒绝（62‰） |

这与部分历史 2.4 Mbps 回显数据不同。应先复核镜像、时钟与调制配置，而非把历史成功点解释为当前算法保证。

## 5. 编译、运行与通信协议

1. 在 e² studio 导入已有工程，选择匹配器件与 CC-RX 工具链，检查 HardwareDebug 配置；先对照 .scfg 和已有生成代码，不必先重新生成。Clean/Build，确认无编译及链接错误。
2. 下载本次生成固件、复位运行，记录镜像版本和实测波特率。确认 UART 命令响应后再接 PC 扫描工具。若自动下载遇到 emulator occupied，关闭其他占用调试连接或按现场操作流程处理。
3. 安装工具：Python 3.10+；Windows COM（GUI 依赖 Tkinter 和 pyserial）。

```powershell
python -m pip install pyserial
python tools\UartRateTester\uart_rate_tester.py
```

终端使用 8N1，不发送任意二进制作为回显测试。单字符 h/s/t/b/c/e 会触发帮助/统计/标记/256-byte burst/清计数/开关回显；@ 开始命令解析并由 CR 或 LF 结束。GUI 压测使用数字 0–9 避免被解释为命令。

```mermaid
sequenceDiagram
    participant H as Host
    participant M as MCU
    H->>M: @PING + LF (current baud)
    M-->>H: @PONG
    H->>M: @SETBAUD:target + LF
    M-->>H: @ACK:SETBAUD:target (old baud)
    Note over H,M: switch / reopen UART
    M-->>H: @READY:target (new baud)
    H->>M: @PING (fallback if READY missed)
    M-->>H: @PONG
    H->>M: digits payload
    M-->>H: echoed payload
```

ACK 先于 set_baud()，不是切换成功证据；GUI 要求 ACK 且 READY 或新速率 PONG。@GETBAUD 读的是目标变量，而非实测线速。@AUTOSWEEP:start,end,step,ms、@AUTOSWEEP:STOP、@AUTOSWEEP:STATUS 可控制 MCU 自动扫描，但服务使用软件延时且 host 需跟随切换时刻，不是确定性高速扫描保证。CLI 工具可用 --help 查看参数，详细操作参照 [UART Rate Tester](tools/UartRateTester/README.md)。

## 6. 实测证据与边界（历史记录）

以下为仓库已有 2026-02-15 记录的整理，不是本次重新烧录或硬件实测。

| 来源 | 记录结果 | 如何理解 |
|---|---|---|
| [2 Mbps retest CSV](tools/UartRateTester/results/agent_2m_retest_20260215_013332.csv) | 3000 × 128 bytes，0 timeout/mismatch，61.127 kbps | 单包往返测试有效吞吐，非物理 2 Mbps 线速 |
| [stable-point CSV](tools/UartRateTester/results/stable_point_scan_20260215_094537.csv) | 2.0M、2.4M 各三轮 switch_ok=1、0% packet loss；2.1～2.3M 切换失败；2.5M 部分和后续大量 recover_base_fail | 离散点而非连续能力曲线；恢复失败不可计作已建立链路的误码 |
| [CHANGE_RECORDS](docs/CHANGE_RECORDS.md) | Record 13 历史多速率通过直到 2M；Record 21 后续检测 current_baud=None、无响应 | 上次结果不是当前板况或量产结论 |

8N1 每字节至少 10 bit：2 Mbps 的理想单向 payload 上限为 200000 B/s=1600 kbps，尚未扣除软件等待、USB 和协议开销；61.127 kbps 是该历史工具报告的有效吞吐。GUI 的 mismatch/timeout 为包比较或读超时计数，不是物理 BER。无实际发送时应把 handshake failure 和链路数据丢失分开。

### 复现实验与排查建议

| 现象 | 首先确认 |
|---|---|
| 无 @PONG | 已烧录镜像、8N1、TX/RX 接线、实际线速、命令终止符、USB COM 和回显状态 |
| ACK 到但新 baud 无响应 | 检查旧/新沿、SMR/SEMR/BRR/MDDR、实际时钟与 TXI/TEI 逻辑；单点先恢复已知 baud |
| rx_ovr 增加 | 软件 ring 满，检查消费速度及 ISR 周期；不等同 SCI 硬件 ORER |
| rx_err 增加 | SCI ERI 事件，外部示波器和错误状态可区分 framing/parity/overrun，计数本身不细分 |
| tx_to 增加 | 等待回调循环超时；核对 DMA 状态、SCI 中断使能与 TXD 实际波形 |

重新生成 SMC 时只保留保护用户区，业务放 src/app；查看 [用户区变更清单](docs/SMC_GEN_MODIFICATIONS.md) 和 [再生成检查](docs/SMC_REGEN_CHECKLIST.md)。本次仅文档更新，没有实板、编译器或 USB 串口验证，也不宣称 4 Mbps 可用。
