`timescale 1ns/1ns
`default_nettype none
module ibex_live;
    reg clk=0, reset_n=1, advance=0, load=0, high=0;
    reg [31:0] data=0;
    wire [63:0] current, unused;
    wire valid, alarm, sticky;
    wire clear=!reset_n;
    ibex_counter #(.CounterWidth(4)) subject(
        .clk_i(clk), .rst_ni(reset_n), .counter_inc_i(advance),
        .counterh_we_i(high), .counter_we_i(load),
        .counter_val_i(data), .counter_val_o(current), .counter_val_upd_o(unused)
    );
    ww_monitor mon(.clk(clk),.clear(clear),.probe(advance),
                   .valid(valid),.alarm(alarm),.sticky(sticky));
    integer cycles=0, wraps=0, resets=0;
    reg latched=0;
    reg [3:0] count=0;
    task automatic tick(input reg rst,input reg inc);
        reg event_bit;
        begin
            reset_n=!rst; advance=inc; load=0; high=0; #1;
            event_bit=!rst && inc && current==15;
            if (valid !== !rst || alarm !== event_bit) $fatal(1,"event mismatch at %0d",cycles);
            if (!rst && (current!==count || sticky!==latched)) $fatal(1,"prior state mismatch");
            if (rst) begin count=0; latched=0; resets=resets+1; end
            else begin
                if (inc) count=count+1;
                if (event_bit) begin latched=1; wraps=wraps+1; end
            end
            clk=1; #1;
            if (current!==count || sticky!==latched) $fatal(1,"shadow state mismatch");
            clk=0; #1; cycles=cycles+1;
        end
    endtask
    integer prior,level,i,inc;
    reg [31:0] prng=32'h6abcadfe;
    initial begin
        for(prior=0; prior<=1; prior=prior+1)
            for(level=0; level<16; level=level+1)
                for(inc=0; inc<=1; inc=inc+1) begin
                    tick(1,0);
                    for(i=0; i<16*prior+level; i=i+1) tick(0,1);
                    tick(0,inc[0]); tick(1,inc[0]);
                end
        for(i=0; i<32768; i=i+1) begin
            prng = prng ^ (prng << 13);
            prng = prng ^ (prng >> 17);
            prng = prng ^ (prng << 5);
            tick(prng[10:5]==0,prng[0]);
        end
        tick(1,0);
        $display("IBEX ACTIVE PASS cycles=%0d resets=%0d wraps=%0d",cycles,resets,wraps);
        // A deliberately inadmissible load makes the next event invisible.
        reset_n=1; advance=0; load=1; data=15; #1; clk=1; #1; clk=0; #1;
        load=0; advance=1; #1;
        if(current!==15 || valid!==1 || alarm!==0) $fatal(1,"missing environmental counterexample");
        $display("IBEX EXCLUDED LOAD current=%0d inc=%0d gold=%0d alarm=%0d",current,advance,
                 advance && !load && !high && current==15,alarm);
        $finish;
    end
endmodule
`default_nettype wire
