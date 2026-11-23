# Space Brain

Space Brain is a Tiny Tapeout digital IP core for detecting vibration bursts in an unsigned 8-bit sensor stream. It uses a Delta encoder, a saturating leaky integrate-and-fire accumulator, and three state-scrubbed processing replicas.

The [datasheet](docs/info.md) describes the pinout, source timing, and default test configuration. The [Tiny Tapeout workflow](.github/workflows/gds.yaml) targets SKY130 and runs the GDS build, precheck, and gate-level simulation.

## Local verification

With Python, Icarus Verilog, and VVP on your path, run the local checks.

```sh
python -m pip install numpy matplotlib
python sim/gen_vectors.py
python scripts/run_seu_benchmark.py
```

The runner checks all 2,000 golden samples before starting the SEU sweep. It writes the functional VCD and benchmark outputs to `sim/`. Use the following command to check an extracted synthesis netlist for 17 distinct flip-flops in each replica.

```sh
python scripts/verify_tmr_netlist.py --expected-ffs 17 path/to/design.nl.v
```
