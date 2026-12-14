#pragma once

#include <array>
#include <bit>
#include <cstdint>
#include <string>

namespace chess {

using Bitboard = uint64_t;

enum Color : int {
    WHITE = 0,
    BLACK = 1,
    NO_COLOR = 2
};

constexpr Color operator~(Color c) {
    return static_cast<Color>(c ^ 1);
}

enum PieceType : int {
    PAWN = 0,
    KNIGHT = 1,
    BISHOP = 2,
    ROOK = 3,
    QUEEN = 4,
    KING = 5,
    NO_PIECE_TYPE = 6
};

enum Piece : int {
    W_PAWN = 0, W_KNIGHT = 1, W_BISHOP = 2, W_ROOK = 3, W_QUEEN = 4, W_KING = 5,
    B_PAWN = 6, B_KNIGHT = 7, B_BISHOP = 8, B_ROOK = 9, B_QUEEN = 10, B_KING = 11,
    NO_PIECE = 12
};

constexpr Piece make_piece(Color c, PieceType pt) {
    return static_cast<Piece>(c * 6 + pt);
}

constexpr Color piece_color(Piece p) {
    return (p < B_PAWN) ? WHITE : (p < NO_PIECE ? BLACK : NO_COLOR);
}

constexpr PieceType piece_type(Piece p) {
    return (p < NO_PIECE) ? static_cast<PieceType>(p % 6) : NO_PIECE_TYPE;
}

enum Square : int {
    A1 = 0, B1, C1, D1, E1, F1, G1, H1,
    A2, B2, C2, D2, E2, F2, G2, H2,
    A3, B3, C3, D3, E3, F3, G3, H3,
    A4, B4, C4, D4, E4, F4, G4, H4,
    A5, B5, C5, D5, E5, F5, G5, H5,
    A6, B6, C6, D6, E6, F6, G6, H6,
    A7, B7, C7, D7, E7, F7, G7, H7,
    A8, B8, C8, D8, E8, F8, G8, H8,
    NO_SQ = 64
};

constexpr int file_of(int sq) { return sq & 7; }
constexpr int rank_of(int sq) { return sq >> 3; }
constexpr Square make_sq(int file, int rank) { return static_cast<Square>((rank << 3) | file); }
constexpr Bitboard sq_bb(int sq) { return 1ULL << sq; }

constexpr int popcount(Bitboard bb) { return std::popcount(bb); }
constexpr int lsb(Bitboard bb) { return std::countr_zero(bb); }
inline int pop_lsb(Bitboard& bb) {
    int sq = std::countr_zero(bb);
    bb &= (bb - 1);
    return sq;
}

inline std::string sq_to_str(int sq) {
    if (sq < 0 || sq >= 64) return "-";
    std::string s;
    s += static_cast<char>('a' + file_of(sq));
    s += static_cast<char>('1' + rank_of(sq));
    return s;
}

inline Square str_to_sq(const std::string& s) {
    if (s.size() < 2) return NO_SQ;
    int f = s[0] - 'a';
    int r = s[1] - '1';
    if (f < 0 || f > 7 || r < 0 || r > 7) return NO_SQ;
    return make_sq(f, r);
}

enum CastlingRights : uint8_t {
    CR_NONE = 0,
    CR_WK = 1,
    CR_WQ = 2,
    CR_BK = 4,
    CR_BQ = 8,
    CR_ALL = 15
};

// Move encoding (uint32_t):
// bits 0..5:   from square
// bits 6..11:  to square
// bits 12..15: flags
enum MoveFlags : uint32_t {
    MF_QUIET       = 0,
    MF_DOUBLE_PUSH = 1,
    MF_KING_CASTLE = 2,
    MF_QUEEN_CASTLE= 3,
    MF_CAPTURE     = 4,
    MF_EP_CAPTURE  = 5,
    MF_PROMO_N     = 8,
    MF_PROMO_B     = 9,
    MF_PROMO_R     = 10,
    MF_PROMO_Q     = 11,
    MF_CAP_PROMO_N = 12,
    MF_CAP_PROMO_B = 13,
    MF_CAP_PROMO_R = 14,
    MF_CAP_PROMO_Q = 15
};

using Move = uint32_t;
constexpr Move MOVE_NONE = 0;

constexpr Move make_move(int from, int to, uint32_t flags = MF_QUIET) {
    return static_cast<uint32_t>(from) | (static_cast<uint32_t>(to) << 6) | (flags << 12);
}

constexpr int move_from(Move m) { return static_cast<int>(m & 0x3F); }
constexpr int move_to(Move m) { return static_cast<int>((m >> 6) & 0x3F); }
constexpr uint32_t move_flags(Move m) { return (m >> 12) & 0xF; }
constexpr bool move_is_capture(Move m) { return (move_flags(m) & 4) != 0; }
constexpr bool move_is_promo(Move m) { return (move_flags(m) & 8) != 0; }
constexpr bool move_is_ep(Move m) { return move_flags(m) == MF_EP_CAPTURE; }
constexpr bool move_is_castle(Move m) {
    uint32_t f = move_flags(m);
    return f == MF_KING_CASTLE || f == MF_QUEEN_CASTLE;
}
constexpr PieceType move_promo_type(Move m) {
    return static_cast<PieceType>((move_flags(m) & 3) + KNIGHT);
}

inline std::string move_to_uci(Move m) {
    if (m == MOVE_NONE) return "0000";
    std::string s = sq_to_str(move_from(m)) + sq_to_str(move_to(m));
    if (move_is_promo(m)) {
        constexpr char pchars[] = {'n', 'b', 'r', 'q'};
        s += pchars[move_flags(m) & 3];
    }
    return s;
}

struct MoveList {
    std::array<Move, 256> moves{};
    int count = 0;

    void clear() { count = 0; }
    void push(Move m) { moves[count++] = m; }
    Move operator[](int i) const { return moves[i]; }
    Move& operator[](int i) { return moves[i]; }
    const Move* begin() const { return moves.data(); }
    const Move* end() const { return moves.data() + count; }
    Move* begin() { return moves.data(); }
    Move* end() { return moves.data() + count; }
};

constexpr int MATE_SCORE = 30000;
constexpr int INF_SCORE  = 32000;
constexpr int MAX_PLY    = 128;

} // namespace chess
