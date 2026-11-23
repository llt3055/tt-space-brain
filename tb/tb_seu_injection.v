`timescale 1ns/1ps

module tb_seu_injection;
    localparam SAMPLE_COUNT = 2000;
    localparam CLOCK_HALF_PERIOD_NS = 10;
    localparam CYCLES_PER_SAMPLE = 20;
    localparam STROBE_HIGH_CYCLES = 4;
    // Alarm threshold 64, leak right shift 4, effective Delta threshold 16.
    localparam [6:0] SENSOR_CONFIG = {1'b0, 2'd3, 4'd8};

    reg clk = 1'b0;
    reg rst_n = 1'b0;
    reg [7:0] ui_in = 8'h00;
    reg [7:0] uio_in = {SENSOR_CONFIG, 1'b0};
    wire [7:0] uo_out;
    wire [7:0] uio_out;
    wire [7:0] uio_oe;

    reg [7:0] samples [0:SAMPLE_COUNT-1];
    integer ppm, seed;
    reg [31:0] seed_draw;
    integer golden_file, sample_idx, cycle_idx;
    integer golden_idx, golden_val, golden_spike, golden_mem, golden_alarm;
    reg [1023:0] csv_line;
    reg expected_alarm = 1'b0;
    integer total_injected_seus = 0;
    integer raw_a_false_alarms = 0;
    integer raw_a_missed_fault_samples = 0;
    integer tmr_false_alarms = 0;
    integer tmr_missed_fault_samples = 0;
    integer tmr_mismatch_events = 0;

    tt_um_space_brain dut (
        .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out),
        .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n)
    );

    always #CLOCK_HALF_PERIOD_NS clk = ~clk;

    task inject_one_seu;
        reg [7:0] mask;
        begin
            mask = 8'b00000001 << $urandom_range(7, 0);
            // Each of the six replica/register pairs is equally likely. The
            // RTL owns subsequent updates, so a flip lasts until it is scrubbed.
            case ($urandom_range(5, 0))
                0: dut.u_core_a.v_mem = dut.u_core_a.v_mem ^ mask;
                1: dut.u_core_a.prev_sample = dut.u_core_a.prev_sample ^ mask;
                2: dut.u_core_b.v_mem = dut.u_core_b.v_mem ^ mask;
                3: dut.u_core_b.prev_sample = dut.u_core_b.prev_sample ^ mask;
                4: dut.u_core_c.v_mem = dut.u_core_c.v_mem ^ mask;
                5: dut.u_core_c.prev_sample = dut.u_core_c.prev_sample ^ mask;
            endcase
            total_injected_seus = total_injected_seus + 1;
        end
    endtask

    initial begin
        if (!$value$plusargs("SEU_PROB_PPM=%d", ppm)) ppm = 0;
        if (!$value$plusargs("SEED=%d", seed)) seed = 1;
        if ((^ppm === 1'bx) || ppm < 0 || ppm > 1000000)
            $fatal(1, "SEU_PROB_PPM must be an integer from 0 to 1000000");
        if (^seed === 1'bx)
            $fatal(1, "SEED must be an integer");
        seed_draw = $urandom(seed);

        $readmemh("sim/vectors_in.hex", samples);
        golden_file = $fopen("sim/vectors_expected.csv", "r");
        if (golden_file == 0)
            $fatal(1, "Could not open sim/vectors_expected.csv");
        if ($fgets(csv_line, golden_file) == 0)
            $fatal(1, "Empty golden CSV");

        repeat (3) @(posedge clk);
        #1 rst_n = 1'b1;
        for (sample_idx = 0; sample_idx < SAMPLE_COUNT; sample_idx = sample_idx + 1) begin
            if ($fgets(csv_line, golden_file) == 0)
                $fatal(1, "Missing golden CSV row %0d", sample_idx);
            if ($sscanf(csv_line, "%d,%d,%d,%d,%d", golden_idx, golden_val,
                        golden_spike, golden_mem, golden_alarm) != 5)
                $fatal(1, "Malformed golden CSV row %0d", sample_idx);
            if (golden_idx !== sample_idx || golden_val < 0 || golden_val > 255 ||
                golden_val[7:0] !== samples[sample_idx] ||
                (golden_alarm !== 0 && golden_alarm !== 1))
                $fatal(1, "Invalid or inconsistent golden CSV row %0d", sample_idx);

            for (cycle_idx = 0; cycle_idx < CYCLES_PER_SAMPLE; cycle_idx = cycle_idx + 1) begin
                @(negedge clk);
                if (cycle_idx == 0) ui_in = samples[sample_idx];
                if ($urandom_range(999999, 0) < ppm) inject_one_seu;

                // The 4th rising edge processes the sample. Until then the
                // preceding sample (or reset) is the expected held alarm.
                if (cycle_idx == STROBE_HIGH_CYCLES) expected_alarm = golden_alarm[0];
                #1;
                if (^uo_out[2:0] === 1'bx)
                    $fatal(1, "Unknown alarm/mismatch at sample %0d cycle %0d", sample_idx, cycle_idx);
                if (uo_out[2] && uo_out[0] == expected_alarm)
                    tmr_mismatch_events = tmr_mismatch_events + 1;

                if (cycle_idx == 0) #2 uio_in[0] = 1'b1;
                if (cycle_idx == STROBE_HIGH_CYCLES) #2 uio_in[0] = 1'b0;
            end

            // Score once near the end of the sample interval, after the last
            // chance to upset held state and before the next valid scrub.
            if (expected_alarm) begin
                if (!uo_out[1]) raw_a_missed_fault_samples = raw_a_missed_fault_samples + 1;
                if (!uo_out[0]) tmr_missed_fault_samples = tmr_missed_fault_samples + 1;
            end else begin
                if (uo_out[1]) raw_a_false_alarms = raw_a_false_alarms + 1;
                if (uo_out[0]) tmr_false_alarms = tmr_false_alarms + 1;
            end
        end

        if ($fgets(csv_line, golden_file) != 0)
            $fatal(1, "Extra rows in golden CSV");
        $fclose(golden_file);
        $display("total_injected_seus=%0d", total_injected_seus);
        $display("raw_a_false_alarms=%0d", raw_a_false_alarms);
        $display("raw_a_missed_fault_samples=%0d", raw_a_missed_fault_samples);
        $display("tmr_false_alarms=%0d", tmr_false_alarms);
        $display("tmr_missed_fault_samples=%0d", tmr_missed_fault_samples);
        $display("tmr_mismatch_events=%0d", tmr_mismatch_events);
        $finish;
    end
endmodule
