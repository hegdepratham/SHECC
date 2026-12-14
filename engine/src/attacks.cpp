#include "attacks.hpp"
#include <vector>

namespace chess::attacks {

std::array<std::array<Bitboard, 64>, 2> pawn_attacks{};
std::array<Bitboard, 64> knight_attacks{};
std::array<Bitboard, 64> king_attacks{};

namespace {

struct Magic {
    Bitboard mask = 0;
    Bitboard magic = 0;
    int shift = 0;
    int offset = 0;
};

std::array<Magic, 64> rook_magics{};
std::array<Magic, 64> bishop_magics{};
std::vector<Bitboard> rook_table;
std::vector<Bitboard> bishop_table;

constexpr Bitboard FILE_A = 0x0101010101010101ULL;
constexpr Bitboard FILE_H = 0x8080808080808080ULL;
constexpr Bitboard FILE_AB = FILE_A | (FILE_A << 1);
constexpr Bitboard FILE_GH = FILE_H | (FILE_H >> 1);

uint64_t rng_state = 0x9E3779B97F4A7C15ULL;
uint64_t splitmix64() {
    uint64_t z = (rng_state += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

Bitboard random_magic_candidate() {
    return splitmix64() & splitmix64() & splitmix64();
}

Bitboard mask_rook(int sq) {
    Bitboard m = 0;
    int r = rank_of(sq), f = file_of(sq);
    for (int rr = r + 1; rr <= 6; ++rr) m |= sq_bb(make_sq(f, rr));
    for (int rr = r - 1; rr >= 1; --rr) m |= sq_bb(make_sq(f, rr));
    for (int ff = f + 1; ff <= 6; ++ff) m |= sq_bb(make_sq(ff, r));
    for (int ff = f - 1; ff >= 1; --ff) m |= sq_bb(make_sq(ff, r));
    return m;
}

Bitboard mask_bishop(int sq) {
    Bitboard m = 0;
    int r = rank_of(sq), f = file_of(sq);
    for (int rr = r + 1, ff = f + 1; rr <= 6 && ff <= 6; ++rr, ++ff) m |= sq_bb(make_sq(ff, rr));
    for (int rr = r + 1, ff = f - 1; rr <= 6 && ff >= 1; ++rr, --ff) m |= sq_bb(make_sq(ff, rr));
    for (int rr = r - 1, ff = f + 1; rr >= 1 && ff <= 6; --rr, ++ff) m |= sq_bb(make_sq(ff, rr));
    for (int rr = r - 1, ff = f - 1; rr >= 1 && ff >= 1; --rr, --ff) m |= sq_bb(make_sq(ff, rr));
    return m;
}

Bitboard slow_rook_attacks(int sq, Bitboard occ) {
    Bitboard atk = 0;
    int r = rank_of(sq), f = file_of(sq);
    for (int rr = r + 1; rr <= 7; ++rr) {
        Bitboard b = sq_bb(make_sq(f, rr));
        atk |= b;
        if (occ & b) break;
    }
    for (int rr = r - 1; rr >= 0; --rr) {
        Bitboard b = sq_bb(make_sq(f, rr));
        atk |= b;
        if (occ & b) break;
    }
    for (int ff = f + 1; ff <= 7; ++ff) {
        Bitboard b = sq_bb(make_sq(ff, r));
        atk |= b;
        if (occ & b) break;
    }
    for (int ff = f - 1; ff >= 0; --ff) {
        Bitboard b = sq_bb(make_sq(ff, r));
        atk |= b;
        if (occ & b) break;
    }
    return atk;
}

Bitboard slow_bishop_attacks(int sq, Bitboard occ) {
    Bitboard atk = 0;
    int r = rank_of(sq), f = file_of(sq);
    for (int rr = r + 1, ff = f + 1; rr <= 7 && ff <= 7; ++rr, ++ff) {
        Bitboard b = sq_bb(make_sq(ff, rr));
        atk |= b;
        if (occ & b) break;
    }
    for (int rr = r + 1, ff = f - 1; rr <= 7 && ff >= 0; ++rr, --ff) {
        Bitboard b = sq_bb(make_sq(ff, rr));
        atk |= b;
        if (occ & b) break;
    }
    for (int rr = r - 1, ff = f + 1; rr >= 0 && ff <= 7; --rr, ++ff) {
        Bitboard b = sq_bb(make_sq(ff, rr));
        atk |= b;
        if (occ & b) break;
    }
    for (int rr = r - 1, ff = f - 1; rr >= 0 && ff >= 0; --rr, --ff) {
        Bitboard b = sq_bb(make_sq(ff, rr));
        atk |= b;
        if (occ & b) break;
    }
    return atk;
}

void init_slider_magics(bool is_rook) {
    auto& magics = is_rook ? rook_magics : bishop_magics;
    auto& table = is_rook ? rook_table : bishop_table;
    table.clear();

    std::vector<Bitboard> occupancies(4096);
    std::vector<Bitboard> ref_attacks(4096);
    std::vector<Bitboard> used(4096);
    std::vector<int> epoch(4096, 0);
    int cur_epoch = 0;

    for (int sq = 0; sq < 64; ++sq) {
        Bitboard mask = is_rook ? mask_rook(sq) : mask_bishop(sq);
        int bits = popcount(mask);
        int perms = 1 << bits;

        // Enumerate subsets using Carry-Rippler trick
        Bitboard subset = 0;
        for (int i = 0; i < perms; ++i) {
            occupancies[i] = subset;
            ref_attacks[i] = is_rook ? slow_rook_attacks(sq, subset) : slow_bishop_attacks(sq, subset);
            subset = (subset - mask) & mask;
        }

        int shift = 64 - bits;
        Bitboard magic = 0;
        while (true) {
            magic = random_magic_candidate();
            if (popcount((mask * magic) & 0xFF00000000000000ULL) < 6) continue;

            ++cur_epoch;
            bool ok = true;
            for (int i = 0; i < perms; ++i) {
                int idx = static_cast<int>((occupancies[i] * magic) >> shift);
                if (epoch[idx] != cur_epoch) {
                    epoch[idx] = cur_epoch;
                    used[idx] = ref_attacks[i];
                } else if (used[idx] != ref_attacks[i]) {
                    ok = false;
                    break;
                }
            }
            if (ok) break;
        }

        int offset = static_cast<int>(table.size());
        magics[sq] = Magic{mask, magic, shift, offset};
        table.resize(offset + perms);
        for (int i = 0; i < perms; ++i) {
            int idx = static_cast<int>((occupancies[i] * magic) >> shift);
            table[offset + idx] = ref_attacks[i];
        }
    }
}

} // namespace

void init() {
    for (int sq = 0; sq < 64; ++sq) {
        Bitboard b = sq_bb(sq);

        // Pawn attacks
        pawn_attacks[WHITE][sq] = ((b << 7) & ~FILE_H) | ((b << 9) & ~FILE_A);
        pawn_attacks[BLACK][sq] = ((b >> 7) & ~FILE_A) | ((b >> 9) & ~FILE_H);

        // Knight attacks
        Bitboard k = 0;
        k |= (b << 17) & ~FILE_A;
        k |= (b << 15) & ~FILE_H;
        k |= (b << 10) & ~FILE_AB;
        k |= (b << 6)  & ~FILE_GH;
        k |= (b >> 17) & ~FILE_H;
        k |= (b >> 15) & ~FILE_A;
        k |= (b >> 10) & ~FILE_GH;
        k |= (b >> 6)  & ~FILE_AB;
        knight_attacks[sq] = k;

        // King attacks
        Bitboard kg = 0;
        kg |= (b << 8) | (b >> 8);
        kg |= ((b << 1) | (b << 9) | (b >> 7)) & ~FILE_A;
        kg |= ((b >> 1) | (b >> 9) | (b << 7)) & ~FILE_H;
        king_attacks[sq] = kg;
    }

    init_slider_magics(false);
    init_slider_magics(true);
}

Bitboard bishop_attacks(int sq, Bitboard occ) {
    const auto& m = bishop_magics[sq];
    int idx = static_cast<int>(((occ & m.mask) * m.magic) >> m.shift);
    return bishop_table[m.offset + idx];
}

Bitboard rook_attacks(int sq, Bitboard occ) {
    const auto& m = rook_magics[sq];
    int idx = static_cast<int>(((occ & m.mask) * m.magic) >> m.shift);
    return rook_table[m.offset + idx];
}

} // namespace chess::attacks
