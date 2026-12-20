// The manual skid event uses only external pins. The Icarus bench also
// compares it with the internal store control of the unchanged source.
`timescale 1ns/1ps
`default_nettype none
module delayed_axis(
    input wire clk, reset, s, d,
    input wire [53:0] payload,
    output wire mismatch
);
    wire spill;
    reg first = 1, seen, wanted, history;
    wire rst = reset || first;
    wire [55:0] original, attached, flattened;
    wire live_a, hit_a, sticky_a, live_f, hit_f, sticky_f;
    // The packed 54-bit data bus contains data, keep, last, ID, dest and user.
    `define BUS(bus) .clk(clk), .rst(rst), .s_axis_tvalid(s), .m_axis_tready(d), \
        .s_axis_tdata(payload[31:0]), .s_axis_tkeep(payload[35:32]), \
        .s_axis_tlast(payload[36]), .s_axis_tid(payload[44:37]), \
        .s_axis_tdest(payload[52:45]), .s_axis_tuser(payload[53]), \
        .s_axis_tready(bus[0]), .m_axis_tvalid(bus[1]), .m_axis_tdata(bus[33:2]), \
        .m_axis_tkeep(bus[37:34]), .m_axis_tlast(bus[38]), .m_axis_tid(bus[46:39]), \
        .m_axis_tdest(bus[54:47]), .m_axis_tuser(bus[55])
    axis_register #(.DATA_WIDTH(32),.REG_TYPE(2)) reference (`BUS(original));
    ww_attached a (`BUS(attached),.ww_valid(live_a),.ww_alarm(hit_a),.ww_sticky(sticky_a));
    ww_instrumented f (`BUS(flattened),.ww_valid(live_f),.ww_alarm(hit_f),.ww_sticky(sticky_f));
    `undef BUS
    assign spill = s && original[0] && original[1] && !d;
    always @(posedge clk) begin
        first <= 0;
        seen <= !rst;
        wanted <= !rst && spill;
        history <= !rst && (history || wanted);
    end
`ifdef SIMULATE
    wire actual_spill = s && reference.genblk1.store_axis_input_to_temp;
`endif
    wire [2:0] expected = {!rst && seen, !rst && wanted, history};
    assign mismatch = !first && (
        original != attached || original != flattened ||
        {live_a,hit_a,sticky_a} != expected ||
        {live_f,hit_f,sticky_f} != expected
    );
endmodule

`ifdef SIMULATE
module axis_delay_tb;
    reg clk=0, reset=1, s=0, d=0;
    reg [53:0] payload=54'h1;
    wire mismatch;
    delayed_axis dut(.*);
    wire result = dut.hit_a;
    wire spill = dut.spill;
    integer j,k,alarms=0,events=0;
    task tick;
        begin
            #1;
            if (mismatch !== 0) $fatal(1,"Delayed wrapper mismatch");
            if (!reset && spill !== dut.actual_spill)
                $fatal(1,"Manual spill condition disagrees with source");
            if (!reset) begin
                if (result) alarms = alarms+1;
                if (spill) events = events+1;
            end
            clk=1; #1; clk=0;
            payload = {payload[52:0],payload[53]^payload[52]^s^d};
        end
    endtask
    initial begin
        for (j=0;j<65536;j=j+1) begin
            reset=1; tick;
            reset=0;
            for (k=0;k<8;k=k+1) begin
                {s,d} = j >> (2*k);
                tick;
            end
            // Supply the extra clock needed to judge the eighth event.
            s=0;d=1; tick;
        end
        if (events==0 || alarms!=events) $fatal(1,"Wrong event count");
        $display("PASS trajectories=65536 targets=524288 events=%0d",events);
        $finish;
    end
endmodule
`endif
`default_nettype wire
