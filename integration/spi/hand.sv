// K=0 busy timeout. K=1 continuously high reply. K=2 final bits differ.
// The two reply monitors observe MISO and the receive strobe only.
module hand #(parameter K = 0) (
    input clk, clear, ready, miso, rx_dv,
    output valid, alarm, output reg sticky
);
    localparam H = K == 0 ? 33 : K == 1 ? 29 : 5;
    localparam W = $clog2(H+1);
    reg [W-1:0] fill;
    always @(posedge clk)
        if (clear) fill <= 0;
        else if (fill < H) fill <= fill + 1'b1;
    assign valid = !clear && fill == H;
    always @(posedge clk)
        if (clear) sticky <= 0;
        else if (alarm) sticky <= 1;
    generate
        if (K == 2) begin : endpoint
            reg [4:0] line;
            always @(posedge clk) line <= {line[3:0], miso};
            assign alarm = valid && rx_dv && (line[0] != line[4]);
        end else begin : duration
            reg [W-1:0] run;
            always @(posedge clk)
                if (clear || !(K == 0 ? !ready : miso)) run <= 0;
                else if (run < H) run <= run + 1'b1;
            assign alarm = valid && run == H && (K == 0 ? !ready : rx_dv);
        end
    endgenerate
endmodule
