`timescale 1ns/1ns
`default_nettype none

module pins(input wire clk_i, rst_ni, filter_i, enable_i, filter_o);
endmodule

module filter_tb;
    reg clk=0, rst_n=1, i=0, e=0;
    wire a, b, early;
    prim_filter #(.AsyncOn(0),.Cycles(4)) vec (
        .clk_i(clk), .rst_ni(rst_n), .filter_i(i), .enable_i(e), .filter_o(a)
    );
    prim_filter_ctr #(.AsyncOn(0),.CntWidth(2)) ctr (
        .clk_i(clk), .rst_ni(rst_n), .filter_i(i), .enable_i(e), .filter_o(b), .thresh_i(2'd3)
    );
    prim_filter_ctr #(.AsyncOn(0),.CntWidth(2)) shorter (
        .clk_i(clk), .rst_ni(rst_n), .filter_i(i), .enable_i(e), .filter_o(early), .thresh_i(2'd2)
    );

    // The mask applies to the recording only. Both filters see binary inputs.
    wire [2:0] raw = {i,e,a};
    reg [2:0] missing=0, changed=0;
    reg odd=0;
    wire [2:0] shown;
    for (genvar k=0; k<3; k=k+1) begin : scope
        assign shown[k] = missing[k] ? (odd ? 1'bz : 1'bx) : raw[k] ^ changed[k];
    end
    pins probe(clk,rst_n,shown[2],shown[1],shown[0]);

`ifdef MONITOR
    wire valid, alarm, sticky;
    ww_monitor monitor(.clk(clk), .clear(!rst_n), .probe(i),
                       .valid(valid), .alarm(alarm), .sticky(sticky));
`endif

    reg [23:0] hide=0, flip=0;
    reg glitch=0;
    task automatic play(input reg [7:0] bits, input reg [7:0] enables);
        reg prev, prev_early, guess;
        reg [7:0] output_word, rises, earlier;
        integer t;
        begin
            #1 rst_n=0;
            #1 clk=1;
            #1 clk=0;
            #1 rst_n=1;
            for (t=0; t<8; t=t+1) begin
                i=bits[7-t];
                e=enables[7-t];
                odd=t[0];
                missing=hide[23-3*t -: 3];
                changed=flip[23-3*t -: 3];
                #2;
                prev=vec.stored_value_q;
                prev_early=shorter.stored_value_q;
                if (a !== b || prev !== ctr.stored_value_q || (^{a,prev,prev_early}) === 1'bx)
                    $fatal(1,"Bad pre-edge level at %0d",t);
                output_word[7-t]=a;
`ifdef MONITOR
                if (valid !== 1'b1) $fatal(1,"Monitor invalid at %0d",t);
                guess=alarm;
`endif
                clk=1;
                #1 clk=0;
                // Observe the change across the actual edge, not its enable equation.
                if (vec.stored_value_q !== ctr.stored_value_q ||
                    (^{vec.stored_value_q,shorter.stored_value_q}) === 1'bx)
                    $fatal(1,"Bad update at %0d",t);
                rises[7-t]=!prev && vec.stored_value_q;
                earlier[7-t]=!prev_early && shorter.stored_value_q;
`ifdef MONITOR
                if (guess !== rises[7-t]) $fatal(1,"Monitor mismatch at %0d",t);
`endif
                #1;
                if (glitch && t==5) rst_n=0;
                #1 rst_n=1;
                #1;
            end
            $display("ROW %02x %02x %02x %02x %02x",bits,enables,output_word,rises,earlier);
        end
    endtask

    integer n;
    reg [7:0] bits, enables;
    initial begin
        if ($test$plusargs("all")) begin
            for (n=0; n<65536; n=n+1)
                play(n[15:8],n[7:0]);
        end else begin
            if (!$value$plusargs("bits=%h",bits) || !$value$plusargs("enables=%h",enables) ||
                !$value$plusargs("hide=%h",hide) || !$value$plusargs("flip=%h",flip))
                $fatal(1,"Missing stimulus");
            glitch=$test$plusargs("glitch");
            $dumpfile("pins.vcd");
            $dumpvars(1,probe);
            play(bits,enables);
        end
        $finish;
    end
endmodule
