// Runs role_board in Verilator. Usage: bench FRAMES OUT, with rom.hex in the working
// directory. Writes each frame as: clock count, lines, then 520 pixels for each line.
#include "Vrole_board.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    const int want = atoi(argv[1]);
    FILE *out = fopen(argv[2], "wb");
    auto *t = new Vrole_board;
    std::vector<std::vector<uint8_t>> frame;
    std::vector<uint8_t> line;
    int frames = -1;                    // the first one starts partway
    bool h = false, v = false;
    long fault = 0;
    for (long n = 0; frames < want && n < 2800000L * (want + 3); n++) {
        t->rst_n = n > 100;
        t->clk = 0;
        t->eval();
        if (t->pixel) {
            if (t->vsync && !v) {
                if (frames >= 0) {
                    uint32_t head[2] = {uint32_t(n), uint32_t(frame.size())};
                    fwrite(head, 4, 2, out);
                    for (auto &l : frame) { l.resize(520); fwrite(l.data(), 1, 520, out); }
                }
                frames++;
                frame.clear();
                line.clear();
            }
            if (t->hsync && !h) { frame.push_back(line); line.clear(); }
            h = t->hsync;
            v = t->vsync;
            line.push_back(t->colour | t->fault << 4);
        }
        if (t->fault && !fault) fault = n;
        t->clk = 1;
        t->eval();
    }
    fclose(out);
    printf("%d frames, first fault at step %ld (0: none)\n", frames, fault);
    return frames < want;
}
