#include "eval.hpp"
#include "attacks.hpp"

#include <algorithm>
#include <cmath>

namespace chess::eval {

namespace {

// PeSTO-inspired Midgame / Endgame material values
constexpr int MG_VAL[6] = { 82, 337, 365, 477, 1025, 0 };
constexpr int EG_VAL[6] = { 94, 281, 297, 512,  936, 0 };
constexpr int PHASE_WEIGHT[6] = { 0, 1, 1, 2, 4, 0 };

// Tables indexed from Black's perspective (a8=0..h8=7, a1=56..h1=63) when flipped:
// For White: idx = (7 - rank) * 8 + file; for Black: idx = rank * 8 + file
constexpr int MG_PAWN[64] = {
      0,   0,   0,   0,   0,   0,   0,   0,
     98, 134,  61,  95,  68, 126,  34, -11,
     -6,   7,  26,  31,  65,  56,  25, -20,
    -14,  13,   6,  21,  23,  12,  17, -23,
    -27,  -2,  -5,  12,  17,   6,  10, -25,
    -26,  -4,  -4, -10,   3,   3,  33, -12,
    -35,  -1, -20, -23, -15,  24,  38, -22,
      0,   0,   0,   0,   0,   0,   0,   0
};

constexpr int EG_PAWN[64] = {
      0,   0,   0,   0,   0,   0,   0,   0,
    178, 173, 158, 134, 147, 132, 165, 187,
     94, 100,  85,  67,  56,  53,  82,  84,
     32,  24,  13,   5,  -2,   4,  17,  17,
     13,   9,  -3,  -7,  -7,  -8,   3,  -1,
      4,   7,  -6,   1,   0,  -5,  -1,  -8,
     13,   8,   8,  10,  13,   0,   2,  -7,
      0,   0,   0,   0,   0,   0,   0,   0
};

constexpr int MG_KNIGHT[64] = {
   -167, -89, -34, -49,  61, -97, -15, -107,
    -73, -41,  72,  36,  23,  62,   7,  -17,
    -47,  60,  37,  65,  84, 129,  73,   44,
     -9,  17,  19,  53,  37,  69,  18,   22,
    -13,   4,  16,  13,  28,  19,  21,   -8,
    -23,  -9,  12,  10,  19,  17,  25,  -16,
    -29, -53, -12,  -3,  -1,  18, -14,  -19,
   -105, -21, -58, -33, -17, -28, -19,  -23
};

constexpr int EG_KNIGHT[64] = {
    -58, -38, -13, -28, -31, -27, -63, -99,
    -25,  -8, -25,  -2,  -9, -25, -24, -52,
    -24, -20,  10,   9,  -1,  -9, -19, -41,
    -17,   3,  22,  22,  22,  11,   8, -18,
    -18,  -6,  16,  25,  16,  17,   4, -18,
    -23,  -3,  -1,  15,  10,  -3, -20, -22,
    -42, -20, -10,  -5,  -2, -20, -23, -44,
    -29, -51, -23, -15, -22, -18, -50, -64
};

constexpr int MG_BISHOP[64] = {
    -29,   4, -82, -37, -25, -42,   7,  -8,
    -26,  16, -18, -13,  30,  59,  18, -47,
    -16,  37,  43,  40,  35,  50,  37,  -2,
     -4,   5,  19,  50,  37,  37,   7,  -2,
     -6,  13,  13,  26,  34,  12,  10,   4,
      0,  15,  15,  15,  14,  27,  18,  10,
      4,  15,  16,   0,   7,  21,  33,   1,
    -33,  -3, -14, -21, -13, -12, -39, -21
};

constexpr int EG_BISHOP[64] = {
    -14, -21, -11,  -8,  -7,  -9, -17, -24,
     -8,  -4,   7, -12,  -3, -13,  -4, -14,
      2,  -8,   0,  -1,  -2,   6,   0,   4,
     -3,   9,  12,   9,  14,  10,   3,   2,
     -6,   3,  13,  19,   7,  10,  -3,  -9,
    -12,  -3,   8,  10,  13,   3,  -7, -15,
    -14, -18,  -7,  -1,   4,  -9, -15, -27,
    -23,  -9, -23,  -5,  -9, -16,  -5, -17
};

constexpr int MG_ROOK[64] = {
     32,  42,  32,  51,  63,   9,  31,  43,
     27,  32,  58,  62,  80,  67,  26,  44,
     -5,  19,  26,  36,  17,  45,  61,  16,
    -24, -11,   7,  26,  24,  35,  -8, -20,
    -36, -26, -12,  -1,   9,  -7,   6, -23,
    -45, -25, -16, -17,   3,   0,  -5, -33,
    -44, -16, -20,  -9,  -1,  11,  -6, -71,
    -19, -13,   1,  17,  16,   7, -37, -26
};

constexpr int EG_ROOK[64] = {
     13,  10,  18,  15,  12,  12,   8,   5,
     11,  13,  13,  11, -3,   3,   8,   3,
      7,   7,   7,   5,   4,  -3,  -5,  -3,
      4,   3,  13,   1,   2,   1,  -1,   2,
      3,   5,   8,   4,  -5,  -6,  -8, -11,
     -4,   0,  -5,  -1,  -7, -12,  -8, -16,
     -6,  -6,   0,   2,  -9,  -9, -11,  -3,
     -9,   2,   3,  -1,  -5, -13,   4, -20
};

constexpr int MG_QUEEN[64] = {
    -28,   0,  29,  12,  59,  44,  43,  45,
    -24, -39,  -5,   1, -16,  57,  28,  54,
    -13, -17,   7,   8,  29,  56,  47,  57,
    -27, -27, -16, -16,  -1,  17,  -2,   1,
     -9, -26,  -9, -10,  -2,  -4,   3,  -3,
    -14,   2, -11,  -2,  -5,   2,  14,   5,
    -35,  -8,  11,   2,   8,  15,  -3,   1,
     -1, -18,  -9,  10, -15, -25, -31, -50
};

constexpr int EG_QUEEN[64] = {
     -9,  22,  22,  27,  27,  19,  10,  20,
    -17,  20,  32,  41,  58,  25,  30,   0,
    -20,   6,   9,  49,  47,  35,  19,   9,
      3,  22,  24,  45,  57,  40,  57,  36,
    -18,  28,  19,  47,  31,  34,  39,  23,
    -16, -27,  15,   6,   9,  17,  10,   5,
    -22, -23, -30, -16, -16, -23, -36, -32,
    -33, -28, -22, -43,  -5, -32, -20, -41
};

constexpr int MG_KING[64] = {
    -65,  23,  16, -15, -56, -34,   2,  13,
     29,  -1, -20,  -7,  -8,  -4, -38, -29,
     -9,  24,   2, -16, -20,   6,  22, -22,
    -17, -20, -12, -27, -30, -25, -14, -36,
    -49,  -1, -27, -39, -46, -44, -33, -51,
    -14, -14, -22, -46, -44, -30, -15, -27,
      1,   7,  -8, -64, -43, -16,   9,   8,
    -15,  36,  12, -54,   8, -28,  24,  14
};

constexpr int EG_KING[64] = {
    -74, -35, -18, -18, -11,  15,   4, -17,
    -12,  17,  14,  17,  17,  38,  23,  11,
     10,  17,  23,  15,  20,  45,  44,  13,
     -8,  22,  24,  27,  26,  33,  26,   3,
    -18,  -4,  21,  24,  27,  23,   9, -11,
    -19,  -3,  11,  21,  23,  16,   7,  -9,
    -27, -11,   4,  13,  14,   4,  -5, -17,
    -53, -33, -21, -14, -19, -14, -24, -43
};

const int* MG_PST[6] = { MG_PAWN, MG_KNIGHT, MG_BISHOP, MG_ROOK, MG_QUEEN, MG_KING };
const int* EG_PST[6] = { EG_PAWN, EG_KNIGHT, EG_BISHOP, EG_ROOK, EG_QUEEN, EG_KING };

int pst_index(int sq, Color c) {
    int r = rank_of(sq);
    int f = file_of(sq);
    return (c == WHITE) ? ((7 - r) * 8 + f) : (r * 8 + f);
}

} // namespace

int evaluate(const Board& board, const StyleProfile& style, Color root_side) {
    int mg_score[2] = {0, 0};
    int eg_score[2] = {0, 0};
    int game_phase = 0;

    for (int c_idx = 0; c_idx < 2; ++c_idx) {
        Color c = static_cast<Color>(c_idx);
        for (int pt = PAWN; pt <= KING; ++pt) {
            Bitboard bb = board.pieces(c, static_cast<PieceType>(pt));
            while (bb) {
                int sq = pop_lsb(bb);
                int idx = pst_index(sq, c);
                int mg = MG_VAL[pt] + MG_PST[pt][idx];
                int eg = EG_VAL[pt] + EG_PST[pt][idx];

                if (pt == KNIGHT) {
                    mg = static_cast<int>(mg * style.knight_bias);
                    eg = static_cast<int>(eg * style.knight_bias);
                } else if (pt == BISHOP) {
                    mg = static_cast<int>(mg * style.bishop_bias);
                    eg = static_cast<int>(eg * style.bishop_bias);
                } else if (pt == PAWN) {
                    int rel_rank = (c == WHITE) ? rank_of(sq) : (7 - rank_of(sq));
                    if (rel_rank >= 3) {
                        int adv_bonus = (rel_rank - 2) * 6;
                        mg += static_cast<int>(adv_bonus * (style.pawn_advance - 1.0));
                    }
                }

                mg_score[c_idx] += mg;
                eg_score[c_idx] += eg;
                game_phase += PHASE_WEIGHT[pt];
            }
        }

        // Bishop pair bonus
        if (popcount(board.pieces(c, BISHOP)) >= 2) {
            int bp = static_cast<int>(30 * style.bishop_bias);
            mg_score[c_idx] += bp;
            eg_score[c_idx] += bp + 10;
        }
    }

    // Style adjustments: King shelter, aggression toward enemy king, and trade bias
    if (style.aggression != 1.0 || style.castling_bonus != 1.0 || std::abs(style.trade_bias) > 0.1) {
        Bitboard occ = board.occupancy_all();
        for (int c_idx = 0; c_idx < 2; ++c_idx) {
            Color c = static_cast<Color>(c_idx);
            Color enemy = ~c;
            int our_king = board.king_square(c);
            int enemy_king = board.king_square(enemy);

            // Pawn shield in front of king
            Bitboard shield_zone = attacks::king_attacks[our_king];
            int shield_pawns = popcount(shield_zone & board.pieces(c, PAWN));
            mg_score[c_idx] += static_cast<int>(shield_pawns * 12 * (style.castling_bonus - 1.0));

            // Attackers near enemy king zone
            Bitboard enemy_zone = attacks::king_attacks[enemy_king] | sq_bb(enemy_king);
            int attack_units = 0;
            Bitboard knights = board.pieces(c, KNIGHT);
            while (knights) {
                int sq = pop_lsb(knights);
                if (attacks::knight_attacks[sq] & enemy_zone) attack_units += 14;
            }
            Bitboard bishops = board.pieces(c, BISHOP);
            while (bishops) {
                int sq = pop_lsb(bishops);
                if (attacks::bishop_attacks(sq, occ) & enemy_zone) attack_units += 16;
            }
            Bitboard rooks = board.pieces(c, ROOK);
            while (rooks) {
                int sq = pop_lsb(rooks);
                if (attacks::rook_attacks(sq, occ) & enemy_zone) attack_units += 22;
            }
            Bitboard queens = board.pieces(c, QUEEN);
            while (queens) {
                int sq = pop_lsb(queens);
                if (attacks::queen_attacks(sq, occ) & enemy_zone) attack_units += 32;
            }

            if (style.aggression != 1.0) {
                mg_score[c_idx] += static_cast<int>(attack_units * (style.aggression - 1.0));
            }
        }

        // Trade bias: symmetric bonus for keeping queens / non-pawn pieces vs trading down
        if (std::abs(style.trade_bias) > 0.1) {
            int total_non_pawns = popcount(
                board.pieces(WHITE, KNIGHT) | board.pieces(WHITE, BISHOP) |
                board.pieces(WHITE, ROOK) | board.pieces(WHITE, QUEEN) |
                board.pieces(BLACK, KNIGHT) | board.pieces(BLACK, BISHOP) |
                board.pieces(BLACK, ROOK) | board.pieces(BLACK, QUEEN));
            bool both_queens = (board.pieces(WHITE, QUEEN) != 0) && (board.pieces(BLACK, QUEEN) != 0);
            int complexity_bonus = static_cast<int>(style.trade_bias * (total_non_pawns / 14.0 + (both_queens ? 0.5 : 0.0)));
            mg_score[root_side] += complexity_bonus;
        }
    }

    int mg = mg_score[WHITE] - mg_score[BLACK];
    int eg = eg_score[WHITE] - eg_score[BLACK];

    int mg_phase = std::min(game_phase, 24);
    int eg_phase = 24 - mg_phase;
    int score = (mg * mg_phase + eg * eg_phase) / 24;

    return (board.side_to_move() == WHITE) ? score : -score;
}

} // namespace chess::eval
