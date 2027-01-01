// The CIA of rtl/mos6526.v (in its "old" 6526 mode), clocked only by PHI2.
//
// `clk` is PHI2 inverted, so everything happens as PHI2 falls. mos6526 takes two
// steps there, on separate edges of a faster clock: the bus access, then the timers
// and pins. Here `bus` works out the state after the access (the n_ signals), and the
// clocked block takes the second step from that. Reads are combinational.
//
// FLAG# and TOD are sampled once per cycle, so a pulse shorter than that can be missed.
// check_cia.py compares the two cores cycle by cycle.
module mos6526_phi2 (
  input  wire       clk,
  input  wire       res_n,
  input  wire       cs_n,
  input  wire       rw,
  input  wire [3:0] rs,
  input  wire [7:0] db_in,
  output reg  [7:0] db_out,
  input  wire [7:0] pa_in,
  output reg  [7:0] pa_out,
  output wire [7:0] pa_oe,
  input  wire [7:0] pb_in,
  output reg  [7:0] pb_out,
  output wire [7:0] pb_oe,
  input  wire       flag_n,
  output reg        pc_n,
  input  wire       tod,
  input  wire       sp_in,
  output wire       sp_out,
  input  wire       cnt_in,
  output reg        cnt_out,
  output reg        irq_n
);

wire rd = !cs_n & rw;
wire wr = !cs_n & !rw;

reg [7:0]  pra, prb, ddra, ddrb, sdr, cra, crb, imr_reg;
reg [7:0]  ta_lo, ta_hi, tb_lo, tb_hi;
reg [15:0] timer_a, timer_b;
reg [4:0]  imr, icr;
reg        timer_b_int, int_reset, pcr, old_flag;
reg        countA0, countA1, countA2, countA3, loadA1, oneShotA0, timerAff;
reg        countB0, countB1, countB2, countB3, loadB1, oneShotB0, timerBff;
reg [23:0] tod_time, tod_alarm, tod_latch;     // pm, hours, minutes, seconds, tenths
reg        tod_prev, tod_run, tod_latched, tod_alarm_reg;
reg [2:0]  tod_count;
reg        sp_pending, sp_transmit, icr3, sp_out_reg;
reg [7:0]  sp_shiftreg;
reg        cnt_in_prev, cnt_in_r, cnt_out_r, cra6_prev;
reg [2:0]  cnt_pulsecnt;

assign pa_oe  = ddra;
assign pb_oe  = ddrb;
assign sp_out = sp_out_reg | ~cra[6];

always @* begin
  case (rs)
    4'h0: db_out = pa_in;
    4'h1: db_out = pb_in;
    4'h2: db_out = ddra;
    4'h3: db_out = ddrb;
    4'h4: db_out = timer_a[7:0];
    4'h5: db_out = timer_a[15:8];
    4'h6: db_out = timer_b[7:0];
    4'h7: db_out = timer_b[15:8];
    4'h8: db_out = {4'h0, tod_latch[3:0]};
    4'h9: db_out = {1'b0, tod_latch[10:4]};
    4'ha: db_out = {1'b0, tod_latch[17:11]};
    4'hb: db_out = {tod_latch[23], 2'h0, tod_latch[22:18]};
    4'hc: db_out = sdr;
    4'hd: db_out = {~irq_n, 2'b00, icr};
    4'he: db_out = {cra[7:5], 1'b0, cra[3:0]};
    4'hf: db_out = {crb[7:5], 1'b0, crb[3:0]};
  endcase
end

// A tenth of a second later. Each digit's carry looks at the time before the step.
function [23:0] tenth_later(input [23:0] t);
  reg [5:0] hr;
  reg [6:0] min, sec;
  reg [3:0] tenths;
  begin
    {hr, min, sec, tenths} = t;
    tenths = (t[3:0] == 4'h9) ? 4'h0 : t[3:0] + 4'h1;
    if (t[3:0] == 4'h9) begin
      sec[3:0] = sec[3:0] + 4'h1;
      if (t[7:4] == 4'h9) begin
        sec[3:0] = 4'h0;
        sec[6:4] = t[10:8] + 3'h1;
      end
      if (t[10:4] == 7'h59) begin
        sec[6:4] = 3'h0;
        min[3:0] = t[14:11] + 4'h1;
        if (t[14:11] == 4'h9) begin
          min[3:0] = 4'h0;
          min[6:4] = t[17:15] + 3'h1;
        end
        if (t[17:11] == 7'h59) begin
          min[6:4] = 3'h0;
          hr[3:0] = t[21:18] + 4'h1;
          if (t[21:18] == 4'h9) begin
            hr[4]   = 1'b1;
            hr[3:0] = t[22] ? t[21:18] + 4'h1 : 4'h0;
          end
          if (t[22:18] == 5'h11) hr[5] = ~t[23];
          else if (t[22:18] == 5'h12) hr[4:0] = 5'h01;
        end
      end
    end
    tenth_later = {hr, min, sec, tenths};
  end
endfunction

// ---- First step: TOD input, then the bus access ------------------------------
reg [7:0]  n_pra, n_prb, n_ddra, n_ddrb, n_sdr, n_cra, n_crb, n_imr_reg;
reg [7:0]  n_ta_lo, n_ta_hi, n_tb_lo, n_tb_hi;
reg [15:0] n_timer_a, n_timer_b;
reg        n_countA3, n_countB3, n_timerAff, n_timerBff;
reg        n_int_reset, n_pcr, n_sp_pending, n_tod_run, n_tod_latched;
reg [23:0] n_tod_time, n_tod_alarm;
reg [2:0]  n_tod_count;
reg        tick;

wire a_wraps = !(countA3 ? timer_a - 16'd1 : timer_a) & countA2;
wire b_wraps = !(countB3 ? timer_b - 16'd1 : timer_b) & countB2;

always @* begin : bus
  n_pra = pra;  n_prb = prb;  n_ddra = ddra;  n_ddrb = ddrb;
  n_sdr = sdr;  n_cra = cra;  n_crb = crb;    n_imr_reg = imr_reg;
  n_ta_lo = ta_lo;  n_ta_hi = ta_hi;  n_tb_lo = tb_lo;  n_tb_hi = tb_hi;
  n_timer_a = timer_a;  n_countA3 = countA3;  n_timerAff = timerAff;
  n_timer_b = timer_b;  n_countB3 = countB3;  n_timerBff = timerBff;
  n_tod_run = tod_run;  n_tod_alarm = tod_alarm;  n_tod_latched = tod_latched;
  n_sp_pending = sp_pending;
  n_int_reset  = int_reset | (rd && rs == 4'hd);
  n_pcr        = pcr & !(!cs_n && rs == 4'h1);

  // Switching to 50 Hz can complete a tenth without a new TOD edge.
  tick        = tod_run && ((cra[7] && tod_count == 3'd5) || tod_count == 3'd6);
  n_tod_count = (tick || !tod_run) ? 3'd0 : tod_count;
  if (tod_run && tod && !tod_prev) n_tod_count = n_tod_count + 3'd1;
  if ((cra[7] && n_tod_count == 3'd5) || n_tod_count == 3'd6) begin
    tick        = 1'b1;
    n_tod_count = 3'd0;
  end
  n_tod_time = tick ? tenth_later(tod_time) : tod_time;

  if (rd && rs == 4'h8) n_tod_latched = 1'b0;
  if (rd && rs == 4'hb) n_tod_latched = 1'b1;

  if (wr)
    case (rs)
      4'h0: n_pra  = db_in;
      4'h1: n_prb  = db_in;
      4'h2: n_ddra = db_in;
      4'h3: n_ddrb = db_in;
      4'h4: begin
        n_ta_lo = db_in;
        if (a_wraps) n_timer_a = {ta_hi, db_in};
      end
      4'h5: begin
        n_ta_hi = db_in;
        if (!cra[0]) begin
          n_timer_a = {db_in, ta_lo};
          n_countA3 = 1'b0;
        end
      end
      4'h6: begin
        n_tb_lo = db_in;
        if (b_wraps) n_timer_b = {tb_hi, db_in};
      end
      4'h7: begin
        n_tb_hi = db_in;
        if (!crb[0]) begin
          n_timer_b = {db_in, tb_lo};
          n_countB3 = 1'b0;
        end
      end
      4'h8: if (crb[7]) n_tod_alarm[3:0] = db_in[3:0];
            else begin
              n_tod_run       = 1'b1;
              n_tod_time[3:0] = db_in[3:0];
            end
      4'h9: if (crb[7]) n_tod_alarm[10:4] = db_in[6:0];
            else        n_tod_time[10:4]  = db_in[6:0];
      4'ha: if (crb[7]) n_tod_alarm[17:11] = db_in[6:0];
            else        n_tod_time[17:11]  = db_in[6:0];
      4'hb: if (crb[7]) n_tod_alarm[23:18] = {db_in[7], db_in[4:0]};
            else begin
              n_tod_run         = 1'b0;
              n_tod_time[23:18] = {db_in[7] ^ (db_in[4:0] == 5'h12), db_in[4:0]};
            end
      4'hc: begin
        n_sdr        = db_in;
        n_sp_pending = 1'b1;
      end
      4'hd: n_imr_reg = db_in;
      4'he: begin
        n_cra      = db_in;
        n_timerAff = timerAff | (db_in[0] & ~cra[0]);
      end
      4'hf: begin
        n_crb      = db_in;
        n_timerBff = timerBff | (db_in[0] & ~crb[0]);
      end
    endcase
end

// ---- Second step: timers, serial port, interrupts and pins -------------------
wire [15:0] next_a = n_countA3 ? n_timer_a - 16'd1 : n_timer_a;
wire [15:0] next_b = n_countB3 ? n_timer_b - 16'd1 : n_timer_b;
wire        a_over = !next_a & countA2;
wire        b_over = !next_b & countB2;
wire        cnt_rise = cnt_in_r & ~cnt_in_prev;
wire [7:0]  sp_in_next = {sp_shiftreg[6:0], sp_in};
wire [4:0]  icr_adj = {icr[4:2], timer_b_int, icr[0]};

always @(posedge clk or negedge res_n)
  if (!res_n) begin
    pra <= 8'h00;  prb <= 8'h00;  ddra <= 8'h00;  ddrb <= 8'h00;
    pa_out <= 8'hff;  pb_out <= 8'hff;  pc_n <= 1'b1;  pcr <= 1'b1;
    sdr <= 8'h00;  cra <= 8'h00;  crb <= 8'h00;
    ta_lo <= 8'hff;  ta_hi <= 8'hff;  timer_a <= 16'hffff;
    tb_lo <= 8'hff;  tb_hi <= 8'hff;  timer_b <= 16'hffff;
    {countA0, countA1, countA2, countA3, loadA1, oneShotA0, timerAff} <= 7'd0;
    {countB0, countB1, countB2, countB3, loadB1, oneShotB0, timerBff} <= 7'd0;
    imr <= 5'h00;  imr_reg <= 8'h00;  icr <= 5'h00;  irq_n <= 1'b1;
    timer_b_int <= 1'b0;  int_reset <= 1'b0;  old_flag <= 1'b1;
    tod_time <= {6'h01, 18'h00000};  tod_alarm <= 24'h000000;  tod_latch <= 24'h000000;
    tod_prev <= 1'b0;  tod_run <= 1'b0;  tod_latched <= 1'b0;  tod_alarm_reg <= 1'b0;
    tod_count <= 3'd0;
    sp_pending <= 1'b0;  sp_transmit <= 1'b0;  icr3 <= 1'b0;  sp_out_reg <= 1'b0;
    sp_shiftreg <= 8'h00;
    cnt_in_prev <= 1'b1;  cnt_in_r <= 1'b1;  cnt_out_r <= 1'b1;  cnt_out <= 1'b1;
    cra6_prev <= 1'b0;  cnt_pulsecnt <= 3'd0;
  end else begin
    pra <= n_pra;  prb <= n_prb;  ddra <= n_ddra;  ddrb <= n_ddrb;
    ta_lo <= n_ta_lo;  ta_hi <= n_ta_hi;  tb_lo <= n_tb_lo;  tb_hi <= n_tb_hi;
    sdr <= n_sdr;  sp_pending <= n_sp_pending;  imr_reg <= n_imr_reg;
    tod_time <= n_tod_time;  tod_alarm <= n_tod_alarm;  tod_run <= n_tod_run;
    tod_latched <= n_tod_latched;  tod_count <= n_tod_count;  tod_prev <= tod;

    // Ports
    pa_out <= n_pra | ~n_ddra;
    pb_out <= n_prb | ~n_ddrb;
    if (n_cra[1]) pb_out[6] <= n_cra[2] ? n_timerAff ^ a_over : a_over;
    if (n_crb[1]) pb_out[7] <= n_crb[2] ? n_timerBff ^ b_over : b_over;
    pc_n <= n_pcr;
    pcr  <= 1'b1;

    // Timer A
    cra       <= {n_cra[7:5], 1'b0, n_cra[3:0]};
    countA0   <= cnt_rise;
    countA1   <= countA0;
    countA2   <= (n_cra[5] ? countA1 : 1'b1) & n_cra[0];
    countA3   <= countA2;
    loadA1    <= n_cra[4];
    oneShotA0 <= n_cra[3];
    timer_a   <= next_a;
    timerAff  <= n_timerAff ^ a_over;
    if (a_over && (n_cra[3] | oneShotA0)) begin
      cra[0]  <= 1'b0;
      countA2 <= 1'b0;
    end
    if (a_over | loadA1) begin
      timer_a <= {n_ta_hi, n_ta_lo};
      countA3 <= 1'b0;
    end

    // Timer B
    crb       <= {n_crb[7:5], 1'b0, n_crb[3:0]};
    countB0   <= cnt_rise;
    countB1   <= countB0;
    countB2   <= (n_crb[6] ? a_over & (~n_crb[5] | cnt_in_r) : (~n_crb[5] | countB1)) & n_crb[0];
    countB3   <= countB2;
    loadB1    <= n_crb[4];
    oneShotB0 <= n_crb[3];
    timer_b   <= next_b;
    timerBff  <= n_timerBff ^ b_over;
    if (b_over && (n_crb[3] | oneShotB0)) begin
      crb[0]  <= 1'b0;
      countB2 <= 1'b0;
    end
    if (b_over | loadB1) begin
      timer_b <= {n_tb_hi, n_tb_lo};
      countB3 <= 1'b0;
    end

    // Time of day
    if (!n_tod_latched) tod_latch <= n_tod_time;
    tod_alarm_reg <= n_tod_time == n_tod_alarm;

    // Serial port
    icr3 <= 1'b0;
    if (!n_cra[6]) begin
      if (cnt_rise) begin
        sp_shiftreg <= sp_in_next;
        if (cnt_pulsecnt == 3'd0) begin
          sdr  <= sp_in_next;
          icr3 <= 1'b1;
        end
      end
      sp_transmit <= 1'b0;
    end else if (n_sp_pending && !sp_transmit) begin
      sp_pending  <= 1'b0;
      sp_transmit <= 1'b1;
      sp_shiftreg <= n_sdr;
    end else if (!cnt_out_r && cnt_out) begin
      if (cnt_pulsecnt == 3'd7) begin
        icr3        <= 1'b1;
        sp_transmit <= 1'b0;
      end
      {sp_out_reg, sp_shiftreg} <= {sp_shiftreg, 1'b0};
    end

    // CNT
    cra6_prev   <= n_cra[6];
    cnt_in_r    <= cnt_in;
    cnt_in_prev <= cnt_in_r;
    cnt_out     <= cnt_out_r;
    if (n_cra[6] ? (!cnt_out_r && cnt_out) : (!cnt_in_r && cnt_in_prev))
      cnt_pulsecnt <= cnt_pulsecnt + 3'd1;
    else if (n_cra[6] != cra6_prev) cnt_pulsecnt <= 3'd0;
    if (!n_cra[6]) cnt_out_r <= 1'b1;
    else if (a_over) cnt_out_r <= ~(sp_transmit & cnt_out_r);

    // Interrupts. Reading ICR as timer B runs out loses ICR's bit but not the
    // interrupt, as on the 6526.
    old_flag <= flag_n;
    if (n_int_reset) begin
      icr         <= 5'h00;
      timer_b_int <= 1'b0;
    end
    if (a_over) icr[0] <= 1'b1;
    if (b_over) begin
      icr[1]      <= !n_int_reset;
      timer_b_int <= 1'b1;
    end
    if (!n_int_reset && n_tod_time == n_tod_alarm && !tod_alarm_reg) icr[2] <= 1'b1;
    if (icr3) icr[3] <= 1'b1;
    if (old_flag & ~flag_n) icr[4] <= 1'b1;
    int_reset <= 1'b0;
    imr       <= n_imr_reg[7] ? imr | n_imr_reg[4:0] : imr & ~n_imr_reg[4:0];
    irq_n     <= n_int_reset | (irq_n & ~|(imr & icr_adj));
  end

endmodule
