-- The VHDL cores of role_die.sv, with their generics and fixed inputs set.
library IEEE;
use IEEE.std_logic_1164.all;
use IEEE.numeric_std.all;

entity role_cores is
    port (
        clk        : in  std_logic;
        reset      : in  std_logic;

        cpu_ena    : in  std_logic;
        cpu_rdy    : in  std_logic;
        cpu_irq_n  : in  std_logic;
        cpu_nmi_n  : in  std_logic;
        cpu_di     : in  unsigned(7 downto 0);
        cpu_dq     : out unsigned(7 downto 0);
        cpu_addr   : out unsigned(15 downto 0);
        cpu_we     : out std_logic;
        cpu_port   : out unsigned(7 downto 0);

        vic_phi    : in  std_logic;
        vic_ena    : in  std_logic;
        vic_pixel  : in  std_logic;
        vic_cs     : in  std_logic;
        vic_we     : in  std_logic;
        vic_rs     : in  unsigned(5 downto 0);
        vic_reg_di : in  unsigned(7 downto 0);
        vic_reg_dq : out unsigned(7 downto 0);
        vic_di     : in  unsigned(7 downto 0);
        vic_colour : in  unsigned(3 downto 0);
        vic_addr   : out unsigned(13 downto 0);
        vic_owns   : out std_logic;
        vic_ba     : out std_logic;
        vic_irq_n  : out std_logic;
        vic_hsync  : out std_logic;
        vic_vsync  : out std_logic;
        vic_index  : out unsigned(3 downto 0)
    );
end entity;

architecture rtl of role_cores is
    signal port_o : unsigned(7 downto 0);
begin
    cpu_port <= port_o;

    cpu: entity work.cpu_6510
    port map (
        clk => clk, reset => reset, enable => cpu_ena,
        nmi_n => cpu_nmi_n, irq_n => cpu_irq_n, rdy => cpu_rdy,
        di => cpu_di, addr => cpu_addr, do => cpu_dq, we => cpu_we,
        -- As in c64_system: bits 0-2 have pull-ups, bit 4 is the cassette switch.
        diIO => port_o(7) & port_o(6) & port_o(5) & '0' & port_o(3) & "111",
        doIO => port_o
    );

    vic: entity work.video_vicii_656x
    generic map (
        registeredAddress => false, emulateRefresh => true,
        emulateLightpen => true, emulateGraphics => true
    )
    port map (
        clk => clk, reset => reset, phi => vic_phi,
        enaData => vic_ena, enaPixel => vic_pixel,
        baSync => '0', ba => vic_ba,
        mode6569 => '1', mode6567old => '0', mode6567R8 => '0', mode6572 => '0',
        turbo_en => '0', variant => "00",
        cs => vic_cs, we => vic_we, lp_n => '1',
        aRegisters => vic_rs, diRegisters => vic_reg_di, do => vic_reg_dq,
        di => vic_di, diColor => vic_colour,
        vicAddr => vic_addr, addrValid => vic_owns, irq_n => vic_irq_n,
        hSync => vic_hsync, vSync => vic_vsync, colorIndex => vic_index
    );
end architecture;
