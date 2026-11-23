#!/usr/bin/env python3
"""Generate Tiny Tapeout stimulus, integer golden results, and a waveform preview."""

import argparse
import csv
from operator import index
from pathlib import Path

import numpy as np


SAMPLE_COUNT = 2_000
SAMPLE_RATE_HZ = 100_000
GLITCH_START, GLITCH_INDEX, GLITCH_END = 600, 625, 650
FAULT_START, FAULT_END = 1_200, 1_320
CFG_DELTA_TH = 8
CFG_LEAK_SHIFT = 3
CFG_ALARM_TH_SEL = 0
SPIKE_WEIGHT = 24


def generate_samples():
    """Return the deterministic 8-bit vibration trace at 100 kHz."""
    rng = np.random.default_rng(42)
    seconds = np.arange(SAMPLE_COUNT) / SAMPLE_RATE_HZ
    hum = 3 * np.sin(2 * np.pi * 240 * seconds)
    noise = rng.normal(0, 2, SAMPLE_COUNT)
    samples = np.rint(128 + hum + noise).astype(np.int16)
    samples[GLITCH_INDEX] += 40

    # Alternate short positive and negative excursions to produce a burst of
    # signed jumps. The first three spacings make the initial alarm sustained.
    start = FAULT_START
    positive = True
    onset_intervals = iter((4, 4, 2))
    while start <= FAULT_END:
        interval = next(onset_intervals, None)
        if interval is None:
            interval = int(rng.integers(2, 5))
        stop = min(start + interval, FAULT_END + 1)
        offset = int(rng.integers(30, 35)) if positive else -int(rng.integers(12, 17))
        samples[start:stop] += offset
        start = stop
        positive = not positive

    return np.clip(samples, 0, 255).astype(np.uint8)


def golden_model(
    samples,
    cfg_delta_th=CFG_DELTA_TH,
    cfg_leak_shift=CFG_LEAK_SHIFT,
    cfg_alarm_th_sel=CFG_ALARM_TH_SEL,
):
    """Yield (sample_idx, sample_val, spike, v_mem, alarm) per valid sample.

    Reset initializes both the previous sample and the membrane to zero.
    Between valid samples the model state holds.
    """
    cfg_delta_th = index(cfg_delta_th)
    cfg_leak_shift = index(cfg_leak_shift)
    cfg_alarm_th_sel = index(cfg_alarm_th_sel)
    if not (0 <= cfg_delta_th <= 15 and 0 <= cfg_leak_shift <= 3 and 0 <= cfg_alarm_th_sel <= 1):
        raise ValueError("Delta, leak, and alarm configuration must fit in 4, 2, and 1 bits")

    delta_th = cfg_delta_th << 1
    leak_shift = cfg_leak_shift + 1
    alarm_th = 64 << cfg_alarm_th_sel
    previous_sample = 0
    v_mem = 0
    for sample_idx, sample in enumerate(samples):
        sample_val = index(sample)
        if not 0 <= sample_val <= 255:
            raise ValueError(f"Sample {sample_idx} must fit in 8 unsigned bits")

        diff = abs(sample_val - previous_sample)
        spike = int(diff >= delta_th)
        leak = v_mem >> leak_shift
        if v_mem > 0 and leak == 0:
            leak = 1
        v_leaked = v_mem - leak
        v_mem = min(255, v_leaked + (SPIKE_WEIGHT if spike else 0))
        alarm = int(v_mem >= alarm_th)
        yield sample_idx, sample_val, spike, v_mem, alarm
        previous_sample = sample_val


def verify(trace):
    """Check default stimulus expectations and return the alarm timing."""
    _, _, spike, v_mem, alarm = trace.T
    false_alarms = int(alarm[:GLITCH_START].sum() + alarm[GLITCH_END + 1:FAULT_START].sum())
    if false_alarms:
        raise RuntimeError(f"Baseline produced {false_alarms} alarm samples")
    if alarm[GLITCH_START:GLITCH_END + 1].any() or not spike[GLITCH_INDEX:GLITCH_INDEX + 2].all():
        raise RuntimeError("The isolated glitch must produce Delta spikes without an alarm")

    burst_alarms = np.flatnonzero(alarm[FAULT_START:FAULT_END + 1])
    if not burst_alarms.size or burst_alarms[0] >= 15:
        raise RuntimeError("Fault detection latency must be under 150 us")
    trigger = FAULT_START + int(burst_alarms[0])
    if not alarm[trigger:FAULT_END + 1].all():
        raise RuntimeError("The alarm dropped before the fault burst ended")

    recovery = FAULT_END + 1
    recovery_clear = np.flatnonzero(alarm[recovery:] == 0)
    recovery_zero = np.flatnonzero(v_mem[recovery:] == 0)
    if not recovery_clear.size or not recovery_zero.size:
        raise RuntimeError("The alarm and membrane must return to zero during recovery")
    clear = recovery + int(recovery_clear[0])
    zero = recovery + int(recovery_zero[0])
    if alarm[clear:].any() or v_mem[zero:].any():
        raise RuntimeError("The recovery tail did not stay at zero")
    return trigger, clear, zero, false_alarms


def save_preview(path, trace):
    """Render a headless waveform preview for the default configuration."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    sample_idx, samples, spike, v_mem, alarm = trace.T
    ms_per_sample = 1_000 / SAMPLE_RATE_HZ
    time_ms = sample_idx * ms_per_sample
    fig, axes = plt.subplots(4, 1, sharex=True, figsize=(11, 7), layout="constrained")
    fig.suptitle("Vibration fault detection at 100 kHz", fontsize=15)
    for ax in axes:
        ax.axvline(GLITCH_INDEX * ms_per_sample, color="#a95b16", linestyle=":", label="Isolated glitch")
        ax.axvspan(FAULT_START * ms_per_sample, (FAULT_END + 1) * ms_per_sample,
                   color="#e9ad60", alpha=0.25, label="Fault burst")
        ax.grid(axis="y", alpha=0.25)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].plot(time_ms, samples, color="#205e87", linewidth=0.9)
    axes[0].set_ylabel("Sensor count")
    axes[0].legend(loc="upper left", ncol=2, frameon=False)
    axes[1].step(time_ms, spike, where="post", color="#205e87", linewidth=0.8)
    axes[1].set_ylabel("Delta spike")
    axes[2].step(time_ms, v_mem, where="post", color="#205e87")
    threshold_line = axes[2].axhline(
        64 << CFG_ALARM_TH_SEL, color="#646464", linestyle="--", label="Alarm threshold"
    )
    axes[2].set_ylabel("Membrane count")
    axes[2].legend(handles=[threshold_line], loc="upper left", frameon=False)
    axes[3].step(time_ms, alarm, where="post", color="#a22f32")
    axes[3].set_ylabel("Alarm")
    axes[3].set_xlabel("Time (ms)")
    for ax in (axes[1], axes[3]):
        ax.set_yticks((0, 1))
        ax.set_ylim(-0.12, 1.12)
    axes[3].set_xlim(0, SAMPLE_COUNT * ms_per_sample)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-plot", action="store_true", help="skip the Matplotlib waveform preview")
    args = parser.parse_args()

    samples = generate_samples()
    rows = list(golden_model(samples))
    trace = np.asarray(rows)
    trigger, clear, zero, false_alarms = verify(trace)

    output_dir = Path(__file__).resolve().parent
    (output_dir / "vectors_in.hex").write_text(
        "".join(f"{sample:02x}\n" for sample in samples), encoding="ascii"
    )
    with (output_dir / "vectors_expected.csv").open("w", encoding="ascii", newline="") as output:
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(("sample_idx", "sample_val", "spike", "v_mem", "alarm"))
        writer.writerows(rows)
    if not args.no_plot:
        save_preview(output_dir / "golden_preview.png", trace)

    latency = trigger - FAULT_START
    latency_us = latency * 1_000_000 // SAMPLE_RATE_HZ
    print(f"Fault onset sample {FAULT_START}, alarm trigger sample {trigger}, latency {latency} samples ({latency_us} us)")
    print(f"False alarm samples during normal operation: {false_alarms}. Isolated glitch stayed below threshold.")
    print(f"Alarm cleared at sample {clear}, membrane reached zero at sample {zero}.")


if __name__ == "__main__":
    main()
