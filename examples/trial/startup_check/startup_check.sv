// One capture per boot for a 16-channel startup self-test.
// The shared analog front end can delay settling for any number of clocks.
// The final result remains selected until the next sampled reset.
module startup_check (
    input  wire       clk,
    input  wire       rst,
    input  wire [3:0] select_ch,
    input  wire       settled,
    output wire [4:0] status,
    output wire       mismatch
);
    localparam SELECT = 2'd0, POWER = 2'd1, WAIT_READY = 2'd2, HOLD = 2'd3;
    reg [1:0] phase;
    reg [3:0] latched_ch;

    // The power and wait cycles share one status code. Channel 15
    // contains a deliberate mismatch for the startup diagnostic.
    assign status = phase == SELECT ? 5'd0 :
                    phase == HOLD   ? {1'b1, latched_ch} : 5'd1;
    assign mismatch = status == 5'd31;

    always @(posedge clk) begin
        if (rst) begin
            phase <= SELECT;
            latched_ch <= 4'd0;
        end else begin
            case (phase)
                SELECT: begin
                    latched_ch <= select_ch;
                    phase <= POWER;
                end
                POWER: phase <= WAIT_READY;
                WAIT_READY: if (settled) phase <= HOLD;
                HOLD: phase <= HOLD;
            endcase
        end
    end
endmodule
