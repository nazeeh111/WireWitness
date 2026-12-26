// Fixed OpenTitan installations. Expose state after flattening the real exports.
// TWO uses physical ages [127,31]. The three-lane layout uses [0,127,31].
`default_nettype none
`ifdef TWO
  `define LANES 2
  `define ADDR 7
`else
  `define LANES 3
  `define ADDR 5
`endif
`ifdef SUBJECT
module subject(input wire clk, clear, x, en, input wire [`LANES-1:0] present,
    output wire dut, installed, valid, known, alarm, sticky);
    prim_filter #(.AsyncOn(0), .Cycles(128)) original (
        .clk_i(clk), .rst_ni(!clear), .enable_i(en), .filter_i(x), .filter_o(dut)
    );
    ww_instrumented wrapper (
        .clk_i(clk), .rst_ni(!clear), .enable_i(en), .filter_i(x), .filter_o(installed),
        .ww_present(present), .ww_valid(valid), .ww_known(known), .ww_alarm(alarm), .ww_sticky(sticky)
    );
endmodule
`else
module invariant(input wire clk, clear, x, en, input wire [`LANES-1:0] present,
    input wire [`ADDR-1:0] address, output wire outputs_ok, state_ok);
    localparam integer K = `LANES == 2 ? 31 : 0;
    localparam integer L = `LANES == 2 ? 96 : 31;
    localparam integer W = `LANES == 2 ? 2 : 8;
    wire dut, installed, valid, known, alarm, sticky, old_y, new_y;
    wire [127:0] old_q, new_q;
    wire [7:0] phase;
    wire [`ADDR-1:0] cursor, following;
    wire [W-1:0] word;
    wire [W-1:0] memory [0:(1<<`ADDR)-1];
`ifndef TWO
    wire [5:0] tail;
`endif
    subject check (
        .clk(clk), .clear(clear), .x(x), .en(en), .present(present),
        .dut(dut), .installed(installed), .valid(valid), .known(known), .alarm(alarm), .sticky(sticky),
        .\original.stored_vector_q (old_q), .\original.stored_value_q (old_y),
        .\wrapper.dut.stored_vector_q (new_q), .\wrapper.dut.stored_value_q (new_y),
        .\wrapper.observer.store.cursor (cursor), .\wrapper.observer.store.following (following),
`include "word_rows.svh"
`ifndef TWO
        .\wrapper.observer.history (tail),
`endif
        .\wrapper.observer.phase (phase), .\wrapper.observer.word (word)
    );

    // Source and receipt histories indexed by age minus one. A flag
    // arrives at the corresponding age, independently of the RAM wiring.
    reg [126:0] source, received;
    reg [7:0] count;
    reg held;
    wire [2:0] flags = present;
    wire launch = K == 0 && flags[0];
    wire early = K == 0 ? flags[2] : flags[1];
    wire late = K == 0 ? flags[1] : flags[0];
    wire [127:0] seen = {received,1'b0} | {late,95'd0,early,30'd0,launch};
    wire ready = !clear && count == 134;
    wire answered = ready && seen[127];
    wire hit = answered && source[126];
    always @(posedge clk) begin
        source <= clear ? 0 : {source[125:0],x};
        received <= clear ? 0 : seen[126:0];
        count <= clear ? 0 : count < 134 ? count+1 : count;
        held <= !clear && (held || hit);
    end

    // Each row contains one or four simultaneous trits. The oldest
    // word is in the synchronous read register. Unwritten RAM may be stale.
    wire [253:0] digits;
    for (genvar j=0; j<127; j=j+1) begin: receipt
        assign digits[2*j+:2] = received[j] ? {source[j],!source[j]} : 2'd0;
    end
    wire [W*L-1:0] queue;
    for (genvar i=0; i<L; i=i+1) begin: row
        for (genvar c=0; c<W/2; c=c+1) begin: column
            assign queue[W*i+2*c+:2] = digits[2*(K+c*L+i)+:2];
        end
    end
    function automatic live(input [`ADDR-1:0] slot);
        reg [`ADDR:0] age;
        reg [W-1:0] expected;
        begin
            age = cursor >= slot ? cursor-slot : cursor+L-slot;
            expected = queue[(age-1)*W+:W];
            live = slot >= L || slot == cursor ||
                (count < age ? expected == 0 : memory[slot] == expected);
        end
    endfunction
    wire [W-1:0] oldest = queue[L*W-1-:W];
    wire related = phase == count && count <= 134 && cursor < L && held == sticky &&
        (count < L ? oldest == 0 : oldest == word) &&
`ifdef TWO
        received[30:0] == 0 &&
`else
        tail == digits[253:248] &&
`endif
        (clear || (old_q[126:0] == source && new_q[126:0] == source && old_y == new_y));

    // An arbitrary row and the row needed for this read suffice for
    // induction. Clear establishes the relation without any state premise.
    wire [`ADDR-1:0] read_slot = cursor == L-1 ? 0 : cursor+1;
    wire applies = clear || (related && live(address) && live(read_slot));
    assign outputs_ok = !applies || (
        {dut,ready,answered,hit} == {installed,valid,known,alarm} &&
        (clear || (following == read_slot && following != cursor)));
    reg [`ADDR-1:0] chosen, next_cursor;
    reg applied;
    always @(posedge clk) begin
        chosen <= address;
        next_cursor <= clear ? 0 : read_slot;
        applied <= applies;
    end
    assign state_ok = !applied || (related && cursor == next_cursor && live(chosen));
endmodule
`endif
`default_nettype wire
