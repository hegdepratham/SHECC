#include "perft.hpp"
#include "movegen.hpp"

#include <chrono>
#include <iostream>
#include <vector>

namespace chess::perft {

uint64_t count_nodes(Board& board, int depth) {
    if (depth == 0) return 1;

    MoveList list;
    movegen::generate_all(board, list);

    if (depth == 1) {
        uint64_t legal = 0;
        for (Move m : list) {
            if (board.make_move(m)) {
                ++legal;
                board.unmake_move(m);
            }
        }
        return legal;
    }

    uint64_t nodes = 0;
    for (Move m : list) {
        if (!board.make_move(m)) continue;
        nodes += count_nodes(board, depth - 1);
        board.unmake_move(m);
    }
    return nodes;
}

bool run_suite() {
    struct TestCase {
        const char* name;
        const char* fen;
        int depth;
        uint64_t expected;
    };

    const std::vector<TestCase> tests = {
        {"Startpos D1", "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", 1, 20},
        {"Startpos D2", "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", 2, 400},
        {"Startpos D3", "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", 3, 8902},
        {"Startpos D4", "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", 4, 197281},
        {"Startpos D5", "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", 5, 4865609},
        {"Kiwipete D1", "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", 1, 48},
        {"Kiwipete D2", "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", 2, 2039},
        {"Kiwipete D3", "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", 3, 97862},
        {"Kiwipete D4", "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", 4, 4085603},
        {"Pos3 (EP/Pins) D4", "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", 4, 43238},
        {"Pos3 (EP/Pins) D5", "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", 5, 674624},
        {"Pos4 (Promos) D4", "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1", 4, 422333},
        {"Pos5 (Edwards) D4", "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8", 4, 2103487},
        {"Pos6 D4", "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10", 4, 3894594},
    };

    bool all_ok = true;
    Board board;
    auto t0 = std::chrono::steady_clock::now();

    for (const auto& tc : tests) {
        board.set_fen(tc.fen);
        auto ts = std::chrono::steady_clock::now();
        uint64_t got = count_nodes(board, tc.depth);
        auto te = std::chrono::steady_clock::now();
        double ms = std::chrono::duration<double, std::milli>(te - ts).count();
        bool ok = (got == tc.expected);
        if (!ok) all_ok = false;
        std::cout << (ok ? "[PASS] " : "[FAIL] ") << tc.name
                  << " | got=" << got << " expected=" << tc.expected
                  << " (" << ms << " ms)\n";
    }

    auto t1 = std::chrono::steady_clock::now();
    double total_ms = std::chrono::duration<double, std::milli>(t1 - t0).count();
    std::cout << "Perft suite " << (all_ok ? "PASSED" : "FAILED")
              << " in " << total_ms << " ms.\n";
    return all_ok;
}

} // namespace chess::perft
