// Compile with the original RTL and monitor.sv. Use ww_attached as top.
module ww_attached (
    input wire clk,
    input wire rst,
    input wire request,
    input wire accept,
    output wire response,
    output wire ww_valid,
    output wire ww_alarm,
    output wire ww_sticky
);
    pipeline ww_subject (
        .clk(clk),
        .rst(rst),
        .request(request),
        .accept(accept),
        .response(response)
    );
    ww_monitor ww_observer (
        .clk(clk),
        .clear(rst),
        .probe({request, accept}),
        .valid(ww_valid),
        .alarm(ww_alarm),
        .sticky(ww_sticky)
    );
endmodule
