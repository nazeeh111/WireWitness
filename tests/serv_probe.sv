// One faulty response and two values of an independently variable input.
`timescale 1ns / 1ps
module serv_probe;
    reg clk = 0, rst, i_ibus_cyc = 0, i_wb_ibus_ack;
    reg [31:0] i_ibus_adr, i_wb_ibus_rdt;
    wire [31:0] o_ibus_rdt, o_wb_ibus_adr;
    wire o_ibus_ack, o_wb_ibus_cyc, ww_valid, ww_alarm, ww_sticky;
    ww_attached dut(.*);

    task tick(input clear, input hit, input data, input report_due);
    begin
        rst = clear;
        i_wb_ibus_ack = hit;
        i_ibus_adr = hit ? 32'd2 : 32'd0;
        i_wb_ibus_rdt = {31'd0, data};
        #1;
        if ({ww_valid, ww_alarm} !== {report_due, report_due})
            $fatal(1, "Unexpected D3 answer on probe %b", dut.ww_observer.probe);
        clk = 1; #1; clk = 0;
    end
    endtask

    task trial(input value);
    begin
        tick(1, 0, 0, 0);
        tick(0, 1, 0, 0);
        tick(0, 0, value, 0);
        tick(0, 0, 0, 0);
        tick(0, 0, 0, 1);
    end
    endtask

    initial begin
        trial(0);
        trial(1);
        $finish;
    end
endmodule
