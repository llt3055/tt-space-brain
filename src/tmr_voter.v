`default_nettype none
module tmr_voter #(
    parameter WIDTH = 1
) (
    input  wire [WIDTH-1:0] a,
    input  wire [WIDTH-1:0] b,
    input  wire [WIDTH-1:0] c,
    (* keep = "true", DONT_TOUCH = "TRUE" *) output wire [WIDTH-1:0] out,
    (* keep = "true", DONT_TOUCH = "TRUE" *) output wire mismatch
);
    assign out = (a & b) | (b & c) | (a & c);
    assign mismatch = (|(a ^ b)) | (|(b ^ c));
endmodule
`default_nettype wire
