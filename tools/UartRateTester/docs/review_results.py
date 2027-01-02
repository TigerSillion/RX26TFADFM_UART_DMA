"""Offline review of the archived 2026-02-15 CSVs. Never opens serial ports.

This reproduces documentation arithmetic only. It does not repeat a historical
hardware test or infer a baud limit. Run with Python 3.10+ and standard library.
"""
from collections import Counter
import csv
from pathlib import Path

RESULTS = Path(__file__).resolve().parents[1] / "results"


def read(name):
    with (RESULTS / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def divider_gate(baud, clock=120_000_000):
    # Source-order replay of uart_dma_port_set_baud (not a SCI model).
    best = None
    for d in (32, 16, 64, 32, 12, 48, 192, 768):
        if clock < d * baud:
            continue
        n = max(1, (clock + (d * baud) // 2) // (d * baud))
        brr = n - 1
        if brr > 255:
            continue
        actual = clock // (d * n)
        error = abs(actual - baud) * 1000 // baud
        if best is None or error < best[0]:
            best = (error, d, brr, actual)
    return best


def main():
    files = sorted(RESULTS.glob("*.csv"))
    # Restrict to 2026-02-15 snapshots even if newer measurements are added.
    files = [f for f in files if "20260215_" in f.name]
    rows = {f.name: read(f.name) for f in files}
    schemas = Counter(tuple(records[0]) for records in rows.values())
    assert (len(files), sum(map(len, rows.values())), len(schemas)) == (21, 255, 7)
    print("Historical files, rows, schemas:", len(files), sum(map(len, rows.values())), len(schemas))
    for name, records in rows.items():
        print(len(records), name)

    for group in (
        ("002132", "002142", "002202", "002230", "002234"),
        ("002501", "002513", "002515", "002518"),
    ):
        snapshots = [rows[f"uart_rate_scan_20260215_{s}.csv"] for s in group]
        for old, new in zip(snapshots, snapshots[1:]):
            assert new[:len(old)] == old
        print("GUI family:", [len(x) for x in snapshots], "cumulative prefix verified")

    stable = rows["stable_point_scan_20260215_094537.csv"]
    assert len({(r["baud"], r["round"]) for r in stable}) == 63
    assert sorted(Counter(r["baud"] for r in stable).values()) == [3] * 21
    status = Counter()
    for r in stable:
        if r["switch_ok"] == "1":
            assert float(r["pkt_loss_pct"]) == int(r["timeout_pkts"]) == int(r["mismatch_pkts"]) == 0
            status["success"] += 1
        else:
            # These are placeholders from the control-loop failure branch, not
            # measured timeout packets: see uart_stable_point_scan.py L163-184.
            assert float(r["pkt_loss_pct"]) == 100 and int(r["timeout_pkts"]) == 300
            status[r["first_fail"].split(":")[0]] += 1
    assert status == {"success": 6, "switch_fail": 10, "recover_base_fail": 47}
    assert Counter(r["baud"] for r in stable if r["switch_ok"] == "1") == {"2000000": 3, "2400000": 3}
    print("Stable point stages:", dict(status))

    point = rows["pointwise_2m_to_4m_20260215_015021.csv"]
    reached = [r for r in point if r["reachable"] == "1"]
    assert [(int(r["baud"]), int(r["ok"])) for r in reached] == [(2_000_000, 500), (2_400_000, 500)]
    state = Counter(r["first_fail"].split(":")[1] for r in point if r["reachable"] == "0")
    assert state == {"ping_new_fail": 4, "ack_fail": 15}
    print("Pointwise failure stages:", dict(state))

    for suffix, packet_total in (("014445", 120), ("014543", 200)):
        name = next(k for k in rows if k.endswith(suffix+".csv"))
        assert {int(r["baud"]) for r in rows[name] if r["reachable"] == "1"} == {2_100_000, 2_200_000, 2_300_000, 2_500_000}
        assert all(int(r["ok"]) == packet_total for r in rows[name] if r["reachable"] == "1")
    for suffix, packet_total in (("011437", 200), ("012747", 150)):
        archive = rows[f"desc_100k_scan_20260215_{suffix}.csv"]
        assert all(int(r["ok_pkts"]) == 0 for r in archive)
        for r in archive:
            if int(r["baud"]) in (600_000, 700_000):
                assert int(r["mismatch_pkts"]) == packet_total
                assert int(r["sent_bytes"]) == int(r["recv_bytes"]) == packet_total*128
    r, = rows["agent_2m_retest_20260215_013332.csv"]
    assert int(r["packets"]) == int(r["ok"]) == 3000
    assert int(r["sent"]) == int(r["recv"]) == 3000*128
    assert int(r["mismatch"]) == int(r["timeout"]) == 0
    kbps = int(r["recv"]) * 8 / float(r["sec"]) / 1000
    assert abs(kbps - float(r["kbps"])) < 0.0005
    print(f"2M echo: {kbps:.6f} kbps, {float(r['sec'])/3000*1000:.6f} ms/packet, "
          f"{kbps/1600*100:.6f}% of ideal one-direction 8N1 payload capacity")
    print("Source arithmetic, NOT hardware:")
    for baud in [115_200, *range(2_000_000, 4_000_001, 100_000)]:
        e, d, brr, actual = divider_gate(baud)
        print(baud, d, brr, actual, e, "accept" if e <= 25 else "reject")
    assert divider_gate(2_400_000) == (41, 16, 2, 2_500_000)
    assert divider_gate(2_500_000) == (0, 16, 2, 2_500_000)
    print("PASS: archive consistency and formula replay; no serial access")


if __name__ == "__main__":
    main()
