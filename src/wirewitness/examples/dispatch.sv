// One-cycle receipt and a status bit crossing two additional register stages.
// A rejected offer flips the status once. Consecutive rejects are legal.
module dispatch(
    input wire clk, rst, offer, ready,
    output reg queued, sent, toggle, relay, status
);
    always @(posedge clk) begin
        if (rst) begin
            queued <= 0;
            sent <= 0;
            toggle <= 0;
            relay <= 0;
            status <= 0;
        end else begin
            queued <= offer;
            sent <= offer && ready;
            toggle <= toggle ^ (queued && !sent);
            relay <= toggle;
            status <= relay;
        end
    end
endmodule
