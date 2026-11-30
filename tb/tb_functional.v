`timescale 1ns/1ps

module tb_functional;
    localparam integer SAMPLE_COUNT = 2000;
    localparam integer CLOCK_HALF_PERIOD_NS = 10;
    localparam integer STROBE_HIGH_CYCLES = 4;
    localparam integer SAMPLE_PERIOD_CYCLES = 20;

    // Match the configuration used to generate the golden vectors.
    localparam [3:0] CFG_DELTA_TH = 4'd8;
    localparam [1:0] CFG_LEAK_SHIFT = 2'd3;
    localparam       CFG_ALARM_TH_SEL = 1'b0;

    reg clk;
    reg rst_n;
    reg [7:0] ui_in;
    reg [7:0] uio_in;
    wire [7:0] uo_out;
    wire [7:0] uio_out;
    wire [7:0] uio_oe;

    reg [7:0] samples [0:SAMPLE_COUNT-1];
    integer sample_idx;
    integer csv_file;

    tt_um_space_brain dut (
        .ui_in(ui_in),
        .uo_out(uo_out),
        .uio_in(uio_in),
        .uio_out(uio_out),
        .uio_oe(uio_oe),
        .ena(1'b1),
        .clk(clk),
        .rst_n(rst_n)
    );

    always #CLOCK_HALF_PERIOD_NS clk = ~clk;

    initial begin
        clk = 1'b0;
        rst_n = 1'b0;
        ui_in = 8'h00;
        uio_in = {CFG_ALARM_TH_SEL, CFG_LEAK_SHIFT, CFG_DELTA_TH, 1'b0};

        $readmemh("sim/vectors_in.hex", samples);
        csv_file = $fopen("sim/rtl_functional_out.csv", "w");
        if (csv_file == 0)
            $fatal(1, "Could not open sim/rtl_functional_out.csv");
        $fwrite(csv_file, "sample_idx,alarm_tmr_voted,alarm_raw_a,spike_pulse_voted,v_mem_top4,sample_val,v_mem\n");
        $dumpfile("sim/functional.vcd");
        $dumpvars(0, tb_functional);

        repeat (3) @(posedge clk);
        #1 rst_n = 1'b1;

        for (sample_idx = 0; sample_idx < SAMPLE_COUNT; sample_idx = sample_idx + 1) begin
            if ((^samples[sample_idx]) === 1'bx)
                $fatal(1, "Missing or unknown stimulus at sample %0d", sample_idx);

            @(negedge clk);
            ui_in = samples[sample_idx];
            #3 uio_in[0] = 1'b1;

            // The third rising edge captures the bundle. The fourth advances the replicas.
            repeat (STROBE_HIGH_CYCLES) @(posedge clk);
            #1;
            if (dut.sensor_data_sync_a !== samples[sample_idx])
                $fatal(1, "Captured data differs at sample %0d", sample_idx);
            if (uo_out[2] !== 1'b0)
                $fatal(1, "Unexpected TMR mismatch at sample %0d", sample_idx);
            if ({uio_oe, uio_out} !== 16'h0000)
                $fatal(1, "Bidirectional outputs active at sample %0d", sample_idx);
            $fwrite(csv_file, "%0d,%0d,%0d,%0d,%0d,%0d,%0d\n",
                    sample_idx, uo_out[0], uo_out[1], uo_out[3], uo_out[7:4],
                    dut.sensor_data_sync_a, dut.tmr_v_mem_voted);

            @(negedge clk);
            #3 uio_in[0] = 1'b0;
            repeat (SAMPLE_PERIOD_CYCLES - STROBE_HIGH_CYCLES - 1) @(negedge clk);
        end

        $fclose(csv_file);
        $display("Functional simulation recorded %0d samples.", SAMPLE_COUNT);
        $finish;
    end
endmodule
