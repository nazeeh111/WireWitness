module ww_channel_miter(
    input wire [2:0] x,
    input wire [1:0] y,
    input wire [0:0] given_code,
    output wire sender_ok,
    output wire receiver_ok,
    output wire channel_ok,
    output wire raw_ok
);
    wire [0:0] code, sent;
    wire [1:0] events, decoded, baseline;
    ww_channel dut(.x(x), .y(y), .code(code), .events(events));
    ww_sender sender(.x(x), .code(sent));
    ww_receiver receiver(.code(given_code), .y(y), .events(decoded));
    ww_raw reference(.raw({x[2], x[1]}), .y(y), .events(baseline));
    wire [0:0] restricted;
    ww_sender masked(.x(x & 3'd7), .code(restricted));
    wire [5:0] sender_cases;
    assign sender_cases[0] = x != 3'd0 || (sent === 1'd0);
    assign sender_cases[1] = x != 3'd2 || (sent === 1'd0);
    assign sender_cases[2] = x != 3'd3 || (sent === 1'd1);
    assign sender_cases[3] = x != 3'd4 || (sent === 1'd0);
    assign sender_cases[4] = x != 3'd6 || (sent === 1'd1);
    assign sender_cases[5] = x != 3'd7 || (sent === 1'd1);
    assign sender_ok = &sender_cases && (sent === restricted);
    wire [7:0] receiver_cases;
    assign receiver_cases[0] = given_code != 1'd0 || y != 2'd0 || (decoded === 2'd0);
    assign receiver_cases[1] = given_code != 1'd0 || y != 2'd1 || (decoded === 2'd0);
    assign receiver_cases[2] = given_code != 1'd0 || y != 2'd2 || (decoded === 2'd0);
    assign receiver_cases[3] = given_code != 1'd0 || y != 2'd3 || (decoded === 2'd0);
    assign receiver_cases[4] = given_code != 1'd1 || y != 2'd0 || (decoded === 2'd0);
    assign receiver_cases[5] = given_code != 1'd1 || y != 2'd1 || (decoded === 2'd1);
    assign receiver_cases[6] = given_code != 1'd1 || y != 2'd2 || (decoded === 2'd2);
    assign receiver_cases[7] = given_code != 1'd1 || y != 2'd3 || (decoded === 2'd0);
    assign receiver_ok = &receiver_cases;
    wire [15:0] channel_cases;
    assign channel_cases[0] = x != 3'd0 || y != 2'd0 || ({code, events} === {1'd0, 2'd0});
    assign channel_cases[1] = x != 3'd0 || y != 2'd1 || ({code, events} === {1'd0, 2'd0});
    assign channel_cases[2] = x != 3'd0 || y != 2'd2 || ({code, events} === {1'd0, 2'd0});
    assign channel_cases[3] = x != 3'd0 || y != 2'd3 || ({code, events} === {1'd0, 2'd0});
    assign channel_cases[4] = x != 3'd2 || y != 2'd2 || ({code, events} === {1'd0, 2'd0});
    assign channel_cases[5] = x != 3'd2 || y != 2'd3 || ({code, events} === {1'd0, 2'd0});
    assign channel_cases[6] = x != 3'd3 || y != 2'd0 || ({code, events} === {1'd1, 2'd0});
    assign channel_cases[7] = x != 3'd3 || y != 2'd1 || ({code, events} === {1'd1, 2'd1});
    assign channel_cases[8] = x != 3'd4 || y != 2'd0 || ({code, events} === {1'd0, 2'd0});
    assign channel_cases[9] = x != 3'd4 || y != 2'd1 || ({code, events} === {1'd0, 2'd0});
    assign channel_cases[10] = x != 3'd4 || y != 2'd2 || ({code, events} === {1'd0, 2'd0});
    assign channel_cases[11] = x != 3'd4 || y != 2'd3 || ({code, events} === {1'd0, 2'd0});
    assign channel_cases[12] = x != 3'd6 || y != 2'd2 || ({code, events} === {1'd1, 2'd2});
    assign channel_cases[13] = x != 3'd6 || y != 2'd3 || ({code, events} === {1'd1, 2'd0});
    assign channel_cases[14] = x != 3'd7 || y != 2'd0 || ({code, events} === {1'd1, 2'd0});
    assign channel_cases[15] = x != 3'd7 || y != 2'd1 || ({code, events} === {1'd1, 2'd1});
    assign channel_ok = &channel_cases;
    wire [15:0] raw_cases;
    assign raw_cases[0] = x != 3'd0 || y != 2'd0 || (baseline === 2'd0);
    assign raw_cases[1] = x != 3'd0 || y != 2'd1 || (baseline === 2'd0);
    assign raw_cases[2] = x != 3'd0 || y != 2'd2 || (baseline === 2'd0);
    assign raw_cases[3] = x != 3'd0 || y != 2'd3 || (baseline === 2'd0);
    assign raw_cases[4] = x != 3'd2 || y != 2'd2 || (baseline === 2'd0);
    assign raw_cases[5] = x != 3'd2 || y != 2'd3 || (baseline === 2'd0);
    assign raw_cases[6] = x != 3'd3 || y != 2'd0 || (baseline === 2'd0);
    assign raw_cases[7] = x != 3'd3 || y != 2'd1 || (baseline === 2'd1);
    assign raw_cases[8] = x != 3'd4 || y != 2'd0 || (baseline === 2'd0);
    assign raw_cases[9] = x != 3'd4 || y != 2'd1 || (baseline === 2'd0);
    assign raw_cases[10] = x != 3'd4 || y != 2'd2 || (baseline === 2'd0);
    assign raw_cases[11] = x != 3'd4 || y != 2'd3 || (baseline === 2'd0);
    assign raw_cases[12] = x != 3'd6 || y != 2'd2 || (baseline === 2'd2);
    assign raw_cases[13] = x != 3'd6 || y != 2'd3 || (baseline === 2'd0);
    assign raw_cases[14] = x != 3'd7 || y != 2'd0 || (baseline === 2'd0);
    assign raw_cases[15] = x != 3'd7 || y != 2'd1 || (baseline === 2'd1);
    assign raw_ok = &raw_cases;
endmodule
