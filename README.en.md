# RX26T UART + DMA serial communication and baud-rate validation

[中文](README.md) · [Host tester](tools/UartRateTester/README.md) · [Change records](docs/CHANGE_RECORDS.md)

## 1. Purpose and scope

This project examines SCI5 serial communication with the RX26T DMAC: receive/transmit behavior, runtime baud switching, data integrity, and error recovery. It is a standalone communication experiment, not a FOC motor-control implementation. Although the project directory retains “Motor” in its name, main() currently invokes only the UART demo.

RXI5 activates DMAC0 for one received byte; the completion ISR enqueues it in a software ring and rearms the DMA channel. TX uses a software-triggered DMAC1 transfer for each byte and waits for a completion callback with a timeout. The Python host supplies command handshakes, echo tests, rate sweeps and CSV output. Physical line rate, DMA movement, application processing and end-to-end payload throughput are distinct metrics.

## 2. Hardware and wiring

This original logical diagram is derived from the current Smart Configurator configuration, not from a physical board schematic.

```mermaid
flowchart LR
  PC["PC / Python + pyserial"] <--> U["USB-UART adapter, voltage matched"]
  U -->|"TX → PB6 / RXD5 (pin 17)"| MCU["RX26T R5F526TFCxFM"]
  MCU -->|"PB5 / TXD5 (pin 18) → RX"| U
  U ---|"Common GND"| MCU
  DBG["Compatible RX debugger"] --- MCU
```

| Item | Current project evidence |
|---|---|
| MCU | .cproject and .scfg select R5F526TFCxFM; repository name FADFM is not device evidence |
| SCI5 RXD | PB6, package pin 17; MPC.PB6PFS=0x0A |
| SCI5 TXD | PB5, package pin 18; MPC.PB5PFS=0x0A |
| Wiring | Adapter TX to MCU RX, adapter RX from MCU TX, common ground |
| Electrical interface | Logic-level UART; do not directly attach RS-232 voltage levels or RS-485 A/B. Confirm actual I/O voltage and prevent supply backfeed |
| Debug | Compatible target and RX debugger; power only the communication setup, not an inverter or high-voltage power stage |

Verify signal levels, idle-high TX, common ground and continuity before increasing baud. Connector/header pinout, USB adapter model, actual cable length and probe details are not established in the source.

## 3. Software and configuration

| Item | Source-recorded setup |
|---|---|
| IDE/compiler | e² studio .project/.cproject; CC-RX v3.07.00. Exact IDE release not inferred |
| SMC | RX26TFADFM_UART_DMA_Motor.scfg; r_bsp 7.70; SCI 1.12.0; DMAC 1.8.0 |
| Clocks | SMC ICLK=120 MHz, PCLKA=120 MHz, PCLKB=60 MHz; SCI5 CountingClockB=60 MHz |
| UART | 8N1, LSB first, internal clock; RXI5/TXI5 priorities 10 |
| Current generated startup setting | .scfg Bitrate FreeValue=2000000; generated BRR=0x00, MDDR=0x89, bit-rate modulation enabled |
| DMAC0 | SCI5 RXI5, normal mode, 8-bit, fixed source/destination, count=1, completion interrupt priority 10 |
| DMAC1 | software trigger, normal mode, 8-bit, fixed source/destination, count=1 |
| Software ring | 256-byte array, one reserved slot, effective capacity 255 bytes; full ring increments rx_overrun_count |

**Startup configuration discrepancy:** the application initializes g_uart_baud to 115200 and prints ready@115200; the GUI also starts at 115200. The current generator, however, selects 2 Mbps, and init() binds DMA addresses and variables without calling set_baud(115200). Therefore neither the banner nor @GETBAUD establishes actual wire speed. Check which image is flashed, read SCI5.SMR/SEMR/BRR/MDDR and measure bit width before running a baud scan. Historical results are not uniquely tied to the current Git HEAD.

## 4. Architecture and implementation

```mermaid
flowchart TB
  R["SCI5.RDR — RXI5"] --> D0["DMAC0: one byte"]
  D0 --> S["g_sci5_rx_byte"]
  S --> ISR["Completion ISR: enqueue / drop if full"]
  ISR -->|"reload DMCRA = 1; start"| D0
  ISR --> F["Software RX ring: 255 usable"]
  F --> A["main / demo: poll, parse or echo"]
  A --> D1["DMAC1: software trigger per byte"]
  D1 --> T["SCI5.TDR → TXD5"]
  T --> E["TXI5 or TEI5 callback sets tx_done"]
  E --> A
```

| Source | Role |
|---|---|
| [main](src/RX26TFADFM_UART_DMA_Motor.c) | Executes uart_dma_demo_run_forever() |
| [demo](src/app/uart_dma/uart_dma_demo.c) | Echo, commands, diagnostics and autosweep |
| [port](src/app/uart_dma/uart_dma_port.c) | DMA address binding, start/stop, ring, baud search and counters |
| [SCI5](src/smc_gen/Config_SCI5/Config_SCI5.c) / [callbacks](src/smc_gen/Config_SCI5/Config_SCI5_user.c) | Generated setup and application callback bridge |
| [DMAC0](src/smc_gen/Config_DMAC0/Config_DMAC0.c) / [DMAC1](src/smc_gen/Config_DMAC1/Config_DMAC1.c) | Request source, data transfer and rearming |
| [Host tool](tools/UartRateTester/uart_rate_tester.py) | Handshake, scan, packet comparison, CSV |

Despite its name, tx_async() polls for every byte and is not a non-blocking block-DMA interface. Its 2,000,000 timeout threshold is loop iterations, not milliseconds. Both TXI5 and TEI5 currently invoke the same completion callback, so tx_done is not proof of the final stop bit leaving the wire; verify the final edge/TEI before switching rates. RX DMA requires an ISR rearm per byte and is not an autonomous cyclic DMA stream. The [historical middleware flow](docs/MIDDLEWARE_FLOW_UART_DMA.md) describes an earlier one-byte mailbox; current code uses the software ring.

### Baud calculation boundaries

The port searches SMR/SEMR/BRR candidates using BSP_PCLKA_HZ. It rounds N, computes baud=clock/(divisor×N), sets BRR=N−1, truncates relative error to integer per-mille and rejects error above 25‰; requested range is 9600 to 4000000. Runtime switching disables bit-rate modulation, unlike generated startup.

The following is an arithmetic replay of the current candidate algorithm using the configured 120 MHz PCLKA, **not actual SCI5 line-speed evidence**. The selected SCI clock and effective hardware divisors (including 60 MHz PCLKB) must be reconciled with the hardware manual and measured signal.

| Requested bps | Selected divisor / BRR | Calculated bps | Algorithm gate |
|---:|---:|---:|---|
| 115200 | 16 / 64 | 115384 | Pass |
| 2000000 | 12 / 4 | 2000000 | Pass |
| 2100000 | 12 / 4 | 2000000 | Reject (47‰) |
| 2400000 | 16 / 2 | 2500000 | Reject (41‰) |
| 2500000 | 16 / 2 | 2500000 | Pass |
| 4000000 | 16 / 1 | 3750000 | Reject (62‰) |

Historical echo success at 2.4 Mbps conflicts with the current algorithm's calculated gate. Reconcile firmware image, clock and modulation first rather than treating the record as a current software guarantee.

## 5. Build and run

1. Import the existing project into e² studio, select the matching MCU and CC-RX toolchain, review HardwareDebug and the existing generated code before any regeneration. Clean/Build and check compilation and link output.
2. Program the matching newly built image, reset/run, record version and measured baud, and establish a command response before scanning. If the emulator is occupied, close other debugger connections or follow the board's debug flow.
3. Use Python 3.10+, Tkinter and pyserial with Windows COM access.

```powershell
python -m pip install pyserial
python tools\UartRateTester\uart_rate_tester.py
```

Use 8N1. Character commands h/s/t/b/c/e invoke help, statistics, test token, 256-byte burst, clear counters or echo toggle. @ begins a command, terminated by CR or LF. The test GUI uses digits 0–9 to avoid command characters; arbitrary binary is not a transparent echo payload.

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

ACK precedes set_baud(), so it alone is not success. GUI requires ACK and READY or a new-rate PONG. @GETBAUD reports the target variable, not measured speed. MCU autosweep commands @AUTOSWEEP:start,end,step,ms, @AUTOSWEEP:STOP and @AUTOSWEEP:STATUS use software delay and require the host to follow; this is not a deterministic high-speed sweep guarantee. Run CLI tools with --help to review arguments and see the [host guide](tools/UartRateTester/README.md).

## 6. Historical evidence and limits

These are archived results dated 2026-02-15, not measurements repeated in this documentation update.

| Evidence | Reported result | Interpretation |
|---|---|---|
| [2 Mbps retest CSV](tools/UartRateTester/results/agent_2m_retest_20260215_013332.csv) | 3000 × 128 bytes, zero timeout/mismatch, 61.127 kbps | Single-packet round-trip effective throughput, not physical 2 Mbps line speed |
| [Stable-point CSV](tools/UartRateTester/results/stable_point_scan_20260215_094537.csv) | 2.0M and 2.4M switch_ok=1 and zero packet loss for three rounds each; 2.1–2.3M switch failed; many recovery failures from 2.5M onward | Discrete valid points, not a continuous operating range; a failed recovery is not BER |
| [Change records](docs/CHANGE_RECORDS.md) | Record 13 reported historical pass to 2M; Record 21 later saw current_baud=None and no response | Past result is not current board state or production qualification |

8N1 consumes at least ten wire bits per payload byte. At 2 Mbps the ideal one-direction payload ceiling is 200000 B/s=1600 kbps before software, USB and protocol overhead. The 61.127 kbps historical result is useful payload throughput in that test. GUI mismatch/timeout counters are packet-level observations, not physical BER. Distinguish a failed handshake from data loss after a link is established.

### Reproduction and troubleshooting

| Symptom | First check |
|---|---|
| No @PONG | Flashed image, 8N1, TX/RX wiring, actual line rate, command terminator, COM and echo state |
| ACK but no response at new rate | Old/new edge, SMR/SEMR/BRR/MDDR, real clock and TXI/TEI behavior; recover known rate first |
| rx_ovr grows | Software ring full; consumer service/ISR rate; not equivalent to hardware ORER |
| rx_err grows | SCI ERI event; inspect physical waveforms and error flags; counter does not distinguish individual error types |
| tx_to grows | Callback wait-loop timeout; inspect DMA and SCI interrupt states plus TXD waveform |

Keep application logic in src/app and preserve generator-protected user regions; see [SMC modifications](docs/SMC_GEN_MODIFICATIONS.md) and [regeneration checklist](docs/SMC_REGEN_CHECKLIST.md). Documentation-only update; no new target build, flash or UART hardware test, and no assertion of verified 4 Mbps operation.
