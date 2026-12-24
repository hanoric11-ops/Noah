#include "noah_native_abi.h"

#include <iostream>
#include <string_view>

extern "C" {
std::int32_t noah_io_abi_version() noexcept;
std::int32_t noah_index_abi_version() noexcept;
std::int32_t noah_game_abi_version() noexcept;
std::int32_t noah_text_abi_version() noexcept;
double noah_io_rms_i16(const std::int16_t*, std::int32_t) noexcept;
std::uint64_t noah_index_fast_fnv1a(const char*, std::int32_t) noexcept;
void noah_game_clamp_frame(std::int32_t, std::int32_t, std::int32_t, std::int32_t,
                           std::int32_t, std::int32_t, std::int32_t*, std::int32_t*) noexcept;
std::int32_t noah_text_dialogue_tokens_utf8(const char*, std::int32_t, char*, std::int32_t) noexcept;
}

int main() {
    if (noah_io_abi_version() != NOAH_NATIVE_ABI_VERSION ||
        noah_index_abi_version() != NOAH_NATIVE_ABI_VERSION ||
        noah_game_abi_version() != NOAH_NATIVE_ABI_VERSION ||
        noah_text_abi_version() != NOAH_NATIVE_ABI_VERSION) {
        std::cerr << "Native ABI version mismatch\n";
        return 1;
    }
    const std::int16_t samples[] = {-42, 42};
    if (noah_io_rms_i16(samples, 2) != 42.0) {
        std::cerr << "Native PCM RMS mismatch\n";
        return 1;
    }
    if (noah_index_fast_fnv1a("hello", 5) != 0xa430d84680aabd0bULL) {
        std::cerr << "Native index hash mismatch\n";
        return 1;
    }
    std::int32_t x = -1, y = -1;
    noah_game_clamp_frame(-10, 900, 200, 100, 1000, 800, &x, &y);
    if (x != 0 || y != 700) {
        std::cerr << "Native frame clamp mismatch\n";
        return 1;
    }
    char out[32]{};
    const auto len = noah_text_dialogue_tokens_utf8("ABCD ABCD", 9, out, sizeof(out));
    if (len != 1 || std::string_view(out, 5) != std::string_view("abcd\0", 5)) {
        std::cerr << "Native text token mismatch\n";
        return 1;
    }
    return 0;
}
