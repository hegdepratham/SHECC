#pragma once

#include "board.hpp"
#include <random>
#include <string>
#include <unordered_map>
#include <vector>

namespace chess {

struct StyleProfile {
    std::string player_name = "default";
    double aggression = 1.0;      // Multiplier on king-zone attack & pawn storms
    double trade_bias = 0.0;      // + keeps pieces/queens, - encourages trades (cp)
    double knight_bias = 1.0;     // Multiplier on knight value
    double bishop_bias = 1.0;     // Multiplier on bishop value
    double castling_bonus = 1.0;  // Multiplier on king pawn-shield / castling safety
    double pawn_advance = 1.0;    // Multiplier on pawn advancement
    double temperature = 0.0;     // Softmax sampling temperature in cp (0 = deterministic)
    int search_depth_cap = 0;     // 0 = no cap (use GUI/time limit)
    int multipv_candidates = 4;   // Top-K root candidates when temperature > 0
    int book_max_ply = 24;        // Max half-moves to consult opening book
    double estimated_acpl = 0.0;  // Informational ACPL from PGNs
};

struct BookEntry {
    Move move = MOVE_NONE;
    int count = 1;
};

class OpeningBook {
public:
    bool load_tsv(const std::string& path);
    Move probe(uint64_t hash, std::mt19937_64& rng, bool deterministic = false) const;
    size_t position_count() const { return entries_.size(); }
    void clear() { entries_.clear(); }

private:
    std::unordered_map<uint64_t, std::vector<BookEntry>> entries_;
};

bool load_style_profile(const std::string& path, StyleProfile& out);

} // namespace chess
