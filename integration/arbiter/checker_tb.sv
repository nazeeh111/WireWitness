// Simulate every reachable control state times every 8-bit input.
// Build each entry through a clocked prefix. No internal state is forced.
`timescale 1ns/1ps
module checker_tb;
    reg clk = 0, rst = 0;
    reg [3:0] request = 0, acknowledge = 0;
    wire [3:0] grant, shadow;
    wire grant_valid, shadow_valid;
    wire [1:0] grant_encoded, shadow_encoded;
    wire valid, alarm, sticky;

    arbiter #(
        .PORTS(4), .ARB_TYPE_ROUND_ROBIN(1), .ARB_BLOCK(1),
        .ARB_BLOCK_ACK(1), .ARB_LSB_HIGH_PRIORITY(1)
    ) original(clk, rst, request, acknowledge, grant, grant_valid, grant_encoded);

    ww_attached observed(
        .clk(clk), .rst(rst), .request(request), .acknowledge(acknowledge),
        .grant(shadow), .grant_valid(shadow_valid), .grant_encoded(shadow_encoded),
        .ww_valid(valid), .ww_alarm(alarm), .ww_sticky(sticky)
    );

    integer state, inputs, port, i, seen, fires;
    reg [3:0] one_hot, mask, eligible;
    reg [1:0] code;
    reg latched;

    task check_outputs;
        begin
            if ({grant, grant_valid, grant_encoded, original.mask_reg} !==
                {one_hot, |one_hot, code, mask})
                $fatal(1, "Reference disagreement, entry %d, input %h", state, inputs);
            if ({shadow, shadow_valid, shadow_encoded, observed.ww_subject.mask_reg} !==
                {grant, grant_valid, grant_encoded, original.mask_reg})
                $fatal(1, "DUT output or state changed");
            if (valid !== !rst || alarm !== (!rst && grant[0] && !acknowledge[0]))
                $fatal(1, "Alarm disagreement, entry %d, input %h", state, inputs);
            if (sticky !== latched) $fatal(1, "Sticky disagreement");
        end
    endtask

    // Independent one-hot reference. A grant is held until acknowledged.
    // With no pending request, the mask remembers the last served port.
    task tick;
        begin
            #1;
            if (rst) begin
                one_hot = 0;
                mask = 0;
                code = 0;
                latched = 0;
            end else begin
                check_outputs;
                latched = latched | (one_hot[0] && !acknowledge[0]);
                if (one_hot == 0 || |(one_hot & acknowledge)) begin
                    eligible = request & mask;
                    if (eligible == 0) eligible = request;
                    one_hot = 0;
                    code = 0;
                    for (i = 3; i >= 0; i = i - 1)
                        if (eligible[i]) begin
                            code = i;
                            one_hot = 1 << i;
                            mask = 4'hf << (i+1);
                        end
                end
            end
            clk = 1;
            #1;
            check_outputs;
            clk = 0;
        end
    endtask

    initial begin
        seen = 0;
        fires = 0;
        for (state = 0; state < 8; state = state + 1)
            for (inputs = 0; inputs < 256; inputs = inputs + 1) begin
                rst = 1;
                request = 0;
                acknowledge = 0;
                tick;
                rst = 0;
                if (state > 0) begin
                    port = (state - 1) % 4;
                    request = 1 << port;
                    tick;
                    if (state >= 5) begin
                        request = 0;
                        acknowledge = 15;
                        tick;
                    end
                end
                {request, acknowledge} = inputs;
                #1;
                check_outputs;
                fires = fires + alarm;
                tick;
                seen = seen + 1;
            end
        if (seen != 2048 || fires != 128) $fatal(1, "Coverage mismatch");
        $display("Checked %0d transitions with %0d pre-edge alarms", seen, fires);
        $finish;
    end
endmodule
