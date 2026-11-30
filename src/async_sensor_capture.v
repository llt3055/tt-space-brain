`default_nettype none
module async_sensor_capture (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       ext_valid_async,
    input  wire [7:0] sensor_data_async,
    output reg  [7:0] sensor_data_sync,
    output reg        sample_pulse
);
    (* keep = "true", ASYNC_REG = "TRUE", DONT_TOUCH = "TRUE" *) reg sync_ff1;
    (* keep = "true", ASYNC_REG = "TRUE", DONT_TOUCH = "TRUE" *) reg sync_ff2;
    (* keep = "true", DONT_TOUCH = "TRUE" *) reg sync_ff2_delayed;
    wire valid_rise = sync_ff2 & ~sync_ff2_delayed;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sync_ff1 <= 1'b0;
            sync_ff2 <= 1'b0;
            sync_ff2_delayed <= 1'b0;
            sensor_data_sync <= 8'h00;
            sample_pulse <= 1'b0;
        end else begin
            sync_ff1 <= ext_valid_async;
            sync_ff2 <= sync_ff1;
            sync_ff2_delayed <= sync_ff2;
            sample_pulse <= valid_rise;
            // The source holds the bundled data through this capture edge.
            if (valid_rise)
                sensor_data_sync <= sensor_data_async;
        end
    end
endmodule
`default_nettype wire
