# Why did 2.4 Mbaud pass while 2.5 Mbaud failed? A UART stress-test detective story on RX26T

[简体中文](README.md) · [Original tool guide, preserved verbatim](README.original.md) · [Back to the MCU project](../../README.en.md)

The most tempting question when testing a UART is “What's the maximum baud rate?” This little tool produced a much more interesting answer. In the archived logs, echoes succeed at 2.0 and 2.4 Mbaud while the switch to 2.1 Mbaud fails. A separate run that follows the MCU's own baud sweep reports almost the opposite set of reachable points. Is the divider inaccurate, did the host miss the baud-change window, is the command parser stuck, or did the DMA path lose data?

Before replacing the USB-UART adapter, split the problem into four observable stages: **command handshake, baud change, reception of the expected byte count, and exact comparison of the returned bytes**. This directory retains all 21 original CSV files from February 15, 2026 and the actual Python programs; they let us study the behavior without guessing that a failure at any one stage is a physical baud ceiling.

> This guide reviews the current source and existing records. Figures show source-derived behavior and recalculated CSV values, not oscilloscope captures. No COM port, physical board, firmware build or reflashing was used in this documentation update. The historical image, adapter, cable length, voltages, and synchronized timings are not fully recorded.

## 1. Follow one character all the way through the MCU

This is a standalone RX26T SCI5 + DMA communication experiment, **not a motor FOC application**. A Windows PC uses a voltage-matched USB-UART adapter to connect to SCI5 and asks the firmware to echo an ASCII digit. The current project has the following pin assignment. Check the actual board schematic for header numbers and power arrangements rather than guessing.

| Signal | Connection | Current project evidence |
| --- | --- | --- |
| RXD5 | USB-UART TX → RX26T PB6, package pin 17 | [Generated SCI5 setup](../../src/smc_gen/Config_SCI5/Config_SCI5.c#L49-L95) |
| TXD5 | RX26T PB5, package pin 18 → USB-UART RX | Same source |
| GND | Common reference | Match logic voltage; do not connect RS-232 voltage directly to the MCU |
| Framing | 8 data bits, no parity, 1 stop bit (8N1) | Generated setup and defaults of Python `serial.Serial(...)` |
| Tools | Python 3.10+, Tkinter for GUI, pyserial, Windows COM access | [Original requirements](README.original.md), [launch BAT](run_uart_rate_tester.bat) |

First check the adapter and target voltage, TX/RX directions and idle-high signal. Identify the programmed image and the actual SCI bit width; do not treat a printed banner as a measurement. Use an idle, dedicated communication bench with no competing application consuming SCI5 and no autosweep or other serial tool interfering. **No evidence in this archive guarantees 4 Mbaud with any particular USB-UART product.**

An easy assumption to get wrong: DMA0 transfers **one byte per transaction** to a temporary variable, not directly into the entire 256-byte FIFO. The DMA completion ISR copies the byte to a software ring and reloads/restarts DMA; the foreground consumes the ring and the TX routine starts DMA1 one byte at a time, waiting for a completion flag. Only 255 of the ring's 256 slots are usable because one slot distinguishes full from empty. With ideal uninterrupted 2 Mbaud 8N1 input, a byte arrives every 5 µs, giving approximately 1.275 ms to fill 255 slots if there is no consumption. That is a capacity calculation, not a measured sustainable throughput.

![A walk through the UART echo path](../../docs/uart-byte-journey.svg)

Trace the implementation: [RX/TX address binding](../../src/app/uart_dma/uart_dma_port.c#L191-L197), [RX queue ISR](../../src/app/uart_dma/uart_dma_port.c#L158-L189), [TX loop](../../src/app/uart_dma/uart_dma_port.c#L72-L107), [foreground logic](../../src/app/uart_dma/uart_dma_demo.c#L26-L108). The software TX completion flag is not necessarily equivalent to the final stop bit leaving TXD; see the [main project's byte-by-byte guide](../../README.en.md).

### Why not echo every byte from 0x00 to 0xFF?

Echo starts enabled in the MCU. The byte `@` enters command mode; CR or LF ends a command. The command buffer is 80 bytes, with room for 79 command characters. Outside a command, `h/H` emits help, `s/S` reports diagnostic counters, `t/T` emits a test token, `b/B` sends a 256-byte burst, `c/C` clears counters, and `e/E` toggles echo. A random binary payload might trigger other responses or even turn off echo for later data.

Thus the GUI deliberately sends repeating **`0123456789`** bytes. The CLI tools default to a 128-byte copy of the same digit pattern. This is not a sequenced or CRC-protected binary frame, nor does it cover all possible bytes. Certain repeated-block, replayed identical packet and reordering faults may be invisible. A production-grade test would first require a distinct, sequenced and checked protocol that cannot collide with the command channel; that is beyond the existing implementation and has not been added here.

## 2. Three tools, three different questions

| Entry point | Question answered | Defaults and limitations |
| --- | --- | --- |
| [uart_rate_tester.py](uart_rate_tester.py) | GUI: negotiate from a known starting point, then try candidates and identify the stage that fails | 512 B, 100 packets, 0.50 s; nine candidates: 115200 / 230400 / 460800 / 921600 / 1000000 / 1500000 / 2000000 / 3000000 / 4000000; first bad packet stops that candidate's stress loop |
| [uart_desc_loss_scan.py](uart_desc_loss_scan.py) | Probe echo from high to low without a command handshake | COM3; 2.5M → 100k in 100k steps; 200 packets, 128 B, base timeout 0.02 s; does not issue SETBAUD to make the target follow the PC |
| [uart_stable_point_scan.py](uart_stable_point_scan.py) | Use explicit host-driven baud changes and return to a recovery base between repeated targets | COM3; 2M → 4M in 100k steps, base 2M, 3 rounds/point, 400 packets/round, 0.10 s, fixed 128 B; a failed recovery can skip the subsequent payload tests |

Launch from the repository root (actual argument examples, not commands executed for this review):

```powershell
python --version
python -m pip install pyserial
python tools\UartRateTester\uart_rate_tester.py
# Or: tools\UartRateTester\run_uart_rate_tester.bat
```

Check that the Python distribution includes Tcl/Tk if Tkinter is absent. The BAT switches to the repository root so automatic CSV paths are in the expected place. The GUI enumerates serial ports with pyserial. Once the actual programmed startup baud is confirmed, try a small payload, a few packets and just the **115200** candidate before increasing the load. Each tool attempts to set DTR and RTS False after opening the port. This is not proof that a reset-sensitive adapter never glitches these control lines during open.

CLI help and an example:

```powershell
python tools\UartRateTester\uart_desc_loss_scan.py --help
python tools\UartRateTester\uart_stable_point_scan.py --help
# Only use on a confirmed idle communication bench. Replace COM3 as appropriate:
python tools\UartRateTester\uart_stable_point_scan.py --port COM3 --base 2000000 --start 2000000 --end 2400000 --step 100000 --packets 100 --rounds 3 --timeout 0.10
```

These programs do not all establish the same starting baud automatically. The archived runs also used differing test arguments; never infer each CSV's original settings from today's defaults.

## 3. Don't make both endpoints guess the new baud

Suppose the MCU and PC are exchanging messages at 115200 and you want to switch to 2 Mbaud. If the PC changes its COM settings before sending the request, an MCU still at 115200 may not understand the command. The GUI asks and acknowledges at the old rate, then confirms the new one.

![Old baud ACK, new baud READY or PING](docs/baud-handshake.svg)

The sequence is implemented in [GUI L220–249](uart_rate_tester.py#L220-L249), [L273–325](uart_rate_tester.py#L273-L325), [L327–396](uart_rate_tester.py#L327-L396) and [MCU handler L177–216](../../src/app/uart_dma/uart_dma_demo.c#L177-L216):

| Stage | PC action (LF is the real byte 0x0A) | Firmware action / success criteria |
| --- | --- | --- |
| Synchronize | Clear input, send one LF, consume a line, send `@PING\n`, look for `@PONG` | LF can terminate an unfinished command; communication still needs the correct baud |
| Old rate | Send `@SETBAUD:2000000\n`, look for `@ACK:SETBAUD:2000000` | ACK is sent **before** calling `uart_dma_port_set_baud()`; ACK alone does not certify a hardware change |
| Changeover | Close old port, sleep 80 ms, reopen with the target baud | MCU sends `@READY:2000000\r\n` on success, or `@ERR:UNSUPPORTED` / `@ERR:BAD_BAUD` on failure |
| New rate | Look for READY, otherwise clear input, send LF, consume a line, send PING and look for PONG | GUI marks Y only for ACK and (READY or PONG at the target baud) |
| Payload | Open, clear input/output, write digits and wait for the same number of bytes | All packet bytes must be equal for a successful echo |

The handshake token loop uses a deadline of `max(1.5,4*timeout)` seconds; READY uses `max(2.0,5*timeout)`. A blocking `readline()` or `read()` can still extend the actual elapsed time beyond that loop deadline. This is not precise real-time scheduling. The switch row's `sent` includes the SETBAUD bytes only; `recv` adds the last ACK and READY line lengths, not the complete fallback PONG exchange. `@PING\n` is 6 B and `@PONG\r\n` is 7 B; the pre-sync LF is not counted in those six sent bytes. Token detection uses substring matching, not uniquely sequenced requests and responses. The reported kbps for such control rows is not echo bandwidth.

**Startup setting discrepancy:** today's SMC project configures SCI5 for 2 Mbaud and the generated [SMR/SEMR/BRR/MDDR](../../src/smc_gen/Config_SCI5/Config_SCI5.c#L64-L87) includes bit-rate modulation. However, `uart_dma_port_init()` merely initializes `g_uart_baud=115200` and DMA addresses; `start()` does not call `set_baud(115200)`. Foreground prints `ready@115200` and GUI always probes 115200 first. Even `@GETBAUD` reports a variable, not actual measured wire speed. Reconcile the programmed image and measured bit width first. References: [init/start](../../src/app/uart_dma/uart_dma_port.c#L41-L63), [banner](../../src/app/uart_dma/uart_dma_demo.c#L26-L38), [GETBAUD](../../src/app/uart_dma/uart_dma_demo.c#L211-L216).

When a GUI switch fails, the worker proceeds to its next candidate but updates `current_baud` only after a successful switch. If the old-rate ACK arrived but the new-rate READY/PING did not, the endpoints might now be unsynchronized. The next failure is therefore not an independent observation of a hardware speed limit.

### Why the two CLIs need different interpretations

- The descending tool opens at the target baud and probes one packet. If it fails, it tries a one-time `e` and then tests all remaining packets, including after failures. [Probe and recovery](uart_desc_loss_scan.py#L49-L59), [packet loop](uart_desc_loss_scan.py#L62-L116), [main loop](uart_desc_loss_scan.py#L135-L176). But `e` is a **toggle**, not a command that guarantees echo is enabled; it can be counterproductive if echo was already enabled or the baud is wrong. No command makes the MCU switch to the currently probed baud. The output first describes what the host received when probing that rate.
- The stable-point tool [discovers from 17 predefined rates](uart_stable_point_scan.py#L35-L76), returns to the base, waits for the old-rate ACK with a 2 s loop deadline, sleeps 120 ms after close, then uses new-rate PING with a 1.5 s logical deadline rather than waiting for READY. Between rounds it attempts to return to base, discover again if necessary, and recover a second time. A failed recovery emits `recover_base_fail` or `recover_base_fail2:...`, **skipping payload stress**. [Round loop L147–193](uart_stable_point_scan.py#L147-L193). A failed new-rate PING can leave `cur` at its old assumption; “known base” is not proof of actual synchronization.
- The MCU also supports `@AUTOSWEEP:start,end,step,interval_ms` (nonzero step, interval ≥10 ms). It emits `@SWEEP:SET` before switching, `@SWEEP:OK` on success, or `@SWEEP:ERR` and stops on failure. It delays in the foreground software loop, not a precision hardware timer; host timing must follow the target windows. The autosweep CSVs are retained historical artifacts, not evidence of a standalone autosweep-follow script among these three current Python files. See [MCU L218–321](../../src/app/uart_dma/uart_dma_demo.c#L218-L321).

## 4. 2 Mbaud means two million wire bits per second, not two million bits of application data

Each 8N1 byte consists of one start bit, eight data bits and one stop bit. For a 128-byte packet:

| Calculation | 115200 baud | 2,000,000 baud | 2,400,000 baud |
| --- | ---: | ---: | ---: |
| Bit time 1/B | 8.681 µs | 0.500 µs | 0.417 µs |
| Wire time per byte 10/B | 86.806 µs | 5.000 µs | 4.167 µs |
| Gapless 128 B one direction 1280/B | 11.111 ms | 0.640 ms | 0.533 ms |
| Fully serialized both directions 2560/B | 22.222 ms | 1.280 ms | 1.067 ms |
| Ideal one-direction 8N1 payload capacity 0.8B | 92.16 kbps | 1600 kbps | 1920 kbps |

The fully serialized round trip is a reference model, not a UART hard limit: a full-duplex echo can overlap the two directions. The real tool writes and flushes a packet, waits for its echo, then sends the next packet. Python scheduling, USB adapter/driver latency, per-byte DMA and ISR handling, foreground processing and possible retries all influence the elapsed time.

GUI [L398–492](uart_rate_tester.py#L398-L492) starts the clock **before** opening the port, checks Stop each packet, writes and flushes, then assembles exactly the expected return length. Short reads indicate timeout; a full-length return with wrong content means mismatch. The first bad packet stops this baud. The sent/recv columns are byte counts, not packet counts; partial returns contribute to the `recv*8 / seconds / 1000` rate even if they aren't valid echoes. A blocking read limits Stop responsiveness, and Done / 100% means the worker finished, not that every candidate passed. UI updates use `root.after`, the log queue drains every 120 ms, and CSVs are written from the existing results list. Start does not clear it, so use Clear Results to separate independent runs. See [L138–174](uart_rate_tester.py#L138-L174) and [L512–549](uart_rate_tester.py#L512-L549).

The descending tool's [dynamic timeout L43–46](uart_desc_loss_scan.py#L43-L46) is:

```text
wire_time = 20*payload_length / baud
timeout = max(base_timeout, 8*wire_time + 0.010)
```

With default 128 B, the formula gives 0.02024 s at 2M, 0.18778 s at 115200 and 0.21480 s at 100k. Both CLI tools keep testing later packets after a failed packet, without clearing buffers between every packet. A late return could contaminate the next echo. They classify timeout vs mismatch based on length and content; descending computes failure rates and **received-byte** throughput, while stable-point CSV has no elapsed time/byte count from which to calculate kbps. I/O exceptions can also populate all-failed records, not that many actual on-wire timeouts. See [descending stats](uart_desc_loss_scan.py#L94-L116) and [stable-point stress](uart_stable_point_scan.py#L89-L132).

## 5. Read the archives by stage, not by the highest number on the baud axis

![Historical baud-state matrix](docs/historical-baud-matrix.svg)

The 63 rows of [stable_point_scan_20260215_094537.csv](results/stable_point_scan_20260215_094537.csv) represent 21 baud candidates × 3 rounds. At both 2M and 2.4M, all three rounds record a successful switch/echo stage with 0% packet loss, zero timeout and mismatch. At 2.1/2.2/2.3M, nine rounds, plus round one at 2.5M, report `switch_fail:ping_new_fail`. The other two rounds at 2.5M and the 45 rounds at 2.6–4M report `recover_base_fail`. In total: **6 successful rounds, 10 switch failures and 47 unavailable base recoveries**. The failure rows populate timeout=300 as a failure placeholder for the configured packet target, without sending the corresponding stress packets. This differs from the script's present default of 400 packets/round; don't merge these settings or count the 47 recovery failures as validated tests of high baud rates.

The [pointwise scan](results/pointwise_2m_to_4m_20260215_015021.csv) is a different flow: 500 successful packets at 2M and 2.4M, approximately 59.897 and 59.750 kbps. Four rates (2.1/2.2/2.3/2.5M) fail a new-rate PING; the 15 rates 2.6–4M fail the ACK at the old rate. This last category says nothing conclusive about successful target-rate physical reception.

![Wire rate versus archived echo](docs/echo-throughput.svg)

The [long 2M run](results/agent_2m_retest_20260215_013332.csv) records 3000/3000 good packets, 384000 B returned, 50.255691 s:

```text
128 B × 3000 = 384000 B
384000 × 8 / 50.255691 / 1000 = 61.127... kbps
Average elapsed per complete echo = 16.752 ms (50.255691 / 3000)
Ideal one-direction capacity = 2M × 8/10 = 1600 kbps
This echo rate is approximately 3.82% of that reference capacity,
not a measurement of UART occupancy.
```

Do not subtract 1.28 ms from 16.752 ms and call the remainder fixed MCU overhead. Directions can overlap; PC scheduling and port opening are included, and the archive does not provide timestamped component measurements. What the record does support is about 61 kbps of useful returned payload for this zero-failed-packet run, **not a continuous silicon DMA throughput limit**.

The [windowed autosweep-follow file](results/autosweep_follow_windowed_20260215_014543.csv) happens to record 200 successful packets each at 2.1/2.2/2.3/2.5M, but does not confirm PONG at 2M or 2.4M. The [from115200 file](results/autosweep_follow_from_115200_20260215_014445.csv) records 120 packets at each reachable point. These runs and host-driven switching use different synchronization conditions; the logs do not identify an identical firmware image and full setup. Taking the union of these successful points and calling every rate from 2–2.5M stable would be unwarranted.

A second warning comes from the descending runs. In the [first](results/desc_100k_scan_20260215_011437.csv), 700k and 600k both returned 25600/25600 bytes yet all 200 packets mismatched. In the [second](results/desc_100k_scan_20260215_012747.csv), both returned 19200/19200 bytes yet all 150 packets mismatched. **0% byte count loss and 100% wrong packet content can coexist.** All 25 baud points in each record have zero successful echoes. That does not show that even 100k is physically impossible: the descending host may not have been synchronized with the MCU.

### Now consider the divider: the present source can even reject 2.4M

The [port routine L199–286](../../src/app/uart_dma/uart_dma_port.c#L199-L286) searches eight table divisors (32/16/64/32/12/48/192/768) using `BSP_PCLKA_HZ`. For each divisor D and desired baud B, find N = round(F/(D×B)), BRR = N−1, computed baud = floor(F/(D×N)), and integer error = `floor(abs(actual−B)*1000/B)`. The comparison selects a strictly smaller integer per-mille error (first table entry wins ties); BRR >255 is skipped, the target must be 9600–4000000, and the candidate is rejected if error exceeds 25‰. Runtime switching disables modulation. Replaying the **software formula** at the project's F=120 MHz yields:

| Requested | Chosen D / BRR | Calculated rate | Integer error | Software gate |
| ---: | ---: | ---: | ---: | --- |
| 115200 | 16 / 64 | 115384 | 1‰ | Accept |
| 2.0M | 12 / 4 | 2000000 | 0‰ | Accept |
| 2.1M | 12 / 4 | 2000000 | 47‰ | Reject |
| 2.2M | 12 / 4 | 2000000 | 90‰ | Reject |
| 2.3M | 16 / 2 | 2500000 | 86‰ | Reject |
| 2.4M | 16 / 2 | 2500000 | 41‰ | Reject |
| 2.5M | 16 / 2 | 2500000 | 0‰ | Accept |
| 3.0M | 12 / 2 | 3333333 | 111‰ | Reject |
| 3.3M / 3.4M | 12 / 2 | 3333333 | 10‰ / 19‰ | Accept |
| 3.7M | 32 / 0 | 3750000 | 13‰ | Accept |
| 3.8M | 16 / 1 | 3750000 | 13‰ | Accept |
| 4.0M | 16 / 1 | 3750000 | 62‰ | Reject |

**The archived 2.4M success contradicts this current software gate**, while the 2.5M arithmetic accept does not match the archived host-switch failure. Higher numerical accept points such as 3.3M were not exercised in the stable-point archive due to base recovery failures. The gate, actual SCI clock/registers, measured wire speed, and full echo results are distinct observations. The project specifies PCLKA 120 MHz, but SCI5 CountingClockB/PCLKB 60 MHz; the software uses PCLKA. Therefore these are the current routine's arithmetic decisions, not verified wire speed or a proven root cause. See the [main clock discussion](../../README.en.md) and [divider table](../../src/app/uart_dma/uart_dma_port.c#L5-L38).

## 6. CSV map: 21 files, 255 rows, seven header schemas

These are all retained original artifacts, not rewritten or merged. Depending on schema, `ok` may be a Y/N indicator, a 0/1 status or successful-packet count. `recv` may count bytes; `timeout` may denote actual short reads, control-stage failure or a placeholder. In particular the nine GUI CSVs are two families of cumulative snapshots. The first five grow from one to five lines; the last four grow from one to seven. Do not add their 31 rows and claim 31 independent runs.

| Archive (2026-02-15 file suffix) | Rows | What they show |
| --- | ---: | --- |
| [002132](results/uart_rate_scan_20260215_002132.csv) / [002142](results/uart_rate_scan_20260215_002142.csv) / [002202](results/uart_rate_scan_20260215_002202.csv) / [002230](results/uart_rate_scan_20260215_002230.csv) / [002234](results/uart_rate_scan_20260215_002234.csv) | 1+2+3+4+5 | Five accumulated empty bad-pong rows, no payload |
| [002501](results/uart_rate_scan_20260215_002501.csv) / [002513](results/uart_rate_scan_20260215_002513.csv) / [002515](results/uart_rate_scan_20260215_002515.csv) / [002518](results/uart_rate_scan_20260215_002518.csv) | 1+3+5+7 | One UNKNOWN_CMD, three successful handshakes followed by equal-length mismatch of first 512 B packet |
| [agent_cli 004135](results/agent_cli_scan_20260215_004135.csv) | 5 | 25600 B stress at 115200, followed by 230400 READY and further 115200 handshake failures |
| [resync 004341](results/agent_cli_scan_resync_20260215_004341.csv) | 20 | Two runs through 921600, new-rate PING fail at 1M |
| [after_baud_algo 005400](results/agent_cli_scan_after_baud_algo_20260215_005400.csv) | 48 | Three runs through 2M (38400 B/run; 60.22–60.43 kbps), 3M PING fail |
| [desc 011437](results/desc_100k_scan_20260215_011437.csv) / [012747](results/desc_100k_scan_20260215_012747.csv) | 25+25 | 200 and 150 packets/point; equal-length mismatch, partial returns, absent returns |
| [2M retest 013332](results/agent_2m_retest_20260215_013332.csv) | 1 | 3000 packets / 384000 B, 61.127 kbps |
| [asc 013630](results/asc_100k_scan_20260215_013630.csv) / [host deterministic 014834](results/asc_100k_host_deterministic_20260215_014834.csv) | 2+2 | 2M successes 1000 / 800 packets; 2.1M switch fail |
| [autosweep follow 014445](results/autosweep_follow_from_115200_20260215_014445.csv) / [windowed 014543](results/autosweep_follow_windowed_20260215_014543.csv) | 6+6 | 120 / 200 packets at reachable points differing from host-driven scans |
| [pointwise 015021](results/pointwise_2m_to_4m_20260215_015021.csv) | 21 | 500 packets each at 2M/2.4M; four new-rate PING failures and 15 ACK failures |
| [stable point 094537](results/stable_point_scan_20260215_094537.csv) | 63 | Three rounds/point; 6 successes / 10 switch failures / 47 recovery failures |

For an offline replay, run `python docs/review_results.py` ([script](docs/review_results.py)) from this directory (Python standard library only). It checks the archival row/schema counts, cumulative GUI prefixes, failure stages, 2M goodput and reproduces the current divider arithmetic. It **does not import pyserial, open a COM port, send commands, or create new measurement results**. This is a consistency check of the repository's historical records, not a certification or repetition of the historical board experiment.

## 7. Use the failing stage to choose the next measurement

| Observation | What to distinguish next (not a diagnosed root cause) |
| --- | --- |
| No 115200 PONG or UNKNOWN_CMD | Verify flashed version, actual bit width, TX/RX/GND and COM ownership. Check a real LF rather than literal backslash+n; keep control characters out of echo data. |
| Old-rate ACK missing | Recover a known communicating baud first; preserve the outgoing command, incoming text and wire trace. Don't charge the failure to the untested target rate. |
| ACK but no new-rate READY/PING | Separate firmware set_baud result, actual registers/clock and final old-rate stop bit from host close/reopen timing; READY can be lost in the window. |
| New-rate token succeeds but short packets follow | Inspect [diagnostics](../../src/app/uart_dma/uart_dma_demo.c#L133-L145): rx, rx_ovr, tx, tx_to, rx_err; examine CPU ring/DMA rearming, SCI error status and host buffering. Compare with a known working low rate using the same build. |
| Equal-length mismatch | Preserve the first differing byte and neighboring frame bytes; distinguish stale echoes, interference, inserted command text and repeating-pattern ambiguities. Count alone is not enough. |
| Most descending probes fail | First show that MCU and PC have the same baud before interpreting loss. Avoid blindly toggling e. |
| All later points fail after a failed switch | Stop and independently recover the actual base, then test individual target points. Don't turn skipped candidates into a hardware ceiling. |

Use the tool only on a confirmed communication bench. If the target is currently controlling a power stage, motor or another load, isolate it into a standalone UART experiment rather than letting this tester modify an active application. Diagnostic commands themselves consume bandwidth and insert text; compare counter baselines/deltas separately from the echo payload.

Useful next-run records include exact image and source revision, PCLKA/PCLKB/SCI5 settings, measured bit width, adapter/length/voltage, independent recovery before each candidate, payload size/count, TX/RX completion timestamps, and the first raw error bytes. Establish reachability before increasing the number of packets and rounds. Even 3000 zero-failure packets describe a finite sample, not a perpetual no-error guarantee; production qualification needs separate coverage and confidence targets.

The lasting lesson is not a single maximum-rate number. It is knowing **which stage has evidence and which stage was not tested at all**.
