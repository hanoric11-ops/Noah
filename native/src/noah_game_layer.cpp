// noah_game_layer.cpp — Clean-room C++20 overlay/avatar frame math & platform probe.
#include <algorithm>
#include <cstdint>

#ifdef _WIN32
  #define NOAH_EXPORT extern "C" __declspec(dllexport)
#else
  #define NOAH_EXPORT extern "C" __attribute__((visibility("default")))
#endif

NOAH_EXPORT std::int32_t noah_game_abi_version() noexcept {
    return 20260701;
}

NOAH_EXPORT std::int32_t noah_game_layer_probe() noexcept {
#ifdef _WIN32
    return 1;  // Windows DXGI/D3D11 target
#elif defined(__linux__)
    return 2;  // Linux POSIX target
#else
    return 3;
#endif
}

NOAH_EXPORT void noah_game_smooth_pos(
    double cur_x,
    double cur_y,
    double target_x,
    double target_y,
    double alpha,
    double* out_x,
    double* out_y
) noexcept {
    if (!out_x || !out_y) return;
    const double a = std::clamp(alpha, 0.0, 1.0);
    *out_x = cur_x + (target_x - cur_x) * a;
    *out_y = cur_y + (target_y - cur_y) * a;
}

NOAH_EXPORT void noah_game_clamp_frame(
    std::int32_t x,
    std::int32_t y,
    std::int32_t w,
    std::int32_t h,
    std::int32_t scr_w,
    std::int32_t scr_h,
    std::int32_t* out_x,
    std::int32_t* out_y
) noexcept {
    if (!out_x || !out_y) return;
    const std::int32_t max_x = std::max<std::int32_t>(0, scr_w - w);
    const std::int32_t max_y = std::max<std::int32_t>(0, scr_h - h);
    *out_x = std::clamp(x, 0, max_x);
    *out_y = std::clamp(y, 0, max_y);
}
