#include "uci.hpp"
#include "board.hpp"
#include "perft.hpp"
#include "profile.hpp"
#include "search.hpp"

#include <filesystem>
#include <iostream>
#include <sstream>
#include <thread>

namespace chess::uci {

namespace {

std::string resolve_default_path(const std::string& exe_dir, const std::string& rel) {
    namespace fs = std::filesystem;
    if (fs::exists(rel)) return rel;
    if (!exe_dir.empty()) {
        fs::path p = fs::path(exe_dir) / rel;
        if (fs::exists(p)) return p.string();
        fs::path p_up = fs::path(exe_dir).parent_path() / rel;
        if (fs::exists(p_up)) return p_up.string();
    }
    return rel;
}

} // namespace

void loop(const std::string& exe_dir) {
    Board board;
    SearchEngine engine;
    StyleProfile style;
    OpeningBook book;

    bool use_book = true;
    int game_ply = 0;
    int multipv_opt = 1;
    uint64_t seed_opt = 0;
    bool deterministic_opt = false;
    int clone_strength_opt = 100;
    std::string play_mode_opt = "clone";

    std::string style_path = resolve_default_path(exe_dir, "data/style_profile.json");
    std::string book_path = resolve_default_path(exe_dir, "data/opening_book.tsv");

    if (load_style_profile(style_path, style)) {
        std::cout << "info string loaded style profile (" << style.player_name << ")\n";
    }
    if (book.load_tsv(book_path)) {
        std::cout << "info string loaded opening book (" << book.position_count() << " positions)\n";
    }

    std::jthread search_thread;

    auto join_search = [&]() {
        engine.stop();
        if (search_thread.joinable()) {
            search_thread.join();
        }
    };

    std::string line;
    while (std::getline(std::cin, line)) {
        std::istringstream iss(line);
        std::string cmd;
        if (!(iss >> cmd)) continue;

        if (cmd == "uci") {
            std::cout << "id name " << style.player_name << "\n";
            std::cout << "id author SHECC\n";
            std::cout << "option name UseBook type check default " << (use_book ? "true" : "false") << "\n";
            std::cout << "option name BookPath type string default " << book_path << "\n";
            std::cout << "option name StylePath type string default " << style_path << "\n";
            std::cout << "option name Temperature type spin default "
                      << static_cast<int>(style.temperature) << " min 0 max 200\n";
            std::cout << "option name MultiPV type spin default " << multipv_opt << " min 1 max 10\n";
            std::cout << "option name Seed type spin default " << seed_opt << " min 0 max 2147483647\n";
            std::cout << "option name Deterministic type check default " << (deterministic_opt ? "true" : "false") << "\n";
            std::cout << "option name PlayMode type combo default " << play_mode_opt
                      << " var clone var stronger_self var engine\n";
            std::cout << "option name CloneStrength type spin default " << clone_strength_opt << " min 0 max 100\n";
            std::cout << "uciok\n" << std::flush;
        } else if (cmd == "isready") {
            std::cout << "readyok\n" << std::flush;
        } else if (cmd == "ucinewgame") {
            join_search();
            engine.clear();
            if (seed_opt > 0) engine.set_seed(seed_opt);
            board.set_fen(START_FEN);
            game_ply = 0;
        } else if (cmd == "setoption") {
            std::string tok, name, value;
            while (iss >> tok && tok != "name") {}
            while (iss >> tok && tok != "value") {
                if (!name.empty()) name += " ";
                name += tok;
            }
            std::getline(iss >> std::ws, value);

            if (name == "UseBook") {
                use_book = (value == "true" || value == "1");
            } else if (name == "BookPath") {
                book_path = value;
                if (book.load_tsv(book_path)) {
                    std::cout << "info string loaded book (" << book.position_count() << " positions)\n";
                } else {
                    std::cout << "info string failed to load book: " << book_path << "\n";
                }
            } else if (name == "StylePath") {
                style_path = value;
                if (load_style_profile(style_path, style)) {
                    std::cout << "info string loaded style (" << style.player_name << ")\n";
                } else {
                    std::cout << "info string failed to load style: " << style_path << "\n";
                }
            } else if (name == "Temperature") {
                try {
                    style.temperature = std::stod(value);
                } catch (...) {}
            } else if (name == "MultiPV") {
                try {
                    multipv_opt = std::clamp(std::stoi(value), 1, 10);
                } catch (...) {}
            } else if (name == "Seed") {
                try {
                    seed_opt = static_cast<uint64_t>(std::max(0LL, std::stoll(value)));
                    engine.set_seed(seed_opt);
                } catch (...) {}
            } else if (name == "Deterministic") {
                deterministic_opt = (value == "true" || value == "1");
            } else if (name == "PlayMode") {
                if (value == "clone" || value == "stronger_self" || value == "engine") {
                    play_mode_opt = value;
                }
            } else if (name == "CloneStrength") {
                try {
                    clone_strength_opt = std::clamp(std::stoi(value), 0, 100);
                } catch (...) {}
            }
        } else if (cmd == "position") {
            join_search();
            std::string sub;
            iss >> sub;
            game_ply = 0;

            if (sub == "startpos") {
                board.set_fen(START_FEN);
                std::string maybe_moves;
                if (iss >> maybe_moves && maybe_moves == "moves") {
                    std::string mstr;
                    while (iss >> mstr) {
                        Move m = board.parse_uci_move(mstr);
                        if (m != MOVE_NONE && board.make_move(m)) ++game_ply;
                    }
                }
            } else if (sub == "fen") {
                std::string fen, tok;
                while (iss >> tok && tok != "moves") {
                    if (!fen.empty()) fen += " ";
                    fen += tok;
                }
                board.set_fen(fen);
                if (tok == "moves") {
                    std::string mstr;
                    while (iss >> mstr) {
                        Move m = board.parse_uci_move(mstr);
                        if (m != MOVE_NONE && board.make_move(m)) ++game_ply;
                    }
                }
            }
        } else if (cmd == "go") {
            join_search();
            SearchLimits limits;
            std::string tok;
            while (iss >> tok) {
                if (tok == "depth") {
                    iss >> limits.max_depth;
                    limits.explicit_depth = true;
                } else if (tok == "movetime") {
                    iss >> limits.movetime_ms;
                } else if (tok == "wtime" && board.side_to_move() == WHITE) {
                    iss >> limits.time_left_ms;
                } else if (tok == "btime" && board.side_to_move() == BLACK) {
                    iss >> limits.time_left_ms;
                } else if (tok == "winc" && board.side_to_move() == WHITE) {
                    iss >> limits.inc_ms;
                } else if (tok == "binc" && board.side_to_move() == BLACK) {
                    iss >> limits.inc_ms;
                } else if (tok == "movestogo") {
                    iss >> limits.movestogo;
                } else if (tok == "infinite") {
                    limits.infinite = true;
                }
            }

            if (!limits.explicit_depth && limits.movetime_ms == 0 &&
                limits.time_left_ms == 0 && !limits.infinite) {
                limits.max_depth = 6;
            }
            limits.multipv = multipv_opt;
            limits.deterministic = deterministic_opt;
            limits.clone_strength = clone_strength_opt;
            limits.play_mode = play_mode_opt;

            search_thread = std::jthread([&, limits, game_ply]() {
                Board local_board = board;
                Move best = engine.find_best_move(local_board, limits, style, &book, game_ply, use_book, true);
                std::cout << "bestmove " << move_to_uci(best) << "\n" << std::flush;
            });
        } else if (cmd == "stop") {
            join_search();
        } else if (cmd == "d") {
            board.print();
        } else if (cmd == "perft") {
            int d = 3;
            iss >> d;
            uint64_t n = perft::count_nodes(board, d);
            std::cout << "Nodes: " << n << "\n";
        } else if (cmd == "quit") {
            join_search();
            break;
        }
    }
}

} // namespace chess::uci
