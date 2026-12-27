// A three-bit command and seven observed status bits. In arbitrary
// entry mode every bit can affect the alarm. Normal operation uses
// codes in {0,15,17,18,19,36,40,44,64} after active-low reset.
module coverage(
    input wire clk, rst_n, input wire [2:0] command,
    output reg [6:0] word, output wire hit);
    reg [1:0] mode;
    always @(posedge clk)
        if (!rst_n) mode <= 0;
        else if (mode == 0) mode <= command[0];
        else if (mode == 1) mode <= 1;
        else mode <= mode + 1;
    always @* begin
        if (mode[1])
            word = command < 6 ? (7'd127 ^ (7'd1 << command)) : 7'd127;
        else if (mode == 0)
            word = command[0] ? 7'd0 : 7'd64;
        else case (command)
            0: word = 7'd15;
            1: word = 7'd19;
            2: word = 7'd44;
            3: word = 7'd17;
            4: word = 7'd18;
            5: word = 7'd36;
            6: word = 7'd40;
            default: word = 7'd0;
        endcase
    end
    assign hit = !word[6] || (&word[5:0]);
endmodule
