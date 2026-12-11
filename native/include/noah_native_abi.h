#pragma once

#include <cstdint>

#if defined(_WIN32)
  #define NOAH_NATIVE_EXPORT extern "C" __declspec(dllexport)
#else
  #define NOAH_NATIVE_EXPORT extern "C" __attribute__((visibility("default")))
#endif

inline constexpr std::int32_t NOAH_NATIVE_ABI_VERSION = 20260701;
