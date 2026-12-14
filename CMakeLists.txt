cmake_minimum_required(VERSION 3.16)
project(chess_clone LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

add_executable(chess_clone
    engine/src/main.cpp
    engine/src/attacks.cpp
    engine/src/zobrist.cpp
    engine/src/board.cpp
    engine/src/movegen.cpp
    engine/src/perft.cpp
    engine/src/eval.cpp
    engine/src/profile.cpp
    engine/src/search.cpp
    engine/src/uci.cpp
)

target_include_directories(chess_clone PRIVATE engine/src)

if (MSVC)
    target_compile_options(chess_clone PRIVATE /O2 /W4)
else()
    target_compile_options(chess_clone PRIVATE -O3 -march=native -Wall -Wextra)
endif()
