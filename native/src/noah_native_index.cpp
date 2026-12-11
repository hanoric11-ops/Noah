// noah_native_index.cpp — Clean-room C++20 fast filesystem scanner & string matcher.
#include "noah_native_abi.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <string>
#include <string_view>
#include <system_error>
#include <unordered_map>
#include <vector>

namespace fs = std::filesystem;

namespace {
bool is_ignored_dir(std::u8string_view name) noexcept {
    return name == u8".git" || name == u8".venv" || name == u8"node_modules" ||
           name == u8"__pycache__" || name == u8".pytest_cache" ||
           name == u8"build" || name == u8"dist";
}

bool is_ascii(std::string_view bytes) noexcept {
    for (const unsigned char byte : bytes) {
        if (byte >= 0x80U) return false;
    }
    return true;
}

bool decode_utf8(std::string_view bytes, std::u32string& output) {
    output.clear();
    output.reserve(bytes.size());
    for (std::size_t i = 0; i < bytes.size();) {
        const auto first = static_cast<unsigned char>(bytes[i]);
        char32_t codepoint = 0;
        std::size_t width = 0;
        if (first <= 0x7FU) {
            codepoint = first;
            width = 1;
        } else if (first >= 0xC2U && first <= 0xDFU) {
            codepoint = first & 0x1FU;
            width = 2;
        } else if (first >= 0xE0U && first <= 0xEFU) {
            codepoint = first & 0x0FU;
            width = 3;
        } else if (first >= 0xF0U && first <= 0xF4U) {
            codepoint = first & 0x07U;
            width = 4;
        } else {
            return false;
        }
        if (i + width > bytes.size()) return false;
        for (std::size_t offset = 1; offset < width; ++offset) {
            const auto next = static_cast<unsigned char>(bytes[i + offset]);
            if ((next & 0xC0U) != 0x80U) return false;
            codepoint = (codepoint << 6U) | (next & 0x3FU);
        }
        if ((width == 2 && codepoint < 0x80U) ||
            (width == 3 && codepoint < 0x800U) ||
            (width == 4 && codepoint < 0x10000U) ||
            (codepoint >= 0xD800U && codepoint <= 0xDFFFU) ||
            codepoint > 0x10FFFFU) {
            return false;
        }
        output.push_back(codepoint);
        i += width;
    }
    return true;
}
}  // namespace

NOAH_NATIVE_EXPORT std::int32_t noah_index_abi_version() noexcept {
    return NOAH_NATIVE_ABI_VERSION;
}

NOAH_NATIVE_EXPORT std::uint64_t noah_index_fast_fnv1a(const char* data, std::int32_t length) noexcept {
    std::uint64_t h = 14695981039346656037ULL;
    if (!data || length <= 0) return h;
    for (std::int32_t i = 0; i < length; ++i) {
        h ^= static_cast<unsigned char>(data[i]);
        h *= 1099511628211ULL;
    }
    return h;
}

NOAH_NATIVE_EXPORT std::int32_t noah_index_contains_ci_ascii(const char* haystack, const char* needle) noexcept {
    if (!haystack || !needle) return 0;
    const std::size_t nlen = std::strlen(needle);
    if (nlen == 0) return 1;
    const std::size_t hlen = std::strlen(haystack);
    if (nlen > hlen) return 0;
    for (std::size_t i = 0; i + nlen <= hlen; ++i) {
        bool ok = true;
        for (std::size_t j = 0; j < nlen; ++j) {
            if (std::tolower(static_cast<unsigned char>(haystack[i + j])) !=
                std::tolower(static_cast<unsigned char>(needle[j]))) {
                ok = false;
                break;
            }
        }
        if (ok) return 1;
    }
    return 0;
}

// Compute the same character-multiset upper bound used by Python's
// SequenceMatcher.quick_ratio, in one batch. The mask lets Python run the exact
// Ratcliff/Obershelp ratio only for candidates that can reach its threshold.
NOAH_NATIVE_EXPORT std::int32_t noah_index_fuzzy_prefilter_utf8(
    const char* query_utf8,
    std::int32_t query_bytes,
    const char* candidates_utf8,
    std::int32_t candidates_bytes,
    const std::int32_t* offsets,
    const std::int32_t* lengths,
    std::int32_t candidate_count,
    double min_length_ratio,
    double min_ratio,
    std::uint8_t* out_mask,
    std::int32_t output_capacity
) noexcept {
    if (query_bytes < 0 || candidates_bytes < 0 || candidate_count < 0 ||
        output_capacity < candidate_count ||
        (query_bytes > 0 && !query_utf8) ||
        (candidates_bytes > 0 && !candidates_utf8) ||
        (candidate_count > 0 && (!offsets || !lengths || !out_mask)) ||
        !std::isfinite(min_length_ratio) || !std::isfinite(min_ratio) ||
        min_length_ratio < 0.0 || min_length_ratio > 1.0 ||
        min_ratio < 0.0 || min_ratio > 1.0) {
        return -1;
    }
    if (candidate_count == 0) return 0;

    try {
        const std::string_view query_bytes_view = query_utf8
            ? std::string_view(query_utf8, static_cast<std::size_t>(query_bytes))
            : std::string_view{};
        const bool query_ascii = is_ascii(query_bytes_view);
        std::u32string query;
        std::size_t query_length = query_bytes_view.size();
        std::array<std::int32_t, 128> remaining_ascii_counts{};
        std::unordered_map<char32_t, std::int32_t> remaining_counts;
        if (query_ascii) {
            for (const unsigned char codepoint : query_bytes_view) {
                ++remaining_ascii_counts[codepoint];
            }
        } else {
            if (!decode_utf8(query_bytes_view, query)) return -1;
            query_length = query.size();
            remaining_counts.reserve(query.size());
            for (const char32_t codepoint : query) ++remaining_counts[codepoint];
        }
        std::vector<char32_t> matched_codepoints;
        matched_codepoints.reserve(query_length);

        std::u32string candidate;
        for (std::int32_t index = 0; index < candidate_count; ++index) {
            const std::int32_t offset = offsets[index];
            const std::int32_t length = lengths[index];
            if (offset < 0 || length < 0 ||
                static_cast<std::int64_t>(offset) + length > candidates_bytes) {
                return -1;
            }
            const std::string_view candidate_view = length > 0
                ? std::string_view(
                    candidates_utf8 + offset, static_cast<std::size_t>(length)
                )
                : std::string_view{};
            const bool candidate_ascii = is_ascii(candidate_view);
            std::size_t candidate_length = candidate_view.size();
            if (!candidate_ascii) {
                if (!decode_utf8(candidate_view, candidate)) return -1;
                candidate_length = candidate.size();
            }

            const std::size_t denominator = query_length + candidate_length;
            if (denominator == 0) {
                // SequenceMatcher treats two empty sequences as a perfect match.
                out_mask[index] = 1U;
                continue;
            }
            const double length_upper_bound =
                2.0 * static_cast<double>(std::min(query_length, candidate_length)) /
                static_cast<double>(denominator);
            if (length_upper_bound < min_length_ratio) {
                out_mask[index] = 0U;
                continue;
            }

            std::int32_t common = 0;
            matched_codepoints.clear();
            if (query_ascii) {
                const auto count_ascii = [&](unsigned char codepoint) {
                    if (codepoint < 0x80U && remaining_ascii_counts[codepoint] > 0) {
                        --remaining_ascii_counts[codepoint];
                        ++common;
                        matched_codepoints.push_back(codepoint);
                    }
                };
                if (candidate_ascii) {
                    for (const unsigned char codepoint : candidate_view) {
                        count_ascii(codepoint);
                    }
                } else {
                    for (const char32_t codepoint : candidate) {
                        if (codepoint < 0x80U) {
                            count_ascii(static_cast<unsigned char>(codepoint));
                        }
                    }
                }
            } else {
                const auto count_unicode = [&](char32_t codepoint) {
                    const auto found = remaining_counts.find(codepoint);
                    if (found != remaining_counts.end() && found->second > 0) {
                        --found->second;
                        ++common;
                        matched_codepoints.push_back(codepoint);
                    }
                };
                if (candidate_ascii) {
                    for (const unsigned char codepoint : candidate_view) {
                        count_unicode(codepoint);
                    }
                } else {
                    for (const char32_t codepoint : candidate) count_unicode(codepoint);
                }
            }
            const double multiset_upper_bound =
                2.0 * static_cast<double>(common) / static_cast<double>(denominator);
            out_mask[index] = multiset_upper_bound >= min_ratio ? 1U : 0U;
            if (query_ascii) {
                for (const char32_t codepoint : matched_codepoints) {
                    ++remaining_ascii_counts[static_cast<unsigned char>(codepoint)];
                }
            } else {
                for (const char32_t codepoint : matched_codepoints) {
                    ++remaining_counts.find(codepoint)->second;
                }
            }
        }
        return candidate_count;
    } catch (...) {
        // Optional C ABI operation: fall back to Python rather than throwing.
        return -1;
    }
}

NOAH_NATIVE_EXPORT std::int64_t noah_index_count_files(
    const char* root_utf8,
    std::int32_t max_depth
) noexcept {
    if (!root_utf8 || !*root_utf8) return -1;
    try {
        std::error_code ec;
        const fs::path root = fs::u8path(root_utf8);
        if (!fs::exists(root, ec) || ec || !fs::is_directory(root, ec) || ec) return -1;

        std::int64_t total = 0;
        fs::recursive_directory_iterator it(
            root,
            fs::directory_options::skip_permission_denied,
            ec
        );
        if (ec) return -1;
        const fs::recursive_directory_iterator end;
        for (; it != end; it.increment(ec)) {
            if (ec) {
                ec.clear();
                continue;
            }

            const fs::directory_entry& ent = *it;
            std::error_code type_ec;
            if (ent.is_directory(type_ec)) {
                if (type_ec) continue;
                const std::u8string filename = ent.path().filename().u8string();
                // Python's os.walk fallback counts files at max_depth, but
                // does not descend into directories at that depth.
                if (is_ignored_dir(filename) ||
                    (max_depth > 0 && it.depth() >= max_depth)) {
                    it.disable_recursion_pending();
                }
                continue;
            }
            if (type_ec) continue;
            if (ent.is_regular_file(type_ec) && !type_ec) ++total;
        }
        return total;
    } catch (...) {
        // Exceptions must not cross the optional C ABI boundary.
        return -1;
    }
}
