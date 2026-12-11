// noah_native_io.cpp — Clean-room C++20 I/O & Audio DSP (VAD, AEC subtract, hotkey hash).
#include <cmath>
#include <cstdint>
#include <algorithm>

#ifdef _WIN32
  #define NOAH_EXPORT extern "C" __declspec(dllexport)
#else
  #define NOAH_EXPORT extern "C" __attribute__((visibility("default")))
#endif

NOAH_EXPORT std::int32_t noah_io_abi_version() noexcept {
    return 20260701;
}

NOAH_EXPORT double noah_io_rms_i16(const std::int16_t* samples, std::int32_t count) noexcept {
    if (!samples || count <= 0) return 0.0;
    double acc = 0.0;
    for (std::int32_t i = 0; i < count; ++i) {
        const double v = static_cast<double>(samples[i]);
        acc += v * v;
    }
    return std::sqrt(acc / static_cast<double>(count));
}

// Process little-endian PCM16 directly from the Python bytes buffer. This keeps
// the audio-beat path from materializing an array/list before calculating RMS.
NOAH_EXPORT double noah_io_rms_pcm16le(
    const std::uint8_t* bytes,
    std::int32_t byte_count
) noexcept {
    if (!bytes || byte_count < 2) return 0.0;
    const std::int32_t count = byte_count / 2;
    double acc = 0.0;
    for (std::int32_t i = 0; i < count; ++i) {
        const std::int32_t offset = i * 2;
        const std::uint16_t bits = static_cast<std::uint16_t>(bytes[offset]) |
            static_cast<std::uint16_t>(static_cast<std::uint16_t>(bytes[offset + 1]) << 8);
        const std::int32_t sample = bits < 0x8000U
            ? static_cast<std::int32_t>(bits)
            : static_cast<std::int32_t>(bits) - 0x10000;
        const double value = static_cast<double>(sample);
        acc += value * value;
    }
    return count > 0 ? std::sqrt(acc / static_cast<double>(count)) : 0.0;
}

// Decode one PCM16LE frame and calculate its RMS in signed-16-bit units in a
// single pass. The caller owns the output buffer; odd trailing bytes are ignored.
NOAH_EXPORT std::int32_t noah_io_pcm16le_to_float32_with_rms(
    const std::uint8_t* bytes,
    std::int32_t byte_count,
    float* output,
    std::int32_t output_capacity,
    double* rms_i16
) noexcept {
    if (!rms_i16 || byte_count < 0 || output_capacity < 0) return -1;
    const std::int32_t count = byte_count / 2;
    if (count > output_capacity || (count > 0 && (!bytes || !output))) return -1;

    double acc = 0.0;
    for (std::int32_t i = 0; i < count; ++i) {
        const std::int32_t offset = i * 2;
        const std::uint16_t bits = static_cast<std::uint16_t>(bytes[offset]) |
            static_cast<std::uint16_t>(static_cast<std::uint16_t>(bytes[offset + 1]) << 8);
        const std::int32_t sample = bits < 0x8000U
            ? static_cast<std::int32_t>(bits)
            : static_cast<std::int32_t>(bits) - 0x10000;
        output[i] = static_cast<float>(sample) / 32768.0f;
        const double value = static_cast<double>(sample);
        acc += value * value;
    }
    *rms_i16 = count > 0 ? std::sqrt(acc / static_cast<double>(count)) : 0.0;
    return count;
}

NOAH_EXPORT std::int32_t noah_io_vad_active_i16(
    const std::int16_t* samples,
    std::int32_t count,
    double threshold_rms
) noexcept {
    const double rms = noah_io_rms_i16(samples, count);
    return rms >= threshold_rms ? 1 : 0;
}

NOAH_EXPORT void noah_io_aec_subtract_i16(
    const std::int16_t* mic,
    const std::int16_t* ref,
    std::int16_t* out,
    std::int32_t count,
    double gain
) noexcept {
    if (!mic || !ref || !out || count <= 0) return;
    const double g = std::clamp(gain, 0.0, 2.0);
    for (std::int32_t i = 0; i < count; ++i) {
        const double cleaned = static_cast<double>(mic[i]) - g * static_cast<double>(ref[i]);
        const double clamped = std::clamp(cleaned, -32768.0, 32767.0);
        out[i] = static_cast<std::int16_t>(std::llround(clamped));
    }
}

NOAH_EXPORT std::uint64_t noah_io_hotkey_signature(
    std::uint32_t modifiers,
    std::uint32_t vk_code
) noexcept {
    return (static_cast<std::uint64_t>(modifiers) << 32) | static_cast<std::uint64_t>(vk_code);
}
