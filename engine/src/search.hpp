#pragma once

#include "board.hpp"
#include "profile.hpp"

#include <atomic>
#include <chrono>
#include <random>
#include <vector>

namespace chess {

struct SearchLimits {
    int max_depth = 64;
    int64_t movetime_ms = 0; // 0 = use clock/depth
    int64_t time_left_ms = 0;
    int64_t inc_ms = 0;
    int movestogo = 0;
    bool infinite = false;
    bool explicit_depth = false;
    int multipv = 1;
    bool deterministic = false;
    int clone_strength = 100;
    std::string play_mode = "clone"; // "clone", "stronger_self", "engine"
};

struct RootCandidate {
    Move move = MOVE_NONE;
    int score = 0;
};

class SearchEngine {
public:
    SearchEngine();

    void clear();
    void stop() { stopped_.store(true, std::memory_order_relaxed); }
    void set_seed(uint64_t seed);

    Move find_best_move(Board& board,
                        const SearchLimits& limits,
                        const StyleProfile& style,
                        const OpeningBook* book,
                        int game_ply,
                        bool use_book = true,
                        bool verbose = true);

private:
    enum TTFlag : uint8_t { TT_NONE = 0, TT_EXACT = 1, TT_ALPHA = 2, TT_BETA = 3 };

    struct TTEntry {
        uint64_t key = 0;
        int32_t score = 0;
        Move move = MOVE_NONE;
        int16_t depth = 0;
        uint8_t flag = TT_NONE;
    };

    int negamax(Board& board, int depth, int ply, int alpha, int beta, bool allow_null,
                const StyleProfile& style, Color root_side);
    int qsearch(Board& board, int ply, int alpha, int beta,
                const StyleProfile& style, Color root_side);

    void score_moves(const Board& board, const MoveList& list, std::array<int, 256>& scores,
                     Move tt_move, int ply) const;
    void pick_move(MoveList& list, std::array<int, 256>& scores, int start_idx) const;

    void check_time();
    static int score_to_tt(int score, int ply);
    static int score_from_tt(int score, int ply);

    std::vector<TTEntry> tt_;
    std::array<std::array<Move, 2>, MAX_PLY> killers_{};
    std::array<std::array<std::array<int, 64>, 64>, 2> history_{};

    std::atomic<bool> stopped_{false};
    uint64_t nodes_ = 0;
    std::chrono::steady_clock::time_point start_time_;
    int64_t hard_limit_ms_ = 0;
    int64_t soft_limit_ms_ = 0;
    std::mt19937_64 rng_;
};

} // namespace chess
