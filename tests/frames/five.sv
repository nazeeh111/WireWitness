// conformance.py supplies COUNT, one instance per spelling and seed_sticky.
// Each output column has one bit per monitor in ascending instance order.
`timescale 1ns/1ps
module five;
    reg clk = 0;
    reg live, clear, put, take;
    reg [2:0] sample;
    reg [7:0] payload;
    wire [7:0] data;
    wire full, ack;
    wire [2:0] probe = live ? {take, put, full} : sample;
    wire [0:`COUNT-1] valid, alarm, sticky;
    mailbox dut(.clk(clk), .rst(clear), .put(put), .take(take), .payload(payload),
                .ack(ack), .data(data), .full(full));
    `include "instances.svh"

    task tick;
        begin
            #1;
            $write("%b %b %b ", valid, alarm, sticky);
            clk = 1;
            #1;
            $display("%b", sticky);
            clk = 0;
        end
    endtask

    task transfer(input [2:0] command, input [7:0] value, input expected_full,
                  input expected_drop, input expected_ack, input [7:0] expected_data);
        begin
            {clear, put, take} = command;
            payload = value;
            #1;
            if (full !== expected_full || dut.dropped !== expected_drop)
                $fatal(1, "Mailbox state or drop disagrees on %b", command);
            tick();
            if (ack !== expected_ack || data !== expected_data)
                $fatal(1, "Mailbox response disagrees on %b", command);
        end
    endtask

    integer i;
    initial begin
        // All isolated (full, put, take, clear, old sticky) combinations.
        live = 0;
        for (i = 0; i < 32; i = i + 1) begin
            {sample[0], sample[1], sample[2], clear} = i[4:1];
            seed_sticky(i[0]);
            tick();
        end

        // Four initial conditions. From the first rising edge onward,
        // the DUT and the monitors update their own state without forcing.
        live = 1;
        for (i = 0; i < 4; i = i + 1) begin
            dut.full = i[1];
            seed_sticky(i[0]);
            transfer(3'b100, 8'h00, i[1], 0, 0, 8'h00); // clear
            transfer(3'b010, 8'ha5, 0,    0, 1, 8'ha5); // fill
            transfer(3'b000, 8'h00, 1,    0, 0, 8'ha5); // hold
            transfer(3'b011, 8'h53, 1,    0, 1, 8'h53); // replace
            transfer(3'b010, 8'hf0, 1,    1, 0, 8'h53); // blocked write
            if (full !== 1'b1) $fatal(1, "Blocked write lost the stored byte");
        end
    end
endmodule
