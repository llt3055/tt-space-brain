# SPDX-FileCopyrightText: © 2024 Tiny Tapeout
# SPDX-License-Identifier: Apache-2.0

import csv
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer


@cocotb.test()
async def test_golden_trace(dut):
    vector_dir = Path(__file__).resolve().parents[1] / "sim"
    stimulus = [int(word, 16) for word in (vector_dir / "vectors_in.hex").read_text().split()]
    with (vector_dir / "vectors_expected.csv").open(newline="") as golden_file:
        expected = list(csv.DictReader(golden_file))
    assert len(stimulus) == len(expected) == 2000

    # Allow settling time in gate-level simulation with the PDK unit-delay models.
    Clock(dut.clk, 100, unit="ns").start()
    config = (3 << 5) | (8 << 1)
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = config
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 3)
    await Timer(5, unit="ns")
    dut.rst_n.value = 1

    for sample_idx, (sample, row) in enumerate(zip(stimulus, expected)):
        assert int(row["sample_idx"]) == sample_idx and int(row["sample_val"]) == sample
        await FallingEdge(dut.clk)
        dut.ui_in.value = sample
        await Timer(3, unit="ns")
        dut.uio_in.value = config | 1

        # The two synchronizer stages and capture precede the replica update.
        await ClockCycles(dut.clk, 4)
        await Timer(20, unit="ns")
        alarm = int(row["alarm"])
        expected_uo = (int(row["v_mem"]) & 0xF0) | (int(row["spike"]) << 3) | (alarm << 1) | alarm
        observed_uo = int(dut.uo_out.value)
        assert observed_uo == expected_uo, (
            f"sample {sample_idx}: uo_out=0x{observed_uo:02x}, expected 0x{expected_uo:02x}"
        )
        assert int(dut.uio_oe.value) == int(dut.uio_out.value) == 0, (
            f"sample {sample_idx}: active bidirectional outputs"
        )

        await FallingEdge(dut.clk)
        await Timer(3, unit="ns")
        dut.uio_in.value = config
        await ClockCycles(dut.clk, 16)
