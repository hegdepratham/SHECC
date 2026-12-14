#pragma once

#include "board.hpp"
#include <cstdint>

namespace chess::perft {

uint64_t count_nodes(Board& board, int depth);
bool run_suite();

} // namespace chess::perft
