#pragma once

#include "types.hpp"

namespace chess::attacks {

void init();

extern std::array<std::array<Bitboard, 64>, 2> pawn_attacks;
extern std::array<Bitboard, 64> knight_attacks;
extern std::array<Bitboard, 64> king_attacks;

Bitboard bishop_attacks(int sq, Bitboard occ);
Bitboard rook_attacks(int sq, Bitboard occ);
inline Bitboard queen_attacks(int sq, Bitboard occ) {
    return bishop_attacks(sq, occ) | rook_attacks(sq, occ);
}

} // namespace chess::attacks
