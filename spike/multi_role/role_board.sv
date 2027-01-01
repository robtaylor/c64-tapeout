// A C64 board made of five copies of role_die, wired like the real one.
//
// `clk` belongs to the board and steps time by a sixteenth of a dot: 7.93 ns on a PAL
// C64. No die gets it. Every chip's delay is a whole number of steps, set below.
//
// The RAM sits behind multiplexers and the PLA, as in a C64, and checks its datasheet
// limits. Memories give wrong data until their access time has passed. `fault` is set for
// good if the RAM's limits are broken or two chips drive a bus together.
//
// Shared wires are muxes. One that nobody drives keeps its last value.
`default_nettype none

// Delays W wires by N steps.
module steps #(parameter W = 1, parameter N = 1) (input wire clk, input wire [W-1:0] i, output wire [W-1:0] o);
    generate
        if (N == 0) begin : none
            assign o = i;
        end else begin : some
            reg [W*N-1:0] q;
            always @(posedge clk) q <= (W*N)'({q, i});
            assign o = q[W*N-1 -: W];
        end
    endgenerate
endmodule

// The delays are for typical chips. sweep_delays.py tries others.
module role_board #(
    parameter VIC_PAD = 2, parameter CPU_PAD = 2, parameter CIA_PAD = 2,    // clock or input to output
    parameter AEC_LATE = 3, parameter VIC_DRIVE = 2, parameter CPU_HOLD = 7,    // role_die's delay cells
    parameter PLA_STEPS = 3                                                 // input to output
) (
    input  wire       clk,
    input  wire       rst_n,
    output wire       pixel,
    output wire       hsync,
    output wire       vsync,
    output wire [3:0] colour,
    output reg        fault
);
    localparam MUX = 2;             // 74LS257 and 74LS258: 16 ns

    wire [39:0] cpu_i, cpu_o, cpu_e, vic_i, vic_o, vic_e, pla_i, pla_o, pla_e;
    wire [39:0] cia1_i, cia1_o, cia1_e, cia2_i, cia2_o, cia2_e;

    // ---- Clocks. The CPU passes PHI0 on as PHI2. ----------------------
    reg [3:0] div;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) div <= 4'd0;
        else        div <= div + 4'd1;
    wire dot_clk = div[3];
    assign pixel = div == 4'd7;     // just before the next dot

    wire [39:0] vic_od, vic_ed;
    wire        phi2, phi0 = vic_od[25];
    steps #(1, CPU_PAD) cpu_phi2 (.clk(clk), .i(phi0), .o(phi2));

    role_die vic  (.clk(dot_clk), .rst_n(rst_n), .role(2'd1), .p_in(vic_i), .p_out(vic_o), .p_oe(vic_e));
    role_die cpu  (.clk(~phi0),   .rst_n(rst_n), .role(2'd0), .p_in(cpu_i), .p_out(cpu_o), .p_oe(cpu_e));
    role_die cia1 (.clk(~phi2),   .rst_n(rst_n), .role(2'd2), .p_in(cia1_i), .p_out(cia1_o), .p_oe(cia1_e));
    role_die cia2 (.clk(~phi2),   .rst_n(rst_n), .role(2'd2), .p_in(cia2_i), .p_out(cia2_o), .p_oe(cia2_e));
    role_die pla  (.clk(~phi2),   .rst_n(rst_n), .role(2'd3), .p_in(pla_i), .p_out(pla_o), .p_oe(pla_e));

    // ---- Pins, after their delays -------------------------------------------
    // The delay cells inside the dies have no delay in simulation, so it's added here. The
    // CPU's hold its outputs and delay the start of its write data. AEC still turns its
    // pins off at once.
    wire [39:0] cia1_od, cia1_ed, cia2_od, cia2_ed;
    wire [24:0] cpu_od;
    wire [5:0]  pla_od;
    wire [2:0]  cpu_port;
    wire        vic_drive_late, aec, cpu_data_oe, cpu_drives;
    steps #(26, CPU_PAD + CPU_HOLD) cpu_pins (.clk(clk), .i({cpu_o[24:0], cpu_e[0]}), .o({cpu_od, cpu_data_oe}));
    steps #(4, CPU_PAD)   cpu_fast  (.clk(clk), .i({cpu_o[32:30], cpu_e[8]}), .o({cpu_port, cpu_drives}));
    steps #(80, VIC_PAD)  vic_pins  (.clk(clk), .i({vic_o, vic_e}),   .o({vic_od, vic_ed}));
    steps #(80, CIA_PAD)  cia1_pins (.clk(clk), .i({cia1_o, cia1_e}), .o({cia1_od, cia1_ed}));
    steps #(80, CIA_PAD)  cia2_pins (.clk(clk), .i({cia2_o, cia2_e}), .o({cia2_od, cia2_ed}));
    steps #(6, PLA_STEPS) pla_pins  (.clk(clk), .i(pla_o[38:33]),     .o(pla_od));
    steps #(1, VIC_DRIVE) vic_drive (.clk(clk), .i(vic_ed[8]),        .o(vic_drive_late));
    steps #(1, AEC_LATE)  aec_pin   (.clk(clk), .i(vic_od[27]),       .o(aec));
    wire cpu_writes = cpu_data_oe & cpu_drives;

    wire ras_n = vic_od[20];
    wire cas_n = vic_od[21];
    wire ba    = vic_od[28];
    wire rw    = cpu_od[24] | ~cpu_drives;
    wire irq_n = ~(vic_ed[26] | cia1_ed[26]);
    wire nmi_n = ~cia2_ed[26];
    wire casram_n = pla_od[0], basic_n = pla_od[1], kernal_n = pla_od[2];
    wire charom_n = pla_od[3], io_n = pla_od[4], colour_we_n = pla_od[5];
    assign colour = vic_o[37:34];
    assign hsync  = vic_o[38];
    assign vsync  = vic_o[39];

    // Nothing else drives these pins, so they are pulled up.
    wire [39:0] cia1_own = cia1_od | ~cia1_ed, cia2_own = cia2_od | ~cia2_ed;

    // ---- Address buses ------------------------------------------------------
    // `a` is the system bus. `ma` is the multiplexed one that the RAM and VIC share. CAS#
    // switches the multiplexers. The latch keeps the VIC's low byte for the ROMs.
    wire [1:0]  va15_14 = ~cia2_own[13:12];
    wire        vic_drives = vic_ed[8] & vic_drive_late;
    reg  [15:0] last_a;
    reg  [7:0]  last_ma, low_latch;
    wire [7:0]  ma_cpu;
    wire [1:0]  ma_bank;
    wire [15:0] a  = (aec & cpu_drives) ? cpu_od[23:8]
                   : (~aec & vic_drives) ? {4'hF, vic_od[19:16], low_latch} : last_a;
    wire [7:0]  ma = aec ? ma_cpu : vic_drives ? {ma_bank, vic_od[13:8]} : last_ma;
    steps #(8, MUX) cpu_mux  (.clk(clk), .i(cas_n ? a[7:0] : a[15:8]),       .o(ma_cpu));
    steps #(2, MUX) bank_mux (.clk(clk), .i(cas_n ? vic_od[15:14] : va15_14), .o(ma_bank));
    always @(posedge clk) begin
        last_a  <= a;
        last_ma <= ma;
        if (ras_n) low_latch <= ma;
    end

    wire cs_vic, cs_colour, cs_cia1, cs_cia2;
    steps #(4, 2) decoder (
        .clk(clk),
        .i({4{~io_n}} & {a[11:10] == 2'b00, a[11:10] == 2'b10, a[11:8] == 4'hC, a[11:8] == 4'hD}),
        .o({cs_vic, cs_colour, cs_cia1, cs_cia2})
    );

    // ---- Memories -----------------------------------------------------------
    wire [7:0] d, ram_q, rom_q;
    wire [3:0] colour_q;
    wire       ram_oe;
    wire [10:0] ram_broken;
    board_dram ram (
        .clk(clk), .rst_n(rst_n), .ras_n(ras_n), .cas_n(casram_n), .we_n(rw),
        .ma(ma), .d(d), .q(ram_q), .oe(ram_oe), .broken(ram_broken)
    );

    // The ROMs start to drive 24 ns after each time they're selected. That's an assumption:
    // their datasheets only give the longest time.
    wire        rom_selected = ~(basic_n & kernal_n & charom_n);
    reg  [2:0]  rom_on;
    always @(posedge clk) rom_on <= rom_selected ? {rom_on[1:0], 1'b1} : 3'b000;
    wire        rom_oe = rom_selected & rom_on[2];
    wire [14:0] rom_a  = ~charom_n ? {3'b100, a[11:0]} : {1'b0, ~basic_n, a[12:0]};
    wire        rom_ready, colour_ready;
    reg  [7:0]  rom [0:20479];
    reg  [7:0]  rom_raw;
    initial $readmemh("rom.hex", rom);
    always @(posedge clk) rom_raw <= rom[rom_a];
    access_time #(16, 45, 19) rom_time (.clk(clk), .a(a), .en(rom_selected), .ready(rom_ready));  // 350, 150 ns
    assign rom_q = rom_ready ? rom_raw : ~rom_raw;

    // A 2114. Its address and data must hold still while it's written.
    wire [7:0] colour_raw;
    wire       colour_write = cs_colour & ~colour_we_n;
    reg        colour_write_q;
    wire       colour_fault = colour_write & colour_write_q & (a[9:0] != last_a[9:0] || d[3:0] != last_d[3:0]);
    always @(posedge clk) colour_write_q <= colour_write;
    board_ram8kx8 colour_ram (
        .CLK(clk), .CEN(1'b0), .GWEN(~colour_write), .WEN(8'h00),
        .A({3'b000, a[9:0]}), .D({4'h0, d[3:0]}), .Q(colour_raw)
    );
    access_time #(10, 38, 1) colour_time (.clk(clk), .a(a[9:0]), .en(1'b1), .ready(colour_ready));  // 300 ns
    assign colour_q = colour_ready ? colour_raw[3:0] : ~colour_raw[3:0];

    // ---- Data bus -----------------------------------------------------------
    wire       colour_oe = cs_colour & colour_we_n & rw;
    wire [6:0] drivers = {cpu_writes, vic_ed[0], cia1_ed[0], cia2_ed[0], rom_oe, ram_oe, colour_oe};
    reg  [7:0] last_d;
    assign d = cpu_writes ? cpu_od[7:0]  : vic_ed[0]  ? vic_od[7:0]
             : cia1_ed[0] ? cia1_od[7:0] : cia2_ed[0] ? cia2_od[7:0]
             : rom_oe     ? rom_q        : ram_oe     ? ram_q
             : colour_oe  ? {last_d[7:4], colour_q} : last_d;
    always @(posedge clk) last_d <= d;

    // A chip's inputs must not change in the step when it samples them. The VIC samples as
    // PHI0 changes, the CPU as PHI0 falls and the CIAs as PHI2 falls.
    reg        vic_phi_q, phi0_q, phi2_q, rw_q;
    reg  [1:0] cia_q;
    reg  [3:0] colour_q_q;
    always @(posedge clk) {vic_phi_q, phi0_q, phi2_q, rw_q, cia_q, colour_q_q}
                       <= {vic_o[25], phi0, phi2, rw, cs_cia1, cs_cia2, colour_q};
    wire       d_moves    = d != last_d;
    wire       vic_reads  = ~aec | (cs_vic & ~rw);
    wire       cia_moves  = {cs_cia1, cs_cia2} != cia_q
                          || (cia_q != 2'b00 && (d_moves || rw != rw_q || a[3:0] != last_a[3:0]));
    wire [2:0] hold_fault = {
        vic_o[25] != vic_phi_q & vic_reads & (d_moves | (vic_phi_q & ~aec & colour_q != colour_q_q)),
        phi0_q & ~phi0 & rw & d_moves,
        phi2_q & ~phi2 & cia_moves
    };

    // The first few cycles after reset don't count.
    reg [9:0] age;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) age <= 10'd0;
        else if (!(&age)) age <= age + 10'd1;

    wire       data_clash = (drivers & (drivers - 7'd1)) != 7'd0;
    wire       any_fault  = &age & (ram_broken != 11'd0 | colour_fault | hold_fault != 3'd0 | data_clash | (cpu_drives & vic_drives));
    always @(posedge clk or negedge rst_n)
        if (!rst_n)         fault <= 1'b0;
        else if (any_fault) fault <= 1'b1;
`ifdef VERILATOR
    always @(posedge clk) if (any_fault && !fault)
        $display("first fault: RAM %b, colour RAM %b, hold (VIC CPU CIA) %b, data bus drivers %b, address bus %b",
                 ram_broken, colour_fault, hold_fault, drivers, cpu_drives & vic_drives);
`endif

    // ---- Wiring. Pins that nothing drives are pulled up. --------------------
    // The dies get the data bus as it was a step ago. `hold_fault` checks that it's the same.
    assign cpu_i  = {10'h3FF, nmi_n, ba, aec, irq_n, phi0, rw, a, last_d};
    assign vic_i  = {6'h3F, aec ? last_d[3:0] : colour_q, ~cs_vic, 1'b1, aec, irq_n, phi0, rw,
                     10'h3FF, ma[5:0], last_d};
    assign cia1_i = {2'b11, cia1_own[37:30], ~cs_cia1, 2'b11, irq_n, phi2, rw,
                     4'hF, cia1_own[19:12], a[3:0], last_d};
    assign cia2_i = {2'b11, cia2_own[37:30], ~cs_cia2, 2'b11, nmi_n, phi2, rw,
                     4'hF, cia2_own[19:12], a[3:0], last_d};
    assign pla_i  = {7'h7F, cpu_port, 1'b1, ba, aec, 2'b11, rw, a[15:12], 5'h1F,
                     va15_14[0], ma[5:4], cas_n, 11'h7FF};
endmodule

// High once `a` has been stable for ADDRESS steps and `en` high for ENABLE steps.
module access_time #(parameter W = 1, parameter ADDRESS = 1, parameter ENABLE = 1) (
    input wire clk, input wire [W-1:0] a, input wire en, output wire ready
);
    reg [W-1:0] a_q;
    reg [6:0]   a_steps, en_steps;
    always @(posedge clk) begin
        a_q      <= a;
        a_steps  <= (a != a_q) ? 7'd1 : (&a_steps)  ? a_steps  : a_steps + 7'd1;
        en_steps <= !en        ? 7'd0 : (&en_steps) ? en_steps : en_steps + 7'd1;
    end
    assign ready = a == a_q && a_steps >= ADDRESS && en_steps >= ENABLE;
endmodule

// Eight 4164 RAM chips, 200 ns grade: the slowest in the Fairchild F4164 datasheet.
// Limits are in 7.93 ns steps, rounded up.
module board_dram (
    input wire clk, input wire rst_n,
    input wire ras_n, input wire cas_n, input wire we_n,
    input wire [7:0] ma, input wire [7:0] d,
    output wire [7:0] q, output wire oe, output wire [10:0] broken
);
    localparam RP = 16, RAS = 26, RC = 42, RAH = 4, CAH = 7, CAS = 18, CP = 11, RAC = 26, CAC = 18;

    reg        ras_q, cas_q, reading, write_go;
    reg [7:0]  ma_q, row, col;
    reg [6:0]  ras_steps, cas_steps, cycle_steps;       // since each last changed, or fell
    wire       ras_fall = ras_q & ~ras_n, ras_rise = ~ras_q & ras_n;
    wire       cas_fall = cas_q & ~cas_n, cas_rise = ~cas_q & cas_n;
    function automatic [6:0] next(input restart, input [6:0] n);
        next = restart ? 7'd1 : (&n) ? n : n + 7'd1;
    endfunction

    // The datasheet's name for each limit is beside it.
    reg        we_q;
    reg  [7:0] d_last;
    wire       ma_moves = ma != ma_q, d_moves = ~we_n & (d != d_last);
    assign broken = {
        ras_fall & (ras_steps < RP),                                    // tRP
        ras_fall & (cycle_steps < RC),                                  // tRC
        ras_fall & ~cas_n,                                              // tCRP
        ras_fall & ma_moves,                                            // tASR
        ras_rise & (ras_steps < RAS),                                   // tRAS
        ~ras_n & ~ras_fall & (ras_steps < RAH) & ma_moves,              // tRAH
        cas_fall & (cas_steps < CP),                                    // tCP
        cas_fall & ma_moves,                                            // tASC
        cas_fall & (ras_n | d_moves | (we_n != we_q)),                  // tDS, tWCS
        cas_rise & (cas_steps < CAS),                                   // tCAS
        ~cas_n & ~cas_fall & (cas_steps < CAH) & (ma_moves | d_moves | (we_n != we_q))  // tCAH, tDH, tWCH
    };
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            {ras_q, cas_q, reading, write_go} <= 4'b1100;
            {ras_steps, cas_steps, cycle_steps} <= {3{7'h7F}};
        end else begin
            ras_q <= ras_n;
            cas_q <= cas_n;
            ras_steps   <= next(ras_fall | ras_rise, ras_steps);
            cas_steps   <= next(cas_fall | cas_rise, cas_steps);
            cycle_steps <= next(ras_fall, cycle_steps);
            write_go    <= cas_fall & ~we_n;
            if (cas_fall) reading <= we_n;
        end
    always @(posedge clk) begin
        ma_q   <= ma;
        we_q   <= we_n;
        d_last <= d;
        if (ras_fall) row <= ma;
        if (cas_fall) col <= ma;
    end

    wire [15:0] addr = {col, row};
    wire [7:0]  bank_q [0:7];
    generate
        for (genvar i = 0; i < 8; i++) begin : bank
            board_ram8kx8 m (
                .CLK(clk), .CEN(addr[15:13] != i), .GWEN(~write_go), .WEN(8'h00),
                .A(addr[12:0]), .D(d_last), .Q(bank_q[i])
            );
        end
    endgenerate
    wire ready = cas_steps >= CAC && cycle_steps >= RAC;
    assign oe = ~cas_n & ~cas_q & reading;
    assign q  = ready ? bank_q[addr[15:13]] : ~bank_q[addr[15:13]];
endmodule
`default_nettype wire
