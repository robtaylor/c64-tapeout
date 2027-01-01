// Runs both CIAs on the same random bus traffic and pins. Usage: bench CYCLES SEED
// Compares every read and, after every cycle, every output pin.
#include "Vcia_pair.h"
#include <cstdio>
#include <cstdlib>
#include <random>

int main(int argc, char **argv) {
    const long cycles = atol(argv[1]);
    std::mt19937 rng(atoi(argv[2]));
    auto r = [&](int n) { return int(rng() % n); };
    auto *t = new Vcia_pair;
    auto tick = [&](bool p, bool n) {
        t->phi2_p = p; t->phi2_n = n;
        t->clk = 0; t->eval(); t->clk = 1; t->eval();
    };
    long reads = 0, irqs = 0, seen[32] = {0}, icr_seen[5] = {0}, bad = 0;
    // Only one reset, at the start: the reference leaves its timers' pipelines
    // running through a reset, and the new core clears them.
    int reset = 20, busy = 50, tod_rate = 20;
    bool irq = false;
    t->cs_n = t->flag_n = t->sp_in = t->cnt_in = 1;
    for (long c = 0; c < cycles; c++) {
        if (c % 4096 == 0) { busy = 1 + r(200); tod_rate = 2 + r(40); }
        t->res_n = reset == 0;
        if (reset) reset--;
        // PHI2 is low: the pins move, and the reference settles on its fast clock.
        if (r(12) == 0) t->cnt_in = !t->cnt_in;
        if (r(4) == 0) t->sp_in = r(2);
        if (r(60) == 0) t->flag_n = !t->flag_n;
        if (r(tod_rate) == 0) t->tod = !t->tod;
        t->pa_in = r(256); t->pb_in = r(256);
        t->eval();
        for (int i = 0; i < 5; i++) tick(false, false);
        // PHI2 is high: an access, now and then.
        const bool sel = t->res_n && r(busy) < 2;
        t->cs_n = !sel;
        t->rw = r(2);
        t->rs = r(16);
        int d = r(256);
        if (!t->rw) switch (t->rs) {
            case 4: case 6: d = r(3) ? r(12) : d; break;            // short timers
            case 5: case 7: d = r(8) ? 0 : r(3); break;
            case 8: d = r(10); break;
            case 9: case 10: d = r(2) ? 0x59 : r(3) ? 0 : r(6) << 4 | r(10); break;
            case 11: d = (r(2) ? 0x11 : 1 + r(9)) | (r(4) == 0) | r(2) << 7; break;
            case 14: case 15: d = r(4) ? d | 1 : d; break;
        }
        t->db_in = d;
        t->eval();
        const int dut_db = t->dut_db;
        tick(false, true);
        if (sel) seen[t->rw << 4 | t->rs]++;
        if (sel && t->rw) {
            reads++;
            if (t->rs == 13) for (int i = 0; i < 5; i++) icr_seen[i] += t->ref_db >> i & 1;
            if (t->ref_db != dut_db && bad++ < 5)
                printf("cycle %ld: register %d reads %02x, not %02x\n", c, t->rs, dut_db, t->ref_db);
        }
        // PHI2 falls: the new core does everything now, the reference takes its second step.
        t->clk_phi2 = 1; t->eval();
        t->cs_n = 1; t->eval();
        tick(true, false);
        t->clk_phi2 = 0; t->eval();
        const uint64_t diff = t->ref_pins ^ t->dut_pins;
        if (diff && reset == 0 && bad++ < 5)
            printf("cycle %ld: pins differ: %09llx\n", c, (unsigned long long)diff);
        const bool now = !(t->ref_pins >> 35 & 1);
        irqs += now && !irq;
        irq = now;
        if (bad > 1000) break;
    }
    printf("%ld cycles, %ld reads, %ld interrupts, ICR bits seen", cycles, reads, irqs);
    for (long i : icr_seen) printf(" %ld", i);
    printf(": %s\n", bad ? "DIFFERENT" : "same");
    for (long i : seen) if (!i) { puts("some register was never accessed"); return 1; }
    for (long i : icr_seen) if (!i) { puts("some interrupt never happened"); return 1; }
    return bad != 0;
}
