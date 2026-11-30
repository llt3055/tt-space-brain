`default_nettype none
module event_lif_core (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       sample_pulse,
    input  wire [7:0] sensor_data_sync,
    input  wire [3:0] cfg_delta_th,
    input  wire [1:0] cfg_leak_shift,
    input  wire       cfg_alarm_th_sel,
    input  wire       test_sel,
    input  wire [7:0] tmr_v_mem_voted,
    input  wire [7:0] tmr_prev_voted,
    (* keep = "true", DONT_TOUCH = "TRUE" *) output reg [7:0] prev_sample,
    (* keep = "true", DONT_TOUCH = "TRUE" *) output reg [7:0] v_mem,
    (* keep = "true", DONT_TOUCH = "TRUE" *) output reg       spike,
    output wire       alarm
);
    // Both subtraction operands are unsigned and the selected result is nonnegative.
    wire [7:0] diff = (sensor_data_sync >= tmr_prev_voted)
                    ? (sensor_data_sync - tmr_prev_voted)
                    : (tmr_prev_voted - sensor_data_sync);
    wire       spike_next = diff >= {3'b000, cfg_delta_th, 1'b0};

    // Shift by one first, then by the configured 0 to 3 places.
    wire [7:0] leak_shifted = {1'b0, tmr_v_mem_voted[7:1]} >> cfg_leak_shift;
    wire [7:0] leak = (leak_shifted == 8'd0 && tmr_v_mem_voted != 8'd0)
                    ? 8'd1 : leak_shifted;
    wire [7:0] v_leaked = tmr_v_mem_voted - leak;
    wire [8:0] integrated = {1'b0, v_leaked} + (spike_next ? 9'd24 : 9'd0);
    wire [7:0] v_next = integrated[8] ? 8'hff : integrated[7:0];

    wire [7:0] alarm_th = cfg_alarm_th_sel ? 8'd128 : 8'd64;
    assign alarm = v_mem >= alarm_th;

    // Self-test mode: leak shift code 0 with the 128 threshold can never alarm
    // from reset, so that code is reused. Each replica decodes it locally.
    wire       test_mode = cfg_alarm_th_sel & (cfg_leak_shift == 2'b00);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            prev_sample <= 8'h00;
            v_mem <= 8'h00;
            spike <= 1'b0;
        end else begin
            spike <= sample_pulse & spike_next & ~test_mode;
            if (sample_pulse) begin
                if (!test_mode) begin
                    // All replicas advance from the majority state on each valid sample.
                    prev_sample <= sensor_data_sync;
                    v_mem <= v_next;
                end else if (test_sel) begin
                    // Self-test: only a selected replica loads the sample into its membrane.
                    v_mem <= sensor_data_sync;
                end
            end
        end
    end
endmodule
`default_nettype wire
