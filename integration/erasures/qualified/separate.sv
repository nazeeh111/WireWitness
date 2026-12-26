// Hand baseline for the three-tap plan. Each gap uses a separate block.
// The write address wraps at a power of two. Read D-1 rows behind it
// because the block output register supplies the final cycle of delay.
module gap #(parameter D=31, A=$clog2(D))(
    input wire clk, clear,
    input wire [1:0] sample,
    output reg [1:0] result
);
    reg [A-1:0] write;
    wire [A-1:0] read = write - (D-1);
    (* ram_style = "block" *) reg [1:0] mem [0:(1<<A)-1];
    always @(posedge clk) begin
        write <= clear ? 0 : write + 1'b1;
        mem[write] <= sample;
        result <= mem[read];
    end
endmodule

module ww_monitor(
    input wire clk, clear,
    input wire [2:0] probe, present,
    output wire valid, known, alarm,
    output reg sticky
);
    // Unlike the compiler's encoding this uses a received flag and payload.
    wire [1:0] early, late;
    wire [1:0] first = {present[0],probe[0]};
    wire [1:0] second = present[2] ? {1'b1,probe[2]} : early;
    gap #(.D(31)) a(clk,clear,first,early);
    gap #(.D(96)) b(clk,clear,second,late);
    reg [7:0] elapsed;
    // All old data have drained before the first eligible launch is due.
    assign valid = !clear && elapsed == 134;
    assign known = valid && (present[1] || late[1]);
    assign alarm = known && (present[1] ? probe[1] : late[0]);
    always @(posedge clk) begin
        if (clear) begin
            elapsed <= 0;
            sticky <= 0;
        end else begin
            if (elapsed < 134) elapsed <= elapsed + 1'b1;
            if (alarm) sticky <= 1;
        end
    end
endmodule
