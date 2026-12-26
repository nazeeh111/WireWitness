// Handwritten adapter used only if no external monitor is supplied.
module ww_monitor(input wire clk, clear, input wire [0:0] probe,
                  output wire valid, alarm, output reg sticky);
    localparam integer D=`DEADLINE, GAP=D-`TAP_AGE;
    localparam integer WIDTH = D ? $clog2(D+1) : 1;
    reg [WIDTH-1:0] fill;
    wire payload;
    generate
        if (GAP==0) assign payload=probe[0];
        else begin
            reg [GAP-1:0] history;
            always @(posedge clk) history <= clear ? 0 : (history<<1) | probe[0];
            assign payload=history[GAP-1];
        end
    endgenerate
    assign valid=!clear && fill==D;
    assign alarm=valid && payload;
    always @(posedge clk)
        if (clear) begin
            fill<=0;
            sticky<=0;
        end else begin
            if (fill<D) fill<=fill+1;
            sticky<=sticky || alarm;
        end
endmodule
