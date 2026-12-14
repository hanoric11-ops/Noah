cmake_minimum_required(VERSION 3.20)
project(NoahNativeCore VERSION 1.0.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}")
set(CMAKE_LIBRARY_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}")

if(MSVC)
    add_compile_options(/O2 /W4 /utf-8)
else()
    add_compile_options(-O3 -Wall -Wextra)
endif()

add_library(noah_native_io SHARED src/noah_native_io.cpp)
add_library(noah_native_index SHARED src/noah_native_index.cpp)
add_library(noah_game_layer SHARED src/noah_game_layer.cpp)
add_library(noah_native_text SHARED src/noah_native_text.cpp)

foreach(tgt IN ITEMS noah_native_io noah_native_index noah_game_layer noah_native_text)
    target_include_directories(${tgt} PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/include")
    set_target_properties(${tgt} PROPERTIES PREFIX "")
endforeach()
