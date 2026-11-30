# Space Brain Tiny Tapeout tests

`test.py` replays all 2,000 golden samples from `sim/` and checks the public output and bidirectional pins for each valid sample. `test_v11.py` adds pin-level tests that compare the design with the pure-Python reference model in `ref_model.py`:

- the reference model against the golden vectors,
- every configuration code, with samples one below, exactly at and one above each Delta threshold,
- the strobe and data timing limits given in the datasheet,
- a reset in the middle of a sample, and the first sample after reset,
- the self-test sequence printed in the datasheet, and a walk of every membrane bit of every replica.

Three more tests flip RTL registers and are skipped at gate level: every replica flip-flop bit upset at every clock offset of a sample period, the same bit upset in two replicas, and upsets in the shared capture path, which this revision does not mask.

All tests use a 10 MHz test clock to allow settling in the SKY130 unit-delay cell models.

## RTL simulation

Run from the repository root with Icarus Verilog installed.

```sh
python -m pip install -r test/requirements.txt
make -C test
python -m cocotb_tools.check_results test/results.xml
```

## SKY130 gate-level simulation

After hardening, copy the powered SKY130 netlist into `test/gate_level_netlist.v` and set `PDK_ROOT` to the directory containing `sky130A`.

```sh
cp runs/wokwi/final/pnl/tt_um_space_brain.pnl.v test/gate_level_netlist.v
make -C test GATES=yes
python -m cocotb_tools.check_results test/results.xml
```

The Tiny Tapeout GDS workflow installs the PDK and supplies the powered netlist for its gate-level test job.

## Waveform

```sh
gtkwave test/tb.fst test/tb.gtkw
```
