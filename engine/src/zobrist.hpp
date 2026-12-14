#pragma once

#include "types.hpp"

namespace chess::zobrist {

void init();

extern std::array<std::array<uint64_t, 64>, 12> piece_keys;
extern std::array<uint64_t, 16> castling_keys;
extern std::array<uint64_t, 8> ep_file_keys;
extern uint64_t side_key;

} // namespace chess::zobrist
