#!/usr/bin/env python3
"""Check RTL against the golden vectors and benchmark sampled alarm errors."""

import argparse
import csv
import statistics
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
SIM = ROOT / "sim"
SEU_RATES_PPM = (0, 100, 500, 1000, 2500, 5000, 10000)
SEEDS = (53773, 128517, 360749, 674839, 954697)
CLOCKS_PER_SAMPLE = 20
GOLDEN_COLUMNS = ("sample_idx", "sample_val", "spike", "v_mem", "alarm")
RTL_COLUMNS = (
    "sample_idx", "sample_val", "spike_pulse_voted", "v_mem", "v_mem_top4",
    "alarm_tmr_voted", "alarm_raw_a",
)
METRICS = (
    "total_injected_seus", "raw_a_false_alarms", "raw_a_missed_fault_samples",
    "tmr_false_alarms", "tmr_missed_fault_samples", "tmr_mismatch_events",
)


def run_command(*args):
    result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        details = "\n".join(part.strip() for part in (result.stdout, result.stderr) if part.strip())
        raise RuntimeError(f"{args[0]} exited with code {result.returncode}\n{details}")
    return result.stdout


def compile_testbench(module, binary):
    sources = sorted((ROOT / "src").glob("*.v"))
    sources.append(ROOT / "tb" / f"{module}.v")
    run_command("iverilog", "-g2012", "-Wall", "-s", module, "-o", str(binary),
                *(str(path) for path in sources))


def read_trace(path, columns):
    with path.open(encoding="ascii", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames is None or len(reader.fieldnames) != len(columns) or set(reader.fieldnames) != set(columns):
            raise ValueError(f"Unexpected CSV header in {path}")
        trace = []
        for sample_idx, row in enumerate(reader):
            if None in row or any(row[column] is None for column in columns):
                raise ValueError(f"Unexpected number of fields in {path} at sample {sample_idx}")
            values = {column: int(row[column]) for column in columns}
            if values["sample_idx"] != sample_idx:
                raise ValueError(f"Expected sample index {sample_idx} in {path}")
            trace.append(values)
        return trace


def verify_functional_trace(golden):
    rtl = read_trace(SIM / "rtl_functional_out.csv", RTL_COLUMNS)
    if len(rtl) != len(golden):
        raise ValueError(f"RTL emitted {len(rtl)} rows for {len(golden)} golden samples")
    for reference, observed in zip(golden, rtl):
        expected = {
            "sample_val": reference["sample_val"],
            "spike_pulse_voted": reference["spike"],
            "v_mem": reference["v_mem"],
            "v_mem_top4": reference["v_mem"] >> 4,
            "alarm_tmr_voted": reference["alarm"],
            "alarm_raw_a": reference["alarm"],
        }
        for signal, value in expected.items():
            if observed[signal] != value:
                sample = reference["sample_idx"]
                raise ValueError(f"Functional mismatch at sample {sample}, {signal} expected {value}, got {observed[signal]}")


def read_metrics(stdout):
    metrics = {}
    for line in stdout.splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key in METRICS:
            if key in metrics:
                raise ValueError(f"SEU testbench repeated metric {key}")
            metrics[key] = int(value)
            if metrics[key] < 0:
                raise ValueError(f"SEU testbench reported a negative count for {key}")
    missing = set(METRICS) - metrics.keys()
    if missing:
        raise ValueError(f"SEU testbench omitted {', '.join(sorted(missing))}\n{stdout.strip()}")
    return metrics


def sweep(binary, sample_count, alarm_count):
    rows = []
    injection_cycles = CLOCKS_PER_SAMPLE * sample_count
    clear_count = sample_count - alarm_count
    for rate in SEU_RATES_PPM:
        runs = []
        for seed in SEEDS:
            stdout = run_command("vvp", str(binary), f"+SEU_PROB_PPM={rate}", f"+SEED={seed}")
            try:
                run = read_metrics(stdout)
                if run["total_injected_seus"] > injection_cycles or run["tmr_mismatch_events"] > injection_cycles:
                    raise ValueError("a cycle count exceeded the run length")
                if rate == 0 and any(run.values()):
                    raise ValueError("the zero-injection control reported an injection or error")
                for kind in ("raw_a", "tmr"):
                    false_alarms = run[f"{kind}_false_alarms"]
                    missed_fault = run[f"{kind}_missed_fault_samples"]
                    if false_alarms > clear_count or missed_fault > alarm_count:
                        raise ValueError(f"{kind} alarm errors exceeded the corresponding golden sample count")
                    run[f"{kind}_system_error_rate_pct"] = 100 * (false_alarms + missed_fault) / sample_count
                runs.append(run)
            except ValueError as error:
                raise ValueError(f"{rate} PPM, seed {seed}: {error}") from error

        row = {
            "seu_prob_ppm": rate,
            "seed_count": len(SEEDS),
            "seeds": " ".join(map(str, SEEDS)),
            "samples_per_run": sample_count,
            "golden_alarm_samples_per_run": alarm_count,
            "golden_clear_samples_per_run": clear_count,
            "injection_cycles_per_run": injection_cycles,
            "total_observed_samples": sample_count * len(SEEDS),
        }
        for metric in runs[0]:
            values = [run[metric] for run in runs]
            if metric in METRICS:
                row[f"{metric}_sum"] = sum(values)
            row[f"{metric}_mean"] = statistics.mean(values)
            row[f"{metric}_std"] = statistics.stdev(values)
        rows.append(row)
        print(f"{rate:>5,} PPM  "
              f"raw A {row['raw_a_system_error_rate_pct_mean']:.3f}%  "
              f"TMR {row['tmr_system_error_rate_pct_mean']:.3f}%  "
              f"injected SEUs {row['total_injected_seus_sum']:,}", flush=True)
    return rows


def save_results(rows):
    with (SIM / "seu_results.csv").open("w", encoding="ascii", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def save_plot(rows):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator, NullFormatter

    rates = [row["seu_prob_ppm"] for row in rows[1:]]
    with plt.rc_context({"font.family": "serif", "font.size": 9, "axes.linewidth": 0.7}):
        fig, (control, sweep_ax) = plt.subplots(
            1, 2, sharey=True, figsize=(6.9, 3.9), gridspec_kw={"width_ratios": (1, 8)},
        )
        fig.subplots_adjust(left=0.105, right=0.97, top=0.93, bottom=0.26, wspace=0.06)
        series = (
            ("raw_a", "Unprotected Single Core", "#b44c1b", "o", "-"),
            ("tmr", "TMR-Protected Core", "#205d91", "s", "--"),
        )
        upper = 0.0
        for kind, label, color, marker, linestyle in series:
            mean = [row[f"{kind}_system_error_rate_pct_mean"] for row in rows]
            std = [row[f"{kind}_system_error_rate_pct_std"] for row in rows]
            high = [avg + spread for avg, spread in zip(mean, std)]
            low = [max(0, avg - spread) for avg, spread in zip(mean, std)]
            upper = max(upper, *high)
            sweep_ax.fill_between(rates, low[1:], high[1:], color=color, alpha=0.16, linewidth=0)
            sweep_ax.plot(rates, mean[1:], color=color, marker=marker, linestyle=linestyle,
                          markersize=4.3, linewidth=1.25, label=label)
            control.errorbar(0, mean[0], yerr=std[0], color=color, marker=marker, linestyle="none",
                             markerfacecolor="none", markersize=7 if kind == "raw_a" else 4)

        top = max(0.1, upper * 1.30)
        control.set_ylim(-0.035 * top, top)
        control.yaxis.set_major_locator(MaxNLocator(nbins=5))
        for ax in (control, sweep_ax):
            ax.grid(axis="y", color="#d6d6d6", linewidth=0.55)
            ax.spines[["top", "right"]].set_visible(False)
        control.set_ylabel("System Error Rate (%)")
        control.set_title("Control", fontsize=8)
        control.set_xlim(-0.52, 0.52)
        control.set_xticks([0])
        sweep_ax.spines["left"].set_visible(False)
        sweep_ax.tick_params(axis="y", left=False, labelleft=False)
        sweep_ax.set_xscale("log")
        sweep_ax.set_xlim(rates[0] * 0.87, rates[-1] * 1.18)
        sweep_ax.set_xticks(rates, [f"{rate:,}" for rate in rates])
        sweep_ax.xaxis.set_minor_formatter(NullFormatter())
        sweep_ax.legend(loc="upper left", frameon=False, fontsize=8)
        fig.supxlabel("SEU injection probability (PPM per clock cycle)", y=0.155, fontsize=9)
        fig.text(0.105, 0.087,
                 f"Mean ± 1 sample standard deviation, {len(SEEDS)} seeds per rate and "
                 f"{rows[0]['samples_per_run']:,} alarm observations per seed.", fontsize=7.5)
        fig.text(0.105, 0.052,
                 "The single-core series uses the raw Replica A alarm within the TMR design with state scrubbing.",
                 fontsize=7.5)
        fig.savefig(SIM / "seu_benchmark_curve.png", dpi=350)
        plt.close(fig)


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        golden = read_trace(SIM / "vectors_expected.csv", GOLDEN_COLUMNS)
        if len(golden) != 2_000 or any(row["alarm"] not in (0, 1) for row in golden):
            raise ValueError("Expected 2,000 golden samples with binary alarm values")
        with TemporaryDirectory(prefix="space-brain-seu-") as temp_dir:
            functional = Path(temp_dir) / "functional.vvp"
            compile_testbench("tb_functional", functional)
            run_command("vvp", str(functional))
            verify_functional_trace(golden)
            print(f"Functional check passed for all {len(golden):,} samples.", flush=True)

            benchmark = Path(temp_dir) / "seu_injection.vvp"
            compile_testbench("tb_seu_injection", benchmark)
            rows = sweep(benchmark, len(golden), sum(row["alarm"] for row in golden))
        save_results(rows)
        save_plot(rows)
    except (OSError, ImportError, RuntimeError, ValueError) as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 1
    print("Saved sim/seu_results.csv and sim/seu_benchmark_curve.png.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
