// noah_native_io.cpp — Clean-room C++20 I/O & Audio DSP (VAD, AEC subtract, hotkey hash).
#include "noah_native_abi.h"

#include <algorithm>
#include <cmath>
#include <cstdint>

namespace {
std::int32_t decode_pcm16le_sample(
    const std::uint8_t* bytes,
    std::int32_t sample_index
) noexcept {
    const std::int32_t offset = sample_index * 2;
    const std::uint16_t bits = static_cast<std::uint16_t>(bytes[offset]) |
        static_cast<std::uint16_t>(static_cast<std::uint16_t>(bytes[offset + 1]) << 8);
    return bits < 0x8000U
        ? static_cast<std::int32_t>(bits)
        : static_cast<std::int32_t>(bits) - 0x10000;
}

// Python round() uses ties-to-even, unlike std::llround()'s ties-away rule.
double round_ties_to_even(double value) noexcept {
    if (!std::isfinite(value)) return 0.0;
    const double lower = std::floor(value);
    const double fraction = value - lower;
    if (fraction < 0.5) return lower;
    if (fraction > 0.5) return lower + 1.0;
    const auto lower_integer = static_cast<std::int64_t>(lower);
    return lower_integer % 2 == 0 ? lower : lower + 1.0;
}
}  // namespace

NOAH_NATIVE_EXPORT std::int32_t noah_io_abi_version() noexcept {
    return NOAH_NATIVE_ABI_VERSION;
}

// PCM16 squares fit in 32-bit signed integers and their sum fits uint64_t at
// the int32 C ABI count limit; integer accumulation avoids scalar double work.
NOAH_NATIVE_EXPORT double noah_io_rms_i16(const std::int16_t* samples, std::int32_t count) noexcept {
    if (!samples || count <= 0) return 0.0;
    std::uint64_t sum_squares = 0;
    for (std::int32_t i = 0; i < count; ++i) {
        const std::int32_t sample = samples[i];
        sum_squares += static_cast<std::uint32_t>(sample * sample);
    }
    return std::sqrt(static_cast<double>(sum_squares) / static_cast<double>(count));
}

// Process little-endian PCM16 directly from the Python bytes buffer. This keeps
// the audio-beat path from materializing an array/list before calculating RMS.
NOAH_NATIVE_EXPORT double noah_io_rms_pcm16le(
    const std::uint8_t* bytes,
    std::int32_t byte_count
) noexcept {
    if (!bytes || byte_count < 2) return 0.0;
    const std::int32_t count = byte_count / 2;
    std::uint64_t sum_squares = 0;
    for (std::int32_t i = 0; i < count; ++i) {
        const std::int32_t sample = decode_pcm16le_sample(bytes, i);
        sum_squares += static_cast<std::uint32_t>(sample * sample);
    }
    return count > 0
        ? std::sqrt(static_cast<double>(sum_squares) / static_cast<double>(count))
        : 0.0;
}

// Decode one PCM16LE frame and calculate its RMS in signed-16-bit units in a
// single pass. The caller owns the output buffer; odd trailing bytes are ignored.
NOAH_NATIVE_EXPORT std::int32_t noah_io_pcm16le_to_float32_with_rms(
    const std::uint8_t* bytes,
    std::int32_t byte_count,
    float* output,
    std::int32_t output_capacity,
    double* rms_i16
) noexcept {
    if (!rms_i16 || byte_count < 0 || output_capacity < 0) return -1;
    const std::int32_t count = byte_count / 2;
    if (count > output_capacity || (count > 0 && (!bytes || !output))) return -1;

    std::uint64_t sum_squares = 0;
    for (std::int32_t i = 0; i < count; ++i) {
        const std::int32_t sample = decode_pcm16le_sample(bytes, i);
        output[i] = static_cast<float>(sample) / 32768.0f;
        sum_squares += static_cast<std::uint32_t>(sample * sample);
    }
    *rms_i16 = count > 0
        ? std::sqrt(static_cast<double>(sum_squares) / static_cast<double>(count))
        : 0.0;
    return count;
}

// Decode and decimate PCM16LE in one pass for integer-ratio sample-rate
// conversion (for example, 48 kHz to 16 kHz). The final partial stride is kept,
// matching NumPy's input[::step] slicing semantics.
NOAH_NATIVE_EXPORT std::int32_t noah_io_pcm16le_decimate_to_float32_with_rms(
    const std::uint8_t* bytes,
    std::int32_t byte_count,
    std::int32_t step,
    float* output,
    std::int32_t output_capacity,
    double* rms_i16
) noexcept {
    if (!rms_i16 || byte_count < 0 || step <= 0 || output_capacity < 0) return -1;
    const std::int32_t sample_count = byte_count / 2;
    const std::int32_t output_count = sample_count / step +
        (sample_count % step == 0 ? 0 : 1);
    if (output_count > output_capacity ||
        (output_count > 0 && (!bytes || !output))) return -1;

    std::uint64_t sum_squares = 0;
    for (std::int32_t out_index = 0; out_index < output_count; ++out_index) {
        const std::int32_t source_index = out_index * step;
        const std::int32_t sample = decode_pcm16le_sample(bytes, source_index);
        output[out_index] = static_cast<float>(sample) / 32768.0f;
        sum_squares += static_cast<std::uint32_t>(sample * sample);
    }
    *rms_i16 = output_count > 0
        ? std::sqrt(static_cast<double>(sum_squares) / static_cast<double>(output_count))
        : 0.0;
    return output_count;
}

// Linear PCM16LE resampling for non-integer sample-rate ratios. output_count
// is chosen by the caller to preserve Python's round/linspace sizing contract.
NOAH_NATIVE_EXPORT std::int32_t noah_io_pcm16le_resample_linear_to_float32_with_rms(
    const std::uint8_t* bytes,
    std::int32_t byte_count,
    std::int32_t output_count,
    float* output,
    std::int32_t output_capacity,
    double* rms_i16
) noexcept {
    if (!rms_i16 || byte_count < 0 || output_count < 0 || output_capacity < 0) return -1;
    const std::int32_t sample_count = byte_count / 2;
    if (output_count > output_capacity ||
        (output_count > 0 && (sample_count <= 0 || !bytes || !output))) return -1;

    double acc = 0.0;
    const double scale = output_count > 1
        ? static_cast<double>(sample_count - 1) / static_cast<double>(output_count - 1)
        : 0.0;
    for (std::int32_t out_index = 0; out_index < output_count; ++out_index) {
        const double source_pos = output_count == 1
            ? 0.0
            : (out_index + 1 == output_count
                ? static_cast<double>(sample_count - 1)
                : static_cast<double>(out_index) * scale);
        const std::int32_t left_index = static_cast<std::int32_t>(source_pos);
        const std::int32_t right_index = std::min(left_index + 1, sample_count - 1);
        const double fraction = source_pos - static_cast<double>(left_index);
        const double left = static_cast<double>(decode_pcm16le_sample(bytes, left_index)) / 32768.0;
        const double right = static_cast<double>(decode_pcm16le_sample(bytes, right_index)) / 32768.0;
        const float value = static_cast<float>(left + (right - left) * fraction);
        output[out_index] = value;
        const double value_d = static_cast<double>(value);
        acc += value_d * value_d;
    }
    *rms_i16 = output_count > 0
        ? std::sqrt(acc / static_cast<double>(output_count)) * 32768.0
        : 0.0;
    return output_count;
}

NOAH_NATIVE_EXPORT std::int32_t noah_io_vad_active_i16(
    const std::int16_t* samples,
    std::int32_t count,
    double threshold_rms
) noexcept {
    const double rms = noah_io_rms_i16(samples, count);
    return rms >= threshold_rms ? 1 : 0;
}

NOAH_NATIVE_EXPORT void noah_io_aec_subtract_i16(
    const std::int16_t* mic,
    const std::int16_t* ref,
    std::int16_t* out,
    std::int32_t count,
    double gain
) noexcept {
    if (!mic || !ref || !out || count <= 0) return;
    // Match Python's max(0.0, min(2.0, gain)) ordering for NaN as well.
    const double g = std::isnan(gain) ? 2.0 : std::clamp(gain, 0.0, 2.0);
    for (std::int32_t i = 0; i < count; ++i) {
        const double cleaned = static_cast<double>(mic[i]) - g * static_cast<double>(ref[i]);
        const double clamped = std::clamp(cleaned, -32768.0, 32767.0);
        out[i] = static_cast<std::int16_t>(round_ties_to_even(clamped));
    }
}

NOAH_NATIVE_EXPORT std::uint64_t noah_io_hotkey_signature(
    std::uint32_t modifiers,
    std::uint32_t vk_code
) noexcept {
    return (static_cast<std::uint64_t>(modifiers) << 32) | static_cast<std::uint64_t>(vk_code);
}
