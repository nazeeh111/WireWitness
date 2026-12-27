// Connect just one observed bit. Never force the DUT or monitor state.
// This is a complete behavioral test only in the published two-gate family.
`timescale 1ns/1ps
module trial;
    reg clk = 0;
    reg clear, put, take;
    reg [7:0] payload;
    wire full, sticky;
    mailbox subject(.clk(clk), .rst(clear), .put(put), .take(take),
                    .payload(payload), .full(full), .ack(), .data());
    ww_monitor trigger_under_test(.clk(clk), .clear(clear), .probe({take, put, full}),
                                  .sticky(sticky), .alarm(), .valid());

    task drive(input [2:0] command, input [7:0] value);
        begin
            {clear, put, take} = command;
            payload = value;
            #5 clk = 1;
            #1;
            clk = 0;
            #4;
        end
    endtask

    reg [1:0] readings;
    initial begin
        drive(3'b100, 8'h00); // synchronous clear
        drive(3'b010, 8'ha5); // fill
        drive(3'b000, 8'h00); // hold
        drive(3'b011, 8'h53); // replace
        readings[1] = sticky;
        drive(3'b010, 8'hf0); // blocked write
        readings[0] = sticky;
        if (readings !== 2'b01)
            $fatal(1, "Expected sticky 01 after edges 4 and 5, observed %b", readings);
        $display("PASS sticky 01 after edges 4 and 5");
        $finish;
    end
endmodule
