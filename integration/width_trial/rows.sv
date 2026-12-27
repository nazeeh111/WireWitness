// Deposit each binary control state before an edge of the original RTL.
// The command contains source valid, source last and sink ready.
module rows;
`ifdef DOWN
    localparam IB = 16, OB = 8, N = 8;
    `define CONTROL {a.core.downsize.s_axis_tkeep_reg, a.core.downsize.s_axis_tlast_reg, a.core.downsize.s_axis_tvalid_reg, a.core.downsize.m_axis_tvalid_reg, a.saved_last, a.held, a.first}
`else
    localparam IB = 8, OB = 16, N = 7;
    `define CONTROL {a.core.upsize.seg_reg, a.core.upsize.s_axis_tlast_reg, a.core.upsize.s_axis_tvalid_reg, a.core.upsize.m_axis_tvalid_reg, a.saved_last, a.held, a.first}
`endif
    reg clk=0, rst, sv, sl, mr;
    wire sr, mv, first, held, saved;
    adapter #(.IN_BITS(IB),.OUT_BITS(OB)) a (
        .clk(clk),.rst(rst),.s_valid(sv),.s_last(sl),.m_ready(mr),.s_data({IB{1'b0}}),
        .s_ready(sr),.m_valid(mv),.first(first),.held(held),.saved_last(saved));
    wire allowed = (!first || !sv) && (!held || (sv && (saved == sl)));
    wire event_bit = sv && sr && mv && !mr;
    reg [5:0] seen;
    integer state, command, reset;
    initial begin
        #2;
        for (state=0; state<(1<<N); state=state+1)
        for (command=0; command<8; command=command+1)
        for (reset=0; reset<2; reset=reset+1) begin
            `CONTROL = state;
            {sv,sl,mr} = command;
            rst = reset;
            #1;
            if (`CONTROL !== state[N-1:0]) $fatal(1,"bad deposit");
            seen = {allowed,sv,sr,mv,mr,event_bit};
            clk=1; #1;
            $display("%0d %0d %0d %0d %0d",state,command,reset,seen,`CONTROL);
            clk=0; #1;
        end
    end
endmodule
