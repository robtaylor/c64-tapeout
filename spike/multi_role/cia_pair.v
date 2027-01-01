// The reference CIA and the one under test, side by side for cia_bench.cpp.
`ifndef DUT
`define DUT mos6526_phi2
`endif
module cia_pair (
  input clk, input phi2_p, input phi2_n, input clk_phi2, input res_n,
  input cs_n, input rw, input [3:0] rs, input [7:0] db_in, input [7:0] pa_in, input [7:0] pb_in,
  input flag_n, input tod, input sp_in, input cnt_in,
  output [7:0] ref_db, output [7:0] dut_db, output [36:0] ref_pins, output [36:0] dut_pins
);
  mos6526 ref_cia (.mode(1'b0), .clk(clk), .phi2_p(phi2_p), .phi2_n(phi2_n), .res_n(res_n),
    .cs_n(cs_n), .rw(rw), .rs(rs), .db_in(db_in), .db_out(ref_db), .pa_in(pa_in), .pb_in(pb_in),
    .flag_n(flag_n), .tod(tod), .sp_in(sp_in), .cnt_in(cnt_in),
    .pa_out(ref_pins[7:0]), .pa_oe(ref_pins[15:8]), .pb_out(ref_pins[23:16]), .pb_oe(ref_pins[31:24]),
    .pc_n(ref_pins[32]), .sp_out(ref_pins[33]), .cnt_out(ref_pins[34]), .irq_n(ref_pins[35]));
  `DUT dut_cia (.clk(clk_phi2), .res_n(res_n),
`ifdef ONE_EDGE
    .mode(1'b0), .phi2_p(1'b1), .phi2_n(1'b1),
`endif
    .cs_n(cs_n), .rw(rw), .rs(rs), .db_in(db_in), .db_out(dut_db), .pa_in(pa_in), .pb_in(pb_in),
    .flag_n(flag_n), .tod(tod), .sp_in(sp_in), .cnt_in(cnt_in),
    .pa_out(dut_pins[7:0]), .pa_oe(dut_pins[15:8]), .pb_out(dut_pins[23:16]), .pb_oe(dut_pins[31:24]),
    .pc_n(dut_pins[32]), .sp_out(dut_pins[33]), .cnt_out(dut_pins[34]), .irq_n(dut_pins[35]));
  assign ref_pins[36] = 1'b0;
  assign dut_pins[36] = 1'b0;
endmodule
