#include "board.hpp"
#include "attacks.hpp"
#include "movegen.hpp"
#include "zobrist.hpp"

#include <iostream>
#include <sstream>

namespace chess {

namespace {

constexpr std::array<uint8_t, 64> make_castling_mask() {
    std::array<uint8_t, 64> m{};
    m.fill(CR_ALL);
    m[A1] = CR_ALL & ~CR_WQ;
    m[E1] = CR_ALL & ~(CR_WK | CR_WQ);
    m[H1] = CR_ALL & ~CR_WK;
    m[A8] = CR_ALL & ~CR_BQ;
    m[E8] = CR_ALL & ~(CR_BK | CR_BQ);
    m[H8] = CR_ALL & ~CR_BK;
    return m;
}

constexpr auto CASTLING_MASK = make_castling_mask();

char piece_to_char(Piece p) {
    constexpr const char* chars = "PNBRQKpnbrqk.";
    return chars[p];
}

Piece char_to_piece(char c) {
    switch (c) {
        case 'P': return W_PAWN;
        case 'N': return W_KNIGHT;
        case 'B': return W_BISHOP;
        case 'R': return W_ROOK;
        case 'Q': return W_QUEEN;
        case 'K': return W_KING;
        case 'p': return B_PAWN;
        case 'n': return B_KNIGHT;
        case 'b': return B_BISHOP;
        case 'r': return B_ROOK;
        case 'q': return B_QUEEN;
        case 'k': return B_KING;
        default: return NO_PIECE;
    }
}

} // namespace

Board::Board() {
    history_.reserve(512);
    set_fen(START_FEN);
}

void Board::clear() {
    pieces_bb_.fill(0);
    occ_bb_.fill(0);
    mailbox_.fill(NO_PIECE);
    side_ = WHITE;
    castling_ = CR_NONE;
    ep_square_ = NO_SQ;
    halfmove_clock_ = 0;
    fullmove_number_ = 1;
    hash_ = 0;
    history_.clear();
}

void Board::put_piece(Piece p, int sq) {
    Bitboard b = sq_bb(sq);
    pieces_bb_[p] |= b;
    occ_bb_[piece_color(p)] |= b;
    occ_bb_[2] |= b;
    mailbox_[sq] = p;
    hash_ ^= zobrist::piece_keys[p][sq];
}

void Board::remove_piece(int sq) {
    Piece p = mailbox_[sq];
    Bitboard b = sq_bb(sq);
    pieces_bb_[p] &= ~b;
    occ_bb_[piece_color(p)] &= ~b;
    occ_bb_[2] &= ~b;
    mailbox_[sq] = NO_PIECE;
    hash_ ^= zobrist::piece_keys[p][sq];
}

void Board::move_piece(int from, int to) {
    Piece p = mailbox_[from];
    Bitboard fb = sq_bb(from);
    Bitboard tb = sq_bb(to);
    Bitboard ftb = fb | tb;
    pieces_bb_[p] ^= ftb;
    occ_bb_[piece_color(p)] ^= ftb;
    occ_bb_[2] ^= ftb;
    mailbox_[from] = NO_PIECE;
    mailbox_[to] = p;
    hash_ ^= zobrist::piece_keys[p][from] ^ zobrist::piece_keys[p][to];
}

bool Board::set_fen(const std::string& fen) {
    clear();
    std::istringstream iss(fen);
    std::string board_part, side_part, castle_part, ep_part;
    if (!(iss >> board_part >> side_part >> castle_part >> ep_part)) {
        return false;
    }

    int rank = 7;
    int file = 0;
    for (char c : board_part) {
        if (c == '/') {
            --rank;
            file = 0;
        } else if (c >= '1' && c <= '8') {
            file += (c - '0');
        } else {
            Piece p = char_to_piece(c);
            if (p == NO_PIECE || rank < 0 || file > 7) return false;
            put_piece(p, make_sq(file, rank));
            ++file;
        }
    }

    side_ = (side_part == "b") ? BLACK : WHITE;
    if (side_ == BLACK) {
        hash_ ^= zobrist::side_key;
    }

    castling_ = CR_NONE;
    if (castle_part != "-") {
        for (char c : castle_part) {
            if (c == 'K') castling_ |= CR_WK;
            else if (c == 'Q') castling_ |= CR_WQ;
            else if (c == 'k') castling_ |= CR_BK;
            else if (c == 'q') castling_ |= CR_BQ;
        }
    }
    hash_ ^= zobrist::castling_keys[castling_];

    if (ep_part != "-") {
        ep_square_ = str_to_sq(ep_part);
        if (ep_square_ != NO_SQ) {
            hash_ ^= zobrist::ep_file_keys[file_of(ep_square_)];
        }
    }

    if (!(iss >> halfmove_clock_)) halfmove_clock_ = 0;
    if (!(iss >> fullmove_number_)) fullmove_number_ = 1;
    return true;
}

std::string Board::to_fen(bool four_fields_only) const {
    std::string fen;
    for (int r = 7; r >= 0; --r) {
        int empty = 0;
        for (int f = 0; f < 8; ++f) {
            Piece p = mailbox_[make_sq(f, r)];
            if (p == NO_PIECE) {
                ++empty;
            } else {
                if (empty > 0) {
                    fen += static_cast<char>('0' + empty);
                    empty = 0;
                }
                fen += piece_to_char(p);
            }
        }
        if (empty > 0) fen += static_cast<char>('0' + empty);
        if (r > 0) fen += '/';
    }

    fen += (side_ == WHITE) ? " w " : " b ";

    if (castling_ == CR_NONE) {
        fen += '-';
    } else {
        if (castling_ & CR_WK) fen += 'K';
        if (castling_ & CR_WQ) fen += 'Q';
        if (castling_ & CR_BK) fen += 'k';
        if (castling_ & CR_BQ) fen += 'q';
    }

    fen += ' ';
    fen += (ep_square_ == NO_SQ) ? "-" : sq_to_str(ep_square_);

    if (!four_fields_only) {
        fen += ' ' + std::to_string(halfmove_clock_) + ' ' + std::to_string(fullmove_number_);
    }
    return fen;
}

void Board::print() const {
    std::cout << "\n";
    for (int r = 7; r >= 0; --r) {
        std::cout << (r + 1) << "  ";
        for (int f = 0; f < 8; ++f) {
            std::cout << piece_to_char(mailbox_[make_sq(f, r)]) << ' ';
        }
        std::cout << "\n";
    }
    std::cout << "   a b c d e f g h\n";
    std::cout << "FEN: " << to_fen() << "\n\n";
}

bool Board::is_square_attacked(int sq, Color attacker) const {
    // Pawns: check reverse pawn attacks from sq
    if (attacks::pawn_attacks[~attacker][sq] & pieces(attacker, PAWN)) return true;
    if (attacks::knight_attacks[sq] & pieces(attacker, KNIGHT)) return true;
    if (attacks::king_attacks[sq] & pieces(attacker, KING)) return true;

    Bitboard occ = occ_bb_[2];
    Bitboard bishops_queens = pieces(attacker, BISHOP) | pieces(attacker, QUEEN);
    if (attacks::bishop_attacks(sq, occ) & bishops_queens) return true;

    Bitboard rooks_queens = pieces(attacker, ROOK) | pieces(attacker, QUEEN);
    if (attacks::rook_attacks(sq, occ) & rooks_queens) return true;

    return false;
}

bool Board::make_move(Move m) {
    UndoInfo u;
    u.castling = castling_;
    u.ep_square = ep_square_;
    u.halfmove_clock = halfmove_clock_;
    u.hash = hash_;
    u.captured = NO_PIECE;

    int from = move_from(m);
    int to = move_to(m);
    uint32_t flags = move_flags(m);
    Piece moved = mailbox_[from];
    Color us = side_;
    Color them = ~us;

    if (ep_square_ != NO_SQ) {
        hash_ ^= zobrist::ep_file_keys[file_of(ep_square_)];
        ep_square_ = NO_SQ;
    }

    ++halfmove_clock_;
    if (piece_type(moved) == PAWN) {
        halfmove_clock_ = 0;
    }

    if (flags == MF_EP_CAPTURE) {
        int cap_sq = make_sq(file_of(to), rank_of(from));
        u.captured = mailbox_[cap_sq];
        remove_piece(cap_sq);
        halfmove_clock_ = 0;
    } else if (move_is_capture(m)) {
        u.captured = mailbox_[to];
        remove_piece(to);
        halfmove_clock_ = 0;
    }

    move_piece(from, to);

    if (move_is_promo(m)) {
        remove_piece(to);
        put_piece(make_piece(us, move_promo_type(m)), to);
    } else if (flags == MF_DOUBLE_PUSH) {
        int ep_sq = (us == WHITE) ? (from + 8) : (from - 8);
        ep_square_ = static_cast<Square>(ep_sq);
        hash_ ^= zobrist::ep_file_keys[file_of(ep_square_)];
    } else if (flags == MF_KING_CASTLE) {
        if (us == WHITE) move_piece(H1, F1);
        else move_piece(H8, F8);
    } else if (flags == MF_QUEEN_CASTLE) {
        if (us == WHITE) move_piece(A1, D1);
        else move_piece(A8, D8);
    }

    hash_ ^= zobrist::castling_keys[castling_];
    castling_ &= CASTLING_MASK[from] & CASTLING_MASK[to];
    hash_ ^= zobrist::castling_keys[castling_];

    side_ = them;
    hash_ ^= zobrist::side_key;
    if (us == BLACK) {
        ++fullmove_number_;
    }

    history_.push_back(u);

    // Check legality: our king must not be in check
    if (is_square_attacked(king_square(us), them)) {
        unmake_move(m);
        return false;
    }
    return true;
}

void Board::unmake_move(Move m) {
    const UndoInfo u = history_.back();
    history_.pop_back();

    side_ = ~side_;
    Color us = side_;
    if (us == BLACK) {
        --fullmove_number_;
    }

    int from = move_from(m);
    int to = move_to(m);
    uint32_t flags = move_flags(m);

    if (flags == MF_KING_CASTLE) {
        if (us == WHITE) move_piece(F1, H1);
        else move_piece(F8, H8);
    } else if (flags == MF_QUEEN_CASTLE) {
        if (us == WHITE) move_piece(D1, A1);
        else move_piece(D8, A8);
    }

    if (move_is_promo(m)) {
        remove_piece(to);
        put_piece(make_piece(us, PAWN), to);
    }

    move_piece(to, from);

    if (u.captured != NO_PIECE) {
        if (flags == MF_EP_CAPTURE) {
            int cap_sq = make_sq(file_of(to), rank_of(from));
            put_piece(u.captured, cap_sq);
        } else {
            put_piece(u.captured, to);
        }
    }

    castling_ = u.castling;
    ep_square_ = u.ep_square;
    halfmove_clock_ = u.halfmove_clock;
    hash_ = u.hash;
}

void Board::make_null_move() {
    UndoInfo u;
    u.castling = castling_;
    u.ep_square = ep_square_;
    u.halfmove_clock = halfmove_clock_;
    u.hash = hash_;
    u.captured = NO_PIECE;

    if (ep_square_ != NO_SQ) {
        hash_ ^= zobrist::ep_file_keys[file_of(ep_square_)];
        ep_square_ = NO_SQ;
    }

    ++halfmove_clock_;
    side_ = ~side_;
    hash_ ^= zobrist::side_key;
    if (side_ == WHITE) ++fullmove_number_;

    history_.push_back(u);
}

void Board::unmake_null_move() {
    const UndoInfo u = history_.back();
    history_.pop_back();

    if (side_ == WHITE) --fullmove_number_;
    side_ = ~side_;
    castling_ = u.castling;
    ep_square_ = u.ep_square;
    halfmove_clock_ = u.halfmove_clock;
    hash_ = u.hash;
}

bool Board::is_repetition(int search_ply) const {
    if (halfmove_clock_ < 4) return false;
    int limit = std::max(0, static_cast<int>(history_.size()) - halfmove_clock_);
    int reps = 0;
    for (int i = static_cast<int>(history_.size()) - 2; i >= limit; i -= 2) {
        if (history_[i].hash == hash_) {
            if (i >= static_cast<int>(history_.size()) - search_ply) {
                return true; // Twofold inside search tree
            }
            ++reps;
            if (reps >= 2) return true; // Threefold overall
        }
    }
    return false;
}

bool Board::is_draw(int search_ply) const {
    if (halfmove_clock_ >= 100) return true;
    if (is_repetition(search_ply)) return true;

    // Insufficient material (K vs K, K+N vs K, K+B vs K)
    if (pieces_bb_[W_PAWN] == 0 && pieces_bb_[B_PAWN] == 0 &&
        pieces_bb_[W_ROOK] == 0 && pieces_bb_[B_ROOK] == 0 &&
        pieces_bb_[W_QUEEN] == 0 && pieces_bb_[B_QUEEN] == 0) {
        int wn = popcount(pieces_bb_[W_KNIGHT]);
        int wb = popcount(pieces_bb_[W_BISHOP]);
        int bn = popcount(pieces_bb_[B_KNIGHT]);
        int bb = popcount(pieces_bb_[B_BISHOP]);
        if (wn + wb <= 1 && bn + bb <= 1) return true;
    }
    return false;
}

bool Board::has_non_pawn_material(Color c) const {
    return (pieces(c, KNIGHT) | pieces(c, BISHOP) | pieces(c, ROOK) | pieces(c, QUEEN)) != 0;
}

Move Board::parse_uci_move(const std::string& uci) const {
    MoveList list;
    movegen::generate_all(*this, list);
    for (Move m : list) {
        if (move_to_uci(m) == uci) {
            return m;
        }
    }
    return MOVE_NONE;
}

} // namespace chess
