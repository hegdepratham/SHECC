#include "search.hpp"
#include "eval.hpp"
#include "movegen.hpp"

#include <algorithm>
#include <cmath>
#include <iostream>

namespace chess {

namespace {

constexpr int VICTIM_VAL[7] = { 100, 320, 330, 500, 900, 20000, 0 };

} // namespace

SearchEngine::SearchEngine()
    : tt_(1 << 20), rng_(std::random_device{}()) {
    clear();
}

void SearchEngine::clear() {
    std::fill(tt_.begin(), tt_.end(), TTEntry{});
    for (auto& k : killers_) k.fill(MOVE_NONE);
    for (auto& c : history_) {
        for (auto& f : c) f.fill(0);
    }
}

void SearchEngine::set_seed(uint64_t seed) {
    if (seed == 0) {
        rng_.seed(std::random_device{}());
    } else {
        rng_.seed(seed);
    }
}

int SearchEngine::score_to_tt(int score, int ply) {
    if (score > MATE_SCORE - 500) return score + ply;
    if (score < -MATE_SCORE + 500) return score - ply;
    return score;
}

int SearchEngine::score_from_tt(int score, int ply) {
    if (score > MATE_SCORE - 500) return score - ply;
    if (score < -MATE_SCORE + 500) return score + ply;
    return score;
}

void SearchEngine::check_time() {
    if (hard_limit_ms_ > 0 && (nodes_ & 2047) == 0) {
        auto now = std::chrono::steady_clock::now();
        int64_t elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(now - start_time_).count();
        if (elapsed >= hard_limit_ms_) {
            stopped_.store(true, std::memory_order_relaxed);
        }
    }
}

void SearchEngine::score_moves(const Board& board, const MoveList& list,
                               std::array<int, 256>& scores, Move tt_move, int ply) const {
    Color us = board.side_to_move();
    for (int i = 0; i < list.count; ++i) {
        Move m = list[i];
        if (m == tt_move) {
            scores[i] = 2'000'000;
            continue;
        }
        if (move_is_capture(m)) {
            Piece victim_p = move_is_ep(m) ? W_PAWN : board.piece_on(move_to(m));
            Piece attacker_p = board.piece_on(move_from(m));
            int v = VICTIM_VAL[piece_type(victim_p)];
            int a = VICTIM_VAL[piece_type(attacker_p)];
            int promo = move_is_promo(m) ? VICTIM_VAL[move_promo_type(m)] : 0;
            scores[i] = 1'000'000 + v * 16 - a + promo;
        } else if (move_is_promo(m)) {
            scores[i] = 900'000 + VICTIM_VAL[move_promo_type(m)];
        } else if (ply < MAX_PLY && killers_[ply][0] == m) {
            scores[i] = 800'000;
        } else if (ply < MAX_PLY && killers_[ply][1] == m) {
            scores[i] = 700'000;
        } else {
            scores[i] = history_[us][move_from(m)][move_to(m)];
        }
    }
}

void SearchEngine::pick_move(MoveList& list, std::array<int, 256>& scores, int start_idx) const {
    int best_idx = start_idx;
    int best_score = scores[start_idx];
    for (int i = start_idx + 1; i < list.count; ++i) {
        if (scores[i] > best_score) {
            best_score = scores[i];
            best_idx = i;
        }
    }
    if (best_idx != start_idx) {
        std::swap(list[start_idx], list[best_idx]);
        std::swap(scores[start_idx], scores[best_idx]);
    }
}

int SearchEngine::qsearch(Board& board, int ply, int alpha, int beta,
                          const StyleProfile& style, Color root_side) {
    ++nodes_;
    check_time();
    if (stopped_.load(std::memory_order_relaxed)) return 0;

    if (ply >= MAX_PLY - 1) {
        return eval::evaluate(board, style, root_side);
    }

    int stand_pat = eval::evaluate(board, style, root_side);
    if (stand_pat >= beta) return beta;
    if (stand_pat > alpha) alpha = stand_pat;

    MoveList list;
    movegen::generate_captures(board, list);
    std::array<int, 256> scores{};
    score_moves(board, list, scores, MOVE_NONE, ply);

    for (int i = 0; i < list.count; ++i) {
        pick_move(list, scores, i);
        Move m = list[i];
        if (!board.make_move(m)) continue;
        int score = -qsearch(board, ply + 1, -beta, -alpha, style, root_side);
        board.unmake_move(m);

        if (stopped_.load(std::memory_order_relaxed)) return 0;
        if (score >= beta) return beta;
        if (score > alpha) alpha = score;
    }
    return alpha;
}

int SearchEngine::negamax(Board& board, int depth, int ply, int alpha, int beta, bool allow_null,
                          const StyleProfile& style, Color root_side) {
    ++nodes_;
    check_time();
    if (stopped_.load(std::memory_order_relaxed)) return 0;

    if (ply > 0 && board.is_draw(ply)) {
        return 0;
    }

    if (ply >= MAX_PLY - 1) {
        return eval::evaluate(board, style, root_side);
    }

    bool in_check = board.in_check();
    if (in_check && depth < MAX_PLY - 2) {
        ++depth;
    }

    if (depth <= 0) {
        return qsearch(board, ply, alpha, beta, style, root_side);
    }

    uint64_t hash = board.hash();
    size_t tt_idx = hash & (tt_.size() - 1);
    const TTEntry& tte = tt_[tt_idx];
    Move tt_move = MOVE_NONE;
    if (tte.key == hash && tte.flag != TT_NONE) {
        tt_move = tte.move;
        if (ply > 0 && tte.depth >= depth) {
            int tt_score = score_from_tt(tte.score, ply);
            if (tte.flag == TT_EXACT) return tt_score;
            if (tte.flag == TT_ALPHA && tt_score <= alpha) return alpha;
            if (tte.flag == TT_BETA && tt_score >= beta) return beta;
        }
    }

    // Null-move pruning
    if (depth >= 3 && allow_null && !in_check && ply > 0 &&
        board.has_non_pawn_material(board.side_to_move())) {
        int R = 2 + (depth >= 6 ? 1 : 0);
        board.make_null_move();
        int score = -negamax(board, depth - 1 - R, ply + 1, -beta, -beta + 1, false, style, root_side);
        board.unmake_null_move();
        if (stopped_.load(std::memory_order_relaxed)) return 0;
        if (score >= beta) return beta;
    }

    MoveList list;
    movegen::generate_all(board, list);
    std::array<int, 256> scores{};
    score_moves(board, list, scores, tt_move, ply);

    int legal_moves = 0;
    int orig_alpha = alpha;
    int best_score = -INF_SCORE;
    Move best_move = MOVE_NONE;

    for (int i = 0; i < list.count; ++i) {
        pick_move(list, scores, i);
        Move m = list[i];
        if (!board.make_move(m)) continue;
        ++legal_moves;

        int score = 0;
        bool is_quiet = !move_is_capture(m) && !move_is_promo(m);
        if (legal_moves == 1) {
            score = -negamax(board, depth - 1, ply + 1, -beta, -alpha, true, style, root_side);
        } else {
            int reduction = 0;
            if (legal_moves >= 4 && depth >= 3 && !in_check && is_quiet) {
                reduction = 1 + (legal_moves >= 8 && depth >= 5 ? 1 : 0);
            }
            // PVS + LMR
            score = -negamax(board, depth - 1 - reduction, ply + 1, -alpha - 1, -alpha, true, style, root_side);
            if (score > alpha && reduction > 0) {
                score = -negamax(board, depth - 1, ply + 1, -alpha - 1, -alpha, true, style, root_side);
            }
            if (score > alpha && score < beta) {
                score = -negamax(board, depth - 1, ply + 1, -beta, -alpha, true, style, root_side);
            }
        }

        board.unmake_move(m);
        if (stopped_.load(std::memory_order_relaxed)) return 0;

        if (score > best_score) {
            best_score = score;
            best_move = m;
            if (score > alpha) {
                alpha = score;
                if (alpha >= beta) {
                    if (is_quiet && ply < MAX_PLY) {
                        if (killers_[ply][0] != m) {
                            killers_[ply][1] = killers_[ply][0];
                            killers_[ply][0] = m;
                        }
                        Color us = board.side_to_move();
                        history_[us][move_from(m)][move_to(m)] =
                            std::min(history_[us][move_from(m)][move_to(m)] + depth * depth, 500'000);
                    }
                    break;
                }
            }
        }
    }

    if (legal_moves == 0) {
        return in_check ? (-MATE_SCORE + ply) : 0;
    }

    TTEntry& out = tt_[tt_idx];
    out.key = hash;
    out.score = score_to_tt(best_score, ply);
    out.move = best_move;
    out.depth = static_cast<int16_t>(depth);
    if (best_score <= orig_alpha) out.flag = TT_ALPHA;
    else if (best_score >= beta) out.flag = TT_BETA;
    else out.flag = TT_EXACT;

    return best_score;
}

Move SearchEngine::find_best_move(Board& board,
                                  const SearchLimits& limits,
                                  const StyleProfile& style,
                                  const OpeningBook* book,
                                  int game_ply,
                                  bool use_book,
                                  bool verbose) {
    stopped_.store(false, std::memory_order_relaxed);
    nodes_ = 0;
    start_time_ = std::chrono::steady_clock::now();

    // Legal root moves
    MoveList raw_list;
    movegen::generate_all(board, raw_list);
    std::vector<Move> legal_moves;
    legal_moves.reserve(raw_list.count);
    for (Move m : raw_list) {
        if (board.make_move(m)) {
            legal_moves.push_back(m);
            board.unmake_move(m);
        }
    }
    if (legal_moves.empty()) return MOVE_NONE;
    if (legal_moves.size() == 1) {
        if (verbose) {
            std::cout << "info depth 1 score cp 0 nodes 1 pv " << move_to_uci(legal_moves[0]) << "\n";
        }
        return legal_moves[0];
    }

    // Effective mode & style configuration
    const bool engine_only = (limits.play_mode == "engine");
    const bool stronger_self = (limits.play_mode == "stronger_self");
    StyleProfile eff_style = engine_only ? StyleProfile{} : style;
    const double strength_ratio = std::clamp(limits.clone_strength, 0, 100) / 100.0;
    bool eff_use_book = use_book && !engine_only && (limits.clone_strength >= 10);

    if (engine_only) {
        eff_style.temperature = 0.0;
        eff_style.search_depth_cap = 0;
    } else if (stronger_self) {
        eff_style.temperature = std::min(18.0, style.temperature * 0.25) * strength_ratio;
        if (style.search_depth_cap > 0) {
            eff_style.search_depth_cap = std::max(style.search_depth_cap + 2, 6);
        }
    } else {
        eff_style.temperature = style.temperature * strength_ratio;
    }
    if (limits.deterministic) {
        eff_style.temperature = 0.0;
    }

    // 1. Opening Book Probe (skip when caller explicitly asks for MultiPV analysis)
    if (eff_use_book && limits.multipv <= 1 && book != nullptr && game_ply <= eff_style.book_max_ply) {
        Move bm = book->probe(board.hash(), rng_, limits.deterministic);
        if (bm != MOVE_NONE) {
            if (verbose) {
                std::cout << "info string book hit: " << move_to_uci(bm) << "\n";
            }
            return bm;
        }
    }

    // 2. Time budgeting
    hard_limit_ms_ = 0;
    soft_limit_ms_ = 0;
    if (!limits.infinite) {
        if (limits.movetime_ms > 0) {
            hard_limit_ms_ = std::max<int64_t>(5, limits.movetime_ms - 10);
            soft_limit_ms_ = hard_limit_ms_;
        } else if (limits.time_left_ms > 0) {
            int mtg = (limits.movestogo > 0) ? limits.movestogo : 30;
            int64_t alloc = limits.time_left_ms / mtg + (limits.inc_ms * 3) / 4;
            alloc = std::min(alloc, limits.time_left_ms / 2);
            soft_limit_ms_ = std::max<int64_t>(10, alloc);
            hard_limit_ms_ = std::max<int64_t>(15, std::min(limits.time_left_ms - 15, alloc * 3));
        }
    }

    int target_depth = limits.max_depth;
    if (!limits.explicit_depth && !limits.infinite && eff_style.search_depth_cap > 0) {
        target_depth = std::min(target_depth, eff_style.search_depth_cap);
    }

    Color root_side = board.side_to_move();
    int desired_pvs = std::max(limits.multipv, (eff_style.temperature > 0.5) ? eff_style.multipv_candidates : 1);
    int k_pvs = std::min<int>(static_cast<int>(legal_moves.size()), desired_pvs);

    std::vector<RootCandidate> completed_candidates;
    Move best_move_overall = legal_moves[0];

    for (int depth = 1; depth <= target_depth; ++depth) {
        std::vector<RootCandidate> depth_candidates;
        std::vector<Move> remaining = legal_moves;

        // Sort remaining moves using previous depth ranking if available
        if (!completed_candidates.empty()) {
            std::vector<Move> ordered;
            ordered.reserve(remaining.size());
            for (const auto& c : completed_candidates) {
                if (std::find(remaining.begin(), remaining.end(), c.move) != remaining.end()) {
                    ordered.push_back(c.move);
                }
            }
            for (Move m : remaining) {
                if (std::find(ordered.begin(), ordered.end(), m) == ordered.end()) {
                    ordered.push_back(m);
                }
            }
            remaining = std::move(ordered);
        }

        bool depth_completed = true;
        for (int pv = 0; pv < k_pvs && !remaining.empty(); ++pv) {
            int alpha = -INF_SCORE;
            int beta = INF_SCORE;
            Move pv_best = remaining[0];
            int pv_score = -INF_SCORE;

            for (Move m : remaining) {
                board.make_move(m);
                int score = -negamax(board, depth - 1, 1, -beta, -alpha, true, eff_style, root_side);
                board.unmake_move(m);

                if (stopped_.load(std::memory_order_relaxed)) {
                    depth_completed = false;
                    break;
                }
                if (score > pv_score) {
                    pv_score = score;
                    pv_best = m;
                }
                if (score > alpha) {
                    alpha = score;
                }
            }
            if (!depth_completed) break;

            depth_candidates.push_back(RootCandidate{pv_best, pv_score});
            remaining.erase(std::remove(remaining.begin(), remaining.end(), pv_best), remaining.end());
        }

        if (!depth_completed) break;

        std::sort(depth_candidates.begin(), depth_candidates.end(),
                  [](const RootCandidate& a, const RootCandidate& b) { return a.score > b.score; });

        completed_candidates = std::move(depth_candidates);
        best_move_overall = completed_candidates[0].move;

        auto now = std::chrono::steady_clock::now();
        int64_t elapsed = std::max<int64_t>(
            1, std::chrono::duration_cast<std::chrono::milliseconds>(now - start_time_).count());

        if (verbose) {
            for (size_t i = 0; i < completed_candidates.size(); ++i) {
                const auto& cand = completed_candidates[i];
                std::cout << "info depth " << depth << " multipv " << (i + 1) << " score ";
                if (std::abs(cand.score) > MATE_SCORE - 500) {
                    int plies = MATE_SCORE - std::abs(cand.score);
                    int moves_to_mate = (plies + 1) / 2;
                    std::cout << "mate " << (cand.score > 0 ? moves_to_mate : -moves_to_mate);
                } else {
                    std::cout << "cp " << cand.score;
                }
                std::cout << " nodes " << nodes_
                          << " nps " << ((nodes_ * 1000) / static_cast<uint64_t>(elapsed))
                          << " time " << elapsed
                          << " pv " << move_to_uci(cand.move) << "\n";
            }
            std::cout << std::flush;
        }

        if (soft_limit_ms_ > 0 && elapsed >= soft_limit_ms_) {
            break;
        }
        if (std::abs(completed_candidates[0].score) > MATE_SCORE - 500) {
            break;
        }
    }

    // 3. Softmax Human Sampling (if temperature > 0 and not deterministic/forced mate)
    if (!limits.deterministic && eff_style.temperature > 0.5 && completed_candidates.size() > 1) {
        int max_s = completed_candidates[0].score;
        if (std::abs(max_s) < MATE_SCORE - 1000) {
            std::vector<double> weights;
            weights.reserve(completed_candidates.size());
            double sum = 0.0;
            for (const auto& c : completed_candidates) {
                // Skip absurd blunders > 400cp worse than best unless best itself is awful
                if (max_s - c.score > 400) {
                    weights.push_back(0.0);
                    continue;
                }
                double w = std::exp(static_cast<double>(c.score - max_s) / eff_style.temperature);
                weights.push_back(w);
                sum += w;
            }
            if (sum > 0.0) {
                std::discrete_distribution<size_t> dist(weights.begin(), weights.end());
                size_t chosen = dist(rng_);
                if (verbose && chosen != 0) {
                    std::cout << "info string style-sampled move #" << (chosen + 1)
                              << " (" << move_to_uci(completed_candidates[chosen].move)
                              << ", diff=" << (completed_candidates[chosen].score - max_s) << "cp)\n";
                }
                return completed_candidates[chosen].move;
            }
        }
    }

    return best_move_overall;
}

} // namespace chess
