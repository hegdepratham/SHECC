#pragma once

#include "board.hpp"
#include "profile.hpp"

namespace chess::eval {

int evaluate(const Board& board, const StyleProfile& style, Color root_side = WHITE);

} // namespace chess::eval
