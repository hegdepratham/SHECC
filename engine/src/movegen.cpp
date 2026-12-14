#include "movegen.hpp"
#include "attacks.hpp"

namespace chess::movegen {

namespace {

inline void add_promotions(MoveList& list, int from, int to, bool is_capture) {
    if (is_capture) {
        list.push(make_move(from, to, MF_CAP_PROMO_Q));
        list.push(make_move(from, to, MF_CAP_PROMO_R));
        list.push(make_move(from, to, MF_CAP_PROMO_B));
        list.push(make_move(from, to, MF_CAP_PROMO_N));
    } else {
        list.push(make_move(from, to, MF_PROMO_Q));
        list.push(make_move(from, to, MF_PROMO_R));
        list.push(make_move(from, to, MF_PROMO_B));
        list.push(make_move(from, to, MF_PROMO_N));
    }
}

template <bool CapturesOnly>
void generate_moves_impl(const Board& board, MoveList& list) {
    list.clear();
    Color us = board.side_to_move();
    Color them = ~us;
    Bitboard occ = board.occupancy_all();
    Bitboard empty = ~occ;
    Bitboard enemy = board.occupancy(them);
    Bitboard targets = CapturesOnly ? enemy : ~board.occupancy(us);

    // Pawns
    Bitboard pawns = board.pieces(us, PAWN);
    int push_dir = (us == WHITE) ? 8 : -8;
    int promo_rank = (us == WHITE) ? 7 : 0;
    int start_rank = (us == WHITE) ? 1 : 6;

    Bitboard p_bb = pawns;
    while (p_bb) {
        int from = pop_lsb(p_bb);
        int r = rank_of(from);

        if constexpr (!CapturesOnly) {
            int single_to = from + push_dir;
            if (empty & sq_bb(single_to)) {
                if (rank_of(single_to) == promo_rank) {
                    add_promotions(list, from, single_to, false);
                } else {
                    list.push(make_move(from, single_to, MF_QUIET));
                    if (r == start_rank) {
                        int double_to = single_to + push_dir;
                        if (empty & sq_bb(double_to)) {
                            list.push(make_move(from, double_to, MF_DOUBLE_PUSH));
                        }
                    }
                }
            }
        }

        // Pawn captures
        Bitboard cap_atk = attacks::pawn_attacks[us][from] & enemy;
        while (cap_atk) {
            int to = pop_lsb(cap_atk);
            if (rank_of(to) == promo_rank) {
                add_promotions(list, from, to, true);
            } else {
                list.push(make_move(from, to, MF_CAPTURE));
            }
        }

        // En passant
        if (board.ep_square() != NO_SQ) {
            if (attacks::pawn_attacks[us][from] & sq_bb(board.ep_square())) {
                list.push(make_move(from, board.ep_square(), MF_EP_CAPTURE));
            }
        }
    }

    // Knights
    Bitboard knights = board.pieces(us, KNIGHT);
    while (knights) {
        int from = pop_lsb(knights);
        Bitboard atk = attacks::knight_attacks[from] & targets;
        while (atk) {
            int to = pop_lsb(atk);
            list.push(make_move(from, to, (enemy & sq_bb(to)) ? MF_CAPTURE : MF_QUIET));
        }
    }

    // Bishops
    Bitboard bishops = board.pieces(us, BISHOP);
    while (bishops) {
        int from = pop_lsb(bishops);
        Bitboard atk = attacks::bishop_attacks(from, occ) & targets;
        while (atk) {
            int to = pop_lsb(atk);
            list.push(make_move(from, to, (enemy & sq_bb(to)) ? MF_CAPTURE : MF_QUIET));
        }
    }

    // Rooks
    Bitboard rooks = board.pieces(us, ROOK);
    while (rooks) {
        int from = pop_lsb(rooks);
        Bitboard atk = attacks::rook_attacks(from, occ) & targets;
        while (atk) {
            int to = pop_lsb(atk);
            list.push(make_move(from, to, (enemy & sq_bb(to)) ? MF_CAPTURE : MF_QUIET));
        }
    }

    // Queens
    Bitboard queens = board.pieces(us, QUEEN);
    while (queens) {
        int from = pop_lsb(queens);
        Bitboard atk = attacks::queen_attacks(from, occ) & targets;
        while (atk) {
            int to = pop_lsb(atk);
            list.push(make_move(from, to, (enemy & sq_bb(to)) ? MF_CAPTURE : MF_QUIET));
        }
    }

    // King
    int ksq = board.king_square(us);
    Bitboard katks = attacks::king_attacks[ksq] & targets;
    while (katks) {
        int to = pop_lsb(katks);
        list.push(make_move(ksq, to, (enemy & sq_bb(to)) ? MF_CAPTURE : MF_QUIET));
    }

    // Castling
    if constexpr (!CapturesOnly) {
        uint8_t cr = board.castling_rights();
        if (us == WHITE) {
            if ((cr & CR_WK) && !(occ & (sq_bb(F1) | sq_bb(G1)))) {
                if (!board.is_square_attacked(E1, BLACK) &&
                    !board.is_square_attacked(F1, BLACK) &&
                    !board.is_square_attacked(G1, BLACK)) {
                    list.push(make_move(E1, G1, MF_KING_CASTLE));
                }
            }
            if ((cr & CR_WQ) && !(occ & (sq_bb(D1) | sq_bb(C1) | sq_bb(B1)))) {
                if (!board.is_square_attacked(E1, BLACK) &&
                    !board.is_square_attacked(D1, BLACK) &&
                    !board.is_square_attacked(C1, BLACK)) {
                    list.push(make_move(E1, C1, MF_QUEEN_CASTLE));
                }
            }
        } else {
            if ((cr & CR_BK) && !(occ & (sq_bb(F8) | sq_bb(G8)))) {
                if (!board.is_square_attacked(E8, WHITE) &&
                    !board.is_square_attacked(F8, WHITE) &&
                    !board.is_square_attacked(G8, WHITE)) {
                    list.push(make_move(E8, G8, MF_KING_CASTLE));
                }
            }
            if ((cr & CR_BQ) && !(occ & (sq_bb(D8) | sq_bb(C8) | sq_bb(B8)))) {
                if (!board.is_square_attacked(E8, WHITE) &&
                    !board.is_square_attacked(D8, WHITE) &&
                    !board.is_square_attacked(C8, WHITE)) {
                    list.push(make_move(E8, C8, MF_QUEEN_CASTLE));
                }
            }
        }
    }
}

} // namespace

void generate_all(const Board& board, MoveList& list) {
    generate_moves_impl<false>(board, list);
}

void generate_captures(const Board& board, MoveList& list) {
    generate_moves_impl<true>(board, list);
}

} // namespace chess::movegen
