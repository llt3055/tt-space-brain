# Space Brain Tiny Tapeout tests

The cocotb test replays all 2,000 golden samples from `sim/` and checks the public output and bidirectional pins for each valid sample. It uses a 10 MHz test clock to allow settling in the SKY130 unit-delay cell models.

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
