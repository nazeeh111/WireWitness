// Three selected inputs in physical order [0,127,31]. Compare the installed
// wrapper and a standalone instance with arbitrary data on absent lanes.
`default_nettype none
module capture;
    reg clk = 0, rst_n = 1, x = 0, en = 0;
    reg [2:0] present = 0;
    wire dut, revised;
    wire [3:0] actual, flags;
    prim_filter #(.AsyncOn(0),.Cycles(128)) original (
        .clk_i(clk), .rst_ni(rst_n), .filter_i(x), .enable_i(en), .filter_o(dut)
    );
    ww_instrumented wrapper (
        .clk_i(clk), .rst_ni(rst_n), .filter_i(x), .enable_i(en), .filter_o(revised),
        .ww_present(present), .ww_valid(actual[3]), .ww_known(actual[2]),
        .ww_alarm(actual[1]), .ww_sticky(actual[0])
    );
    wire [2:0] taps = {original.stored_vector_q[30],original.stored_vector_q[126],x};
    wire [2:0] noise = en ? 3'bxxx : ~taps;
    wire [2:0] probe = (taps & present) | (noise & ~present);
    ww_monitor front(clk,!rst_n,probe,present,flags[3],flags[2],flags[1],flags[0]);

    localparam integer N = 900;
    reg [31:0] bits = 32'hf70b1c25;
    reg source [0:N-1];
    reg [2:0] keep [0:N-1];
    reg held, due, answered, hit;
    integer ep,t,u,live=0,hits=0,missing=0,hidden=0;
    initial begin
        for (ep=0; ep<8; ep=ep+1) begin
            // Save the final run alone, including the sampled reset.
            if (ep==7) begin
                $dumpfile("marked.vcd");
                $dumpvars(0,clk,rst_n,probe,present,flags);
            end
            rst_n=0; present=0; #1;
            if ({flags[3:1],actual[3:1]} !== 0 || (ep && {flags[0],actual[0]} !== {2{held}}))
                $fatal(1,"pre-clear epoch=%0d",ep);
            clk=1; #1; clk=0; #1;
            if ({actual,flags} !== 0) $fatal(1,"post-clear epoch=%0d",ep);
            held=0; rst_n=1;
            for (t=0; t<(ep==0 ? 134 : N); t=t+1) begin
                bits={bits[30:0],bits[31]^bits[21]^bits[1]^bits[0]};
                x=bits[10]; en=bits[9];
                case (ep)
                    0,1: present=7;
                    2: present=0;
                    3,4,5: present=1 << (ep-3);
                    6: present=1 << ((t/31)%3);
                    7: present=bits[2:0];
                endcase
                source[t]=x; keep[t]=present;
                u=t-127;
                due=t>=134;
                answered=due && (keep[u][0] || keep[u+31][2] || keep[t][1]);
                hit=answered && source[u];
                #1;
                if (wrapper.ww_taps !== taps || dut !== revised)
                    $fatal(1,"DUT mismatch epoch=%0d t=%0d",ep,t);
                if (flags !== {due,answered,hit,held} || actual !== flags)
                    $fatal(1,"report mismatch epoch=%0d t=%0d",ep,t);
                live=live+due;
                hits=hits+hit;
                missing=missing+(due && !answered);
                hidden=hidden+(due && !answered && source[u]);
                held=held || hit;
                clk=1; #1;
                if (flags[0] !== held || actual[0] !== held || dut !== revised)
                    $fatal(1,"edge mismatch epoch=%0d t=%0d",ep,t);
                clk=0; #1;
            end
        end
        $display("PASS samples=%0d live=%0d hits=%0d unknown=%0d hidden_hits=%0d resets=%0d",
                 134+7*N,live,hits,missing,hidden,ep);
        $finish;
    end
endmodule
`default_nettype wire
