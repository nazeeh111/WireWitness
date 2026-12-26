// The watched wrapper ties i_ce high. The other two paths expose the stall control.
localparam integer LAST=18, PASSES=1;
wire [26:0] original, watched;
`define ROTATE(bus) .i_clk(clk),.i_reset(clear),.i_xval(data[12:0]),.i_yval(data[25:13]), \
    .i_phase(data[45:26]),.o_xval(bus[25:13]),.o_yval(bus[12:0]),.o_aux(bus[26])
cordic_stream dut(`ROTATE(watched),.i_aux(launch));
cordic control(`ROTATE(original),.i_aux(launch && !paired),.i_ce(!paired || t!=0));
`undef ROTATE
wire stalled_tag;
cordic stalled(.i_clk(clk),.i_reset(clear),.i_ce(paired && t!=0),.i_aux(paired && launch),
    .i_xval(13'b0),.i_yval(13'b0),.i_phase(20'b0),.o_aux(stalled_tag),.o_xval(),.o_yval());
wire [18:1] taps={watched[26],dut.dut.ax};
task check_device;
    begin
        if (paired) begin
            if ({original[26],control.ax,stalled_tag,stalled.ax} !== 36'b0)
                $fatal(1,"stall pair diverged");
            if (t==0) begin
                if ({control.i_aux,stalled.i_aux,control.i_ce,stalled.i_ce} !== 4'b0100)
                    $fatal(1,"missing stall");
                $display("stall %0d",t);
            end
            if (taps[18]) $display("enabled %0d",t);
        end
    end
endtask
task finish_device;
    begin end
endtask
