// Each reset permits one diagnostic lane to start. All lanes share a
// calibration code before the terminal code that persists until reset.
module branch_test (
    input  wire       clk,
    input  wire       rst,
    input  wire [2:0] lane,
    output wire [3:0] status,
    output wire       busy
);
    localparam SELECT = 2'd0, CALIBRATE = 2'd1, HOLD = 2'd2;
    reg [1:0] phase;
    reg [2:0] latched;
    // There are seven lanes. Both 6 and 7 select the last one.
    wire [2:0] choice = (lane == 3'd7) ? 3'd6 : lane;

    assign status = (phase == SELECT) ? {1'b0, choice} :
                    (phase == CALIBRATE) ? 4'd14 : (4'd7 + {1'b0, latched});
    assign busy = phase != HOLD;

    always @(posedge clk) begin
        if (rst) begin
            phase <= SELECT;
            latched <= 3'd0;
        end else begin
            case (phase)
                SELECT: begin
                    latched <= choice;
                    phase <= CALIBRATE;
                end
                CALIBRATE: phase <= HOLD;
                default: phase <= HOLD;
            endcase
        end
    end
endmodule
