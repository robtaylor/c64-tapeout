// SPDX-License-Identifier: Apache-2.0
// PnR CAPACITY PROBE — N × gf180mcu_fd_ip_sram__sram512x8m8wm1 (5V).
//
// THROWAWAY SCAFFOLDING. This module answers one empirical question:
// how many 512×8 5V SRAM macros will the 1×1 slot floorplan place, PDN
// and route? It is NOT the CHARGEN / colour-RAM design — the functional
// conversions land separately once the ceiling is known.
//
// Why a probe and not the real design: the binding constraint found in
// phase-1 is macro COUNT (floorplan halos, PDN straps, KLayout wide-metal
// DRC), not silicon area. Area arithmetic says 25 macros is 41% of core;
// only a real `make librelane-pdn` run settles whether the PDN and router
// cope. Building the address decode first would risk that work on an
// unanswered question.
//
// The macros are wired to plausible-but-meaningless logic: a shared address
// and write-data bus (as a real ROM array would have), per-macro chip
// enables, and an XOR reduction of every Q output so nothing can be
// optimised away. The XOR tree is a stand-in for the 25:1 × 8-bit read mux
// a real design would carry, so the routing load is representative.
//
// Set N to walk the capacity ladder:
//   25 = colour RAM (1) + KERNAL+CHARGEN 12 KB (24)
//   17 = colour RAM (1) + 8 KB ROM (16)
//    9 = colour RAM (1) + CHARGEN 4 KB (8)
//    1 = colour RAM only
// N must match the instance count in librelane/config.yaml MACROS.

`default_nettype none

module rom_probe_sram #(
    parameter int N = 25
) (
    input  wire        clk,
    input  wire [8:0]  addr,
    input  wire [7:0]  din,
    input  wire        we,
    input  wire        ce,
    output wire        probe_xor
);

    wire [7:0] macro_dout [0:N-1];

    generate
        for (genvar i = 0; i < N; i++) begin : macro
            // Per-macro chip enable. Derived from the shared `ce` and a
            // slice of the address so the enables are genuinely distinct
            // nets (a constant would let synthesis collapse them).
            wire macro_ce = ce & (addr[4:0] != i);

            `ifdef USE_SRAM_MACROS
            gf180mcu_fd_ip_sram__sram512x8m8wm1 macro_inst (
                .CLK  (clk),
                .CEN  (~macro_ce),              // active-low chip enable
                .GWEN (~(we & macro_ce)),       // active-low global write enable
                .WEN  (8'h00),                  // per-bit write mask (all bits)
                .A    (addr),
                .D    (din),
                .Q    (macro_dout[i])
            );
            `else
            // Behavioural stand-in so cocotb/Yosys-generic elaboration still
            // works. Registered Q, matching the macro.
            reg [7:0] mem [0:511];
            reg [7:0] q_reg;
            always @(posedge clk) begin
                if (macro_ce) begin
                    if (we)
                        mem[addr] <= din;
                    else
                        q_reg <= mem[addr];
                end
            end
            assign macro_dout[i] = q_reg;
            `endif
        end
    endgenerate

    // Fold every Q bit into one observable net. The consumer XORs this into
    // the heartbeat pad, which is functionally don't-care but not constant —
    // so neither Yosys nor ABC can strip the macros or their read paths.
    reg [7:0] fold;
    integer k;
    always @* begin
        fold = 8'h00;
        for (k = 0; k < N; k = k + 1)
            fold = fold ^ macro_dout[k];
    end

    assign probe_xor = ^fold;

endmodule

`default_nettype wire
