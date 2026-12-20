// Arithmetic pair-chain stress test, N >= 3. Sample only legal commands.
// A reset edge is followed by a continuous stream of (lo, hi) letters.
module pair_chain #(
    parameter integer N = 24,
    parameter integer LOOP = 0
) (
    input  wire clk, rst, hidden,
    input  wire [$clog2(N)-1:0] lo, hi,
    output wire legal, hit,
    output reg  [$clog2(N)-1:0] q
);
    localparam integer W = $clog2(N);
    localparam [W:0] LIMIT = (W+1)'(N);
    localparam [W-1:0] LAST = W'(N - 1);
    localparam [W-1:0] PENULT = W'(N - 2);

    wire low = q == lo;
    wire fork_here = (lo == 0) && (hi == 0) && low;
    wire wrap = hi == LAST;
    wire final_pair = wrap && (lo == PENULT);
    wire pair_ok = (lo < hi) && ({1'b0, hi} < LIMIT) && (low || (q == hi));

    assign legal = fork_here || (pair_ok && ((LOOP != 0) || !final_pair));
    assign hit = fork_here && hidden;

    wire [W-1:0] next_lo = wrap ? lo + 1'b1 : lo;
    wire [W-1:0] next_hi = (wrap ? next_lo : hi) + 1'b1;
    always @(posedge clk) begin
        if (rst)
            q <= 0;
        else if (fork_here)
            q <= W'(hidden);
        else if (legal)
            // At the closing pair the low endpoint goes to 1 and high to 0.
            q <= final_pair ? W'(low) : (low ? next_lo : next_hi);
    end
endmodule
