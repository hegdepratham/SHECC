#include "zobrist.hpp"

namespace chess::zobrist {

std::array<std::array<uint64_t, 64>, 12> piece_keys{};
std::array<uint64_t, 16> castling_keys{};
std::array<uint64_t, 8> ep_file_keys{};
uint64_t side_key = 0;

namespace {
uint64_t next_key(uint64_t& state) {
    uint64_t z = (state += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}
} // namespace

void init() {
    uint64_t state = 0x123456789ABCDEF0ULL;
    for (int p = 0; p < 12; ++p) {
        for (int sq = 0; sq < 64; ++sq) {
            piece_keys[p][sq] = next_key(state);
        }
    }
    for (int c = 0; c < 16; ++c) {
        castling_keys[c] = next_key(state);
    }
    for (int f = 0; f < 8; ++f) {
        ep_file_keys[f] = next_key(state);
    }
    side_key = next_key(state);
}

} // namespace chess::zobrist
