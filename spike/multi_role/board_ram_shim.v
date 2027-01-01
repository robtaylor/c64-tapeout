/* The board's RAM chips, as Jacquard sees them. See board_ram_shim.cells.toml. */
module board_ram8kx8 (CLK, CEN, GWEN, WEN, A, D, Q);
  input         CLK;
  input         CEN;
  input         GWEN;
  input  [7:0]  WEN;
  input  [12:0] A;
  input  [7:0]  D;
  output [7:0]  Q;
endmodule
