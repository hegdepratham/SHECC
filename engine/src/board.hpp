#pragma once

#include "types.hpp"
#include <string>
#include <vector>

namespace chess {

constexpr const char* START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

struct UndoInfo {
    Piece captured = NO_PIECE;
    uint8_t castling = CR_NONE;
    Square ep_square = NO_SQ;
    int halfmove_clock = 0;
    uint64_t hash = 0;
};

class Board {
public:
    Board();

    bool set_fen(const std::string& fen);
    std::string to_fen(bool four_fields_only = false) const;
    void print() const;

    Color side_to_move() const { return side_; }
    uint8_t castling_rights() const { return castling_; }
    Square ep_square() const { return ep_square_; }
    int halfmove_clock() const { return halfmove_clock_; }
    int fullmove_number() const { return fullmove_number_; }
    uint64_t hash() const { return hash_; }

    Piece piece_on(int sq) const { return mailbox_[sq]; }
    Bitboard pieces(Piece p) const { return pieces_bb_[p]; }
    Bitboard pieces(Color c, PieceType pt) const { return pieces_bb_[make_piece(c, pt)]; }
    Bitboard occupancy(Color c) const { return occ_bb_[c]; }
    Bitboard occupancy_all() const { return occ_bb_[2]; }
    int king_square(Color c) const { return lsb(pieces_bb_[make_piece(c, KING)]); }

    bool is_square_attacked(int sq, Color attacker) const;
    bool in_check() const { return is_square_attacked(king_square(side_), ~side_); }

    bool make_move(Move m);
    void unmake_move(Move m);
    void make_null_move();
    void unmake_null_move();

    bool is_repetition(int search_ply = 0) const;
    bool is_draw(int search_ply = 0) const;
    bool has_non_pawn_material(Color c) const;

    Move parse_uci_move(const std::string& uci) const;

private:
    void clear();
    void put_piece(Piece p, int sq);
    void remove_piece(int sq);
    void move_piece(int from, int to);

    std::array<Bitboard, 12> pieces_bb_{};
    std::array<Bitboard, 3> occ_bb_{};
    std::array<Piece, 64> mailbox_{};

    Color side_ = WHITE;
    uint8_t castling_ = CR_NONE;
    Square ep_square_ = NO_SQ;
    int halfmove_clock_ = 0;
    int fullmove_number_ = 1;
    uint64_t hash_ = 0;

    std::vector<UndoInfo> history_;
};

} // namespace chess
