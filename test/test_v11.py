# SPDX-License-Identifier: Apache-2.0
"""Pin-level tests added for V1.1.

test_golden_trace in test.py is left untouched: it is the proof that normal
operation did not move. Every test here drives only the pins, so it also runs
on the routed netlist in the gate-level job.
"""

import csv
import random
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ref_model import RefModel  # noqa: E402

VECTOR_DIR = Path(__file__).resolve().parents[1] / "sim"
DEFAULT_CFG = (3 << 4) | 8      # uio_in[7:1]: leak code 3, delta code 8, alarm threshold 64
SELF_TEST_PREFIX = 0b100        # uio_in[7:5]: reserved for the self-test mode


def load_golden():
    stimulus = [int(word, 16) for word in (VECTOR_DIR / "vectors_in.hex").read_text().split()]
    with (VECTOR_DIR / "vectors_expected.csv").open(newline="") as golden_file:
        expected = list(csv.DictReader(golden_file))
    assert len(stimulus) == len(expected) == 2000
    return stimulus, expected


def golden_uo(row):
    alarm = int(row["alarm"])
    return (int(row["v_mem"]) & 0xF0) | (int(row["spike"]) << 3) | (alarm << 1) | alarm


async def reset(dut, cfg=DEFAULT_CFG, start_clock=True):
    """Reset with the strobe low. Returns on a falling clock edge.

    Each test starts the clock once; pass start_clock=False to reset again later in the same test.
    """
    if start_clock:
        Clock(dut.clk, 100, unit="ns").start()
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = cfg << 1
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 3)
    await Timer(5, unit="ns")
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 2)
    await FallingEdge(dut.clk)


async def set_config(dut, cfg):
    """Change uio_in[7:1] with the strobe low. Call and return on a falling clock edge."""
    dut.uio_in.value = cfg << 1
    await ClockCycles(dut.clk, 1)
    await FallingEdge(dut.clk)


async def send(dut, sample, cfg, high=2, period=4, release_data_after=None):
    """Present one sample. Call on a falling clock edge; returns on one, `period` clocks later.

    The strobe rises 3 ns after the call and stays high for `high` rising edges.
    Returns uo_out read 20 ns after the fourth rising edge, which is the edge that
    updates the replicas, and uo_out at the end of the period. The spike bit is
    high only until the fifth rising edge.
    """
    assert 1 <= high < period and period >= 4
    dut.ui_in.value = sample
    await Timer(3, unit="ns")
    dut.uio_in.value = (cfg << 1) | 1
    after_update = None
    for edge in range(1, period + 1):
        await ClockCycles(dut.clk, 1)
        if edge == 4:
            await Timer(20, unit="ns")
            after_update = int(dut.uo_out.value)
        await FallingEdge(dut.clk)
        if edge == high:
            await Timer(3, unit="ns")
            dut.uio_in.value = cfg << 1
        if edge == release_data_after:
            dut.ui_in.value = sample ^ 0xFF
    assert int(dut.uio_oe.value) == 0 and int(dut.uio_out.value) == 0, "active bidirectional outputs"
    return after_update, int(dut.uo_out.value)


async def send_and_check(dut, ref, sample, cfg, **timing):
    """Send one sample and compare uo_out after the update with the reference model."""
    expected = ref.sample(sample, cfg)
    observed, settled = await send(dut, sample, cfg, **timing)
    assert observed == expected, (
        f"cfg 0x{cfg:02x} sample 0x{sample:02x}: uo_out=0x{observed:02x}, expected 0x{expected:02x}"
    )
    return observed, settled


@cocotb.test()
async def test_ref_model_matches_golden(dut):
    """The reference model reproduces all 2,000 golden rows, including the full membrane value."""
    await Timer(1, unit="ns")
    stimulus, expected = load_golden()
    ref = RefModel()
    for sample, row in zip(stimulus, expected):
        assert ref.sample(sample, DEFAULT_CFG) == golden_uo(row), f"sample {row['sample_idx']}: uo_out"
        assert ref.v == [int(row["v_mem"])] * 3, f"sample {row['sample_idx']}: membrane"


@cocotb.test()
async def test_config_sweep(dut):
    """Every configuration code against the reference model.

    Each code gets samples one below, exactly at and one above its delta threshold,
    then 60 samples that swing between the rails.
    """
    rng = random.Random(2611)
    ref = RefModel()
    await reset(dut)
    codes = 0
    saturated = False
    alarmed = set()
    for cfg in range(128):
        if (cfg >> 4) == SELF_TEST_PREFIX:
            continue
        codes += 1
        delta_th = 2 * (cfg & 0xF)
        await set_config(dut, cfg)
        for delta in (delta_th - 1, delta_th, delta_th + 1):
            if delta < 0:
                continue
            base = rng.randrange(0, 256 - delta)
            await send_and_check(dut, ref, base, cfg)
            observed, _ = await send_and_check(dut, ref, base + delta, cfg)
            assert ((observed >> 3) & 1) == int(delta >= delta_th), (
                f"cfg 0x{cfg:02x}: a step of {delta} against a threshold of {delta_th}"
            )
        for _ in range(60):
            sample = rng.choice((0, 255, rng.randrange(256)))
            observed, _ = await send_and_check(dut, ref, sample, cfg)
            saturated = saturated or 255 in ref.v
            if observed & 1:
                alarmed.add(cfg >> 4)
    assert codes == 112
    assert saturated, "the sweep never drove the membrane to 255"
    assert {0b001, 0b010, 0b011, 0b110, 0b111} <= alarmed, f"settings that alarmed: {sorted(alarmed)}"


@cocotb.test()
async def test_strobe_and_data_timing(dut):
    """The documented interface limits.

    A strobe two clocks high and two clocks low, data released after the fourth
    rising edge, and a strobe held high far longer than needed.
    """
    rng = random.Random(1203)
    ref = RefModel()
    cfg = DEFAULT_CFG
    await reset(dut)
    for _ in range(40):
        await send_and_check(dut, ref, rng.randrange(256), cfg, high=2, period=4)
    for _ in range(40):
        _, settled = await send_and_check(dut, ref, rng.randrange(256), cfg, high=2, period=6, release_data_after=4)
        assert settled == ref.uo_out(cfg), "outputs moved after the data was released"
    for _ in range(10):
        _, settled = await send_and_check(dut, ref, rng.randrange(256), cfg, high=50, period=56)
        assert settled == ref.uo_out(cfg), "a long strobe was taken as more than one sample"


@cocotb.test()
async def test_reset_mid_sample(dut):
    """A reset in the middle of a sample returns the chip to its power-on behaviour."""
    stimulus, expected = load_golden()
    golden = list(zip(stimulus, expected))
    await reset(dut)
    for sample, row in golden[:50]:
        observed, _ = await send(dut, sample, DEFAULT_CFG, high=4, period=20)
        assert observed == golden_uo(row), f"sample {row['sample_idx']}: uo_out=0x{observed:02x}"

    # Start sample 50 and reset two clocks into its strobe.
    dut.ui_in.value = stimulus[50]
    await Timer(3, unit="ns")
    dut.uio_in.value = (DEFAULT_CFG << 1) | 1
    await ClockCycles(dut.clk, 2)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 1)
    await Timer(20, unit="ns")
    assert int(dut.uo_out.value) == 0, "outputs must be zero in reset"
    await FallingEdge(dut.clk)
    dut.uio_in.value = DEFAULT_CFG << 1     # strobe low before reset is released
    await ClockCycles(dut.clk, 1)
    await Timer(5, unit="ns")
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 2)
    await FallingEdge(dut.clk)

    for sample, row in golden[:100]:
        observed, _ = await send(dut, sample, DEFAULT_CFG, high=4, period=20)
        assert observed == golden_uo(row), (
            f"after the reset, sample {row['sample_idx']}: uo_out=0x{observed:02x}, expected 0x{golden_uo(row):02x}"
        )


@cocotb.test()
async def test_first_sample_after_reset(dut):
    """Reset clears the stored previous sample, so the first sample is compared with zero."""
    first = True
    for sample, spikes in ((15, 0), (16, 1)):
        await reset(dut, start_clock=first)
        first = False
        observed, _ = await send(dut, sample, DEFAULT_CFG, high=4, period=8)
        assert ((observed >> 3) & 1) == spikes, f"first sample {sample} after reset: uo_out=0x{observed:02x}"
