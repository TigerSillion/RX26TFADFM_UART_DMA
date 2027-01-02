# 为什么 2.4 Mbaud 能通过，2.5 Mbaud 反而不行？用 RX26T 的串口压力测试找答案

[English version](README.en.md) · [最初的工具说明（原样保留）](README.original.md) · [回到 MCU 工程](../../README.md)

很多人调试串口时，只想知道一个数字：最高波特率。这个小工具却给了一个颇有意思的结果：历史记录里，200 万和 240 万波特都能连续回显，210 万又无法完成切换；另一次 MCU 自己扫描波特率的记录恰好相反。究竟是 SCI 的分频精度、主机跟不上切换、命令解析器卡住，还是 DMA 收不到数据？

先别急着换 USB 转串口模块。这个目录保留了原始 Python 工具和 2026-02-15 的 21 个 CSV；它们让我们有机会把一次 UART 通信拆成**握手、波特率切换、等长接收、逐字节比较**四个可观察的阶段。只有最后一关通过，才算该次数据回显测试成功。

> 本页是对仓库当前源码和历史数据的重新梳理。图为源代码行为示意及原 CSV 重算，不是示波器波形；没有在本次文档更新中连接 COM、运行目标板、改动固件或重新烧录。历史测试对应的 MCU 镜像、适配器、线长、电压和时序没有完整记录。

## 1. 先用一个字符弄清楚整条链路

本实验是 RX26T SCI5 + DMA 的独立通信 demo，**不是电机 FOC 软件**。Windows 主机通过匹配电平的 USB-UART 转换器连接板上 SCI5，再让固件将收到的 ASCII 数字原样发回。引脚按此仓库的配置如下；接口排针编号和转接器供电方式请以手头板原理图为准，不要猜。

| 信号 | 接线方向 | 当前工程证据 |
| --- | --- | --- |
| RXD5 | USB-UART TX → RX26T PB6，封装 17 脚 | [生成 SCI5 初始化](../../src/smc_gen/Config_SCI5/Config_SCI5.c#L49-L95) |
| TXD5 | RX26T PB5，封装 18 脚 → USB-UART RX | 同上 |
| GND | 两边共地 | 电平匹配，不能把 RS-232 电压直接接 MCU |
| 串口帧 | 8 data bits / no parity / one stop bit (8N1) | 生成初始化及 Python `serial.Serial(...)` 缺省设置 |
| 工具链 | Python 3.10+、Tkinter（GUI）、pyserial、Windows COM | [旧版要求](README.original.md)、[启动 BAT](run_uart_rate_tester.bat) |

先确认手头转换器和目标电压、连接方向、空闲高电平，再核对烧入的镜像和 SCI 实际位宽；不要将文字 banner 当成真实速率。需要在目标侧空闲、没有其他应用占用 SCI5、确认没有自动扫描和其他串口程序干扰的通信台架上使用。**这个工具并不限于一个固定型号的 USB 串口芯片，也没有记录可证明某个型号一定支持 4 Mbaud。**

整个 RX 数据路径有一个容易误解的地方：DMA0 每次只搬 **1 字节**，目标是临时变量，不是直接写 256 字节 FIFO。DMAC 完成 ISR 把字节放进环形队列并重新设置计数、启动 DMA；前台从队列取出数据；发送路径再逐字节启动 DMAC1 并等待完成标志。256 槽环形队列留一个位置区分空和满，实际容量 255 字节。在 2 Mbaud、8N1 理想连续输入下每 5 µs 一个字节，若完全不消费队列，255 字节约 1.275 ms 填满。该数字只是容量量级，不是目标板可持续吞吐保证。

![A walk through the UART echo path](../../docs/uart-byte-journey.svg)

具体实现：[RX/TX 地址绑定](../../src/app/uart_dma/uart_dma_port.c#L191-L197)、[RX 队列 ISR](../../src/app/uart_dma/uart_dma_port.c#L158-L189)、[TX 循环](../../src/app/uart_dma/uart_dma_port.c#L72-L107)、[前台处理](../../src/app/uart_dma/uart_dma_demo.c#L26-L108)。TX 软件完成标志和 TX 引脚最后一个停止位不一定是同一事件；详见[主工程的 byte-by-byte 指南](../../README.md)。

### 为什么不直接回显 0x00–0xFF？

MCU 默认打开 echo。收到 `@` 时转进命令解析状态，直到 CR 或 LF 才处理命令；缓冲数组 80 字节（最多存 79 个命令字符）。命令之外，`h/H` 打帮助，`s/S` 打诊断统计，`t/T` 发测试 token，`b/B` 发 256-byte burst，`c/C` 清计数器，`e/E` 切换回显开关。随机二进制压力包可能被误当成控制命令、插入其他文本或使后续回显关闭。

所以 GUI 用 **`0123456789` 周期序列**，CLI 默认截取 128 字节的同一数字模式。128 字节只是重复数字，不是 CRC 帧、流水号或完整字节覆盖；它对某些重复块、乱序、延迟上一个相同包的检测能力有限。要做生产级完整性测试，应先在固件和工具两侧定义不会与命令冲突、有编号/校验的真正测试协议；这里不修改既有协议。

## 2. 三个工具看似做同一件事，实际回答的是三个不同问题

| 入口 | 解决什么问题 | 默认配置 / 关键限制 |
| --- | --- | --- |
| [uart_rate_tester.py](uart_rate_tester.py) | 图形界面：从已知起点完成握手，再逐个切换候选，快速找失败阶段 | 512 B、100 包、0.50 s；9 个候选：115200 / 230400 / 460800 / 921600 / 1000000 / 1500000 / 2000000 / 3000000 / 4000000；首个压力包失败即停止该速率 |
| [uart_desc_loss_scan.py](uart_desc_loss_scan.py) | 纯 echo 从高到低采样，不必依赖命令握手 | COM3，2.5M → 100k，步长 100k，200 包，128 B，基础 timeout 0.02 s；不发 SETBAUD，不能保证固件跟随主机 |
| [uart_stable_point_scan.py](uart_stable_point_scan.py) | 主机明确发送切换命令，先回到基准速率再重复目标点 | COM3，2M → 4M，每 100k，基准 2M，3 轮/点、400 包/轮、0.10 s、固定 128 B；恢复失败可能导致后续点未实际测包 |

从工程根目录启动（下面是真实参数示例，运行前核对自己的台架和 COM；不是本文执行过的命令）：

```powershell
python --version
python -m pip install pyserial
python tools\UartRateTester\uart_rate_tester.py
# 或：tools\UartRateTester\run_uart_rate_tester.bat
```

Tkinter 若缺失，先检查 Python 分发版是否带 Tcl/Tk；BAT 会将当前目录切回工程根目录，确保自动输出的位置正确。GUI 通过 pyserial 列出串口，选择后可以先仅勾选 **115200**（前提是实际固件速率已经确认），使用小包/少量包验证，再逐渐加大压力。所有工具打开串口后尝试把 DTR/RTS 设置为 False，无法保证打开端口期间没有控制线瞬态；有重启敏感的板要单独确认。

CLI 帮助与示例：

```powershell
python tools\UartRateTester\uart_desc_loss_scan.py --help
python tools\UartRateTester\uart_stable_point_scan.py --help
# 仅在已确认通信链路的空闲台架上使用；将 COM3 换成真实端口：
python tools\UartRateTester\uart_stable_point_scan.py --port COM3 --base 2000000 --start 2000000 --end 2400000 --step 100000 --packets 100 --rounds 3 --timeout 0.10
```

这三个脚本并不自动约定相同的固件起点。后面的历史记录也用了不同参数，不能把默认值反推成每个 CSV 的测试条件。

## 3. 切波特率不能让双方“同时猜”

假设 MCU 和 PC 正在 115200 通信，现在想跳到 2 Mbaud。若 PC 先把 COM 改成 2M 才发命令，仍在 115200 的 MCU 根本不一定读得懂。GUI 的策略是旧速率下发、旧速率确认、新速率再确认。

![Old baud ACK, new baud READY or PING](docs/baud-handshake.svg)

下面的顺序来自 [GUI L220–249](uart_rate_tester.py#L220-L249)、[L273–325](uart_rate_tester.py#L273-L325)、[L327–396](uart_rate_tester.py#L327-L396) 与 [MCU 命令处理 L177–216](../../src/app/uart_dma/uart_dma_demo.c#L177-L216)：

| 阶段 | 主机动作（字符中的 LF 是真实 0x0A） | 固件动作 / 成功条件 |
| --- | --- | --- |
| 同步 | 清 RX；发一个 LF，读一行，再发 `@PING\n`，找 `@PONG` | 若卡在命令状态，LF 能让其结束；当前波特率正确才可能形成可靠通信 |
| 旧速率 | 发 `@SETBAUD:2000000\n`，等含 `@ACK:SETBAUD:2000000` 的行 | ACK 在调用 `uart_dma_port_set_baud()` **之前**发送；ACK 并不等于硬件已改速率 |
| 开关窗口 | 关闭旧串口，sleep 80 ms，再按目标速率打开 | MCU 成功才发 `@READY:2000000\r\n`；不支持时会发 `@ERR:UNSUPPORTED`，参数错误则 `@ERR:BAD_BAUD` |
| 新速率 | 寻找 READY；若未找到则清 RX、发 LF、读一行、发 PING；新速率 PONG 可替代 READY | GUI 只在 ACK 且（READY 或新速率 PONG）成立时标 Y |
| 压力测试 | 开串口、清输入/输出；发数字序列并读回同样的字节数 | 回显长度与内容全部相等才算包成功 |

握手找 token 的最长逻辑窗口 `max(1.5,4*timeout)` 秒；READY 的窗口 `max(2.0,5*timeout)`。这些是代码的循环截止时间，阻塞的 `readline()` 或 `read()` 可能令实际时间超过它，不能当成精准实时定时器。GUI 的 switch 行 `sent` 仅记 SETBAUD 字节、`recv` 只加 ACK/READY 的最后行长度（不包括 fallback PONG 的全部开销），故该行的 kbps 不是回显带宽。`@PING\n` 是 6 B；`@PONG\r\n` 是 7 B；预同步 LF 未计入 6 B。工具用 substring 找 token，成功也不等于对每次返回有序号匹配。

**注意启动配置矛盾：** 当前 SMC 工程初始 SCI5 设为 2 Mbaud，生成代码 [SMR/SEMR/BRR/MDDR](../../src/smc_gen/Config_SCI5/Config_SCI5.c#L64-L87) 含 bit modulation；`uart_dma_port_init()` 仅初始化 `g_uart_baud=115200` 和 DMA，`start()` 不会调用 `set_baud(115200)`，然后前台输出 `ready@115200`。GUI 又必从 115200 探测。即使看到 banner 或 `@GETBAUD` 返回 115200，也只是软件变量；必须核对目标镜像和真实位宽后才解释失败。证据：[init/start](../../src/app/uart_dma/uart_dma_port.c#L41-L63)、[banner](../../src/app/uart_dma/uart_dma_demo.c#L26-L38)、[GETBAUD](../../src/app/uart_dma/uart_dma_demo.c#L211-L216)。

切换失败后 GUI 继续下一候选，但只有切换成功才更新主机变量 `current_baud`。若 ACK 已收而 READY/PING 都失败，双方可能实际上已经不同步；下一行失败不是一个独立的硬件上限证据。

### 两种 CLI 为什么也不能混着看？

- 降序工具只用目标速率重新打开端口，先试一包；若失败，尝试发一次 `e`，希望恢复 echo，随后开始全部包循环并继续累计失败。[probe 和恢复 L49–59、L135–176](uart_desc_loss_scan.py#L49-L59) [循环](uart_desc_loss_scan.py#L62-L116) [主程序](uart_desc_loss_scan.py#L135-L176)。但是 `e` 是**切换**而非“设为开启”，速率不对或回显原本已经开启均可能使结果更复杂。脚本没有命令或确认让 MCU 也切到当前 baud。它给出的首先是主机在当前目标速率试探的结果。
- 稳定点工具 [探测列表/切换 L35–76](uart_stable_point_scan.py#L35-L76) 先在 17 个预置波特率中找 PONG，再回到 base。它在旧速率等 ACK（2 s 逻辑窗口），关闭、sleep 120 ms，然后以目标速率重新 PING（1.5 s 逻辑窗口），不等待 READY。逐轮回 base；若失败再找当前波特率并尝试恢复；仍失败记 `recover_base_fail` 或 `recover_base_fail2:...`，**跳过压力测试**。[状态循环 L147–193](uart_stable_point_scan.py#L147-L193)。如果第一次切换没得到新速率 PONG，`cur` 可能还保留旧值；“基准已知”不代表实际链路一定在基准。
- MCU 另有 `@AUTOSWEEP:start,end,step,interval_ms`，step 非零、interval 至少 10 ms；每次先回 `@SWEEP:SET`，切换成功再回 `@SWEEP:OK`，错误则回 `@SWEEP:ERR` 并停。它用软件延时在前台服务循环内等待，并不是周期精确的硬件定时器。主机需要跟踪目标的窗口。保留的 autosweep CSV 是历史文件，目录内三个脚本中没有独立的 autosweep-follow 入口；不凭文件名假装有可复现的采样器。[MCU L218–321](../../src/app/uart_dma/uart_dma_demo.c#L218-L321)。

## 4. 2 Mbaud 是“线上一秒 200 万个比特”，不等于应用收到 200 万个有效比特

8N1 一个字节需要 start 1 + data 8 + stop 1 = 10 个线上比特。以 128 B 为例：

| 计算项目 | 115200 baud | 2,000,000 baud | 2,400,000 baud |
| --- | ---: | ---: | ---: |
| 位宽 1/B | 8.681 µs | 0.500 µs | 0.417 µs |
| 单字节线上时间 10/B | 86.806 µs | 5.000 µs | 4.167 µs |
| 128 B 单向无间隙 1280/B | 11.111 ms | 0.640 ms | 0.533 ms |
| 128 B 双向完全串行（不重叠）2560/B | 22.222 ms | 1.280 ms | 1.067 ms |
| 单方向理想 8N1 payload 容量 0.8B | 92.16 kbps | 1600 kbps | 1920 kbps |

双向完全串行的计算是一个参考模型，不是 UART 的硬限制；全双工回显可重叠。实际压力测试在每个包 `write` / `flush` 后等待接满再发下一个包，主机 Python、USB-UART/驱动调度、逐字节 DMAC 和 ISR、前台回显、可能发生的重试等都进了时间边界。

GUI [L398–492](uart_rate_tester.py#L398-L492) 开串口**前**开始计时，循环中每包检查 stop flag，写完再按长度拼接返回数据。短包算 timeout，长度够但不相等算 mismatch，首个错误立即停止该速率。GUI 的 sent/recv 是字节数（部分返回也计入），不是包数；kbps = `recv*8 / seconds / 1000`，包括失败包中读到的字节。GUI 使用 per-read timeout，Stop 也只能在检查点响应；最终进度 100%/Done 只代表 worker 结束，而非所有候选成功。通过 `root.after` 更新界面，日志 queue 每 120 ms drain，导出与已存结果列表参见 [L138–174](uart_rate_tester.py#L138-L174) 与 [L512–549](uart_rate_tester.py#L512-L549)；每次 Start 不自动清空旧列表，使用 Clear Results 才能将新的独立运行与此前分开。

降序工具的 [动态 timeout L43–46](uart_desc_loss_scan.py#L43-L46) 是：

```text
wire_time = 20*payload_length / baud
timeout = max(base_timeout, 8*wire_time + 0.010)
```

默认 128 B，在 2M、115200、100k 分别算出 0.02024 s、0.18778 s、0.21480 s。CLI 降序和稳定点脚本都在包失败后继续跑余下包，不会每包清空缓冲区；一个晚到的返回可能污染下一包。两者按收到长度区分 timeout 和 mismatch；降序脚本计算失败包比例和**收到字节数**的吞吐，稳定点 CSV 没有字节数、用时或吞吐，不能从它推算 kbps。遇 IO 异常时脚本也可填全失败，这不是线路上发生了同等数量的实际超时包。[降序统计](uart_desc_loss_scan.py#L94-L116)，[稳定点包循环](uart_stable_point_scan.py#L89-L132)。

## 5. 看历史结果，不要只盯着最右端的波特率数字

![Historical baud-state matrix](docs/historical-baud-matrix.svg)

重读 [stable_point_scan_20260215_094537.csv](results/stable_point_scan_20260215_094537.csv) 的 63 行：21 个候选，每个 3 轮。2M 和 2.4M 都是 3/3 轮切换/压力测试记录 0% loss、0 timeout、0 mismatch；2.1/2.2/2.3M 的 9 轮，以及 2.5M 首轮是 `switch_fail:ping_new_fail`；2.5M 后两轮和 2.6–4M 的 45 轮是 `recover_base_fail`。合计 **6 轮成功、10 轮切换失败、47 轮无法恢复基准**。失败行填入的 300 timeout 是目标包数的失败占位，并没有执行对应的 300 包压力测试。记录与默认 400 包/轮也不一致，因此不要将两者混用，更不能把 47 行恢复失败当成 47 次测试过的较高速度。

[逐点扫描](results/pointwise_2m_to_4m_20260215_015021.csv) 是不同流程：2M/2.4M 各 500 个成功包，约 59.897/59.750 kbps；2.1/2.2/2.3/2.5M 都是新速率 PING 失败，2.6–4M 的 15 个候选 ACK 失败。注意 ACK 失败发生在旧速率阶段，所以它没有验证目标 baud 的物理收发能力。

![Wire rate versus archived echo](docs/echo-throughput.svg)

[2M 长测](results/agent_2m_retest_20260215_013332.csv) 给出 3000/3000 包全对，384000 B 收回，50.255691 s：

```text
128 B × 3000 = 384000 B
384000 × 8 / 50.255691 / 1000 = 61.127... kbps
平均每个完整 echo 往返 16.752 ms (50.255691 / 3000)
单方向理想容量 2M × 8/10 = 1600 kbps
本次回显有效速率约为其 3.82%；不是 UART 实测占用率
```

这不能用来做“固定 MCU 开销 = 16.752 ms − 1.28 ms”的测量：两向通信可重叠、端口打开与每包调度共同计时、没有时间戳分解。它能说明应用层测试只有约 61 kbps 的接收有效数据率，且该次记录没有发现 echo 错包，**不是硅片 DMA 的连续吞吐率**。

[CPU 自动扫描跟踪窗口](results/autosweep_follow_windowed_20260215_014543.csv) 恰好在 2.1/2.2/2.3/2.5M 各 200 包成功，2M 和 2.4M 未确认到 PONG。另一份 [from115200](results/autosweep_follow_from_115200_20260215_014445.csv) 各可达点为 120 包。并非两种记录互相否定，而是握手及跟踪条件不同；它们本身没有标注相同的固件版本和所有台架条件。不能把成功点做并集，宣布“所有 2.0–2.5M 均稳定”。

两个降序记录则提供另一个很好的警示：[第一轮](results/desc_100k_scan_20260215_011437.csv) 700k 与 600k 都回了 25600/25600 字节，却 200/200 包 mismatch；[第二轮](results/desc_100k_scan_20260215_012747.csv) 两者仍是 19200/19200 字节、150/150 包全错。**字节丢失率 0% 和内容错误率 100% 可以同时存在。** 这两个文件在 25 个速率点全部没有成功包，不能据此宣布哪怕 100k 也不能工作；降序主机未必跟目标同步。

### 再看一次分频器：当前源代码甚至可能主动拒绝 2.4M

[端口代码 L199–286](../../src/app/uart_dma/uart_dma_port.c#L199-L286) 用 `BSP_PCLKA_HZ` 和八个表项的分频因子（32/16/64/32/12/48/192/768）搜索，设 N = round(F/(D×B))、BRR=N−1、计算速率 floor(F/(D×N))，量化误差为 `floor(abs(actual−B)*1000/B)`。选择严格更小的千分比误差（并列保留先出现项），BRR >255 跳过，允许目标范围是 9600–4000000，误差超过 25‰ 则拒绝；运行时关闭 bit modulation。这里用工程配置的 F=120 MHz 完全复算**代码公式**，未代替 SCI 实际有效时钟和硬件分频确认：

| 目标 | 选中 D / BRR | 计算 B | 整数误差 | 当前公式 |
| ---: | ---: | ---: | ---: | --- |
| 115200 | 16 / 64 | 115384 | 1‰ | 接受 |
| 2.0M | 12 / 4 | 2000000 | 0‰ | 接受 |
| 2.1M | 12 / 4 | 2000000 | 47‰ | 拒绝 |
| 2.2M | 12 / 4 | 2000000 | 90‰ | 拒绝 |
| 2.3M | 16 / 2 | 2500000 | 86‰ | 拒绝 |
| 2.4M | 16 / 2 | 2500000 | 41‰ | 拒绝 |
| 2.5M | 16 / 2 | 2500000 | 0‰ | 接受 |
| 3.0M | 12 / 2 | 3333333 | 111‰ | 拒绝 |
| 3.3M / 3.4M | 12 / 2 | 3333333 | 10‰ / 19‰ | 接受 |
| 3.7M | 32 / 0 | 3750000 | 13‰ | 接受 |
| 3.8M | 16 / 1 | 3750000 | 13‰ | 接受 |
| 4.0M | 16 / 1 | 3750000 | 62‰ | 拒绝 |

2.4M 的**历史成功与当前公式拒绝冲突**；2.5M 的公式接受与历史主机切换失败也冲突。更高 3.3M 等虽通过公式筛选，但历史稳定点仍因基准恢复失败而未测。应把软件门限、SCI 实际时钟/寄存器、实际线速和完整回显结果分别核对。工程配置 PCLKA 为 120 MHz，但 SCI5 CountingClockB/PCLKB 为 60 MHz，软件模型使用 PCLKA；因此此表只说明现源码会怎样决定接受/拒绝，不能直接断言线上的速率或根因。见[主工程时钟说明](../../README.md)与[分频模式表](../../src/app/uart_dma/uart_dma_port.c#L5-L38)。

## 6. 历史 CSV 阅读索引（21 文件，255 条数据行，7 种表头）

这些文件全是原有档案，没有覆盖或重写。不同表头的 `ok` 可以是 Y/N、0/1 状态或成功包数；`recv` 可能是字节数；`timeout` 可能是实际包失败、握手标志或失败占位。尤其 GUI 的九份快照是前缀累积：最早五份从同一 1 行递增至 5 行，后四份从另一 1 行递增至 7 行。不能把 31 行直接相加成 31 次独立试验。

| 档案（2026-02-15 文件名） | 行数 | 如何读 |
| --- | ---: | --- |
| [002132](results/uart_rate_scan_20260215_002132.csv) / [002142](results/uart_rate_scan_20260215_002142.csv) / [002202](results/uart_rate_scan_20260215_002202.csv) / [002230](results/uart_rate_scan_20260215_002230.csv) / [002234](results/uart_rate_scan_20260215_002234.csv) | 1+2+3+4+5 | 累积 5 个 bad pong（空结果），无 payload |
| [002501](results/uart_rate_scan_20260215_002501.csv) / [002513](results/uart_rate_scan_20260215_002513.csv) / [002515](results/uart_rate_scan_20260215_002515.csv) / [002518](results/uart_rate_scan_20260215_002518.csv) | 1+3+5+7 | 累积 1 个 UNKNOWN_CMD，3 次握手成功但首个 512B 包等长 mismatch |
| [agent_cli 004135](results/agent_cli_scan_20260215_004135.csv) | 5 | 115200 压力行 25600 B，随后 230400 READY 失败，之后 115200 握手失败 |
| [resync 004341](results/agent_cli_scan_resync_20260215_004341.csv) | 20 | 两轮到 921600；1M 新速率 PING 失败 |
| [after_baud_algo 005400](results/agent_cli_scan_after_baud_algo_20260215_005400.csv) | 48 | 三轮可到 2M（38400 B/轮；60.22–60.43 kbps），3M PING 失败 |
| [desc 011437](results/desc_100k_scan_20260215_011437.csv) / [012747](results/desc_100k_scan_20260215_012747.csv) | 25+25 | 每点 200、150 包；等长 mismatch、短返回、无返回 |
| [2M retest 013332](results/agent_2m_retest_20260215_013332.csv) | 1 | 3000 包/384000 B，61.127 kbps |
| [asc 013630](results/asc_100k_scan_20260215_013630.csv) / [host deterministic 014834](results/asc_100k_host_deterministic_20260215_014834.csv) | 2+2 | 2M 各 1000/800 包成功，2.1M 切换失败 |
| [autosweep follow 014445](results/autosweep_follow_from_115200_20260215_014445.csv) / [windowed 014543](results/autosweep_follow_windowed_20260215_014543.csv) | 6+6 | 各 120/200 包；可达窗口不同于主机逐点切换 |
| [pointwise 015021](results/pointwise_2m_to_4m_20260215_015021.csv) | 21 | 2M/2.4M 各 500 包，4 次新速率 PING fail 和 15 次 ACK fail |
| [stable point 094537](results/stable_point_scan_20260215_094537.csv) | 63 | 3 轮/点；6 success / 10 switch fail / 47 recover fail |

离线重算入口：在本目录执行 `python docs/review_results.py`（[脚本](docs/review_results.py)）（只使用 Python 标准库读取 CSV/打印结果）。它核对行号/schema、GUI 快照前缀、失败阶段及历史 2M goodput，并重放当前软件分频算法。它**不会导入 pyserial、打开 COM、发命令或生成新的测试结果**。脚本复算的是公开仓库历史数据的自洽性，不是认证原实验或重新跑板。

## 7. 真正排故：把失败阶段变成下一次测量的目标

| 观察 | 下一步应区分什么（建议，而非确认根因） |
| --- | --- |
| 初始 115200 没有 PONG 或 UNKNOWN_CMD | 核对烧入版本，检查实际 bit width、TX/RX/GND、COM 占用；确认真实 LF 而非文本反斜杠+n，避免控制字符进入 echo 包 |
| 旧速率 ACK 不成立 | 先恢复已知可通信速率；记录旧速率发送/接收文本和波形，不把失败算在尚未验证的新速率上 |
| ACK 有，新速率 READY/PING 无 | 分别确认固件 set_baud 返回、实际寄存器/时钟、旧速率最后停止位、主机关闭/重开窗口；READY 本身在窗口内可能丢失 |
| 新速率 token 成立，短包 | 观察 [诊断输出](../../src/app/uart_dma/uart_dma_demo.c#L133-L145) 中 rx、rx_ovr、tx、tx_to、rx_err；确认 CPU 队列、DMAC 重置、SCI 错误和主机缓冲；先比较低速同构建，再考虑线速 |
| 等长 mismatch | 保留首个不同字节和前后相邻帧原始内容，区分旧数据、串扰、命令插入、重复序列；仅比较 sent/recv 数量不够 |
| 降序循环多数失败 | 先证明 MCU 和 PC 真的位于同一 baud，再解释损失率；避免无条件发 e 切开关 |
| 上次切换失败后后续全部失败 | 中止、重新确认实际通信基准，再单点试验；不要将跳过的目标累计成硬件极限 |

只用已确认的通信台架做后续测试；如果目标实际正控制功率级、电机或其他负载，应先隔离为独立 UART 实验，不要让此压力工具改变正在运行的应用。诊断指令本身也占用链路，记录计数器的基线与测试结束后的差值，不应把诊断文本算进正在比较的回显包。

值得后续记录的是实际镜像与提交、PCLKA/PCLKB/SCI5 寄存器、测得 bit 宽、转换器/线长/电平、每点独立恢复过程、包长度与数量、发送结束/接收结束时间戳、首个错误的原始数据。确认“可达”以后才逐渐增加包数和多轮测试。即便 3000 包零失败也仅代表该次有限样本，不证明以后零失误；生产指标需另定义覆盖条件和统计置信度。

最有用的收获不是把“最大速率”抄到报告里，而是知道**在哪一层已经有证据，在哪一层还没测过**。这就是这个小测试工具值得留下来的原因。
