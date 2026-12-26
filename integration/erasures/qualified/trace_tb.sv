// Read the two captured buses in fixed and switched order. Each absent
// lane has an X payload. This playback never sees the true request.
module trace_tb;
    reg clk=0, clear;
    reg [3:0] trace [0:31];
    reg [1:0] present, probe;
    wire valid, known, alarm, sticky;
    ww_monitor reporter(.*);
    integer n, t, out;
    initial begin
        $readmemb("trace.mem",trace);
        out = $fopen("flags.csv","w");
        if (!out) $fatal(1,"Missing output");
        $fdisplay(out,"run,sample,valid,known,alarm,sticky");
        for (n=0; n<2; n=n+1) begin
            clear = 1; #1; clk=1; #1; clk=0;
            clear = 0;
            for (t=0; t<16; t=t+1) begin
                {present,probe} = trace[16*n+t];
                #1;
                if (^{valid,known,alarm,sticky} === 1'bx)
                    $fatal(1,"Undefined output run=%0d t=%0d",n,t);
                $fdisplay(out,"%0d,%0d,%b,%b,%b,%b",n,t,valid,known,alarm,sticky);
                clk=1; #1; clk=0;
            end
        end
        $fclose(out);
        $finish;
    end
endmodule
