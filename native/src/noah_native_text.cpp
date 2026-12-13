// noah_native_text.cpp — Clean-room C++20 text tokenization helpers for Noah.
//
// Optional Native Core module. Provides fast UTF-8 dialogue token extraction
// matching noah.memory._dialogue_tokens semantics (lowercase, ё->е, stopwords,
// unique order, 4-char stem for tokens >= 5 chars, max 120 tokens).
#include "noah_native_abi.h"

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>
#include <string_view>
#include <unordered_set>
#include <vector>

namespace {

struct Utf8Char {
    char32_t cp = 0;
    std::uint8_t len = 0;
};

Utf8Char decode_one(const char* data, std::int32_t size, std::int32_t pos) noexcept {
    Utf8Char out;
    if (pos < 0 || pos >= size) return out;
    const auto first = static_cast<unsigned char>(data[pos]);
    if (first <= 0x7FU) {
        out.cp = first;
        out.len = 1;
        return out;
    }
    std::uint8_t width = 0;
    char32_t cp = 0;
    if (first >= 0xC2U && first <= 0xDFU) {
        cp = first & 0x1FU;
        width = 2;
    } else if (first >= 0xE0U && first <= 0xEFU) {
        cp = first & 0x0FU;
        width = 3;
    } else if (first >= 0xF0U && first <= 0xF4U) {
        cp = first & 0x07U;
        width = 4;
    } else {
        return out;
    }
    if (pos + width > size) return out;
    for (std::uint8_t i = 1; i < width; ++i) {
        const auto next = static_cast<unsigned char>(data[pos + i]);
        if ((next & 0xC0U) != 0x80U) return out;
        cp = (cp << 6U) | (next & 0x3FU);
    }
    // Reject overlong / surrogate / out-of-range.
    if ((width == 2 && cp < 0x80U) ||
        (width == 3 && cp < 0x800U) ||
        (width == 4 && cp < 0x10000U) ||
        (cp >= 0xD800U && cp <= 0xDFFFU) ||
        cp > 0x10FFFFU) {
        return out;
    }
    out.cp = cp;
    out.len = width;
    return out;
}

void append_utf8(std::string& out, char32_t cp) {
    if (cp <= 0x7FU) {
        out.push_back(static_cast<char>(cp));
    } else if (cp <= 0x7FFU) {
        out.push_back(static_cast<char>(0xC0U | ((cp >> 6U) & 0x1FU)));
        out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
    } else if (cp <= 0xFFFFU) {
        out.push_back(static_cast<char>(0xE0U | ((cp >> 12U) & 0x0FU)));
        out.push_back(static_cast<char>(0x80U | ((cp >> 6U) & 0x3FU)));
        out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
    } else {
        out.push_back(static_cast<char>(0xF0U | ((cp >> 18U) & 0x07U)));
        out.push_back(static_cast<char>(0x80U | ((cp >> 12U) & 0x3FU)));
        out.push_back(static_cast<char>(0x80U | ((cp >> 6U) & 0x3FU)));
        out.push_back(static_cast<char>(0x80U | (cp & 0x3FU)));
    }
}

char32_t normalize_cp(char32_t cp) noexcept {
    // ASCII upper -> lower
    if (cp >= U'A' && cp <= U'Z') return cp + (U'a' - U'A');
    // Cyrillic А..Я (U+0410..U+042F) -> а..я (U+0430..U+044F)
    if (cp >= 0x0410U && cp <= 0x042FU) return cp + 0x20U;
    // Ё (U+0401) -> е (U+0435), ё (U+0451) -> е
    if (cp == 0x0401U || cp == 0x0451U) return 0x0435U;
    // Kelvin sign lowercases to 'k' in Python.
    if (cp == 0x212AU) return U'k';
    return cp;
}

char32_t lowercase_cp_keep_yo(char32_t cp) noexcept {
    // ASCII upper -> lower
    if (cp >= U'A' && cp <= U'Z') return cp + (U'a' - U'A');
    // Cyrillic А..Я (U+0410..U+042F) -> а..я (U+0430..U+044F)
    if (cp >= 0x0410U && cp <= 0x042FU) return cp + 0x20U;
    // Ё (U+0401) -> ё (U+0451) (keep distinct yo, unlike dialogue token normalization)
    if (cp == 0x0401U) return 0x0451U;
    // Kelvin sign lowercases to 'k' in Python.
    if (cp == 0x212AU) return U'k';
    return cp;
}

bool is_token_cp(char32_t cp) noexcept {
    if (cp >= U'a' && cp <= U'z') return true;
    if (cp >= U'0' && cp <= U'9') return true;
    // Cyrillic а..я (U+0430..U+044F) and е is inside. ё was normalized to е.
    if (cp >= 0x0430U && cp <= 0x044FU) return true;
    return false;
}

bool is_word_cp_keep_yo(char32_t cp) noexcept {
    if (cp >= U'a' && cp <= U'z') return true;
    if (cp >= U'0' && cp <= U'9') return true;
    // Cyrillic а..я (U+0430..U+044F)
    if (cp >= 0x0430U && cp <= 0x044FU) return true;
    // ё (U+0451)
    if (cp == 0x0451U) return true;
    return false;
}

const std::unordered_set<std::string>& stopwords() {
    static const std::unordered_set<std::string> kStop = {
        // Russian
        "как","что","это","для","или","при","про","без","над","под",
        "так","вот","уже","еще","ещё","там","тут","где","кто","чем",
        "все","всё","она","они","оно","его","её","мой","твой","наш",
        "ваш","быть","был","была","были","есть","нет","да","не","на",
        "по","из","от","до","за","со","во","об","но","же","ли","бы",
        // English
        "the","and","for","with","that","this","from","are","was","you",
    };
    return kStop;
}

// Encode first `count` Unicode codepoints of `token` as UTF-8.
std::string utf8_prefix(const std::string& token, std::size_t count) {
    if (count == 0) return std::string();
    std::string out;
    out.reserve(token.size());
    std::size_t seen = 0;
    const char* data = token.data();
    const std::int32_t size = static_cast<std::int32_t>(token.size());
    std::int32_t pos = 0;
    while (pos < size && seen < count) {
        Utf8Char ch = decode_one(data, size, pos);
        if (ch.len == 0) {
            // Should not happen for normalized tokens, but keep it safe.
            out.push_back(data[pos]);
            pos += 1;
            ++seen;
            continue;
        }
        out.append(data + pos, data + pos + ch.len);
        pos += static_cast<std::int32_t>(ch.len);
        ++seen;
    }
    return out;
}


}  // namespace

NOAH_NATIVE_EXPORT std::int32_t noah_text_abi_version() noexcept {
    return NOAH_NATIVE_ABI_VERSION;
}

// Extract dialogue tokens into a NUL-separated UTF-8 buffer.
// Semantics mirror Python noah.memory._dialogue_tokens:
//   - lowercase (ASCII + Cyrillic А-Я/а-я) and ё/Ё -> е
//   - token chars: [a-z0-9а-я] (post-normalization), min length 2 codepoints
//   - skip stopwords
//   - unique, preserve insertion order
//   - for tokens with >= 5 codepoints, also emit 4-codepoint stem (if new and not stopword)
//   - at most 120 tokens total
//
// Returns: number of tokens written (>=0), or -1 on invalid arguments / buffer too small.
NOAH_NATIVE_EXPORT std::int32_t noah_text_dialogue_tokens_utf8(
    const char* text,
    std::int32_t text_bytes,
    char* out_tokens,
    std::int32_t out_cap
) noexcept {
    if (text_bytes < 0 || out_cap < 0) return -1;
    if (text_bytes > 0 && text == nullptr) return -1;
    if (out_cap > 0 && out_tokens == nullptr) return -1;
    if (text_bytes == 0) return 0;

    try {
        const auto& stop = stopwords();
        std::vector<std::string> tokens;
        tokens.reserve(64);
        std::unordered_set<std::string> seen;
        seen.reserve(128);

        std::string current;
        current.clear();
        std::size_t current_chars = 0;

        auto flush_token = [&]() -> bool {
            if (current_chars < 2) {
                current.clear();
                current_chars = 0;
                return true;
            }
            // Stopwords list contains "ещё" and "всё" in original Python, but the
            // Python code lowercases then replaces ё->е BEFORE matching regex and
            // stopwords? Actually: raw = str(text).lower().replace("ё","е"), then
            // regex finds tokens, then checks `tok in _DWI_STOP`. The stop set
            // includes both "еще"/"ещё" and "все"/"всё" forms. After replacement
            // the token will be "еще"/"все", which are in the stop set. So this
            // is fine.
            if (stop.find(current) != stop.end()) {
                current.clear();
                current_chars = 0;
                return true;
            }
            if (seen.find(current) == seen.end()) {
                seen.insert(current);
                tokens.push_back(current);
                if (tokens.size() >= 120) {
                    current.clear();
                    current_chars = 0;
                    return false;
                }
            }
            if (current_chars >= 5) {
                std::string stem = utf8_prefix(current, 4);
                if (!stem.empty() && seen.find(stem) == seen.end() && stop.find(stem) == stop.end()) {
                    seen.insert(stem);
                    tokens.push_back(stem);
                    if (tokens.size() >= 120) {
                        current.clear();
                        current_chars = 0;
                        return false;
                    }
                }
            }
            current.clear();
            current_chars = 0;
            return true;
        };

        std::int32_t pos = 0;
        while (pos < text_bytes) {
            Utf8Char ch = decode_one(text, text_bytes, pos);
            if (ch.len == 0) {
                // Invalid UTF-8 byte: flush current token and skip byte.
                if (!flush_token()) break;
                pos += 1;
                continue;
            }
            const char32_t norm = normalize_cp(ch.cp);
            if (is_token_cp(norm)) {
                append_utf8(current, norm);
                current_chars += 1;
            } else {
                if (!flush_token()) break;
            }
            pos += static_cast<std::int32_t>(ch.len);
        }
        if (tokens.size() < 120) {
            flush_token();
        }

        // Emit NUL-separated tokens.
        std::int32_t needed = 0;
        for (const auto& t : tokens) {
            needed += static_cast<std::int32_t>(t.size()) + 1; // including NUL
        }
        if (needed > out_cap) {
            return -1;
        }
        std::int32_t offset = 0;
        for (const auto& t : tokens) {
            std::memcpy(out_tokens + offset, t.data(), t.size());
            offset += static_cast<std::int32_t>(t.size());
            out_tokens[offset++] = '\0';
        }
        return static_cast<std::int32_t>(tokens.size());
    } catch (...) {
        return -1;
    }
}

// Normalize UTF-8 for search: lowercase ASCII and Russian Cyrillic, ё/Ё -> е.
// Returns number of bytes written to out (>=0), or -1 on invalid args/buffer,
// or -2 if the input contains non-ASCII/non-Russian-Cyrillic codepoints that
// require full Unicode casefold (caller should fall back to Python).
NOAH_NATIVE_EXPORT std::int32_t noah_text_normalize_lower_utf8(
    const char* text,
    std::int32_t text_bytes,
    char* out,
    std::int32_t out_cap
) noexcept {
    if (text_bytes < 0 || out_cap < 0) return -1;
    if (text_bytes > 0 && text == nullptr) return -1;
    if (out_cap > 0 && out == nullptr) return -1;
    if (text_bytes == 0) return 0;
    try {
        std::string result;
        result.reserve(static_cast<std::size_t>(text_bytes));
        std::int32_t pos = 0;
        while (pos < text_bytes) {
            Utf8Char ch = decode_one(text, text_bytes, pos);
            if (ch.len == 0) {
                // Invalid UTF-8 byte: preserve as-is.
                result.push_back(text[pos]);
                pos += 1;
                continue;
            }
            const char32_t cp = ch.cp;
            if (cp <= 0x7FU) {
                // ASCII
                const char32_t norm = (cp >= U'A' && cp <= U'Z') ? (cp + (U'a' - U'A')) : cp;
                result.push_back(static_cast<char>(norm));
            } else if (cp >= 0x0410U && cp <= 0x042FU) {
                // Cyrillic А-Я -> а-я
                append_utf8(result, cp + 0x20U);
            } else if (cp >= 0x0430U && cp <= 0x044FU) {
                // Cyrillic а-я
                append_utf8(result, cp);
            } else if (cp == 0x0401U || cp == 0x0451U) {
                // Ё/ё -> е
                append_utf8(result, 0x0435U);
            } else if (cp == 0x212AU) {
                // Kelvin sign -> k (Python lowercases it)
                result.push_back('k');
            } else {
                // Non-ASCII, non-Russian-Cyrillic: Python may lowercase this in
                // ways we don't model. Ask caller to use Python for correctness.
                return -2;
            }
            pos += static_cast<std::int32_t>(ch.len);
        }
        if (static_cast<std::int32_t>(result.size()) > out_cap) return -1;
        if (!result.empty()) {
            std::memcpy(out, result.data(), result.size());
        }
        return static_cast<std::int32_t>(result.size());
    } catch (...) {
        return -1;
    }
}

// Extract words matching Python mind memory semantics:
//   words = re.findall(r"[а-яёa-z0-9]{2,}", str(text or "").lower())
// Returns all matches in order (duplicates preserved), lowercased, with ё kept.
// Output is NUL-separated UTF-8 tokens.
// Returns: number of tokens (>=0), or -1 on invalid args / insufficient buffer.
NOAH_NATIVE_EXPORT std::int32_t noah_text_extract_words_utf8(
    const char* text,
    std::int32_t text_bytes,
    char* out_tokens,
    std::int32_t out_cap
) noexcept {
    if (text_bytes < 0 || out_cap < 0) return -1;
    if (text_bytes > 0 && text == nullptr) return -1;
    if (out_cap > 0 && out_tokens == nullptr) return -1;
    if (text_bytes == 0) return 0;

    try {
        std::vector<std::string> tokens;
        tokens.reserve(64);

        std::string current;
        std::size_t current_chars = 0;

        auto flush_word = [&]() {
            if (current_chars >= 2) {
                tokens.push_back(current);
            }
            current.clear();
            current_chars = 0;
        };

        std::int32_t pos = 0;
        while (pos < text_bytes) {
            Utf8Char ch = decode_one(text, text_bytes, pos);
            if (ch.len == 0) {
                flush_word();
                pos += 1;
                continue;
            }
            const char32_t norm = lowercase_cp_keep_yo(ch.cp);
            if (is_word_cp_keep_yo(norm)) {
                append_utf8(current, norm);
                current_chars += 1;
            } else {
                flush_word();
            }
            pos += static_cast<std::int32_t>(ch.len);
        }
        flush_word();

        std::int32_t needed = 0;
        for (const auto& t : tokens) {
            needed += static_cast<std::int32_t>(t.size()) + 1;
        }
        if (needed > out_cap) return -1;

        std::int32_t offset = 0;
        for (const auto& t : tokens) {
            std::memcpy(out_tokens + offset, t.data(), t.size());
            offset += static_cast<std::int32_t>(t.size());
            out_tokens[offset++] = '\0';
        }
        return static_cast<std::int32_t>(tokens.size());
    } catch (...) {
        return -1;
    }
}
