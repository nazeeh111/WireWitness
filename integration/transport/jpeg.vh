// Both instances are unmodified. Only the watched path feeds the monitor.
localparam integer LAST=4, PASSES=2;
wire image_start = variant && t==4;
wire [2:0] idx = mode==0 && !clear && t<8 ? t[2:0] : 3'b0;
wire [38:0] original, watched;
`define JPEG(inst,pulse,bus) jpeg_idct_x inst ( \
    .clk_i(clk),.rst_i(clear),.img_start_i(image_start),.img_end_i(1'b0), \
    .inport_valid_i(pulse),.inport_data0_i(data[15:0]),.inport_data1_i(data[31:16]), \
    .inport_data2_i(data[47:32]),.inport_data3_i(data[63:48]),.inport_idx_i(idx), \
    .outport_valid_o(bus[38]),.outport_data_o(bus[37:6]),.outport_idx_o(bus[5:0]))
`JPEG(control,launch && !paired,original);
`JPEG(dut,launch,watched);
`undef JPEG
wire [4:1] taps = {dut.out_stg3_valid_q,dut.out_stg2_valid_q,
                   dut.out_stg1_valid_q,dut.out_stg0_valid_q};
reg [3:0] transition [0:31];
reg [31:0] visited=0;
reg [4:0] previous;
task check_device;
    reg expected;
    begin
        expected=event_at(pattern,t-11) && !(variant && t==11);
        if (watched[38] !== expected) $fatal(1,"outport_valid t=%0d pattern=%0d",t,pattern);
        if (dut.out_stg3_idx_q[0] !== (mode==0 && t>=4 && t<12 && t[0]))
            $fatal(1,"independent index t=%0d",t);
        if (mode==1 && watched[38]) $display("noflush %0d",t);
        if (paired) begin
            if ({original[38],watched[38]} !== 2'b00) $fatal(1,"flush pair diverged");
            if (t==4) begin
                if ({control.out_stg3_valid_q,taps[4]} !== 2'b01 || !image_start)
                    $fatal(1,"missing launch at flush");
                $display("flush %0d",t);
            end
        end
        if (t>0) begin
            if (visited[previous] && transition[previous] !== taps)
                $fatal(1,"nondeterministic valid transition %0d",previous);
            visited[previous]=1;
            transition[previous]=taps;
        end
        previous={taps,launch};
    end
endtask
task finish_device;
    integer r;
    begin
        if (!(&visited)) $fatal(1,"incomplete transition coverage");
        for (r=0; r<32; r=r+1) $display("row %0d %0d",r,transition[r]);
    end
endtask
