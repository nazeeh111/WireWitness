// Reach each state from a real reset with (0,0), (0,1), ..., (0,q-1).
// Circle back after a state-changing command. No forced register values.
module check_tb #(parameter integer N = 24, LOOP = 0);
    localparam integer W = $clog2(N);
    reg clk = 0, rst, hidden;
    reg [W-1:0] lo, hi;
    wire [W-1:0] q;
    wire legal, hit;
    pair_chain #(.N(N), .LOOP(LOOP)) dut(.*);

    task tick;
        begin #1 clk = 1; #1 clk = 0; #1; end
    endtask

    task enter(input integer target);
        integer j;
        begin
            rst = 1; {lo,hi,hidden} = 0; tick;
            rst = 0;
            for (j = 0; j < target; j = j + 1) begin
                hi = W'(j); hidden = (j == 0); tick;
            end
        end
    endtask

    integer state, drive;
    reg accept, value;
    initial begin
        for (state = 0; state < N; state = state + 1) begin
            enter(state);
            for (drive = 0; drive < (2 << (2*W)); drive = drive + 1) begin
                {lo,hi,hidden} = drive[2*W:0]; #1;
                if (q !== W'(state) || ^{legal, hit} === 1'bx)
                    $fatal(1, "Unknown output or incorrect prefix");
                accept = legal; value = hit;
                tick;
                if (^q === 1'bx) $fatal(1, "Unknown successor");
                if (accept) begin
                    $display("MOVE %0d %0d %0d %0d %0d %0d", state, lo, hi, hidden, value, q);
                    if (q != W'(state)) enter(state);
                end else if (q !== W'(state) || value)
                    $fatal(1, "Illegal command changed state or raised event");
            end
        end
        $display("DONE");
        $finish;
    end
endmodule
