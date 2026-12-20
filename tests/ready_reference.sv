// Independent all-words implementation. A legitimate prefix is a
// prefix of 0 1 1 followed by arbitrary bits. Fail closed until reset.
module ww_hand(input wire clk, clear, input wire [0:0] probe, output wire valid, alarm, output reg sticky);
    localparam START=3'd0, ONE=3'd1, TWO=3'd2, HIGH=3'd3, LOW=3'd4, LOST=3'd5;
    reg [2:0] phase;
    wire ready=probe[0];
    assign valid=!clear && ((phase==ONE || phase==TWO) && ready || phase==HIGH || phase==LOW);
    assign alarm=!clear && phase==HIGH && !ready;
    always @(posedge clk) begin
        if (clear) begin phase<=START; sticky<=0; end
        else begin
            if (alarm) sticky<=1;
            case(phase)
                START: phase<=ready ? LOST : ONE;
                ONE: phase<=ready ? TWO : LOST;
                TWO: phase<=ready ? HIGH : LOST;
                HIGH,LOW: phase<=ready ? HIGH : LOW;
                default: phase<=LOST;
            endcase
        end
    end
endmodule

module all_words(input wire clk, rst, probe,output wire mismatch);
    reg fresh=1;
    wire clear=rst || fresh;
    wire [2:0] a,b;
    ww_monitor automated(clk,clear,probe,a[0],a[1],a[2]);
    ww_hand reference(clk,clear,probe,b[0],b[1],b[2]);
    always @(posedge clk) fresh<=0;
    assign mismatch=!fresh && (a!=b);
endmodule

// Legal source traces only. A full skid buffer drops ready on the next edge.
// This detector does not reject impossible startup or subsequent prefixes.
module ww_fall(input wire clk, clear, input wire [0:0] probe, output wire valid, alarm, output reg sticky);
    reg seen, previous;
    assign valid = !clear && seen;
    assign alarm = valid && previous && !probe[0];
    always @(posedge clk) begin
        seen <= !clear;
        previous <= probe[0];
        if (clear) sticky <= 0;
        else if (alarm) sticky <= 1;
    end
endmodule
