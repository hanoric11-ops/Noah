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

namespace {

struct MatchBlock {
    std::size_t a = 0;
    std::size_t b = 0;
    std::size_t size = 0;
};

MatchBlock find_longest_match(
    const std::vector<char32_t>& a,
    const std::vector<char32_t>& b,
    std::size_t alo, std::size_t ahi,
    std::size_t blo, std::size_t bhi
) {
    MatchBlock best;
    if (alo >= ahi || blo >= bhi) return best;

    // Length of current run of matches ending at b[j-1].
    std::vector<std::size_t> prev(bhi - blo, 0);
    std::vector<std::size_t> cur(bhi - blo, 0);

    for (std::size_t i = alo; i < ahi; ++i) {
        const char32_t ca = a[i];
        std::fill(cur.begin(), cur.end(), 0);
        for (std::size_t j = blo; j < bhi; ++j) {
            if (ca != b[j]) continue;
            const std::size_t k = (i == alo || j == blo) ? 1 : (prev[j - blo - 1] + 1);
            cur[j - blo] = k;
            if (k > best.size) {
                best.a = i + 1 - k;
                best.b = j + 1 - k;
                best.size = k;
            }
        }
        prev.swap(cur);
    }
    return best;
}

std::size_t matching_blocks_sum(
    const std::vector<char32_t>& a,
    const std::vector<char32_t>& b,
    std::size_t alo, std::size_t ahi,
    std::size_t blo, std::size_t bhi
) {
    const MatchBlock m = find_longest_match(a, b, alo, ahi, blo, bhi);
    if (m.size == 0) return 0;
    std::size_t total = m.size;
    if (alo < m.a && blo < m.b) {
        total += matching_blocks_sum(a, b, alo, m.a, blo, m.b);
    }
    const std::size_t a_end = m.a + m.size;
    const std::size_t b_end = m.b + m.size;
    if (a_end < ahi && b_end < bhi) {
        total += matching_blocks_sum(a, b, a_end, ahi, b_end, bhi);
    }
    return total;
}

std::vector<char32_t> to_codepoints(const std::string_view bytes) {
    std::vector<char32_t> out;
    out.reserve(bytes.size());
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
            // Invalid byte: treat as a single opaque codepoint to keep deterministic.
            out.push_back(static_cast<char32_t>(0xFFFD));
            i += 1;
            continue;
        }
        if (i + width > bytes.size()) {
            out.push_back(static_cast<char32_t>(0xFFFD));
            i += 1;
            continue;
        }
        bool ok = true;
        for (std::size_t offset = 1; offset < width; ++offset) {
            const auto next = static_cast<unsigned char>(bytes[i + offset]);
            if ((next & 0xC0U) != 0x80U) { ok = false; break; }
            codepoint = (codepoint << 6U) | (next & 0x3FU);
        }
        if (!ok) {
            out.push_back(static_cast<char32_t>(0xFFFD));
            i += 1;
            continue;
        }
        if ((width == 2 && codepoint < 0x80U) ||
            (width == 3 && codepoint < 0x800U) ||
            (width == 4 && codepoint < 0x10000U) ||
            (codepoint >= 0xD800U && codepoint <= 0xDFFFU) ||
            codepoint > 0x10FFFFU) {
            out.push_back(static_cast<char32_t>(0xFFFD));
            i += 1;
            continue;
        }
        out.push_back(codepoint);
        i += width;
    }
    return out;
}

}  // namespace

// Ratcliff-Obershelp similarity ratio (equivalent to difflib.SequenceMatcher.ratio()
// when autojunk has no effect, which holds for short strings < 200 chars).
// Returns ratio in [0.0, 1.0], or -1.0 on invalid input.
NOAH_NATIVE_EXPORT double noah_index_fuzzy_ratio_utf8(
    const char* a_utf8, std::int32_t a_bytes,
    const char* b_utf8, std::int32_t b_bytes
) noexcept {
    if (a_bytes < 0 || b_bytes < 0) return -1.0;
    if ((a_bytes > 0 && !a_utf8) || (b_bytes > 0 && !b_utf8)) return -1.0;
    try {
        const std::string_view a_view = a_utf8 ? std::string_view(a_utf8, static_cast<std::size_t>(a_bytes)) : std::string_view{};
        const std::string_view b_view = b_utf8 ? std::string_view(b_utf8, static_cast<std::size_t>(b_bytes)) : std::string_view{};
        const std::vector<char32_t> a = to_codepoints(a_view);
        const std::vector<char32_t> b = to_codepoints(b_view);
        const std::size_t total = a.size() + b.size();
        if (total == 0) return 1.0;
        const std::size_t matches = matching_blocks_sum(a, b, 0, a.size(), 0, b.size());
        return 2.0 * static_cast<double>(matches) / static_cast<double>(total);
    } catch (...) {
        return -1.0;
    }
}

// Batch Ratcliff-Obershelp ratio for multiple candidates against one query.
// Writes one ratio per candidate into out_ratios (or -1.0 for invalid candidate).
// Returns candidate_count on success, -1 on invalid args.
NOAH_NATIVE_EXPORT std::int32_t noah_index_fuzzy_ratio_batch_utf8(
    const char* query_utf8, std::int32_t query_bytes,
    const char* candidates_utf8, std::int32_t candidates_bytes,
    const std::int32_t* offsets, const std::int32_t* lengths, std::int32_t candidate_count,
    double* out_ratios, std::int32_t out_cap
) noexcept {
    if (query_bytes < 0 || candidates_bytes < 0 || candidate_count < 0 || out_cap < 0) return -1;
    if (candidate_count == 0) return 0;
    if (!query_utf8 && query_bytes > 0) return -1;
    if (!candidates_utf8 && candidates_bytes > 0) return -1;
    if (!offsets || !lengths || !out_ratios) return -1;
    if (out_cap < candidate_count) return -1;
    try {
        const std::string_view q_view = query_utf8 ? std::string_view(query_utf8, static_cast<std::size_t>(query_bytes)) : std::string_view{};
        const std::vector<char32_t> q = to_codepoints(q_view);
        const std::size_t q_total = q.size();
        for (std::int32_t i = 0; i < candidate_count; ++i) {
            const std::int32_t off = offsets[i];
            const std::int32_t len = lengths[i];
            if (off < 0 || len < 0 || off > candidates_bytes || len > candidates_bytes - off) {
                out_ratios[i] = -1.0;
                continue;
            }
            const std::string_view c_view(candidates_utf8 + off, static_cast<std::size_t>(len));
            const std::vector<char32_t> c = to_codepoints(c_view);
            const std::size_t total = q_total + c.size();
            if (total == 0) {
                out_ratios[i] = 1.0;
                continue;
            }
            const std::size_t matches = matching_blocks_sum(q, c, 0, q.size(), 0, c.size());
            out_ratios[i] = 2.0 * static_cast<double>(matches) / static_cast<double>(total);
        }
        return candidate_count;
    } catch (...) {
        return -1;
    }
}

// Combined fuzzy prefilter + exact ratio in one batch pass.
// For each candidate: -2.0 = filtered out by upper bound, -1.0 = invalid,
// >=0.0 = exact Ratcliff-Obershelp ratio (candidate passed upper bound).
// This avoids a second Python/ctypes pass for rejected candidates.
NOAH_NATIVE_EXPORT std::int32_t noah_index_fuzzy_score_batch_utf8(
    const char* query_utf8, std::int32_t query_bytes,
    const char* candidates_utf8, std::int32_t candidates_bytes,
    const std::int32_t* offsets, const std::int32_t* lengths, std::int32_t candidate_count,
    double min_length_ratio, double min_ratio,
    double* out_ratios, std::int32_t out_cap
) noexcept {
    if (query_bytes < 0 || candidates_bytes < 0 || candidate_count < 0 ||
        out_cap < candidate_count ||
        (query_bytes > 0 && !query_utf8) ||
        (candidates_bytes > 0 && !candidates_utf8) ||
        (candidate_count > 0 && (!offsets || !lengths || !out_ratios)) ||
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
        std::u32string query_u32;
        std::vector<char32_t> query_cp;
        std::size_t query_length = query_bytes_view.size();
        std::array<std::int32_t, 128> remaining_ascii_counts{};
        std::unordered_map<char32_t, std::int32_t> remaining_counts;
        if (query_ascii) {
            for (const unsigned char codepoint : query_bytes_view) {
                ++remaining_ascii_counts[codepoint];
            }
        } else {
            if (!decode_utf8(query_bytes_view, query_u32)) return -1;
            query_length = query_u32.size();
            remaining_counts.reserve(query_u32.size());
            for (const char32_t codepoint : query_u32) ++remaining_counts[codepoint];
        }
        std::vector<char32_t> matched_codepoints;
        matched_codepoints.reserve(query_length);
        bool query_cp_ready = false;

        auto ensure_query_cp = [&]() {
            if (query_cp_ready) return;
            query_cp.clear();
            query_cp.reserve(query_length);
            if (query_ascii) {
                for (const unsigned char c : query_bytes_view) query_cp.push_back(static_cast<char32_t>(c));
            } else {
                query_cp.assign(query_u32.begin(), query_u32.end());
            }
            query_cp_ready = true;
        };

        std::u32string candidate_u32;
        for (std::int32_t index = 0; index < candidate_count; ++index) {
            const std::int32_t offset = offsets[index];
            const std::int32_t length = lengths[index];
            if (offset < 0 || length < 0 ||
                static_cast<std::int64_t>(offset) + length > candidates_bytes) {
                out_ratios[index] = -1.0;
                continue;
            }
            const std::string_view candidate_view = length > 0
                ? std::string_view(candidates_utf8 + offset, static_cast<std::size_t>(length))
                : std::string_view{};
            const bool candidate_ascii = is_ascii(candidate_view);
            std::size_t candidate_length = candidate_view.size();
            if (!candidate_ascii) {
                if (!decode_utf8(candidate_view, candidate_u32)) {
                    out_ratios[index] = -1.0;
                    continue;
                }
                candidate_length = candidate_u32.size();
            }

            const std::size_t denominator = query_length + candidate_length;
            if (denominator == 0) {
                out_ratios[index] = 1.0;
                continue;
            }
            const double length_upper_bound =
                2.0 * static_cast<double>(std::min(query_length, candidate_length)) /
                static_cast<double>(denominator);
            if (length_upper_bound < min_length_ratio) {
                out_ratios[index] = -2.0;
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
                    for (const unsigned char codepoint : candidate_view) count_ascii(codepoint);
                } else {
                    for (const char32_t codepoint : candidate_u32) {
                        if (codepoint < 0x80U) count_ascii(static_cast<unsigned char>(codepoint));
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
                    for (const unsigned char codepoint : candidate_view) count_unicode(codepoint);
                } else {
                    for (const char32_t codepoint : candidate_u32) count_unicode(codepoint);
                }
            }
            const double multiset_upper_bound =
                2.0 * static_cast<double>(common) / static_cast<double>(denominator);

            // Restore query counts before any continue/ratio compute.
            if (query_ascii) {
                for (const char32_t codepoint : matched_codepoints) {
                    ++remaining_ascii_counts[static_cast<unsigned char>(codepoint)];
                }
            } else {
                for (const char32_t codepoint : matched_codepoints) {
                    ++remaining_counts.find(codepoint)->second;
                }
            }

            if (multiset_upper_bound < min_ratio) {
                out_ratios[index] = -2.0;
                continue;
            }

            // Passed upper bound: compute exact Ratcliff-Obershelp ratio.
            ensure_query_cp();
            std::vector<char32_t> cand_cp;
            cand_cp.reserve(candidate_length);
            if (candidate_ascii) {
                for (const unsigned char c : candidate_view) cand_cp.push_back(static_cast<char32_t>(c));
            } else {
                cand_cp.assign(candidate_u32.begin(), candidate_u32.end());
            }
            const std::size_t matches = matching_blocks_sum(query_cp, cand_cp, 0, query_cp.size(), 0, cand_cp.size());
            out_ratios[index] = 2.0 * static_cast<double>(matches) / static_cast<double>(denominator);
        }
        return candidate_count;
    } catch (...) {
        return -1;
    }
}

// Per-row fuzzy score for file search: for each row (name_lower, ext_lower)
// computes best ratio among (base=name without ext, name_lower). This avoids
// building 2*N Python candidate strings in the hot fuzzy scan path.
// Returns per-row ratio: >=0.0 exact ratio, -2.0 filtered by upper bound,
// -1.0 invalid row. Return value: row_count on success, -1 on invalid args.
NOAH_NATIVE_EXPORT std::int32_t noah_index_fuzzy_score_rows_utf8(
    const char* query_utf8, std::int32_t query_bytes,
    const char* names_utf8, std::int32_t names_bytes,
    const std::int32_t* name_offsets, const std::int32_t* name_lengths,
    const char* exts_utf8, std::int32_t exts_bytes,
    const std::int32_t* ext_offsets, const std::int32_t* ext_lengths,
    std::int32_t row_count,
    double min_length_ratio, double min_ratio,
    double* out_ratios, std::int32_t out_cap
) noexcept {
    if (query_bytes < 0 || names_bytes < 0 || exts_bytes < 0 || row_count < 0 ||
        out_cap < row_count ||
        (query_bytes > 0 && !query_utf8) ||
        (names_bytes > 0 && !names_utf8) ||
        (exts_bytes > 0 && !exts_utf8) ||
        (row_count > 0 && (!name_offsets || !name_lengths || !ext_offsets || !ext_lengths || !out_ratios)) ||
        !std::isfinite(min_length_ratio) || !std::isfinite(min_ratio) ||
        min_length_ratio < 0.0 || min_length_ratio > 1.0 ||
        min_ratio < 0.0 || min_ratio > 1.0) {
        return -1;
    }
    if (row_count == 0) return 0;

    try {
        const std::string_view query_bytes_view = query_utf8
            ? std::string_view(query_utf8, static_cast<std::size_t>(query_bytes))
            : std::string_view{};
        const bool query_ascii = is_ascii(query_bytes_view);
        std::u32string query_u32;
        std::vector<char32_t> query_cp;
        std::size_t query_length = query_bytes_view.size();
        std::array<std::int32_t, 128> remaining_ascii_counts{};
        std::unordered_map<char32_t, std::int32_t> remaining_counts;
        if (query_ascii) {
            for (const unsigned char codepoint : query_bytes_view) {
                ++remaining_ascii_counts[codepoint];
            }
        } else {
            if (!decode_utf8(query_bytes_view, query_u32)) return -1;
            query_length = query_u32.size();
            remaining_counts.reserve(query_u32.size());
            for (const char32_t codepoint : query_u32) ++remaining_counts[codepoint];
        }
        std::vector<char32_t> matched_codepoints;
        matched_codepoints.reserve(query_length);
        bool query_cp_ready = false;

        auto ensure_query_cp = [&]() {
            if (query_cp_ready) return;
            query_cp.clear();
            query_cp.reserve(query_length);
            if (query_ascii) {
                for (const unsigned char c : query_bytes_view) query_cp.push_back(static_cast<char32_t>(c));
            } else {
                query_cp.assign(query_u32.begin(), query_u32.end());
            }
            query_cp_ready = true;
        };

        std::u32string candidate_u32;

        auto score_candidate = [&](std::string_view candidate_view) -> double {
            const bool candidate_ascii = is_ascii(candidate_view);
            std::size_t candidate_length = candidate_view.size();
            if (!candidate_ascii) {
                if (!decode_utf8(candidate_view, candidate_u32)) return -1.0;
                candidate_length = candidate_u32.size();
            }

            const std::size_t denominator = query_length + candidate_length;
            if (denominator == 0) return 1.0;
            const double length_upper_bound =
                2.0 * static_cast<double>(std::min(query_length, candidate_length)) /
                static_cast<double>(denominator);
            if (length_upper_bound < min_length_ratio) return -2.0;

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
                    for (const unsigned char codepoint : candidate_view) count_ascii(codepoint);
                } else {
                    for (const char32_t codepoint : candidate_u32) {
                        if (codepoint < 0x80U) count_ascii(static_cast<unsigned char>(codepoint));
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
                    for (const unsigned char codepoint : candidate_view) count_unicode(codepoint);
                } else {
                    for (const char32_t codepoint : candidate_u32) count_unicode(codepoint);
                }
            }
            const double multiset_upper_bound =
                2.0 * static_cast<double>(common) / static_cast<double>(denominator);

            // Restore query counts before any continue/ratio compute.
            if (query_ascii) {
                for (const char32_t codepoint : matched_codepoints) {
                    ++remaining_ascii_counts[static_cast<unsigned char>(codepoint)];
                }
            } else {
                for (const char32_t codepoint : matched_codepoints) {
                    ++remaining_counts.find(codepoint)->second;
                }
            }

            if (multiset_upper_bound < min_ratio) return -2.0;

            // Passed upper bound: compute exact Ratcliff-Obershelp ratio.
            ensure_query_cp();
            std::vector<char32_t> cand_cp;
            cand_cp.reserve(candidate_length);
            if (candidate_ascii) {
                for (const unsigned char c : candidate_view) cand_cp.push_back(static_cast<char32_t>(c));
            } else {
                cand_cp.assign(candidate_u32.begin(), candidate_u32.end());
            }
            const std::size_t matches = matching_blocks_sum(query_cp, cand_cp, 0, query_cp.size(), 0, cand_cp.size());
            return 2.0 * static_cast<double>(matches) / static_cast<double>(denominator);
        };

        for (std::int32_t index = 0; index < row_count; ++index) {
            const std::int32_t noff = name_offsets[index];
            const std::int32_t nlen = name_lengths[index];
            const std::int32_t eoff = ext_offsets[index];
            const std::int32_t elen = ext_lengths[index];
            if (noff < 0 || nlen < 0 || static_cast<std::int64_t>(noff) + nlen > names_bytes ||
                eoff < 0 || elen < 0 || static_cast<std::int64_t>(eoff) + elen > exts_bytes) {
                out_ratios[index] = -1.0;
                continue;
            }
            const std::string_view name_view = nlen > 0
                ? std::string_view(names_utf8 + noff, static_cast<std::size_t>(nlen))
                : std::string_view{};
            const std::string_view ext_view = elen > 0
                ? std::string_view(exts_utf8 + eoff, static_cast<std::size_t>(elen))
                : std::string_view{};

            std::string_view base_view = name_view;
            if (!ext_view.empty() && name_view.size() >= ext_view.size() &&
                name_view.substr(name_view.size() - ext_view.size()) == ext_view) {
                base_view = name_view.substr(0, name_view.size() - ext_view.size());
            }

            const double base_score = score_candidate(base_view);
            if (base_score >= min_ratio) {
                out_ratios[index] = base_score;
                continue;
            }
            // If base was invalid (-1) or just below threshold, still try full name.
            if (base_view.size() == name_view.size()) {
                out_ratios[index] = base_score;
                continue;
            }
            const double name_score = score_candidate(name_view);
            // Prefer a real match; else preserve -2 if both filtered, or -1 if invalid.
            if (name_score >= min_ratio) {
                out_ratios[index] = name_score;
            } else if (base_score >= 0.0) {
                out_ratios[index] = base_score; // better than -2
            } else if (name_score >= 0.0) {
                out_ratios[index] = name_score;
            } else if (base_score == -1.0 || name_score == -1.0) {
                out_ratios[index] = -1.0;
            } else {
                out_ratios[index] = -2.0;
            }
        }
        return row_count;
    } catch (...) {
        return -1;
    }
}

// Filter rows by fuzzy match (same scoring as fuzzy_score_rows) and return
// matching row indices in order. If out_fallback_needed is non-NULL it is set
// to 1 when any row could not be scored natively (caller should fall back to
// the Python path for this chunk), else 0.
// Returns number of matched indices written (>=0), or -1 on invalid args.
NOAH_NATIVE_EXPORT std::int32_t noah_index_fuzzy_match_rows_utf8(
    const char* query_utf8, std::int32_t query_bytes,
    const char* names_utf8, std::int32_t names_bytes,
    const std::int32_t* name_offsets, const std::int32_t* name_lengths,
    const char* exts_utf8, std::int32_t exts_bytes,
    const std::int32_t* ext_offsets, const std::int32_t* ext_lengths,
    std::int32_t row_count,
    double min_length_ratio, double min_ratio,
    std::int32_t limit,
    std::int32_t* out_indices, std::int32_t out_cap,
    std::int32_t* out_fallback_needed
) noexcept {
    if (out_fallback_needed) *out_fallback_needed = 0;
    if (query_bytes < 0 || names_bytes < 0 || exts_bytes < 0 || row_count < 0 ||
        limit < 0 || out_cap < 0 ||
        (query_bytes > 0 && !query_utf8) ||
        (names_bytes > 0 && !names_utf8) ||
        (exts_bytes > 0 && !exts_utf8) ||
        (row_count > 0 && (!name_offsets || !name_lengths || !ext_offsets || !ext_lengths)) ||
        (limit > 0 && !out_indices) ||
        !std::isfinite(min_length_ratio) || !std::isfinite(min_ratio) ||
        min_length_ratio < 0.0 || min_length_ratio > 1.0 ||
        min_ratio < 0.0 || min_ratio > 1.0) {
        return -1;
    }
    if (row_count == 0 || limit == 0) return 0;

    try {
        const std::string_view query_bytes_view = query_utf8
            ? std::string_view(query_utf8, static_cast<std::size_t>(query_bytes))
            : std::string_view{};
        const bool query_ascii = is_ascii(query_bytes_view);
        std::u32string query_u32;
        std::vector<char32_t> query_cp;
        std::size_t query_length = query_bytes_view.size();
        std::array<std::int32_t, 128> remaining_ascii_counts{};
        std::unordered_map<char32_t, std::int32_t> remaining_counts;
        if (query_ascii) {
            for (const unsigned char codepoint : query_bytes_view) {
                ++remaining_ascii_counts[codepoint];
            }
        } else {
            if (!decode_utf8(query_bytes_view, query_u32)) return -1;
            query_length = query_u32.size();
            remaining_counts.reserve(query_u32.size());
            for (const char32_t codepoint : query_u32) ++remaining_counts[codepoint];
        }
        std::vector<char32_t> matched_codepoints;
        matched_codepoints.reserve(query_length);
        bool query_cp_ready = false;

        auto ensure_query_cp = [&]() {
            if (query_cp_ready) return;
            query_cp.clear();
            query_cp.reserve(query_length);
            if (query_ascii) {
                for (const unsigned char c : query_bytes_view) query_cp.push_back(static_cast<char32_t>(c));
            } else {
                query_cp.assign(query_u32.begin(), query_u32.end());
            }
            query_cp_ready = true;
        };

        std::u32string candidate_u32;
        auto score_candidate = [&](std::string_view candidate_view) -> double {
            const bool candidate_ascii = is_ascii(candidate_view);
            std::size_t candidate_length = candidate_view.size();
            if (!candidate_ascii) {
                if (!decode_utf8(candidate_view, candidate_u32)) return -1.0;
                candidate_length = candidate_u32.size();
            }
            const std::size_t denominator = query_length + candidate_length;
            if (denominator == 0) return 1.0;
            const double length_upper_bound =
                2.0 * static_cast<double>(std::min(query_length, candidate_length)) /
                static_cast<double>(denominator);
            if (length_upper_bound < min_length_ratio) return -2.0;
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
                    for (const unsigned char codepoint : candidate_view) count_ascii(codepoint);
                } else {
                    for (const char32_t codepoint : candidate_u32) {
                        if (codepoint < 0x80U) count_ascii(static_cast<unsigned char>(codepoint));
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
                    for (const unsigned char codepoint : candidate_view) count_unicode(codepoint);
                } else {
                    for (const char32_t codepoint : candidate_u32) count_unicode(codepoint);
                }
            }
            const double multiset_upper_bound =
                2.0 * static_cast<double>(common) / static_cast<double>(denominator);
            if (query_ascii) {
                for (const char32_t codepoint : matched_codepoints) {
                    ++remaining_ascii_counts[static_cast<unsigned char>(codepoint)];
                }
            } else {
                for (const char32_t codepoint : matched_codepoints) {
                    ++remaining_counts.find(codepoint)->second;
                }
            }
            if (multiset_upper_bound < min_ratio) return -2.0;
            ensure_query_cp();
            std::vector<char32_t> cand_cp;
            cand_cp.reserve(candidate_length);
            if (candidate_ascii) {
                for (const unsigned char c : candidate_view) cand_cp.push_back(static_cast<char32_t>(c));
            } else {
                cand_cp.assign(candidate_u32.begin(), candidate_u32.end());
            }
            const std::size_t matches = matching_blocks_sum(query_cp, cand_cp, 0, query_cp.size(), 0, cand_cp.size());
            return 2.0 * static_cast<double>(matches) / static_cast<double>(denominator);
        };

        std::int32_t match_count = 0;
        const std::int32_t max_out = std::min(limit, out_cap);
        for (std::int32_t index = 0; index < row_count; ++index) {
            if (match_count >= max_out) break;
            const std::int32_t noff = name_offsets[index];
            const std::int32_t nlen = name_lengths[index];
            const std::int32_t eoff = ext_offsets[index];
            const std::int32_t elen = ext_lengths[index];
            if (noff < 0 || nlen < 0 || static_cast<std::int64_t>(noff) + nlen > names_bytes ||
                eoff < 0 || elen < 0 || static_cast<std::int64_t>(eoff) + elen > exts_bytes) {
                if (out_fallback_needed) *out_fallback_needed = 1;
                continue;
            }
            const std::string_view name_view = nlen > 0
                ? std::string_view(names_utf8 + noff, static_cast<std::size_t>(nlen))
                : std::string_view{};
            const std::string_view ext_view = elen > 0
                ? std::string_view(exts_utf8 + eoff, static_cast<std::size_t>(elen))
                : std::string_view{};
            std::string_view base_view = name_view;
            if (!ext_view.empty() && name_view.size() >= ext_view.size() &&
                name_view.substr(name_view.size() - ext_view.size()) == ext_view) {
                base_view = name_view.substr(0, name_view.size() - ext_view.size());
            }

            const double base_score = score_candidate(base_view);
            if (base_score >= min_ratio) {
                out_indices[match_count++] = index;
                continue;
            }
            if (base_view.size() == name_view.size()) {
                if (base_score == -1.0 && out_fallback_needed) *out_fallback_needed = 1;
                continue;
            }
            const double name_score = score_candidate(name_view);
            if (name_score >= min_ratio) {
                out_indices[match_count++] = index;
            } else if ((base_score == -1.0 || name_score == -1.0) && out_fallback_needed) {
                *out_fallback_needed = 1;
            }
        }
        return match_count;
    } catch (...) {
        return -1;
    }
}

// Batch name-match bonus for file search ranking.
// For each candidate name (already lowercased/normalized UTF-8), returns:
// 40 = exact match, 25 = prefix match, 12 = word-boundary substring, 0 = none.
// Returns candidate_count on success, -1 on invalid args.
NOAH_NATIVE_EXPORT std::int32_t noah_index_name_match_bonus_batch_utf8(
    const char* query_utf8, std::int32_t query_bytes,
    const char* candidates_utf8, std::int32_t candidates_bytes,
    const std::int32_t* offsets, const std::int32_t* lengths, std::int32_t candidate_count,
    std::int32_t* out_scores, std::int32_t out_cap
) noexcept {
    if (query_bytes < 0 || candidates_bytes < 0 || candidate_count < 0 || out_cap < 0) return -1;
    if (candidate_count == 0) return 0;
    if (!query_utf8 && query_bytes > 0) return -1;
    if (!candidates_utf8 && candidates_bytes > 0) return -1;
    if (!offsets || !lengths || !out_scores) return -1;
    if (out_cap < candidate_count) return -1;
    try {
        const std::string_view q = query_utf8 ? std::string_view(query_utf8, static_cast<std::size_t>(query_bytes)) : std::string_view{};
        for (std::int32_t i = 0; i < candidate_count; ++i) {
            const std::int32_t off = offsets[i];
            const std::int32_t len = lengths[i];
            if (off < 0 || len < 0 || off > candidates_bytes || len > candidates_bytes - off) {
                out_scores[i] = 0;
                continue;
            }
            const std::string_view name(candidates_utf8 + off, static_cast<std::size_t>(len));
            std::int32_t bonus = 0;
            if (name == q) {
                bonus = 40;
            } else if (!q.empty() && name.size() >= q.size() && name.substr(0, q.size()) == q) {
                bonus = 25;
            } else if (!q.empty()) {
                // Word boundary: " {q}" appears in " {name}" (matches Python logic)
                // Build check without allocating by scanning.
                bool found = false;
                // Check beginning (index 0) - name starts with q already handled; but word boundary at start means " q" in " name" => name starts with q
                // Actually Python does: f" {q_low}" in f" {nl}"
                // So match at position 0 of name means " " + name has " " + q at pos 0.
                if (name.size() + 1 >= q.size() + 1) {
                    // simulate " " + name
                    // position 0: space vs space, then q vs name...
                    // so " " + q is prefix of " " + name iff q is prefix of name (already handled)
                    // other positions: space at pos p+1 in " "+name corresponds to space before name[p]
                    for (std::size_t p = 0; p < name.size(); ++p) {
                        if (name[p] == ' ') {
                            // check if q matches starting at p+1
                            if (p + 1 + q.size() <= name.size() && name.substr(p + 1, q.size()) == q) {
                                found = true;
                                break;
                            }
                        }
                    }
                }
                if (found) bonus = 12;
            }
            out_scores[i] = bonus;
        }
        return candidate_count;
    } catch (...) {
        return -1;
    }
}

// Combined search score: base_score + name_match_bonus for each candidate.
// Same bonus logic as noah_index_name_match_bonus_batch_utf8.
NOAH_NATIVE_EXPORT std::int32_t noah_index_score_search_rows_utf8(
    const char* query_utf8, std::int32_t query_bytes,
    const char* candidates_utf8, std::int32_t candidates_bytes,
    const std::int32_t* offsets, const std::int32_t* lengths, std::int32_t candidate_count,
    std::int32_t base_score,
    std::int32_t* out_scores, std::int32_t out_cap
) noexcept {
    if (query_bytes < 0 || candidates_bytes < 0 || candidate_count < 0 || out_cap < 0) return -1;
    if (candidate_count == 0) return 0;
    if (!query_utf8 && query_bytes > 0) return -1;
    if (!candidates_utf8 && candidates_bytes > 0) return -1;
    if (!offsets || !lengths || !out_scores) return -1;
    if (out_cap < candidate_count) return -1;
    try {
        const std::string_view q = query_utf8 ? std::string_view(query_utf8, static_cast<std::size_t>(query_bytes)) : std::string_view{};
        for (std::int32_t i = 0; i < candidate_count; ++i) {
            const std::int32_t off = offsets[i];
            const std::int32_t len = lengths[i];
            if (off < 0 || len < 0 || off > candidates_bytes || len > candidates_bytes - off) {
                out_scores[i] = base_score;
                continue;
            }
            const std::string_view name(candidates_utf8 + off, static_cast<std::size_t>(len));
            std::int32_t bonus = 0;
            if (name == q) {
                bonus = 40;
            } else if (!q.empty() && name.size() >= q.size() && name.substr(0, q.size()) == q) {
                bonus = 25;
            } else if (!q.empty()) {
                bool found = false;
                for (std::size_t p = 0; p < name.size(); ++p) {
                    if (name[p] == ' ') {
                        if (p + 1 + q.size() <= name.size() && name.substr(p + 1, q.size()) == q) {
                            found = true;
                            break;
                        }
                    }
                }
                if (found) bonus = 12;
            }
            out_scores[i] = base_score + bonus;
        }
        return candidate_count;
    } catch (...) {
        return -1;
    }
}

// Score search rows and return top-k indices by score desc (stable by index).
// out_indices/out_scores receive top_k results (or fewer).
NOAH_NATIVE_EXPORT std::int32_t noah_index_score_search_rows_topk_utf8(
    const char* query_utf8, std::int32_t query_bytes,
    const char* candidates_utf8, std::int32_t candidates_bytes,
    const std::int32_t* offsets, const std::int32_t* lengths, std::int32_t candidate_count,
    std::int32_t base_score,
    std::int32_t top_k,
    std::int32_t* out_indices, std::int32_t* out_scores, std::int32_t out_cap
) noexcept {
    if (query_bytes < 0 || candidates_bytes < 0 || candidate_count < 0 || out_cap < 0 || top_k < 0) return -1;
    if (!query_utf8 && query_bytes > 0) return -1;
    if (!candidates_utf8 && candidates_bytes > 0) return -1;
    if (candidate_count > 0 && (!offsets || !lengths)) return -1;
    if (top_k > out_cap) top_k = out_cap;
    if (candidate_count == 0 || top_k == 0) return 0;
    if (!out_indices || !out_scores) return -1;
    try {
        const std::string_view q = query_utf8 ? std::string_view(query_utf8, static_cast<std::size_t>(query_bytes)) : std::string_view{};
        std::vector<std::pair<std::int32_t, std::int32_t>> scored;
        scored.reserve(static_cast<std::size_t>(candidate_count));
        for (std::int32_t i = 0; i < candidate_count; ++i) {
            const std::int32_t off = offsets[i];
            const std::int32_t len = lengths[i];
            std::int32_t bonus = 0;
            if (off < 0 || len < 0 || off > candidates_bytes || len > candidates_bytes - off) {
                bonus = 0;
            } else {
                const std::string_view name(candidates_utf8 + off, static_cast<std::size_t>(len));
                if (name == q) {
                    bonus = 40;
                } else if (!q.empty() && name.size() >= q.size() && name.substr(0, q.size()) == q) {
                    bonus = 25;
                } else if (!q.empty()) {
                    bool found = false;
                    for (std::size_t p = 0; p < name.size(); ++p) {
                        if (name[p] == ' ') {
                            if (p + 1 + q.size() <= name.size() && name.substr(p + 1, q.size()) == q) {
                                found = true;
                                break;
                            }
                        }
                    }
                    if (found) bonus = 12;
                }
            }
            scored.emplace_back(base_score + bonus, i);
        }
        const std::size_t k = static_cast<std::size_t>(std::min(top_k, candidate_count));
        if (k < scored.size()) {
            std::partial_sort(scored.begin(), scored.begin() + k, scored.end(),
                [](const auto& a, const auto& b) {
                    if (a.first != b.first) return a.first > b.first;
                    return a.second < b.second;
                });
        } else {
            std::sort(scored.begin(), scored.end(),
                [](const auto& a, const auto& b) {
                    if (a.first != b.first) return a.first > b.first;
                    return a.second < b.second;
                });
        }
        std::int32_t n = 0;
        for (std::size_t i = 0; i < k && n < out_cap; ++i) {
            out_indices[n] = scored[i].second;
            out_scores[n] = scored[i].first;
            ++n;
        }
        return n;
    } catch (...) {
        return -1;
    }
}

namespace {
void append_utf8(std::string& out, char32_t cp) {
    if (cp <= 0x7FU) {
        out.push_back(static_cast<char>(cp));
    } else if (cp <= 0x7FFU) {
        out.push_back(static_cast<char>(0xC0U | (cp >> 6U)));
        out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
    } else if (cp <= 0xFFFFU) {
        out.push_back(static_cast<char>(0xE0U | (cp >> 12U)));
        out.push_back(static_cast<char>(0x80U | ((cp >> 6U) & 0x3FU)));
        out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
    } else {
        out.push_back(static_cast<char>(0xF0U | (cp >> 18U)));
        out.push_back(static_cast<char>(0x80U | ((cp >> 12U) & 0x3FU)));
        out.push_back(static_cast<char>(0x80U | ((cp >> 6U) & 0x3FU)));
        out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
    }
}

// genericpath._splitext parity on bytes: returns the extension suffix (the
// empty view when Python would return none) before the caller applies [:12].
// '.' and '/' never appear inside a UTF-8 multibyte sequence, so byte-level
// rfind matches Python's codepoint-level rfind for valid UTF-8 names.
std::string_view split_ext_bytes(std::string_view p) noexcept {
    std::ptrdiff_t sep_index = -1;
    const std::size_t slash = p.rfind('/');
    if (slash != std::string_view::npos) {
        sep_index = static_cast<std::ptrdiff_t>(slash);
    }
#ifdef _WIN32
    // ntpath treats both '\\' and '/' as separators (posixpath: '/' only).
    const std::size_t bslash = p.rfind('\\');
    if (bslash != std::string_view::npos &&
        static_cast<std::ptrdiff_t>(bslash) > sep_index) {
        sep_index = static_cast<std::ptrdiff_t>(bslash);
    }
#endif
    const std::size_t dot = p.rfind('.');
    if (dot == std::string_view::npos) return {};
    const auto dot_index = static_cast<std::ptrdiff_t>(dot);
    if (dot_index <= sep_index) return {};
    std::ptrdiff_t filename_index = sep_index + 1;
    while (filename_index < dot_index) {
        if (p[static_cast<std::size_t>(filename_index)] != '.') {
            return p.substr(dot);
        }
        ++filename_index;
    }
    return {};
}

// Python's ext[:12] slices code points, not bytes.
std::string_view truncate_ext12(std::string_view ext) noexcept {
    std::size_t i = 0;
    int codepoints = 0;
    while (i < ext.size() && codepoints < 12) {
        ++i;
        ++codepoints;
        while (i < ext.size() &&
               (static_cast<unsigned char>(ext[i]) & 0xC0U) == 0x80U) {
            ++i;
        }
    }
    return ext.substr(0, i);
}

// Python str.lower() for the codepoint sets fileindex rows model: ASCII,
// Russian Cyrillic, and the Kelvin sign. replace_yo selects name_low
// (lower + Ё/ё -> е) versus dir_low (plain lower keeps ё). Returns false
// when Python's full Unicode casefold is required (caller marks the row).
bool index_row_lower(char32_t cp, bool replace_yo, char32_t& out) noexcept {
    if (cp <= 0x7FU) {
        out = (cp >= U'A' && cp <= U'Z') ? cp + (U'a' - U'A') : cp;
        return true;
    }
    if (cp >= 0x0410U && cp <= 0x042FU) {
        out = cp + 0x20U;  // А-Я -> а-я
        return true;
    }
    if (cp >= 0x0430U && cp <= 0x044FU) {
        out = cp;  // а-я unchanged
        return true;
    }
    if (cp == 0x0401U || cp == 0x0451U) {
        out = replace_yo ? 0x0435U : 0x0451U;  // Ё/ё -> е or ё
        return true;
    }
    if (cp == 0x212AU) {
        out = U'k';  // Kelvin sign -> k (Python lowercases it)
        return true;
    }
    return false;
}

std::int32_t count_nuls(const char* data, std::int32_t len) noexcept {
    std::int32_t n = 0;
    for (std::int32_t i = 0; i < len; ++i) {
        if (data[i] == '\0') ++n;
    }
    return n;
}
}  // namespace

// Prepare fileindex row fields for a batch of (name, dir) pairs:
//   name_low = name.lower().replace("ё", "е")
//   ext      = os.path.splitext(name)[1][:12]
//   dir_low  = dir.lower()
// names/dirs are NUL-separated UTF-8 blobs produced by joining exactly
// row_count strings (so the NUL count is row_count - 1, verified below);
// one native call then replaces the per-row Python normalization in the
// scan loop. Outputs use the same NUL-separated layout. out_status[i] == 1
// marks a row whose codepoints need Python's full Unicode casefold; the
// wrapper recomputes that row in Python. Returns row_count on success,
// -1 on invalid or mismatched input, -2 when an output buffer is too small.
NOAH_NATIVE_EXPORT std::int32_t noah_index_prepare_rows_utf8(
    const char* names_utf8, std::int32_t names_bytes,
    const char* dirs_utf8, std::int32_t dirs_bytes,
    std::int32_t row_count,
    char* out_names, std::int32_t out_names_cap,
    char* out_exts, std::int32_t out_exts_cap,
    char* out_dirs, std::int32_t out_dirs_cap,
    std::int32_t* out_status, std::int32_t out_status_cap
) noexcept {
    if (row_count < 0 || names_bytes < 0 || dirs_bytes < 0) return -1;
    if (row_count == 0) return 0;
    if (!out_status || out_status_cap < row_count) return -1;
    if (!out_names || !out_exts || !out_dirs) return -1;
    if (names_bytes > 0 && !names_utf8) return -1;
    if (dirs_bytes > 0 && !dirs_utf8) return -1;
    // join() of row_count strings inserts exactly row_count - 1 separators;
    // a NUL inside a row (impossible for filesystem names) is caught here.
    if (count_nuls(names_utf8, names_bytes) != row_count - 1) return -1;
    if (count_nuls(dirs_utf8, dirs_bytes) != row_count - 1) return -1;
    try {
        std::string names_out;
        std::string exts_out;
        std::string dirs_out;
        names_out.reserve(static_cast<std::size_t>(names_bytes));
        exts_out.reserve(static_cast<std::size_t>(names_bytes));
        dirs_out.reserve(static_cast<std::size_t>(dirs_bytes));
        std::int32_t name_pos = 0;
        std::int32_t dir_pos = 0;
        std::u32string decoded;
        for (std::int32_t i = 0; i < row_count; ++i) {
            const bool last = (i == row_count - 1);
            std::int32_t name_end = names_bytes;
            std::int32_t dir_end = dirs_bytes;
            if (!last) {
                const void* name_nul = std::memchr(
                    names_utf8 + name_pos, '\0',
                    static_cast<std::size_t>(names_bytes - name_pos));
                const void* dir_nul = std::memchr(
                    dirs_utf8 + dir_pos, '\0',
                    static_cast<std::size_t>(dirs_bytes - dir_pos));
                if (!name_nul || !dir_nul) return -1;
                name_end = static_cast<std::int32_t>(
                    static_cast<const char*>(name_nul) - names_utf8);
                dir_end = static_cast<std::int32_t>(
                    static_cast<const char*>(dir_nul) - dirs_utf8);
            }
            const std::string_view name(
                names_utf8 + name_pos,
                static_cast<std::size_t>(name_end - name_pos));
            const std::string_view dir(
                dirs_utf8 + dir_pos,
                static_cast<std::size_t>(dir_end - dir_pos));
            if (!last) {
                name_pos = name_end + 1;
                dir_pos = dir_end + 1;
            }

            // name_low: lower + ё->е.
            std::string name_low;
            bool name_ok = decode_utf8(name, decoded);
            if (name_ok) {
                for (const char32_t cp : decoded) {
                    char32_t norm = 0;
                    if (!index_row_lower(cp, true, norm)) {
                        name_ok = false;
                        break;
                    }
                    append_utf8(name_low, norm);
                }
            }
            if (!name_ok) name_low.assign(name);  // placeholder; Python recomputes

            // ext: splitext parity truncated to 12 code points.
            const std::string ext(truncate_ext12(split_ext_bytes(name)));

            // dir_low: plain lower (keeps ё, no е replacement).
            std::string dir_low;
            bool dir_ok = decode_utf8(dir, decoded);
            if (dir_ok) {
                for (const char32_t cp : decoded) {
                    char32_t norm = 0;
                    if (!index_row_lower(cp, false, norm)) {
                        dir_ok = false;
                        break;
                    }
                    append_utf8(dir_low, norm);
                }
            }
            if (!dir_ok) dir_low.assign(dir);

            out_status[i] = (name_ok && dir_ok) ? 0 : 1;
            if (i > 0) {
                names_out.push_back('\0');
                exts_out.push_back('\0');
                dirs_out.push_back('\0');
            }
            names_out.append(name_low);
            exts_out.append(ext);
            dirs_out.append(dir_low);
        }
        if (static_cast<std::int32_t>(names_out.size()) > out_names_cap ||
            static_cast<std::int32_t>(exts_out.size()) > out_exts_cap ||
            static_cast<std::int32_t>(dirs_out.size()) > out_dirs_cap) {
            return -2;
        }
        if (!names_out.empty()) {
            std::memcpy(out_names, names_out.data(), names_out.size());
        }
        if (!exts_out.empty()) {
            std::memcpy(out_exts, exts_out.data(), exts_out.size());
        }
        if (!dirs_out.empty()) {
            std::memcpy(out_dirs, dirs_out.data(), dirs_out.size());
        }
        return row_count;
    } catch (...) {
        // Exceptions must not cross the optional C ABI boundary.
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
