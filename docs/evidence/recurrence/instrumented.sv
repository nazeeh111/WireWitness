module ww_exposed(i_clk, i_reset, i_wr, i_data, o_full, o_fill, i_rd, o_data, o_empty, ww_taps);
  input i_clk;
  wire i_clk;
  input i_reset;
  wire i_reset;
  input i_wr;
  wire i_wr;
  input [7:0] i_data;
  wire [7:0] i_data;
  output o_full;
  reg o_full = 1'h0;
  output [3:0] o_fill;
  wire [3:0] o_fill;
  input i_rd;
  wire i_rd;
  output [7:0] o_data;
  wire [7:0] o_data;
  output o_empty;
  reg o_empty = 1'h1;
  output [1:0] ww_taps;
  wire [1:0] ww_taps;
  wire [2:0] _000_;
  wire [7:0] _001_;
  wire [7:0] _002_;
  wire [7:0] _003_;
  wire [3:0] _004_;
  wire _005_;
  wire [3:0] _006_;
  wire [3:0] _007_;
  wire [2:0] _008_;
  wire [7:0] _009_;
  wire [7:0] _010_;
  wire [3:0] _011_;
  wire _012_;
  wire [3:0] _013_;
  wire [3:0] _014_;
  wire _015_;
  wire _016_;
  wire _017_;
  wire _018_;
  wire _019_;
  wire _020_;
  wire _021_;
  wire _022_;
  wire _023_;
  wire _024_;
  wire _025_;
  wire _026_;
  wire _027_;
  wire _028_;
  wire _029_;
  wire _030_;
  wire _031_;
  wire [15:0] _032_;
  wire [7:0] _033_;
  wire _034_;
  wire _035_;
  wire _036_;
  wire _037_;
  wire _038_;
  wire _039_;
  wire _040_;
  wire _041_;
  wire _042_;
  wire _043_;
  wire _044_;
  wire _045_;
  wire _046_;
  wire _047_;
  wire _048_;
  wire _049_;
  wire _050_;
  wire _051_;
  wire [3:0] _052_;
  wire [31:0] _053_;
  wire _054_;
  wire _055_;
  wire _056_;
  wire [7:0] _057_;
  wire _058_;
  wire _059_;
  wire _060_;
  wire _061_;
  wire [31:0] _062_;
  wire [31:0] _063_;
  wire [7:0] _064_;
  wire [7:0] _065_;
  wire [7:0] _066_;
  wire [7:0] _067_;
  wire [7:0] _068_;
  wire [7:0] _069_;
  wire _070_;
  wire _071_;
  wire _072_;
  wire _073_;
  wire _074_;
  wire _075_;
  wire _076_;
  wire _077_;
  wire [7:0] _078_;
  wire [7:0] _079_;
  wire [7:0] _080_;
  wire [7:0] _081_;
  wire [7:0] _082_;
  wire [7:0] _083_;
  wire [7:0] _084_;
  wire [7:0] _085_;
  reg [2:0] _086_;
  reg [7:0] _087_;
  reg [7:0] _088_;
  wire _089_;
  wire _090_;
  wire _091_;
  wire _092_;
  wire _093_;
  wire [3:0] _094_;
  wire _095_;
  wire [3:0] _096_;
  wire _097_;
  wire [7:0] _098_;
  wire _099_;
  wire [7:0] _100_;
  wire _101_;
  wire [2:0] _102_;
  wire _103_;
  wire [3:0] _104_;
  wire _105_;
  wire [3:0] _106_;
  wire _107_;
  wire [3:0] _108_;
  wire _109_;
  wire _110_;
  wire [3:0] _111_;
  wire _112_;
  wire [3:0] _113_;
  wire [31:0] _114_;
  wire [31:0] _115_;
  wire [31:0] _116_;
  wire [31:0] _117_;
  wire _118_;
  wire _119_;
  wire _120_;
  wire _121_;
  wire _122_;
  wire _123_;
  reg [7:0] \mem[0] ;
  reg [7:0] \mem[1] ;
  reg [7:0] \mem[2] ;
  reg [7:0] \mem[3] ;
  reg [7:0] \mem[4] ;
  reg [7:0] \mem[5] ;
  reg [7:0] \mem[6] ;
  reg [7:0] \mem[7] ;
  wire r_empty;
  wire r_full;
  reg [3:0] rd_addr = 4'h0;
  wire w_rd;
  wire w_wr;
  reg [3:0] wr_addr = 4'h0;
  always @(posedge i_clk)
    \mem[0] [0] <= _078_[0];
  always @(posedge i_clk)
    \mem[0] [1] <= _078_[1];
  always @(posedge i_clk)
    \mem[0] [2] <= _078_[2];
  always @(posedge i_clk)
    \mem[0] [3] <= _078_[3];
  always @(posedge i_clk)
    \mem[0] [4] <= _078_[4];
  always @(posedge i_clk)
    \mem[0] [5] <= _078_[5];
  always @(posedge i_clk)
    \mem[0] [6] <= _078_[6];
  always @(posedge i_clk)
    \mem[0] [7] <= _078_[7];
  always @(posedge i_clk)
    \mem[1] [0] <= _079_[0];
  always @(posedge i_clk)
    \mem[1] [1] <= _079_[1];
  always @(posedge i_clk)
    \mem[1] [2] <= _079_[2];
  always @(posedge i_clk)
    \mem[1] [3] <= _079_[3];
  always @(posedge i_clk)
    \mem[1] [4] <= _079_[4];
  always @(posedge i_clk)
    \mem[1] [5] <= _079_[5];
  always @(posedge i_clk)
    \mem[1] [6] <= _079_[6];
  always @(posedge i_clk)
    \mem[1] [7] <= _079_[7];
  always @(posedge i_clk)
    \mem[2] [0] <= _080_[0];
  always @(posedge i_clk)
    \mem[2] [1] <= _080_[1];
  always @(posedge i_clk)
    \mem[2] [2] <= _080_[2];
  always @(posedge i_clk)
    \mem[2] [3] <= _080_[3];
  always @(posedge i_clk)
    \mem[2] [4] <= _080_[4];
  always @(posedge i_clk)
    \mem[2] [5] <= _080_[5];
  always @(posedge i_clk)
    \mem[2] [6] <= _080_[6];
  always @(posedge i_clk)
    \mem[2] [7] <= _080_[7];
  always @(posedge i_clk)
    \mem[3] [0] <= _081_[0];
  always @(posedge i_clk)
    \mem[3] [1] <= _081_[1];
  always @(posedge i_clk)
    \mem[3] [2] <= _081_[2];
  always @(posedge i_clk)
    \mem[3] [3] <= _081_[3];
  always @(posedge i_clk)
    \mem[3] [4] <= _081_[4];
  always @(posedge i_clk)
    \mem[3] [5] <= _081_[5];
  always @(posedge i_clk)
    \mem[3] [6] <= _081_[6];
  always @(posedge i_clk)
    \mem[3] [7] <= _081_[7];
  always @(posedge i_clk)
    \mem[4] [0] <= _082_[0];
  always @(posedge i_clk)
    \mem[4] [1] <= _082_[1];
  always @(posedge i_clk)
    \mem[4] [2] <= _082_[2];
  always @(posedge i_clk)
    \mem[4] [3] <= _082_[3];
  always @(posedge i_clk)
    \mem[4] [4] <= _082_[4];
  always @(posedge i_clk)
    \mem[4] [5] <= _082_[5];
  always @(posedge i_clk)
    \mem[4] [6] <= _082_[6];
  always @(posedge i_clk)
    \mem[4] [7] <= _082_[7];
  always @(posedge i_clk)
    \mem[5] [0] <= _083_[0];
  always @(posedge i_clk)
    \mem[5] [1] <= _083_[1];
  always @(posedge i_clk)
    \mem[5] [2] <= _083_[2];
  always @(posedge i_clk)
    \mem[5] [3] <= _083_[3];
  always @(posedge i_clk)
    \mem[5] [4] <= _083_[4];
  always @(posedge i_clk)
    \mem[5] [5] <= _083_[5];
  always @(posedge i_clk)
    \mem[5] [6] <= _083_[6];
  always @(posedge i_clk)
    \mem[5] [7] <= _083_[7];
  always @(posedge i_clk)
    \mem[6] [0] <= _084_[0];
  always @(posedge i_clk)
    \mem[6] [1] <= _084_[1];
  always @(posedge i_clk)
    \mem[6] [2] <= _084_[2];
  always @(posedge i_clk)
    \mem[6] [3] <= _084_[3];
  always @(posedge i_clk)
    \mem[6] [4] <= _084_[4];
  always @(posedge i_clk)
    \mem[6] [5] <= _084_[5];
  always @(posedge i_clk)
    \mem[6] [6] <= _084_[6];
  always @(posedge i_clk)
    \mem[6] [7] <= _084_[7];
  always @(posedge i_clk)
    \mem[7] [0] <= _085_[0];
  always @(posedge i_clk)
    \mem[7] [1] <= _085_[1];
  always @(posedge i_clk)
    \mem[7] [2] <= _085_[2];
  always @(posedge i_clk)
    \mem[7] [3] <= _085_[3];
  always @(posedge i_clk)
    \mem[7] [4] <= _085_[4];
  always @(posedge i_clk)
    \mem[7] [5] <= _085_[5];
  always @(posedge i_clk)
    \mem[7] [6] <= _085_[6];
  always @(posedge i_clk)
    \mem[7] [7] <= _085_[7];
  always @(posedge i_clk)
    o_empty <= _092_;
  always @(posedge i_clk)
    rd_addr[0] <= _096_[0];
  always @(posedge i_clk)
    rd_addr[1] <= _096_[1];
  always @(posedge i_clk)
    rd_addr[2] <= _096_[2];
  always @(posedge i_clk)
    rd_addr[3] <= _096_[3];
  always @(posedge i_clk)
    _086_[0] <= _102_[0];
  always @(posedge i_clk)
    _086_[1] <= _102_[1];
  always @(posedge i_clk)
    _086_[2] <= _102_[2];
  always @(posedge i_clk)
    _087_[0] <= _100_[0];
  always @(posedge i_clk)
    _087_[1] <= _100_[1];
  always @(posedge i_clk)
    _087_[2] <= _100_[2];
  always @(posedge i_clk)
    _087_[3] <= _100_[3];
  always @(posedge i_clk)
    _087_[4] <= _100_[4];
  always @(posedge i_clk)
    _087_[5] <= _100_[5];
  always @(posedge i_clk)
    _087_[6] <= _100_[6];
  always @(posedge i_clk)
    _087_[7] <= _100_[7];
  always @(posedge i_clk)
    _088_[0] <= w_wr;
  always @(posedge i_clk)
    _088_[1] <= w_wr;
  always @(posedge i_clk)
    _088_[2] <= w_wr;
  always @(posedge i_clk)
    _088_[3] <= w_wr;
  always @(posedge i_clk)
    _088_[4] <= w_wr;
  always @(posedge i_clk)
    _088_[5] <= w_wr;
  always @(posedge i_clk)
    _088_[6] <= w_wr;
  always @(posedge i_clk)
    _088_[7] <= w_wr;
  always @(posedge i_clk)
    wr_addr[0] <= _106_[0];
  always @(posedge i_clk)
    wr_addr[1] <= _106_[1];
  always @(posedge i_clk)
    wr_addr[2] <= _106_[2];
  always @(posedge i_clk)
    wr_addr[3] <= _106_[3];
  reg \o_fill_reg[0]  = 1'h0;
  always @(posedge i_clk)
    \o_fill_reg[0]  <= _111_[0];
  assign o_fill[0] = \o_fill_reg[0] ;
  reg \o_fill_reg[1]  = 1'h0;
  always @(posedge i_clk)
    \o_fill_reg[1]  <= _111_[1];
  assign o_fill[1] = \o_fill_reg[1] ;
  reg \o_fill_reg[2]  = 1'h0;
  always @(posedge i_clk)
    \o_fill_reg[2]  <= _111_[2];
  assign o_fill[2] = \o_fill_reg[2] ;
  always @(posedge i_clk)
    o_full <= _111_[3];
  assign _030_ = ~w_wr;
  assign _031_ = ~w_rd;
  assign _116_[2] = ~o_fill[2];
  assign _116_[3] = ~o_full;
  assign _053_[0] = ~rd_addr[0];
  assign _052_[0] = ~wr_addr[0];
  assign _116_[1] = ~o_fill[1];
  assign _063_[0] = ~o_fill[0];
  assign _062_[4] = ~_115_[3];
  assign _052_[1] = wr_addr[1] ^ wr_addr[0];
  assign _052_[2] = wr_addr[2] ^ _113_[1];
  assign _052_[3] = wr_addr[3] ^ _113_[2];
  assign _053_[1] = rd_addr[1] ^ rd_addr[0];
  assign _053_[2] = rd_addr[2] ^ _114_[1];
  assign _053_[3] = rd_addr[3] ^ _114_[2];
  assign _062_[1] = _116_[1] ^ o_fill[0];
  assign _062_[3] = _116_[3] ^ _115_[2];
  assign _122_ = _116_[2] & _115_[1];
  assign _032_[1] = _116_[3] & _116_[2];
  assign _121_ = o_full | _119_;
  assign _119_ = _116_[3] & o_fill[2];
  assign _115_[2] = o_fill[2] | _122_;
  assign _115_[3] = _121_ | _120_;
  assign _115_[1] = o_fill[1] | _032_[0];
  assign _117_[2] = o_fill[2] & _117_[1];
  assign _117_[3] = _123_ & _117_[1];
  assign _123_ = o_full & o_fill[2];
  assign _117_[1] = o_fill[1] & o_fill[0];
  assign _113_[2] = wr_addr[2] & _113_[1];
  assign _113_[1] = wr_addr[1] & wr_addr[0];
  assign _114_[2] = rd_addr[2] & _114_[1];
  assign _114_[3] = _118_ & _114_[1];
  assign _118_ = rd_addr[3] & rd_addr[2];
  assign _114_[1] = rd_addr[1] & rd_addr[0];
  assign _120_ = _032_[1] & _115_[1];
  assign _032_[0] = _116_[1] & o_fill[0];
  assign _015_ = _028_ & _029_;
  assign _016_ = _027_ & _015_;
  assign _070_ = _016_ & w_wr;
  assign _017_ = _102_[0] & _015_;
  assign _071_ = _017_ & w_wr;
  assign _018_ = _102_[1] & _029_;
  assign _019_ = _027_ & _018_;
  assign _072_ = _019_ & w_wr;
  assign _020_ = _102_[0] & _018_;
  assign _073_ = _020_ & w_wr;
  assign _021_ = _028_ & _102_[2];
  assign _022_ = _027_ & _021_;
  assign _074_ = _022_ & w_wr;
  assign _023_ = _102_[0] & _021_;
  assign _075_ = _023_ & w_wr;
  assign _024_ = _102_[1] & _102_[2];
  assign _025_ = _027_ & _024_;
  assign _076_ = _025_ & w_wr;
  assign _026_ = _102_[0] & _024_;
  assign _077_ = _026_ & w_wr;
  assign _062_[2] = _116_[2] ^ _115_[1];
  assign _063_[1] = o_fill[1] ^ o_fill[0];
  assign _063_[2] = o_fill[2] ^ _117_[1];
  assign _063_[3] = o_full ^ _117_[2];
  assign _040_ = w_rd | _030_;
  assign _041_ = _031_ | w_wr;
  assign _033_[0] = _032_[0] & _032_[1];
  assign _054_ = _062_[4] | _033_[0];
  assign _034_ = _109_ | _110_;
  assign _036_ = _042_ | _043_;
  assign _037_ = _044_ | _045_;
  assign _038_ = _046_ | _047_;
  assign _039_ = _048_ | _049_;
  assign _061_ = ~o_empty;
  assign _109_ = ~_040_;
  assign _110_ = ~_041_;
  assign w_wr = i_wr & _116_[3];
  assign w_rd = i_rd & _061_;
  assign o_data[0] = rd_addr[2] ? _065_[0] : _064_[0];
  assign o_data[1] = rd_addr[2] ? _065_[1] : _064_[1];
  assign o_data[2] = rd_addr[2] ? _065_[2] : _064_[2];
  assign o_data[3] = rd_addr[2] ? _065_[3] : _064_[3];
  assign o_data[4] = rd_addr[2] ? _065_[4] : _064_[4];
  assign o_data[5] = rd_addr[2] ? _065_[5] : _064_[5];
  assign o_data[6] = rd_addr[2] ? _065_[6] : _064_[6];
  assign o_data[7] = rd_addr[2] ? _065_[7] : _064_[7];
  assign _092_ = i_reset ? 1'h1 : _089_;
  assign _094_[0] = w_rd ? _053_[0] : rd_addr[0];
  assign _094_[1] = w_rd ? _053_[1] : rd_addr[1];
  assign _094_[2] = w_rd ? _053_[2] : rd_addr[2];
  assign _094_[3] = w_rd ? _053_[3] : rd_addr[3];
  assign _096_[0] = i_reset ? 1'h0 : _094_[0];
  assign _096_[1] = i_reset ? 1'h0 : _094_[1];
  assign _096_[2] = i_reset ? 1'h0 : _094_[2];
  assign _096_[3] = i_reset ? 1'h0 : _094_[3];
  assign _100_[0] = w_wr ? i_data[0] : 1'hx;
  assign _100_[1] = w_wr ? i_data[1] : 1'hx;
  assign _100_[2] = w_wr ? i_data[2] : 1'hx;
  assign _100_[3] = w_wr ? i_data[3] : 1'hx;
  assign _100_[4] = w_wr ? i_data[4] : 1'hx;
  assign _100_[5] = w_wr ? i_data[5] : 1'hx;
  assign _100_[6] = w_wr ? i_data[6] : 1'hx;
  assign _100_[7] = w_wr ? i_data[7] : 1'hx;
  assign _102_[0] = w_wr ? wr_addr[0] : 1'hx;
  assign _102_[1] = w_wr ? wr_addr[1] : 1'hx;
  assign _102_[2] = w_wr ? wr_addr[2] : 1'hx;
  assign _104_[0] = w_wr ? _052_[0] : wr_addr[0];
  assign _104_[1] = w_wr ? _052_[1] : wr_addr[1];
  assign _104_[2] = w_wr ? _052_[2] : wr_addr[2];
  assign _104_[3] = w_wr ? _052_[3] : wr_addr[3];
  assign _106_[0] = i_reset ? 1'h0 : _104_[0];
  assign _106_[1] = i_reset ? 1'h0 : _104_[1];
  assign _106_[2] = i_reset ? 1'h0 : _104_[2];
  assign _106_[3] = i_reset ? 1'h0 : _104_[3];
  assign _111_[0] = i_reset ? 1'h0 : _108_[0];
  assign _111_[1] = i_reset ? 1'h0 : _108_[1];
  assign _111_[2] = i_reset ? 1'h0 : _108_[2];
  assign _111_[3] = i_reset ? 1'h0 : _108_[3];
  assign _064_[0] = rd_addr[1] ? _067_[0] : _066_[0];
  assign _064_[1] = rd_addr[1] ? _067_[1] : _066_[1];
  assign _064_[2] = rd_addr[1] ? _067_[2] : _066_[2];
  assign _064_[3] = rd_addr[1] ? _067_[3] : _066_[3];
  assign _064_[4] = rd_addr[1] ? _067_[4] : _066_[4];
  assign _064_[5] = rd_addr[1] ? _067_[5] : _066_[5];
  assign _064_[6] = rd_addr[1] ? _067_[6] : _066_[6];
  assign _064_[7] = rd_addr[1] ? _067_[7] : _066_[7];
  assign _065_[0] = rd_addr[1] ? _069_[0] : _068_[0];
  assign _065_[1] = rd_addr[1] ? _069_[1] : _068_[1];
  assign _065_[2] = rd_addr[1] ? _069_[2] : _068_[2];
  assign _065_[3] = rd_addr[1] ? _069_[3] : _068_[3];
  assign _065_[4] = rd_addr[1] ? _069_[4] : _068_[4];
  assign _065_[5] = rd_addr[1] ? _069_[5] : _068_[5];
  assign _065_[6] = rd_addr[1] ? _069_[6] : _068_[6];
  assign _065_[7] = rd_addr[1] ? _069_[7] : _068_[7];
  assign _066_[0] = rd_addr[0] ? \mem[1] [0] : \mem[0] [0];
  assign _066_[1] = rd_addr[0] ? \mem[1] [1] : \mem[0] [1];
  assign _066_[2] = rd_addr[0] ? \mem[1] [2] : \mem[0] [2];
  assign _066_[3] = rd_addr[0] ? \mem[1] [3] : \mem[0] [3];
  assign _066_[4] = rd_addr[0] ? \mem[1] [4] : \mem[0] [4];
  assign _066_[5] = rd_addr[0] ? \mem[1] [5] : \mem[0] [5];
  assign _066_[6] = rd_addr[0] ? \mem[1] [6] : \mem[0] [6];
  assign _066_[7] = rd_addr[0] ? \mem[1] [7] : \mem[0] [7];
  assign _067_[0] = rd_addr[0] ? \mem[3] [0] : \mem[2] [0];
  assign _067_[1] = rd_addr[0] ? \mem[3] [1] : \mem[2] [1];
  assign _067_[2] = rd_addr[0] ? \mem[3] [2] : \mem[2] [2];
  assign _067_[3] = rd_addr[0] ? \mem[3] [3] : \mem[2] [3];
  assign _067_[4] = rd_addr[0] ? \mem[3] [4] : \mem[2] [4];
  assign _067_[5] = rd_addr[0] ? \mem[3] [5] : \mem[2] [5];
  assign _067_[6] = rd_addr[0] ? \mem[3] [6] : \mem[2] [6];
  assign _067_[7] = rd_addr[0] ? \mem[3] [7] : \mem[2] [7];
  assign _068_[0] = rd_addr[0] ? \mem[5] [0] : \mem[4] [0];
  assign _068_[1] = rd_addr[0] ? \mem[5] [1] : \mem[4] [1];
  assign _068_[2] = rd_addr[0] ? \mem[5] [2] : \mem[4] [2];
  assign _068_[3] = rd_addr[0] ? \mem[5] [3] : \mem[4] [3];
  assign _068_[4] = rd_addr[0] ? \mem[5] [4] : \mem[4] [4];
  assign _068_[5] = rd_addr[0] ? \mem[5] [5] : \mem[4] [5];
  assign _068_[6] = rd_addr[0] ? \mem[5] [6] : \mem[4] [6];
  assign _068_[7] = rd_addr[0] ? \mem[5] [7] : \mem[4] [7];
  assign _069_[0] = rd_addr[0] ? \mem[7] [0] : \mem[6] [0];
  assign _069_[1] = rd_addr[0] ? \mem[7] [1] : \mem[6] [1];
  assign _069_[2] = rd_addr[0] ? \mem[7] [2] : \mem[6] [2];
  assign _069_[3] = rd_addr[0] ? \mem[7] [3] : \mem[6] [3];
  assign _069_[4] = rd_addr[0] ? \mem[7] [4] : \mem[6] [4];
  assign _069_[5] = rd_addr[0] ? \mem[7] [5] : \mem[6] [5];
  assign _069_[6] = rd_addr[0] ? \mem[7] [6] : \mem[6] [6];
  assign _069_[7] = rd_addr[0] ? \mem[7] [7] : \mem[6] [7];
  assign _078_[0] = _070_ ? _100_[0] : \mem[0] [0];
  assign _078_[1] = _070_ ? _100_[1] : \mem[0] [1];
  assign _078_[2] = _070_ ? _100_[2] : \mem[0] [2];
  assign _078_[3] = _070_ ? _100_[3] : \mem[0] [3];
  assign _078_[4] = _070_ ? _100_[4] : \mem[0] [4];
  assign _078_[5] = _070_ ? _100_[5] : \mem[0] [5];
  assign _078_[6] = _070_ ? _100_[6] : \mem[0] [6];
  assign _078_[7] = _070_ ? _100_[7] : \mem[0] [7];
  assign _079_[0] = _071_ ? _100_[0] : \mem[1] [0];
  assign _079_[1] = _071_ ? _100_[1] : \mem[1] [1];
  assign _079_[2] = _071_ ? _100_[2] : \mem[1] [2];
  assign _079_[3] = _071_ ? _100_[3] : \mem[1] [3];
  assign _079_[4] = _071_ ? _100_[4] : \mem[1] [4];
  assign _079_[5] = _071_ ? _100_[5] : \mem[1] [5];
  assign _079_[6] = _071_ ? _100_[6] : \mem[1] [6];
  assign _079_[7] = _071_ ? _100_[7] : \mem[1] [7];
  assign _080_[0] = _072_ ? _100_[0] : \mem[2] [0];
  assign _080_[1] = _072_ ? _100_[1] : \mem[2] [1];
  assign _080_[2] = _072_ ? _100_[2] : \mem[2] [2];
  assign _080_[3] = _072_ ? _100_[3] : \mem[2] [3];
  assign _080_[4] = _072_ ? _100_[4] : \mem[2] [4];
  assign _080_[5] = _072_ ? _100_[5] : \mem[2] [5];
  assign _080_[6] = _072_ ? _100_[6] : \mem[2] [6];
  assign _080_[7] = _072_ ? _100_[7] : \mem[2] [7];
  assign _081_[0] = _073_ ? _100_[0] : \mem[3] [0];
  assign _081_[1] = _073_ ? _100_[1] : \mem[3] [1];
  assign _081_[2] = _073_ ? _100_[2] : \mem[3] [2];
  assign _081_[3] = _073_ ? _100_[3] : \mem[3] [3];
  assign _081_[4] = _073_ ? _100_[4] : \mem[3] [4];
  assign _081_[5] = _073_ ? _100_[5] : \mem[3] [5];
  assign _081_[6] = _073_ ? _100_[6] : \mem[3] [6];
  assign _081_[7] = _073_ ? _100_[7] : \mem[3] [7];
  assign _082_[0] = _074_ ? _100_[0] : \mem[4] [0];
  assign _082_[1] = _074_ ? _100_[1] : \mem[4] [1];
  assign _082_[2] = _074_ ? _100_[2] : \mem[4] [2];
  assign _082_[3] = _074_ ? _100_[3] : \mem[4] [3];
  assign _082_[4] = _074_ ? _100_[4] : \mem[4] [4];
  assign _082_[5] = _074_ ? _100_[5] : \mem[4] [5];
  assign _082_[6] = _074_ ? _100_[6] : \mem[4] [6];
  assign _082_[7] = _074_ ? _100_[7] : \mem[4] [7];
  assign _083_[0] = _075_ ? _100_[0] : \mem[5] [0];
  assign _083_[1] = _075_ ? _100_[1] : \mem[5] [1];
  assign _083_[2] = _075_ ? _100_[2] : \mem[5] [2];
  assign _083_[3] = _075_ ? _100_[3] : \mem[5] [3];
  assign _083_[4] = _075_ ? _100_[4] : \mem[5] [4];
  assign _083_[5] = _075_ ? _100_[5] : \mem[5] [5];
  assign _083_[6] = _075_ ? _100_[6] : \mem[5] [6];
  assign _083_[7] = _075_ ? _100_[7] : \mem[5] [7];
  assign _084_[0] = _076_ ? _100_[0] : \mem[6] [0];
  assign _084_[1] = _076_ ? _100_[1] : \mem[6] [1];
  assign _084_[2] = _076_ ? _100_[2] : \mem[6] [2];
  assign _084_[3] = _076_ ? _100_[3] : \mem[6] [3];
  assign _084_[4] = _076_ ? _100_[4] : \mem[6] [4];
  assign _084_[5] = _076_ ? _100_[5] : \mem[6] [5];
  assign _084_[6] = _076_ ? _100_[6] : \mem[6] [6];
  assign _084_[7] = _076_ ? _100_[7] : \mem[6] [7];
  assign _085_[0] = _077_ ? _100_[0] : \mem[7] [0];
  assign _085_[1] = _077_ ? _100_[1] : \mem[7] [1];
  assign _085_[2] = _077_ ? _100_[2] : \mem[7] [2];
  assign _085_[3] = _077_ ? _100_[3] : \mem[7] [3];
  assign _085_[4] = _077_ ? _100_[4] : \mem[7] [4];
  assign _085_[5] = _077_ ? _100_[5] : \mem[7] [5];
  assign _085_[6] = _077_ ? _100_[6] : \mem[7] [6];
  assign _085_[7] = _077_ ? _100_[7] : \mem[7] [7];
  assign _035_ = _054_ & _110_;
  assign _042_ = _063_[0] & _109_;
  assign _043_ = _063_[0] & _110_;
  assign _044_ = _063_[1] & _109_;
  assign _045_ = _062_[1] & _110_;
  assign _046_ = _063_[2] & _109_;
  assign _047_ = _062_[2] & _110_;
  assign _048_ = _063_[3] & _109_;
  assign _049_ = _062_[3] & _110_;
  assign _027_ = ~_102_[0];
  assign _028_ = ~_102_[1];
  assign _029_ = ~_102_[2];
  assign _089_ = _034_ ? _035_ : o_empty;
  assign _108_[0] = _034_ ? _036_ : o_fill[0];
  assign _108_[1] = _034_ ? _037_ : o_fill[1];
  assign _108_[2] = _034_ ? _038_ : o_fill[2];
  assign _108_[3] = _034_ ? _039_ : o_full;
  assign _000_[2] = _102_[2];
  assign _000_[1] = _102_[1];
  assign _000_[0] = _102_[0];
  assign _001_[7] = _100_[7];
  assign _001_[6] = _100_[6];
  assign _001_[5] = _100_[5];
  assign _001_[4] = _100_[4];
  assign _001_[3] = _100_[3];
  assign _001_[2] = _100_[2];
  assign _001_[1] = _100_[1];
  assign _001_[0] = _100_[0];
  assign _002_[7] = w_wr;
  assign _002_[6] = w_wr;
  assign _002_[5] = w_wr;
  assign _002_[4] = w_wr;
  assign _002_[3] = w_wr;
  assign _002_[2] = w_wr;
  assign _002_[1] = w_wr;
  assign _002_[0] = w_wr;
  assign _003_[7] = o_data[7];
  assign _003_[6] = o_data[6];
  assign _003_[5] = o_data[5];
  assign _003_[4] = o_data[4];
  assign _003_[3] = o_data[3];
  assign _003_[2] = o_data[2];
  assign _003_[1] = o_data[1];
  assign _003_[0] = o_data[0];
  assign _004_[3] = _111_[3];
  assign _004_[2] = _111_[2];
  assign _004_[1] = _111_[1];
  assign _004_[0] = _111_[0];
  assign _005_ = _092_;
  assign _006_[3] = _096_[3];
  assign _006_[2] = _096_[2];
  assign _006_[1] = _096_[1];
  assign _006_[0] = _096_[0];
  assign _007_[3] = _106_[3];
  assign _007_[2] = _106_[2];
  assign _007_[1] = _106_[1];
  assign _007_[0] = _106_[0];
  assign _008_[2] = _102_[2];
  assign _008_[1] = _102_[1];
  assign _008_[0] = _102_[0];
  assign _009_[7] = _100_[7];
  assign _009_[6] = _100_[6];
  assign _009_[5] = _100_[5];
  assign _009_[4] = _100_[4];
  assign _009_[3] = _100_[3];
  assign _009_[2] = _100_[2];
  assign _009_[1] = _100_[1];
  assign _009_[0] = _100_[0];
  assign _010_[7] = w_wr;
  assign _010_[6] = w_wr;
  assign _010_[5] = w_wr;
  assign _010_[4] = w_wr;
  assign _010_[3] = w_wr;
  assign _010_[2] = w_wr;
  assign _010_[1] = w_wr;
  assign _010_[0] = w_wr;
  assign _011_[3] = 1'h0;
  assign _011_[2] = 1'h0;
  assign _011_[1] = 1'h0;
  assign _011_[0] = 1'h0;
  assign _012_ = 1'h1;
  assign _013_[3] = 1'h0;
  assign _013_[2] = 1'h0;
  assign _013_[1] = 1'h0;
  assign _013_[0] = 1'h0;
  assign _014_[3] = 1'h0;
  assign _014_[2] = 1'h0;
  assign _014_[1] = 1'h0;
  assign _014_[0] = 1'h0;
  assign _032_[15] = 1'h1;
  assign _032_[14] = 1'h1;
  assign _032_[13] = 1'h1;
  assign _032_[12] = 1'h1;
  assign _032_[11] = 1'h1;
  assign _032_[10] = 1'h1;
  assign _032_[9] = 1'h1;
  assign _032_[8] = 1'h1;
  assign _032_[7] = 1'h1;
  assign _032_[6] = 1'h1;
  assign _032_[5] = 1'h1;
  assign _032_[4] = 1'h1;
  assign _032_[3] = 1'h1;
  assign _032_[2] = 1'h1;
  assign _033_[7] = 1'h1;
  assign _033_[6] = 1'h1;
  assign _033_[5] = 1'h1;
  assign _033_[4] = 1'h1;
  assign _033_[3] = 1'h1;
  assign _033_[2] = 1'h1;
  assign _033_[1] = 1'h1;
  assign _050_ = 1'h0;
  assign _051_ = o_full;
  assign _053_[31] = 1'h0;
  assign _053_[30] = 1'h0;
  assign _053_[29] = 1'h0;
  assign _053_[28] = 1'h0;
  assign _053_[27] = 1'h0;
  assign _053_[26] = 1'h0;
  assign _053_[25] = 1'h0;
  assign _053_[24] = 1'h0;
  assign _053_[23] = 1'h0;
  assign _053_[22] = 1'h0;
  assign _053_[21] = 1'h0;
  assign _053_[20] = 1'h0;
  assign _053_[19] = 1'h0;
  assign _053_[18] = 1'h0;
  assign _053_[17] = 1'h0;
  assign _053_[16] = 1'h0;
  assign _053_[15] = 1'h0;
  assign _053_[14] = 1'h0;
  assign _053_[13] = 1'h0;
  assign _053_[12] = 1'h0;
  assign _053_[11] = 1'h0;
  assign _053_[10] = 1'h0;
  assign _053_[9] = 1'h0;
  assign _053_[8] = 1'h0;
  assign _053_[7] = 1'h0;
  assign _053_[6] = 1'h0;
  assign _053_[5] = 1'h0;
  assign _053_[4] = _114_[3];
  assign _055_ = 1'h0;
  assign _056_ = o_empty;
  assign _057_[7] = o_data[7];
  assign _057_[6] = o_data[6];
  assign _057_[5] = o_data[5];
  assign _057_[4] = o_data[4];
  assign _057_[3] = o_data[3];
  assign _057_[2] = o_data[2];
  assign _057_[1] = o_data[1];
  assign _057_[0] = o_data[0];
  assign _058_ = w_wr;
  assign _059_ = _116_[3];
  assign _060_ = w_rd;
  assign _062_[31] = _062_[4];
  assign _062_[30] = _062_[4];
  assign _062_[29] = _062_[4];
  assign _062_[28] = _062_[4];
  assign _062_[27] = _062_[4];
  assign _062_[26] = _062_[4];
  assign _062_[25] = _062_[4];
  assign _062_[24] = _062_[4];
  assign _062_[23] = _062_[4];
  assign _062_[22] = _062_[4];
  assign _062_[21] = _062_[4];
  assign _062_[20] = _062_[4];
  assign _062_[19] = _062_[4];
  assign _062_[18] = _062_[4];
  assign _062_[17] = _062_[4];
  assign _062_[16] = _062_[4];
  assign _062_[15] = _062_[4];
  assign _062_[14] = _062_[4];
  assign _062_[13] = _062_[4];
  assign _062_[12] = _062_[4];
  assign _062_[11] = _062_[4];
  assign _062_[10] = _062_[4];
  assign _062_[9] = _062_[4];
  assign _062_[8] = _062_[4];
  assign _062_[7] = _062_[4];
  assign _062_[6] = _062_[4];
  assign _062_[5] = _062_[4];
  assign _062_[0] = _063_[0];
  assign _063_[31] = 1'h0;
  assign _063_[30] = 1'h0;
  assign _063_[29] = 1'h0;
  assign _063_[28] = 1'h0;
  assign _063_[27] = 1'h0;
  assign _063_[26] = 1'h0;
  assign _063_[25] = 1'h0;
  assign _063_[24] = 1'h0;
  assign _063_[23] = 1'h0;
  assign _063_[22] = 1'h0;
  assign _063_[21] = 1'h0;
  assign _063_[20] = 1'h0;
  assign _063_[19] = 1'h0;
  assign _063_[18] = 1'h0;
  assign _063_[17] = 1'h0;
  assign _063_[16] = 1'h0;
  assign _063_[15] = 1'h0;
  assign _063_[14] = 1'h0;
  assign _063_[13] = 1'h0;
  assign _063_[12] = 1'h0;
  assign _063_[11] = 1'h0;
  assign _063_[10] = 1'h0;
  assign _063_[9] = 1'h0;
  assign _063_[8] = 1'h0;
  assign _063_[7] = 1'h0;
  assign _063_[6] = 1'h0;
  assign _063_[5] = 1'h0;
  assign _063_[4] = _117_[3];
  assign _090_ = _109_;
  assign _091_ = _110_;
  assign _093_ = i_reset;
  assign _095_ = w_rd;
  assign _097_ = i_reset;
  assign _098_[7] = w_wr;
  assign _098_[6] = w_wr;
  assign _098_[5] = w_wr;
  assign _098_[4] = w_wr;
  assign _098_[3] = w_wr;
  assign _098_[2] = w_wr;
  assign _098_[1] = w_wr;
  assign _098_[0] = w_wr;
  assign _099_ = w_wr;
  assign _101_ = w_wr;
  assign _103_ = w_wr;
  assign _105_ = w_wr;
  assign _107_ = i_reset;
  assign _112_ = i_reset;
  assign _113_[0] = wr_addr[0];
  assign _114_[31] = 1'h0;
  assign _114_[30] = 1'h0;
  assign _114_[29] = 1'h0;
  assign _114_[28] = 1'h0;
  assign _114_[27] = 1'h0;
  assign _114_[26] = 1'h0;
  assign _114_[25] = 1'h0;
  assign _114_[24] = 1'h0;
  assign _114_[23] = 1'h0;
  assign _114_[22] = 1'h0;
  assign _114_[21] = 1'h0;
  assign _114_[20] = 1'h0;
  assign _114_[19] = 1'h0;
  assign _114_[18] = 1'h0;
  assign _114_[17] = 1'h0;
  assign _114_[16] = 1'h0;
  assign _114_[15] = 1'h0;
  assign _114_[14] = 1'h0;
  assign _114_[13] = 1'h0;
  assign _114_[12] = 1'h0;
  assign _114_[11] = 1'h0;
  assign _114_[10] = 1'h0;
  assign _114_[9] = 1'h0;
  assign _114_[8] = 1'h0;
  assign _114_[7] = 1'h0;
  assign _114_[6] = 1'h0;
  assign _114_[5] = 1'h0;
  assign _114_[4] = 1'h0;
  assign _114_[0] = rd_addr[0];
  assign _115_[31] = _115_[3];
  assign _115_[30] = _115_[3];
  assign _115_[29] = _115_[3];
  assign _115_[28] = _115_[3];
  assign _115_[27] = _115_[3];
  assign _115_[26] = _115_[3];
  assign _115_[25] = _115_[3];
  assign _115_[24] = _115_[3];
  assign _115_[23] = _115_[3];
  assign _115_[22] = _115_[3];
  assign _115_[21] = _115_[3];
  assign _115_[20] = _115_[3];
  assign _115_[19] = _115_[3];
  assign _115_[18] = _115_[3];
  assign _115_[17] = _115_[3];
  assign _115_[16] = _115_[3];
  assign _115_[15] = _115_[3];
  assign _115_[14] = _115_[3];
  assign _115_[13] = _115_[3];
  assign _115_[12] = _115_[3];
  assign _115_[11] = _115_[3];
  assign _115_[10] = _115_[3];
  assign _115_[9] = _115_[3];
  assign _115_[8] = _115_[3];
  assign _115_[7] = _115_[3];
  assign _115_[6] = _115_[3];
  assign _115_[5] = _115_[3];
  assign _115_[4] = _115_[3];
  assign _115_[0] = o_fill[0];
  assign _116_[31] = 1'h1;
  assign _116_[30] = 1'h1;
  assign _116_[29] = 1'h1;
  assign _116_[28] = 1'h1;
  assign _116_[27] = 1'h1;
  assign _116_[26] = 1'h1;
  assign _116_[25] = 1'h1;
  assign _116_[24] = 1'h1;
  assign _116_[23] = 1'h1;
  assign _116_[22] = 1'h1;
  assign _116_[21] = 1'h1;
  assign _116_[20] = 1'h1;
  assign _116_[19] = 1'h1;
  assign _116_[18] = 1'h1;
  assign _116_[17] = 1'h1;
  assign _116_[16] = 1'h1;
  assign _116_[15] = 1'h1;
  assign _116_[14] = 1'h1;
  assign _116_[13] = 1'h1;
  assign _116_[12] = 1'h1;
  assign _116_[11] = 1'h1;
  assign _116_[10] = 1'h1;
  assign _116_[9] = 1'h1;
  assign _116_[8] = 1'h1;
  assign _116_[7] = 1'h1;
  assign _116_[6] = 1'h1;
  assign _116_[5] = 1'h1;
  assign _116_[4] = 1'h1;
  assign _116_[0] = o_fill[0];
  assign _117_[31] = 1'h0;
  assign _117_[30] = 1'h0;
  assign _117_[29] = 1'h0;
  assign _117_[28] = 1'h0;
  assign _117_[27] = 1'h0;
  assign _117_[26] = 1'h0;
  assign _117_[25] = 1'h0;
  assign _117_[24] = 1'h0;
  assign _117_[23] = 1'h0;
  assign _117_[22] = 1'h0;
  assign _117_[21] = 1'h0;
  assign _117_[20] = 1'h0;
  assign _117_[19] = 1'h0;
  assign _117_[18] = 1'h0;
  assign _117_[17] = 1'h0;
  assign _117_[16] = 1'h0;
  assign _117_[15] = 1'h0;
  assign _117_[14] = 1'h0;
  assign _117_[13] = 1'h0;
  assign _117_[12] = 1'h0;
  assign _117_[11] = 1'h0;
  assign _117_[10] = 1'h0;
  assign _117_[9] = 1'h0;
  assign _117_[8] = 1'h0;
  assign _117_[7] = 1'h0;
  assign _117_[6] = 1'h0;
  assign _117_[5] = 1'h0;
  assign _117_[4] = 1'h0;
  assign _117_[0] = o_fill[0];
  assign r_empty = o_empty;
  assign r_full = o_full;
  assign ww_taps[1] = i_wr;
  assign ww_taps[0] = i_rd;
  assign o_fill[3] = o_full;
endmodule

// Compile this file and monitor.sv. Use ww_instrumented as top.
module ww_instrumented (
    input wire i_clk,
    input wire i_reset,
    input wire i_wr,
    input wire [7:0] i_data,
    output wire o_full,
    output wire [3:0] o_fill,
    input wire i_rd,
    output wire [7:0] o_data,
    output wire o_empty,
    output wire ww_valid,
    output wire ww_alarm,
    output wire ww_sticky
);
    wire [1:0] ww_taps;
    ww_exposed dut (
        .i_clk(i_clk),
        .i_reset(i_reset),
        .i_wr(i_wr),
        .i_data(i_data),
        .o_full(o_full),
        .o_fill(o_fill),
        .i_rd(i_rd),
        .o_data(o_data),
        .o_empty(o_empty),
        .ww_taps(ww_taps)
    );
    ww_monitor observer (.clk(i_clk), .clear(i_reset), .probe(ww_taps),
                         .valid(ww_valid), .alarm(ww_alarm), .sticky(ww_sticky));
endmodule
