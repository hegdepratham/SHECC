#include "attacks.hpp"
#include "perft.hpp"
#include "uci.hpp"
#include "zobrist.hpp"

#include <filesystem>
#include <string>

int main(int argc, char** argv) {
    chess::attacks::init();
    chess::zobrist::init();

    if (argc > 1 && std::string(argv[1]) == "--perft") {
        bool ok = chess::perft::run_suite();
        return ok ? 0 : 1;
    }

    std::string exe_dir;
    if (argc > 0 && argv[0] != nullptr) {
        exe_dir = std::filesystem::path(argv[0]).parent_path().string();
    }

    chess::uci::loop(exe_dir);
    return 0;
}
