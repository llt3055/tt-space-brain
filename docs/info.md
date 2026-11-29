## How it works

Space Brain detects bursts in unsigned 8-bit vibration samples. A two-flop synchronizer receives the asynchronous data-valid strobe and an edge detector captures the parallel sample. Each of three Delta/LIF replicas compares the current sample with the voted previous sample. A qualifying change adds 24 counts to the leaky, saturating membrane. The alarm is high when the membrane reaches the selected threshold. The next valid sample advances all replicas from the majority-voted state to repair a single-replica upset.

A single-replica upset here means a transient single-event upset (SEU) that flips a stored digital bit in one replica. The asynchronous capture circuit, majority voters, and clock and reset trees are shared single points of failure. The 1x1 layout uses no spacing constraint for multiple-bit upsets (MBUs). After routing, the closest pair within any TMR flip-flop triplet was 2.759 um center to center, between replicas A and C of `prev_sample[5]`.

## How to test

Apply a clock to `clk`, pulse active-low `rst_n`, and set the configuration on `uio[7:1]`. With `uio[7:1]` set to `7'h38`, the Delta threshold is 16 counts, the leak shift is 4, and the alarm threshold is 64. Drive the unsigned amplitude on `ui[7:0]` and raise `uio[0]`. Hold the data stable through the capture edge. The reference test uses a strobe high time of four clock cycles and 20 cycles between rising edges.

Read the voted alarm on `uo[0]`, Replica A's raw alarm on `uo[1]`, replica disagreement on `uo[2]`, the voted Delta spike on `uo[3]`, and the top four bits of Replica A's membrane on `uo[7:4]`.

## External hardware

Use an external digital pattern source or an ADC with logic that supplies the sample bus and valid strobe at the board's I/O voltage.
