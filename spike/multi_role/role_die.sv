// One die that acts as any of the C64's digital chips, chosen by `role`.
//
// Each role runs on the clock its socket in a C64 has, and on nothing faster. The
// VIC's `clk` is the dot clock, eight to a cycle, from which it makes PHI2: low for
// four dots, then high for four. For the others, `clk` is PHI2 inverted, so that
// they act when PHI2 falls, which is when the 6510 bus transfers data.
//
// Pins, by role. D is the data bus, A the address bus. The VIC's 8-13 carry A0-5 then
// A8-13, 14-19 are A6-11, 20 is RAS# and 21 CAS#. The PLA also has CAS# on 11 and the
// colour RAM's write strobe on 38.
//
//   pin     CPU          VIC              CIA          PLA
//   0-7     D0-7         D0-7             D0-7
//   8-23    A0-15        A0-13            RS0-3, PA    12-14 VA12-14, 20-23 A12-15
//   24      R/W out      R/W in           R/W in       R/W in
//   25      PHI2 in      PHI2 out         PHI2 in
//   26      IRQ# in      IRQ# out         IRQ# out
//   27      AEC in       AEC out                       AEC in
//   28      RDY in       BA out
//   29      NMI# in      CS# in           CS# in
//   30-37   P0-5         D8-11, colour    PB           LORAM HIRAM CHAREN, then
//                                                      CASRAM# BASIC# KERNAL# CHAROM# IO#
//   38, 39               HSYNC, VSYNC     TOD, FLAG#
`default_nettype none

module role_die (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [1:0]  role,
    input  wire [39:0] p_in,
    output reg  [39:0] p_out,
    output reg  [39:0] p_oe
);
    localparam [1:0] CPU = 2'd0, VIC = 2'd1, CIA = 2'd2, PLA = 2'd3;

    wire [7:0]  d    = p_in[7:0];
    wire        rw   = p_in[24];
    wire        aec  = p_in[27];
    wire        cs   = ~p_in[29];

    // ---- PHI2 and reset -----------------------------------------------------
    reg  [2:0] dot;
    wire       phi_out = dot[2];
    wire       phi = (role == VIC) ? phi_out : p_in[25];
    reg        reset;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            dot   <= 3'd0;
            reset <= 1'b1;
        end else begin
            dot <= dot + 3'd1;
            if (dot == 3'd7) reset <= 1'b0;
        end

    // ---- CPU and VIC --------------------------------------------------------
    wire [7:0]  cpu_dq, cpu_port, vic_dq;
    wire [15:0] cpu_a;
    wire [13:0] vic_a;
    wire [3:0]  vic_index;
    wire        cpu_we, vic_owns, vic_ba, vic_irq_n, vic_hsync, vic_vsync;

    // The VIC's RAM timing. Each half cycle is four dots of 127 ns:
    //     0 ns   RAS# and CAS# rise, then AEC changes
    //    63 ns   the address changes, low half on A0-5, and then its pins turn on
    //   127 ns   RAS# falls
    //   190 ns   A0-5 change to the high half
    //   254 ns   CAS# falls
    // AEC comes after CAS#, or the PLA could take the end of a ROM access for the start of
    // a RAM one. The address pins wait so that the CPU, which AEC turns off, is off first.
    reg        ras_n, cas_n, high_half, vic_drive, vic_read_held;
    reg [13:0] vic_a_q;
    reg [5:0]  rs_q;
    wire       aec_late, vic_drive_late;
    wire       vic_read = cs & rw & phi;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) {ras_n, cas_n} <= 2'b11;
        else begin
            ras_n <= dot[1:0] == 2'd3;
            cas_n <= dot[1:0] == 2'd3 || dot[1:0] == 2'd0;
        end
    always @(negedge clk or negedge rst_n)
        if (!rst_n) {high_half, vic_drive, vic_read_held} <= 3'b000;
        else begin
            high_half     <= dot[1:0] != 2'd0;
            vic_read_held <= vic_read;      // keeps data up for 63 ns after PHI2 falls
            if (dot[1:0] == 2'd0) vic_drive <= vic_owns;
        end
    always @(negedge clk) if (dot[1:0] == 2'd0) vic_a_q <= vic_a;
    delay_cells #(12) aec_delay (.i(~vic_owns), .o(aec_late));
    delay_cells #(8) drive_delay (.i(vic_drive), .o(vic_drive_late));

    // The CPU's register address is only on A0-5 until CAS# falls.
    always @(posedge clk) if (dot[1:0] == 2'd0) rs_q <= p_in[13:8];
    wire [5:0] vic_rs = (dot[1:0] == 2'd0) ? p_in[13:8] : rs_q;

    // While the CPU has the bus, the VIC's fetches read $FF or the CPU's write.
    reg  [7:0] vic_bus;
    always @(posedge clk) if (phi) vic_bus <= (cs && !rw) ? d : 8'hFF;

    role_cores cores (
        .clk(clk), .reset(reset),
        .cpu_ena(role == CPU), .cpu_rdy(p_in[28]),
        .cpu_irq_n(p_in[26]), .cpu_nmi_n(p_in[29]), .cpu_di(d),
        .cpu_dq(cpu_dq), .cpu_addr(cpu_a), .cpu_we(cpu_we), .cpu_port(cpu_port),
        .vic_phi(phi), .vic_ena(dot[1:0] == 2'd3 && role == VIC),
        .vic_pixel(role == VIC),
        .vic_cs(cs), .vic_we(~rw), .vic_rs(vic_rs), .vic_reg_di(d), .vic_reg_dq(vic_dq),
        .vic_di(vic_owns ? d : vic_bus), .vic_colour(p_in[33:30]), .vic_addr(vic_a),
        .vic_owns(vic_owns), .vic_ba(vic_ba), .vic_irq_n(vic_irq_n),
        .vic_hsync(vic_hsync), .vic_vsync(vic_vsync), .vic_index(vic_index)
    );

    // ---- CIA ----------------------------------------------------------------
    wire [7:0] cia_dq, pa, pa_oe, pb, pb_oe;
    wire       cia_irq_n;
    mos6526_phi2 cia (
        .clk(clk), .res_n(~reset),
        .cs_n(~cs || role != CIA), .rw(rw), .rs(p_in[11:8]), .db_in(d), .db_out(cia_dq),
        .pa_in(p_in[19:12]), .pa_out(pa), .pa_oe(pa_oe),
        .pb_in(p_in[37:30]), .pb_out(pb), .pb_oe(pb_oe),
        .flag_n(p_in[39]), .pc_n(), .tod(p_in[38]),
        .sp_in(1'b1), .sp_out(), .cnt_in(1'b1), .cnt_out(), .irq_n(cia_irq_n)
    );

    // ---- PLA, without cartridge lines ---------------------------------------
    wire [3:0] hi = p_in[23:20];
    wire loram = p_in[30], hiram = p_in[31], charen = p_in[32];
    wire basic  = aec & rw & (hi[3:1] == 3'b101) & loram & hiram;
    wire kernal = aec & rw & (hi[3:1] == 3'b111) & hiram;
    wire d_page = aec & (hi == 4'hD) & (loram | hiram);
    wire io     = d_page & charen;
    wire charom = (d_page & ~charen & rw) | (~aec & p_in[14:12] == 3'b001);
    wire cas    = ~p_in[11];
    wire casram = cas & ~(basic | kernal | io | charom);
    wire colour_write = cas & io & ~rw;

    // The CPU's outputs change on the edge that ends a write, so they are delayed to hold
    // them past it. Write data also starts late, after the RAM has let go of the bus.
    wire [25:0] cpu_now = {phi & cpu_we, ~cpu_we, cpu_a, cpu_dq};
    wire [25:0] cpu_late;
    generate
        for (genvar n = 0; n < 26; n++) begin : cpu_hold
            delay_cells #(28) hold (.i(cpu_now[n]), .o(cpu_late[n]));
        end
    endgenerate

    // ---- Pins ---------------------------------------------------------------
    always @* begin
        p_out = 40'd0;
        p_oe  = 40'd0;
        case (role)
        CPU: begin
            p_out[7:0]   = cpu_late[7:0];  p_oe[7:0]   = {8{aec & cpu_late[25]}};
            p_out[23:8]  = cpu_late[23:8]; p_oe[23:8]  = {16{aec}};
            p_out[24]    = cpu_late[24];   p_oe[24]    = aec;
            p_out[35:30] = cpu_port[5:0]; p_oe[35:30] = 6'h3F;
        end
        VIC: begin
            p_out[7:0]   = vic_dq;      p_oe[7:0]   = {8{vic_read | (vic_read_held & ~phi)}};
            p_out[13:8]  = high_half ? vic_a_q[13:8] : vic_a_q[5:0];
            p_out[19:14] = vic_a_q[11:6]; p_oe[19:8] = {12{vic_drive & vic_drive_late & vic_owns}};
            p_out[21:20] = {cas_n, ras_n}; p_oe[21:20] = 2'b11;
            p_out[25]    = phi_out;     p_oe[25]    = 1'b1;
            p_oe[26]     = ~vic_irq_n;                      // open drain
            p_out[28:27] = {vic_ba, aec_late}; p_oe[28:27] = 2'b11;
            p_out[39:34] = {vic_vsync, vic_hsync, vic_index}; p_oe[39:34] = 6'h3F;
        end
        CIA: begin
            p_out[7:0]   = cia_dq;      p_oe[7:0]   = {8{cs & rw & phi}};
            p_out[19:12] = pa;          p_oe[19:12] = pa_oe;
            p_oe[26]     = ~cia_irq_n;                      // open drain
            p_out[37:30] = pb;          p_oe[37:30] = pb_oe;
        end
        PLA: begin
            p_out[37:33] = ~{io, charom, kernal, basic, casram};
            p_oe[37:33]  = 5'h1F;
            p_out[38]    = ~colour_write; p_oe[38] = 1'b1;
        end
        endcase
    end
endmodule

// A chain of delay cells: about 1.2 ns each on a fast chip, 2 typical and 3.8 slow.
// Simulation sees no delay here: role_board.sv adds it.
module delay_cells #(parameter N = 1) (input wire i, output wire o);
`ifdef SYNTHESIS
    wire [N:0] tap;
    assign tap[0] = i;
    generate
        for (genvar n = 0; n < N; n++) begin : stage
            (* keep *) gf180mcu_fd_sc_mcu9t5v0__dlyd_1 cell_i (.I(tap[n]), .Z(tap[n+1]));
        end
    endgenerate
    assign o = tap[N];
`else
    assign o = i;
`endif
endmodule
`default_nettype wire
