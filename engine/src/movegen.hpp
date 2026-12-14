#pragma once

#include "board.hpp"

namespace chess::movegen {

void generate_all(const Board& board, MoveList& list);
void generate_captures(const Board& board, MoveList& list);

} // namespace chess::movegen
