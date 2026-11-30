# SPDX-License-Identifier: Apache-2.0
"""Tests added for V1.1.

test_golden_trace in test.py is left untouched: it is the proof that normal
operation did not move. The tests here drive only the pins, so they also run
on the routed netlist in the gate-level job. The exceptions are the upset
tests at the end, which flip RTL registers and are skipped at gate level.
"""

import csv
import os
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
SELF_TEST_PREFIX = 0b100        # uio_in[7:5]: self-test, uio_in[3:1] select replicas C, B, A
SELF_TEST_ALL = 0x47            # uio_in[7:1]: self-test with all three replicas selected
GL = os.environ.get("GATES") == "yes"   # the routed netlist has no RTL registers to flip

# uio_in with the strobe low, ui_in, uo_out. The first seven steps are the datasheet sequence.
SELF_TEST_STEPS = (
    (0x8E, 0x20, 0x20),     # all three replicas loaded
    (0x82, 0xF0, 0xF6),     # A corrupted: raw alarm and flag high, voted alarm low
    (0x80, 0x55, 0xF6),     # nothing selected: the disagreement stays
    (0x70, 0x00, 0x10),     # one normal sample repairs A
    (0x8E, 0x20, 0x20),
    (0x8C, 0xF0, 0x25),     # B and C corrupted: they win the vote
    (0x70, 0x00, 0xE3),     # the wrong value is now unanimous
    (0x8E, 0x20, 0x20),
    (0x84, 0xF0, 0x24),     # B corrupted: only the flag shows it
    (0x70, 0x00, 0x10),
    (0x8E, 0x20, 0x20),
    (0x86, 0xF0, 0xF7),     # A and B corrupted
    (0x70, 0x00, 0xE3),
)

CAMPAIGN_CFG = (2 << 4) | 8     # leak code 2, delta code 8, alarm threshold 64
CAMPAIGN_PERIOD = 10            # clocks per sample: strobe high for four, low for six
CAMPAIGN_HIGH = 4
CAMPAIGN_WARMUP = 2             # sample periods before the first upset
CAMPAIGN_REPEATS = 5            # each flip-flop bit is hit at every clock offset this many times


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

    Each detector code gets samples one below, exactly at and one above its delta
    threshold. Every code, self-test included, then gets 60 samples that swing
    between the rails.
    """
    rng = random.Random(2611)
    ref = RefModel()
    await reset(dut)
    codes = 0
    saturated = False
    alarmed = set()
    for cfg in range(128):
        codes += 1
        delta_th = 2 * (cfg & 0xF)
        await set_config(dut, cfg)
        for delta in (delta_th - 1, delta_th, delta_th + 1):
            if delta < 0 or (cfg >> 4) == SELF_TEST_PREFIX:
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
    assert codes == 128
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


@cocotb.test()
async def test_selftest_sequence(dut):
    """The self-test sequence printed in the datasheet, value for value."""
    ref = RefModel()
    await reset(dut)
    for step, (uio, sample, expected) in enumerate(SELF_TEST_STEPS, start=1):
        cfg = uio >> 1
        await set_config(dut, cfg)
        observed, settled = await send_and_check(dut, ref, sample, cfg, high=4, period=20)
        assert observed == expected, f"step {step}: uo_out=0x{observed:02x}, the datasheet says 0x{expected:02x}"
        assert settled == expected, f"step {step}: uo_out drifted to 0x{settled:02x}"


@cocotb.test()
async def test_selftest_bit_walk(dut):
    """Every membrane bit of every replica can be set alone, is seen by the comparator, and can be cleared."""
    ref = RefModel()
    await reset(dut, SELF_TEST_ALL)
    for replica in range(3):
        only = (SELF_TEST_PREFIX << 4) | (1 << replica)
        for bit in range(8):
            for cfg, sample, flag in ((SELF_TEST_ALL, 0, 0), (only, 1 << bit, 1), (SELF_TEST_ALL, 1 << bit, 0)):
                await set_config(dut, cfg)
                observed, _ = await send_and_check(dut, ref, sample, cfg, high=2, period=6)
                assert ((observed >> 2) & 1) == flag, (
                    f"replica {'ABC'[replica]} bit {bit}: mismatch flag is {(observed >> 2) & 1}, expected {flag}"
                )


def replica_flops(dut):
    """(register, bit, name, kind) for every flip-flop bit of the three replicas."""
    flops = []
    for core in ("u_core_a", "u_core_b", "u_core_c"):
        scope = getattr(dut.user_project, core)
        flops += [(scope.prev_sample, bit, f"{core}.prev_sample[{bit}]", "replica") for bit in range(8)]
        flops += [(scope.v_mem, bit, f"{core}.v_mem[{bit}]", "replica") for bit in range(8)]
        flops.append((scope.spike, 0, f"{core}.spike", "replica"))
    return flops


def shared_capture_flops(dut):
    """(register, bit, name, kind) for the flip-flops of the one capture path all replicas share."""
    scope = dut.user_project.u_sensor_capture
    flops = [(getattr(scope, reg), 0, f"u_sensor_capture.{reg}", "shared")
             for reg in ("sync_ff1", "sync_ff2", "sync_ff2_delayed", "sample_pulse")]
    flops += [(scope.sensor_data_sync, bit, f"u_sensor_capture.sensor_data_sync[{bit}]", "shared") for bit in range(8)]
    return flops


def campaign_sample(period):
    """Quiet stretches, bursts that raise the alarm, and the decay after them."""
    phase = period % 41
    if 14 <= phase < 22:
        return 168 if phase % 2 else 88
    return 126 + (phase * 7) % 5


def observe(dut):
    """((voted alarm and spike, voted membrane, voted previous sample), mismatch flag)"""
    uo = int(dut.uo_out.value)
    top = dut.user_project
    return (uo & 0x09, int(top.tmr_v_mem_voted.value), int(top.tmr_prev_voted.value)), (uo >> 2) & 1


async def campaign_pass(dut, periods, upsets, reference=None):
    """Run `periods` sample periods from reset and return what was seen after every clock.

    `upsets` maps a clock index to the flip-flop bit that is flipped just before that
    clock. With a `reference` from a clean pass, every voted value must match it on
    every clock, and the replicas must agree again by the end of the sample period
    that follows the upset.
    """
    await reset(dut, CAMPAIGN_CFG, start_clock=(reference is None))
    strobe_low = CAMPAIGN_CFG << 1
    seen = []
    watch = None        # (name, kind, clock by which the mismatch flag must be low again)
    for clock in range(periods * CAMPAIGN_PERIOD):
        period, offset = divmod(clock, CAMPAIGN_PERIOD)
        if offset == 0:
            dut.ui_in.value = campaign_sample(period)
            dut.uio_in.value = strobe_low | 1
        elif offset == CAMPAIGN_HIGH:
            dut.uio_in.value = strobe_low
        if clock in upsets:
            register, bit, name, kind = upsets[clock]
            flipped = int(register.value) ^ (1 << bit)
            register.value = flipped
            await Timer(10, unit="ns")
            assert int(register.value) == flipped, f"{name}: the flip did not take"
            voted, flag = observe(dut)
            assert voted == reference[clock - 1], f"{name}: a voted value moved as soon as the bit flipped"
            assert flag == int(kind == "replica"), f"{name}: mismatch flag is {flag} right after the flip"
            watch = (name, kind, (period + 2) * CAMPAIGN_PERIOD - 1)
        await FallingEdge(dut.clk)
        voted, flag = observe(dut)
        if reference is None:
            assert flag == 0, f"clock {clock}: mismatch flag high with no upset"
        else:
            where = f"{watch[0]}: " if watch else ""
            assert voted == reference[clock], f"{where}wrong voted result at clock {clock}"
            if watch is None:
                assert flag == 0, f"clock {clock}: mismatch flag high with no upset pending"
            elif clock == watch[2]:
                assert flag == 0, f"{watch[0]}: the replicas still disagree after the next sample"
                watch = None
        seen.append(voted)
    return seen


def campaign_schedule(flops):
    """One upset every second sample period: every bit, every clock offset, CAMPAIGN_REPEATS times."""
    upsets = {}
    for _ in range(CAMPAIGN_REPEATS):
        for flop in flops:
            for offset in range(CAMPAIGN_PERIOD):
                period = CAMPAIGN_WARMUP + 2 * len(upsets)
                upsets[period * CAMPAIGN_PERIOD + offset] = flop
    return upsets, CAMPAIGN_WARMUP + 2 * len(upsets) + 1


@cocotb.test(skip=GL)
async def test_single_upsets_are_masked(dut):
    """Flip every replica flip-flop bit at every clock offset of a sample period.

    No voted output and no voted state may differ from a clean run on any clock,
    the mismatch flag must rise at once, and the next sample must repair the replica.
    """
    flops = replica_flops(dut)
    assert len(flops) == 51
    upsets, periods = campaign_schedule(flops)
    reference = await campaign_pass(dut, periods, {})
    alarms = {voted[0] & 1 for voted in reference}
    spikes = {(voted[0] >> 3) & 1 for voted in reference}
    assert alarms == {0, 1} and spikes == {0, 1}, "the campaign stimulus must exercise the alarm and the spike"
    await campaign_pass(dut, periods, upsets, reference)
    dut._log.info(f"{len(upsets)} single upsets in {len(flops)} replica flip-flop bits: none changed a voted result")


@cocotb.test(skip=GL)
async def test_double_upset_defeats_the_vote(dut):
    """The limit of TMR, and a control for the test above: the same bit flipped in two replicas wins."""
    ref = RefModel()
    await reset(dut)
    for sample in (128, 130, 127):
        await send_and_check(dut, ref, sample, DEFAULT_CFG, high=4, period=8)
    top = dut.user_project
    before = int(top.tmr_v_mem_voted.value)
    assert [before] * 3 == ref.v
    for core in (top.u_core_a, top.u_core_c):
        core.v_mem.value = int(core.v_mem.value) ^ 0x80
    await Timer(10, unit="ns")
    assert int(top.tmr_v_mem_voted.value) == before ^ 0x80, "two flipped replicas should outvote the third"
    assert (int(dut.uo_out.value) >> 2) & 1 == 1, "the flag should show the disagreement"
    ref.v = [before ^ 0x80, before, before ^ 0x80]
    await FallingEdge(dut.clk)
    observed, _ = await send_and_check(dut, ref, 127, DEFAULT_CFG, high=4, period=8)
    assert (observed >> 2) & 1 == 0 and ref.v[0] > 127, "the next sample makes the wrong value unanimous"


@cocotb.test(skip=GL)
async def test_shared_capture_is_a_single_point(dut):
    """Known limit of this revision: one capture path feeds all three replicas.

    An upset in it reaches every replica alike, so it is not masked and the flag
    stays low. This test counts how often that corrupts the voted state. It also
    proves that the upset tests are able to see a corruption.
    """
    samples = (128, 168, 88, 168, 88, 168)
    ref = RefModel()
    for sample in samples:
        ref.sample(sample, CAMPAIGN_CFG)
    strobe_low = CAMPAIGN_CFG << 1
    corrupted = runs = 0
    first = True
    for flop in shared_capture_flops(dut):
        register, bit, name, _ = flop
        for offset in range(CAMPAIGN_PERIOD):
            await reset(dut, CAMPAIGN_CFG, start_clock=first)
            first = False
            flag_seen = 0
            for clock in range(len(samples) * CAMPAIGN_PERIOD):
                period, phase = divmod(clock, CAMPAIGN_PERIOD)
                if phase == 0:
                    dut.ui_in.value = samples[period]
                    dut.uio_in.value = strobe_low | 1
                elif phase == CAMPAIGN_HIGH:
                    dut.uio_in.value = strobe_low
                if period == 3 and phase == offset:
                    register.value = int(register.value) ^ (1 << bit)
                await FallingEdge(dut.clk)
                flag_seen |= (int(dut.uo_out.value) >> 2) & 1
            voted, _ = observe(dut)
            runs += 1
            corrupted += (voted[1], voted[2]) != (ref.v[0], ref.prev)
            assert flag_seen == 0, f"{name}: a shared upset should not make the replicas disagree"
    dut._log.info(f"shared capture path: {corrupted} of {runs} single upsets corrupted the voted state")
    assert corrupted > 0, "upsets in the shared capture path should be visible; is the injection working?"
