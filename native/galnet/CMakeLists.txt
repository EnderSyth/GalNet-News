cmake_minimum_required(VERSION 3.20)
project(galnet_bridge CXX)
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
# Steam installs the 2019 C++ runtime with X4. Code from a newer compiler can crash on it, so bring our own.
set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
set(REPO "${CMAKE_CURRENT_SOURCE_DIR}/../..")
set(X4N "${REPO}/external/X4Native")

# Reuse X4Native's pinned JSON headers without fetching a second copy.
add_library(galnet_bridge SHARED bridge.cpp)
add_executable(bridge_test EXCLUDE_FROM_ALL bridge_test.cpp)
add_executable(launcher_test EXCLUDE_FROM_ALL launcher_test.cpp)
foreach(target galnet_bridge bridge_test launcher_test)
    target_include_directories(${target} SYSTEM PRIVATE "${X4N}/sdk" "${X4N}/build/_deps/json-src/include")
    target_compile_options(${target} PRIVATE /W4 /utf-8)
endforeach()
set_target_properties(galnet_bridge PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY "$<1:${REPO}/mods/galnet_bridge/native>")
