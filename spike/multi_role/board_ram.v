// Behavioural model for Verilator. For Jacquard, see board_ram_shim.v.
module board_ram8kx8 (CLK, CEN, GWEN, WEN, A, D, Q);
  input         CLK;
  input         CEN;
  input         GWEN;
  input  [7:0]  WEN;
  input  [12:0] A;
  input  [7:0]  D;
  output reg [7:0] Q;
  reg [7:0] mem [0:8191];
  always @(posedge CLK) if (!CEN) begin
    if (!GWEN) mem[A] <= (D & ~WEN) | (mem[A] & WEN);
    else Q <= mem[A];
  end
endmodule
