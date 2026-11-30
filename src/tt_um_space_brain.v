`default_nettype none
module tt_um_space_brain (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    wire       ext_valid_async = uio_in[0];
    wire [3:0] cfg_delta_th = uio_in[4:1];
    wire [1:0] cfg_leak_shift = uio_in[6:5];
    wire       cfg_alarm_th_sel = uio_in[7];
    wire       sample_pulse_a, sample_pulse_b, sample_pulse_c;
    wire [7:0] sensor_data_sync_a, sensor_data_sync_b, sensor_data_sync_c;
    wire       sync_a, sync_b, sync_c;

    (* keep = "true", DONT_TOUCH = "TRUE" *) wire [7:0] v_mem_a, v_mem_b, v_mem_c;
    (* keep = "true", DONT_TOUCH = "TRUE" *) wire [7:0] prev_a, prev_b, prev_c;
    (* keep = "true", DONT_TOUCH = "TRUE" *) wire spike_a, spike_b, spike_c;
    (* keep = "true", DONT_TOUCH = "TRUE" *) wire alarm_raw_a, alarm_b, alarm_c;
    (* keep = "true", DONT_TOUCH = "TRUE" *) wire [7:0] tmr_v_mem_voted, tmr_prev_voted;
    (* keep = "true", DONT_TOUCH = "TRUE" *) wire spike_pulse_voted, alarm_tmr_voted;
    (* keep = "true", DONT_TOUCH = "TRUE" *) wire [7:0] v_mem_mismatch, prev_mismatch;
    (* keep = "true", DONT_TOUCH = "TRUE" *) wire spike_mismatch, alarm_mismatch;
    (* keep = "true", DONT_TOUCH = "TRUE" *) wire tmr_mismatch_flag;

    // One capture path per TMR domain. Only the synchronizer outputs cross domains.
    (* keep_hierarchy = "yes", keep = "true", DONT_TOUCH = "TRUE" *)
    async_sensor_capture u_capture_a (
        .clk(clk), .rst_n(rst_n), .ext_valid_async(ext_valid_async),
        .sensor_data_async(ui_in), .peer_sync_1(sync_b), .peer_sync_2(sync_c),
        .sync_ff2(sync_a), .sensor_data_sync(sensor_data_sync_a),
        .sample_pulse(sample_pulse_a)
    );

    (* keep_hierarchy = "yes", keep = "true", DONT_TOUCH = "TRUE" *)
    async_sensor_capture u_capture_b (
        .clk(clk), .rst_n(rst_n), .ext_valid_async(ext_valid_async),
        .sensor_data_async(ui_in), .peer_sync_1(sync_a), .peer_sync_2(sync_c),
        .sync_ff2(sync_b), .sensor_data_sync(sensor_data_sync_b),
        .sample_pulse(sample_pulse_b)
    );

    (* keep_hierarchy = "yes", keep = "true", DONT_TOUCH = "TRUE" *)
    async_sensor_capture u_capture_c (
        .clk(clk), .rst_n(rst_n), .ext_valid_async(ext_valid_async),
        .sensor_data_async(ui_in), .peer_sync_1(sync_a), .peer_sync_2(sync_b),
        .sync_ff2(sync_c), .sensor_data_sync(sensor_data_sync_c),
        .sample_pulse(sample_pulse_c)
    );

    (* keep_hierarchy = "yes", keep = "true", DONT_TOUCH = "TRUE" *)
    event_lif_core u_core_a (
        .clk(clk), .rst_n(rst_n), .sample_pulse(sample_pulse_a),
        .sensor_data_sync(sensor_data_sync_a), .cfg_delta_th(cfg_delta_th),
        .cfg_leak_shift(cfg_leak_shift), .cfg_alarm_th_sel(cfg_alarm_th_sel),
        .test_sel(cfg_delta_th[0]),
        .tmr_v_mem_voted(tmr_v_mem_voted), .tmr_prev_voted(tmr_prev_voted),
        .prev_sample(prev_a), .v_mem(v_mem_a), .spike(spike_a), .alarm(alarm_raw_a)
    );

    (* keep_hierarchy = "yes", keep = "true", DONT_TOUCH = "TRUE" *)
    event_lif_core u_core_b (
        .clk(clk), .rst_n(rst_n), .sample_pulse(sample_pulse_b),
        .sensor_data_sync(sensor_data_sync_b), .cfg_delta_th(cfg_delta_th),
        .cfg_leak_shift(cfg_leak_shift), .cfg_alarm_th_sel(cfg_alarm_th_sel),
        .test_sel(cfg_delta_th[1]),
        .tmr_v_mem_voted(tmr_v_mem_voted), .tmr_prev_voted(tmr_prev_voted),
        .prev_sample(prev_b), .v_mem(v_mem_b), .spike(spike_b), .alarm(alarm_b)
    );

    (* keep_hierarchy = "yes", keep = "true", DONT_TOUCH = "TRUE" *)
    event_lif_core u_core_c (
        .clk(clk), .rst_n(rst_n), .sample_pulse(sample_pulse_c),
        .sensor_data_sync(sensor_data_sync_c), .cfg_delta_th(cfg_delta_th),
        .cfg_leak_shift(cfg_leak_shift), .cfg_alarm_th_sel(cfg_alarm_th_sel),
        .test_sel(cfg_delta_th[2]),
        .tmr_v_mem_voted(tmr_v_mem_voted), .tmr_prev_voted(tmr_prev_voted),
        .prev_sample(prev_c), .v_mem(v_mem_c), .spike(spike_c), .alarm(alarm_c)
    );

    // Use scalar voters so preserved Yosys modules retain the public type name.
    // LibreLane counts parameter-derived module names as unmapped primitives.
    genvar bit_index;
    generate
        for (bit_index = 0; bit_index < 8; bit_index = bit_index + 1) begin : gen_state_voters
            (* keep_hierarchy = "yes", keep = "true", DONT_TOUCH = "TRUE" *)
            tmr_voter u_tmr_voter_v_mem (
                .a(v_mem_a[bit_index]), .b(v_mem_b[bit_index]), .c(v_mem_c[bit_index]),
                .out(tmr_v_mem_voted[bit_index]), .mismatch(v_mem_mismatch[bit_index])
            );

            (* keep_hierarchy = "yes", keep = "true", DONT_TOUCH = "TRUE" *)
            tmr_voter u_tmr_voter_prev (
                .a(prev_a[bit_index]), .b(prev_b[bit_index]), .c(prev_c[bit_index]),
                .out(tmr_prev_voted[bit_index]), .mismatch(prev_mismatch[bit_index])
            );
        end
    endgenerate

    (* keep_hierarchy = "yes", keep = "true", DONT_TOUCH = "TRUE" *)
    tmr_voter u_tmr_voter_spike (
        .a(spike_a), .b(spike_b), .c(spike_c), .out(spike_pulse_voted), .mismatch(spike_mismatch)
    );

    (* keep_hierarchy = "yes", keep = "true", DONT_TOUCH = "TRUE" *)
    tmr_voter u_tmr_voter_alarm (
        .a(alarm_raw_a), .b(alarm_b), .c(alarm_c), .out(alarm_tmr_voted), .mismatch(alarm_mismatch)
    );

    assign tmr_mismatch_flag = (|v_mem_mismatch) | (|prev_mismatch) | spike_mismatch | alarm_mismatch;
    assign uo_out = {v_mem_a[7:4], spike_pulse_voted, tmr_mismatch_flag, alarm_raw_a, alarm_tmr_voted};
    assign uio_out = 8'h00;
    assign uio_oe = 8'h00;
    wire _unused = &{ena, 1'b0};
endmodule
`default_nettype wire
