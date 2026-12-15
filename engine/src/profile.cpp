#include "profile.hpp"

#include <algorithm>
#include <cctype>
#include <fstream>
#include <sstream>

namespace chess {

bool OpeningBook::load_tsv(const std::string& path) {
    std::ifstream in(path);
    if (!in.is_open()) return false;

    entries_.clear();
    Board b;
    std::string line;
    while (std::getline(in, line)) {
        if (line.empty() || line[0] == '#') continue;

        std::istringstream iss(line);
        std::string fen_part, uci_move;
        int count = 1;

        size_t tab1 = line.find('\t');
        if (tab1 == std::string::npos) continue;
        size_t tab2 = line.find('\t', tab1 + 1);
        if (tab2 == std::string::npos) continue;

        fen_part = line.substr(0, tab1);
        uci_move = line.substr(tab1 + 1, tab2 - tab1 - 1);
        try {
            count = std::stoi(line.substr(tab2 + 1));
        } catch (...) {
            count = 1;
        }
        if (count <= 0) count = 1;

        // Trim whitespace on uci_move
        while (!uci_move.empty() && std::isspace(static_cast<unsigned char>(uci_move.back()))) {
            uci_move.pop_back();
        }

        if (!b.set_fen(fen_part + " 0 1")) continue;
        Move m = b.parse_uci_move(uci_move);
        if (m == MOVE_NONE) continue;

        // Only keep legal moves
        if (!b.make_move(m)) continue;
        uint64_t h = b.hash();
        b.unmake_move(m);
        (void)h;

        entries_[b.hash()].push_back(BookEntry{m, count});
    }
    return !entries_.empty();
}

Move OpeningBook::probe(uint64_t hash, std::mt19937_64& rng, bool deterministic) const {
    auto it = entries_.find(hash);
    if (it == entries_.end() || it->second.empty()) return MOVE_NONE;

    const auto& vec = it->second;
    if (deterministic) {
        auto best_it = std::max_element(vec.begin(), vec.end(),
                                        [](const BookEntry& a, const BookEntry& b) { return a.count < b.count; });
        return best_it->move;
    }

    uint64_t total = 0;
    for (const auto& e : vec) total += static_cast<uint64_t>(e.count);
    if (total == 0) return MOVE_NONE;

    std::uniform_int_distribution<uint64_t> dist(0, total - 1);
    uint64_t pick = dist(rng);
    uint64_t acc = 0;
    for (const auto& e : vec) {
        acc += static_cast<uint64_t>(e.count);
        if (pick < acc) return e.move;
    }
    return vec.front().move;
}

namespace {

bool extract_json_number(const std::string& content, const std::string& key, double& val) {
    std::string needle = "\"" + key + "\"";
    size_t pos = content.find(needle);
    if (pos == std::string::npos) return false;
    pos = content.find(':', pos + needle.size());
    if (pos == std::string::npos) return false;
    ++pos;
    while (pos < content.size() && std::isspace(static_cast<unsigned char>(content[pos]))) ++pos;
    if (pos >= content.size()) return false;
    try {
        size_t idx = 0;
        val = std::stod(content.substr(pos), &idx);
        return idx > 0;
    } catch (...) {
        return false;
    }
}

bool extract_json_string(const std::string& content, const std::string& key, std::string& val) {
    std::string needle = "\"" + key + "\"";
    size_t pos = content.find(needle);
    if (pos == std::string::npos) return false;
    pos = content.find(':', pos + needle.size());
    if (pos == std::string::npos) return false;
    size_t q1 = content.find('"', pos + 1);
    if (q1 == std::string::npos) return false;
    size_t q2 = content.find('"', q1 + 1);
    if (q2 == std::string::npos) return false;
    val = content.substr(q1 + 1, q2 - q1 - 1);
    return true;
}

} // namespace

bool load_style_profile(const std::string& path, StyleProfile& out) {
    std::ifstream in(path);
    if (!in.is_open()) return false;

    std::ostringstream ss;
    ss << in.rdbuf();
    std::string content = ss.str();

    extract_json_string(content, "player_name", out.player_name);
    extract_json_number(content, "aggression", out.aggression);
    extract_json_number(content, "trade_bias", out.trade_bias);
    extract_json_number(content, "knight_bias", out.knight_bias);
    extract_json_number(content, "bishop_bias", out.bishop_bias);
    extract_json_number(content, "castling_bonus", out.castling_bonus);
    extract_json_number(content, "pawn_advance", out.pawn_advance);
    extract_json_number(content, "temperature", out.temperature);
    extract_json_number(content, "estimated_acpl", out.estimated_acpl);

    double tmp = 0.0;
    if (extract_json_number(content, "search_depth_cap", tmp)) {
        out.search_depth_cap = std::max(0, static_cast<int>(tmp));
    }
    if (extract_json_number(content, "multipv_candidates", tmp)) {
        out.multipv_candidates = std::clamp(static_cast<int>(tmp), 1, 10);
    }
    if (extract_json_number(content, "book_max_ply", tmp)) {
        out.book_max_ply = std::max(0, static_cast<int>(tmp));
    }
    return true;
}

} // namespace chess
