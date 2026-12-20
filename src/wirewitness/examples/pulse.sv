// A pulse toggles the hidden phase. An arbitrarily long idle can follow it.
module pulse(input wire clk, rst, pulse_in, output reg phase);
    always @(posedge clk) begin
        if (rst) phase <= 1'b0;
        else if (pulse_in) phase <= !phase;
    end
endmodule
