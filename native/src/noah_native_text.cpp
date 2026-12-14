// noah_native_text.cpp — Clean-room C++20 text tokenization helpers for Noah.
//
// Optional Native Core module. Provides fast UTF-8 dialogue token extraction
// matching noah.memory._dialogue_tokens semantics (lowercase, ё->е, stopwords,
// unique order, 4-char stem for tokens >= 5 chars, max 120 tokens).
#include "noah_native_abi.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <optional>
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

static bool is_ascii_layout_char(char c) noexcept {
    // Characters that appear in the EN layout string.
    switch (c) {
        case 'q': case 'w': case 'e': case 'r': case 't': case 'y': case 'u': case 'i': case 'o': case 'p':
        case '[': case ']':
        case 'a': case 's': case 'd': case 'f': case 'g': case 'h': case 'j': case 'k': case 'l':
        case ';': case '\'':
        case 'z': case 'x': case 'c': case 'v': case 'b': case 'n': case 'm':
        case ',': case '.': case '`':
            return true;
        default:
            return false;
    }
}

static std::string_view en_to_ru_layout(char c) noexcept {
    switch (c) {
        case 'q': return "й"; case 'w': return "ц"; case 'e': return "у"; case 'r': return "к";
        case 't': return "е"; case 'y': return "н"; case 'u': return "г"; case 'i': return "ш";
        case 'o': return "щ"; case 'p': return "з"; case '[': return "х"; case ']': return "ъ";
        case 'a': return "ф"; case 's': return "ы"; case 'd': return "в"; case 'f': return "а";
        case 'g': return "п"; case 'h': return "р"; case 'j': return "о"; case 'k': return "л";
        case 'l': return "д"; case ';': return "ж"; case '\'': return "э";
        case 'z': return "я"; case 'x': return "ч"; case 'c': return "с"; case 'v': return "м";
        case 'b': return "и"; case 'n': return "т"; case 'm': return "ь"; case ',': return "б";
        case '.': return "ю"; case '`': return "ё";
        default: return {};
    }
}

static char ru_to_en_layout(char32_t cp) noexcept {
    // cp must be lowercase Cyrillic (including ё).
    switch (cp) {
        case 0x0439U: return 'q'; // й
        case 0x0446U: return 'w'; // ц
        case 0x0443U: return 'e'; // у
        case 0x043AU: return 'r'; // к
        case 0x0435U: return 't'; // е
        case 0x043DU: return 'y'; // н
        case 0x0433U: return 'u'; // г
        case 0x0448U: return 'i'; // ш
        case 0x0449U: return 'o'; // щ
        case 0x0437U: return 'p'; // з
        case 0x0445U: return '['; // х
        case 0x044AU: return ']'; // ъ
        case 0x0444U: return 'a'; // ф
        case 0x044BU: return 's'; // ы
        case 0x0432U: return 'd'; // в
        case 0x0430U: return 'f'; // а
        case 0x043FU: return 'g'; // п
        case 0x0440U: return 'h'; // р
        case 0x043EU: return 'j'; // о
        case 0x043BU: return 'k'; // л
        case 0x0434U: return 'l'; // д
        case 0x0436U: return ';'; // ж
        case 0x044DU: return '\''; // э
        case 0x044FU: return 'z'; // я
        case 0x0447U: return 'x'; // ч
        case 0x0441U: return 'c'; // с
        case 0x043CU: return 'v'; // м
        case 0x0438U: return 'b'; // и
        case 0x0442U: return 'n'; // т
        case 0x044CU: return 'm'; // ь
        case 0x0431U: return ','; // б
        case 0x044EU: return '.'; // ю
        case 0x0451U: return '`'; // ё
        default: return '\0';
    }
}

static bool is_ru_lat_mapped_cp(char32_t cp) noexcept {
    // lowercase Russian Cyrillic letters + ё
    return (cp >= 0x0430U && cp <= 0x044FU) || cp == 0x0451U;
}

static std::string_view ru_to_lat_map(char32_t cp) noexcept {
    switch (cp) {
        case 0x0430U: return "a";  // а
        case 0x0431U: return "b";  // б
        case 0x0432U: return "v";  // в
        case 0x0433U: return "g";  // г
        case 0x0434U: return "d";  // д
        case 0x0435U: return "e";  // е
        case 0x0451U: return "e";  // ё
        case 0x0436U: return "zh"; // ж
        case 0x0437U: return "z";  // з
        case 0x0438U: return "i";  // и
        case 0x0439U: return "y";  // й
        case 0x043AU: return "k";  // к
        case 0x043BU: return "l";  // л
        case 0x043CU: return "m";  // м
        case 0x043DU: return "n";  // н
        case 0x043EU: return "o";  // о
        case 0x043FU: return "p";  // п
        case 0x0440U: return "r";  // р
        case 0x0441U: return "s";  // с
        case 0x0442U: return "t";  // т
        case 0x0443U: return "u";  // у
        case 0x0444U: return "f";  // ф
        case 0x0445U: return "kh"; // х
        case 0x0446U: return "ts"; // ц
        case 0x0447U: return "ch"; // ч
        case 0x0448U: return "sh"; // ш
        case 0x0449U: return "sch";// щ
        case 0x044AU: return "";   // ъ
        case 0x044BU: return "y";  // ы
        case 0x044CU: return "";   // ь
        case 0x044DU: return "e";  // э
        case 0x044EU: return "yu"; // ю
        case 0x044FU: return "ya"; // я
        default: return {};
    }
}

static std::string_view lat_single_to_ru(char c) noexcept {
    switch (c) {
        case 'a': return "а";
        case 'b': return "б";
        case 'v': return "в";
        case 'g': return "г";
        case 'd': return "д";
        case 'e': return "е";
        case 'z': return "з";
        case 'i': return "и";
        case 'y': return "й";
        case 'k': return "к";
        case 'l': return "л";
        case 'm': return "м";
        case 'n': return "н";
        case 'o': return "о";
        case 'p': return "п";
        case 'r': return "р";
        case 's': return "с";
        case 't': return "т";
        case 'u': return "у";
        case 'f': return "ф";
        // overrides from Python _LAT2RU.update
        case 'w': return "в";
        case 'x': return "кс";
        case 'q': return "к";
        case 'j': return "й";
        case 'c': return "с";
        case 'h': return "х";
        default: return {};
    }
}

// Swap keyboard layout (RU <-> EN) for each character.
// Mirrors Python _swap_layout: lowercases first, then maps both directions.
// Returns bytes written, -1 invalid args/buffer, -2 needs Python fallback.
NOAH_NATIVE_EXPORT std::int32_t noah_text_swap_layout_utf8(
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
        result.reserve(static_cast<std::size_t>(text_bytes) * 2);
        std::int32_t pos = 0;
        while (pos < text_bytes) {
            Utf8Char ch = decode_one(text, text_bytes, pos);
            if (ch.len == 0) {
                // Invalid UTF-8: preserve byte as Python would preserve char? safer fallback.
                return -2;
            }
            char32_t cp = ch.cp;
            // Lowercase ASCII/Cyrillic for mapping (same as Python .lower() for this domain)
            if (cp >= U'A' && cp <= U'Z') {
                cp = cp + (U'a' - U'A');
            } else if (cp >= 0x0410U && cp <= 0x042FU) {
                cp = cp + 0x20U;
            } else if (cp == 0x0401U) {
                cp = 0x0451U; // Ё -> ё
            }

            if (cp <= 0x7FU) {
                const char c = static_cast<char>(cp);
                if (is_ascii_layout_char(c)) {
                    const auto mapped = en_to_ru_layout(c);
                    result.append(mapped.data(), mapped.size());
                } else {
                    // ASCII char not in layout map: keep lowercased.
                    // But if original was non-ASCII-lowercaseable in Python (not possible for ASCII), keep.
                    // Python keeps the lowered char as-is.
                    result.push_back(c);
                }
            } else if (is_ru_lat_mapped_cp(cp)) {
                const char mapped = ru_to_en_layout(cp);
                if (mapped != '\0') {
                    result.push_back(mapped);
                } else {
                    // Russian char not in layout table (should not happen) - keep.
                    append_utf8(result, cp);
                }
            } else if (cp == 0x212AU) {
                // Kelvin sign lowercases to k in Python.
                result.push_back('k');
            } else {
                // Non-ASCII, non-Russian: needs Python full-unicode lowercase for parity.
                return -2;
            }
            pos += static_cast<std::int32_t>(ch.len);
        }
        if (static_cast<std::int32_t>(result.size()) > out_cap) return -1;
        if (!result.empty()) std::memcpy(out, result.data(), result.size());
        return static_cast<std::int32_t>(result.size());
    } catch (...) {
        return -1;
    }
}

// Transliterate Russian Cyrillic to Latin (file search helper).
// Mirrors Python _ru_to_lat: lowercases then maps each char via _RU2LAT.
// Returns bytes written, -1 invalid args/buffer, -2 needs Python fallback.
NOAH_NATIVE_EXPORT std::int32_t noah_text_ru_to_lat_utf8(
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
        result.reserve(static_cast<std::size_t>(text_bytes) * 2);
        std::int32_t pos = 0;
        while (pos < text_bytes) {
            Utf8Char ch = decode_one(text, text_bytes, pos);
            if (ch.len == 0) return -2;
            char32_t cp = ch.cp;
            if (cp >= U'A' && cp <= U'Z') {
                cp = cp + (U'a' - U'A');
            } else if (cp >= 0x0410U && cp <= 0x042FU) {
                cp = cp + 0x20U;
            } else if (cp == 0x0401U) {
                cp = 0x0451U;
            }
            if (is_ru_lat_mapped_cp(cp)) {
                const auto mapped = ru_to_lat_map(cp);
                result.append(mapped.data(), mapped.size());
            } else if (cp <= 0x7FU) {
                result.push_back(static_cast<char>(cp));
            } else if (cp == 0x212AU) {
                result.push_back('k');
            } else {
                return -2;
            }
            pos += static_cast<std::int32_t>(ch.len);
        }
        if (static_cast<std::int32_t>(result.size()) > out_cap) return -1;
        if (!result.empty()) std::memcpy(out, result.data(), result.size());
        return static_cast<std::int32_t>(result.size());
    } catch (...) {
        return -1;
    }
}

// Transliterate Latin to Russian (file search helper).
// Mirrors Python _lat_to_ru: lowercases, then digraph-first greedy match, then single-char map.
// Returns bytes written, -1 invalid args/buffer, -2 needs Python fallback.
NOAH_NATIVE_EXPORT std::int32_t noah_text_lat_to_ru_utf8(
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
        // First pass: decode+lowercase to ASCII bytes where possible.
        // Python lowercases the whole string, then iterates by char index.
        // For this domain only ASCII matters for digraphs; non-ASCII non-Russian => fallback.
        std::string lowered;
        lowered.reserve(static_cast<std::size_t>(text_bytes));
        std::int32_t pos = 0;
        while (pos < text_bytes) {
            Utf8Char ch = decode_one(text, text_bytes, pos);
            if (ch.len == 0) return -2;
            char32_t cp = ch.cp;
            if (cp >= U'A' && cp <= U'Z') {
                cp = cp + (U'a' - U'A');
            } else if (cp >= 0x0410U && cp <= 0x042FU) {
                cp = cp + 0x20U;
            } else if (cp == 0x0401U) {
                cp = 0x0451U;
            }
            if (cp <= 0x7FU) {
                lowered.push_back(static_cast<char>(cp));
            } else if (is_ru_lat_mapped_cp(cp)) {
                // Cyrillic chars pass through as UTF-8 (Python keeps them, they are not in digraph/single maps)
                append_utf8(lowered, cp);
            } else if (cp == 0x212AU) {
                lowered.push_back('k');
            } else {
                return -2;
            }
            pos += static_cast<std::int32_t>(ch.len);
        }

        std::string result;
        result.reserve(lowered.size() * 2);
        std::size_t i = 0;
        while (i < lowered.size()) {
            const unsigned char c = static_cast<unsigned char>(lowered[i]);
            if (c > 0x7FU) {
                // UTF-8 multi-byte (Cyrillic) - copy through as-is.
                Utf8Char ch = decode_one(lowered.data(), static_cast<std::int32_t>(lowered.size()), static_cast<std::int32_t>(i));
                if (ch.len == 0) { append_utf8(result, c); i += 1; continue; }
                append_utf8(result, ch.cp);
                i += ch.len;
                continue;
            }
            // Digraphs in Python order: sch, sh, ch, zh, ts, ya, yu, yo, kh, ja, ju
            bool matched = false;
            auto starts = [&](const char* dig, std::size_t n) -> bool {
                return i + n <= lowered.size() && std::memcmp(lowered.data() + i, dig, n) == 0;
            };
            if (starts("sch", 3)) { result.append("щ"); i += 3; matched = true; }
            else if (starts("sh", 2)) { result.append("ш"); i += 2; matched = true; }
            else if (starts("ch", 2)) { result.append("ч"); i += 2; matched = true; }
            else if (starts("zh", 2)) { result.append("ж"); i += 2; matched = true; }
            else if (starts("ts", 2)) { result.append("ц"); i += 2; matched = true; }
            else if (starts("ya", 2)) { result.append("я"); i += 2; matched = true; }
            else if (starts("yu", 2)) { result.append("ю"); i += 2; matched = true; }
            else if (starts("yo", 2)) { result.append("ё"); i += 2; matched = true; }
            else if (starts("kh", 2)) { result.append("х"); i += 2; matched = true; }
            else if (starts("ja", 2)) { result.append("я"); i += 2; matched = true; }
            else if (starts("ju", 2)) { result.append("ю"); i += 2; matched = true; }
            if (matched) continue;

            const auto mapped = lat_single_to_ru(static_cast<char>(c));
            if (!mapped.empty()) {
                result.append(mapped.data(), mapped.size());
            } else {
                result.push_back(static_cast<char>(c));
            }
            i += 1;
        }

        if (static_cast<std::int32_t>(result.size()) > out_cap) return -1;
        if (!result.empty()) std::memcpy(out, result.data(), result.size());
        return static_cast<std::int32_t>(result.size());
    } catch (...) {
        return -1;
    }
}


static std::optional<std::string> lower_ru_ascii_checked(std::string_view in) {
    std::string out;
    out.reserve(in.size());
    std::int32_t pos = 0;
    const std::int32_t size = static_cast<std::int32_t>(in.size());
    while (pos < size) {
        Utf8Char ch = decode_one(in.data(), size, pos);
        if (ch.len == 0) return std::nullopt;
        char32_t cp = ch.cp;
        if (cp >= U'A' && cp <= U'Z') {
            cp = cp + (U'a' - U'A');
        } else if (cp >= 0x0410U && cp <= 0x042FU) {
            cp = cp + 0x20U;
        } else if (cp == 0x0401U) {
            cp = 0x0451U;
        } else if (cp == 0x212AU) {
            cp = static_cast<char32_t>('k');
        } else if (cp > 0x7FU && !(cp >= 0x0430U && cp <= 0x044FU) && cp != 0x0451U) {
            return std::nullopt;
        }
        if (cp <= 0x7FU) out.push_back(static_cast<char>(cp));
        else append_utf8(out, cp);
        pos += static_cast<std::int32_t>(ch.len);
    }
    return out;
}

static std::optional<std::string> swap_layout_str_checked(const std::string& in) {
    // input is expected to be already lowercased by lower_ru_ascii_checked
    std::string result;
    result.reserve(in.size() * 2);
    std::int32_t pos = 0;
    const std::int32_t size = static_cast<std::int32_t>(in.size());
    while (pos < size) {
        Utf8Char ch = decode_one(in.data(), size, pos);
        if (ch.len == 0) return std::nullopt;
        char32_t cp = ch.cp;
        if (cp <= 0x7FU) {
            const char c = static_cast<char>(cp);
            if (is_ascii_layout_char(c)) {
                const auto mapped = en_to_ru_layout(c);
                result.append(mapped.data(), mapped.size());
            } else {
                result.push_back(c);
            }
        } else if (is_ru_lat_mapped_cp(cp)) {
            const char mapped = ru_to_en_layout(cp);
            if (mapped != '\0') result.push_back(mapped);
            else append_utf8(result, cp);
        } else {
            return std::nullopt;
        }
        pos += static_cast<std::int32_t>(ch.len);
    }
    return result;
}

static std::optional<std::string> ru_to_lat_str_checked(const std::string& in) {
    std::string result;
    result.reserve(in.size() * 2);
    std::int32_t pos = 0;
    const std::int32_t size = static_cast<std::int32_t>(in.size());
    while (pos < size) {
        Utf8Char ch = decode_one(in.data(), size, pos);
        if (ch.len == 0) return std::nullopt;
        char32_t cp = ch.cp;
        if (is_ru_lat_mapped_cp(cp)) {
            const auto mapped = ru_to_lat_map(cp);
            result.append(mapped.data(), mapped.size());
        } else if (cp <= 0x7FU) {
            result.push_back(static_cast<char>(cp));
        } else {
            return std::nullopt;
        }
        pos += static_cast<std::int32_t>(ch.len);
    }
    return result;
}

static std::optional<std::string> lat_to_ru_str_checked(const std::string& in) {
    // input is lowercased ASCII+RU only
    std::string result;
    result.reserve(in.size() * 2);
    std::size_t i = 0;
    while (i < in.size()) {
        const unsigned char c = static_cast<unsigned char>(in[i]);
        if (c > 0x7FU) {
            // Cyrillic UTF-8 char - copy through
            Utf8Char ch = decode_one(in.data(), static_cast<std::int32_t>(in.size()), static_cast<std::int32_t>(i));
            if (ch.len == 0) return std::nullopt;
            append_utf8(result, ch.cp);
            i += ch.len;
            continue;
        }
        auto starts = [&](const char* dig, std::size_t n) -> bool {
            return i + n <= in.size() && std::memcmp(in.data() + i, dig, n) == 0;
        };
        bool matched = false;
        if (starts("sch", 3)) { result.append("щ"); i += 3; matched = true; }
        else if (starts("sh", 2)) { result.append("ш"); i += 2; matched = true; }
        else if (starts("ch", 2)) { result.append("ч"); i += 2; matched = true; }
        else if (starts("zh", 2)) { result.append("ж"); i += 2; matched = true; }
        else if (starts("ts", 2)) { result.append("ц"); i += 2; matched = true; }
        else if (starts("ya", 2)) { result.append("я"); i += 2; matched = true; }
        else if (starts("yu", 2)) { result.append("ю"); i += 2; matched = true; }
        else if (starts("yo", 2)) { result.append("ё"); i += 2; matched = true; }
        else if (starts("kh", 2)) { result.append("х"); i += 2; matched = true; }
        else if (starts("ja", 2)) { result.append("я"); i += 2; matched = true; }
        else if (starts("ju", 2)) { result.append("ю"); i += 2; matched = true; }
        if (matched) continue;
        const auto mapped = lat_single_to_ru(static_cast<char>(c));
        if (!mapped.empty()) result.append(mapped.data(), mapped.size());
        else result.push_back(static_cast<char>(c));
        i += 1;
    }
    return result;
}

static std::string normalize_yo_e(const std::string& in) {
    // replace ё/Ё -> е (Cyrillic U+0435). Input is already lowercase so only ё.
    std::string out;
    out.reserve(in.size());
    std::int32_t pos = 0;
    const std::int32_t size = static_cast<std::int32_t>(in.size());
    while (pos < size) {
        Utf8Char ch = decode_one(in.data(), size, pos);
        if (ch.len == 0) { out.push_back(in[pos]); pos += 1; continue; }
        if (ch.cp == 0x0451U || ch.cp == 0x0401U) append_utf8(out, 0x0435U);
        else if (ch.cp <= 0x7FU) out.push_back(static_cast<char>(ch.cp));
        else append_utf8(out, ch.cp);
        pos += static_cast<std::int32_t>(ch.len);
    }
    return out;
}

static bool ends_with_ru_cyrillic(const std::string& s) {
    if (s.empty()) return false;
    // find last codepoint
    std::int32_t pos = 0;
    const std::int32_t size = static_cast<std::int32_t>(s.size());
    char32_t last = 0;
    bool has = false;
    while (pos < size) {
        Utf8Char ch = decode_one(s.data(), size, pos);
        if (ch.len == 0) { pos += 1; continue; }
        last = ch.cp;
        has = true;
        pos += static_cast<std::int32_t>(ch.len);
    }
    if (!has) return false;
    return (last >= 0x0430U && last <= 0x044FU) || last == 0x0451U;
}

static std::size_t utf8_char_count(const std::string& s) {
    std::size_t n = 0;
    std::int32_t pos = 0;
    const std::int32_t size = static_cast<std::int32_t>(s.size());
    while (pos < size) {
        Utf8Char ch = decode_one(s.data(), size, pos);
        if (ch.len == 0) { pos += 1; n += 1; continue; }
        pos += static_cast<std::int32_t>(ch.len);
        n += 1;
    }
    return n;
}

static std::string utf8_trim(const std::string& s) {
    std::size_t a = 0;
    while (a < s.size() && (s[a] == ' ' || s[a] == '\t' || s[a] == '\n' || s[a] == '\r')) ++a;
    std::size_t b = s.size();
    while (b > a && (s[b-1] == ' ' || s[b-1] == '\t' || s[b-1] == '\n' || s[b-1] == '\r')) --b;
    return s.substr(a, b-a);
}

static std::string collapse_spaces(const std::string& s) {
    std::string out;
    out.reserve(s.size());
    bool prev_space = false;
    for (char c : s) {
        bool sp = (c == ' ' || c == '\t' || c == '\n' || c == '\r');
        if (sp) {
            if (!prev_space && !out.empty()) out.push_back(' ');
            prev_space = true;
        } else {
            out.push_back(c);
            prev_space = false;
        }
    }
    // trim trailing space
    if (!out.empty() && out.back() == ' ') out.pop_back();
    return out;
}

static std::vector<std::string> split_spaces(const std::string& s) {
    std::vector<std::string> parts;
    std::size_t i = 0;
    while (i < s.size()) {
        while (i < s.size() && s[i] == ' ') ++i;
        if (i >= s.size()) break;
        std::size_t j = i;
        while (j < s.size() && s[j] != ' ') ++j;
        parts.push_back(s.substr(i, j - i));
        i = j;
    }
    return parts;
}

static std::vector<std::string> stems_ru(const std::string& word) {
    // Mirrors Python _stems(): only for russian words ending with cyrillic/ё, len>=5 chars.
    std::vector<std::string> out;
    if (utf8_char_count(word) < 5) return out;
    if (!ends_with_ru_cyrillic(word)) return out;
    static const char* kTails[] = {
        "ами","ями","ов","ев","ей","ам","ям","ах","ях","ую","юю",
        "ого","его","ому","ему","ые","ие","ая","яя","ой","ий",
        "ым","им","ом","ем","у","ю","а","я","ы","и","е","ь"
    };
    // Note: tails are UTF-8; "ами" is 6 bytes / 3 chars etc.
    for (const char* tail : kTails) {
        std::string t(tail);
        if (word.size() >= t.size() && word.compare(word.size() - t.size(), t.size(), t) == 0) {
            std::string stem = word.substr(0, word.size() - t.size());
            if (utf8_char_count(stem) >= 4) {
                bool dup = false;
                for (const auto& x : out) { if (x == stem) { dup = true; break; } }
                if (!dup) out.push_back(std::move(stem));
            }
        }
    }
    return out;
}

// Expand a file-search query into deterministic variants (NUL-separated).
// Mirrors Python noah.fileindex.expand_query() for ASCII + Russian Cyrillic input.
// Returns: number of variants (>=0), or -1 on invalid args/buffer, or -2 on fallback needed.
NOAH_NATIVE_EXPORT std::int32_t noah_text_expand_file_query_utf8(
    const char* text,
    std::int32_t text_bytes,
    char* out_buf,
    std::int32_t out_cap
) noexcept {
    if (text_bytes < 0 || out_cap < 0) return -1;
    if (text_bytes > 0 && text == nullptr) return -1;
    if (out_cap > 0 && out_buf == nullptr) return -1;
    if (text_bytes == 0) return 0;
    try {
        std::string raw_in(text, static_cast<std::size_t>(text_bytes));
        // strip
        raw_in = utf8_trim(raw_in);
        // remove % and _
        std::string cleaned;
        cleaned.reserve(raw_in.size());
        for (unsigned char c : raw_in) {
            if (c == '%' || c == '_') continue;
            cleaned.push_back(static_cast<char>(c));
        }
        // lower (checked)
        auto lowered = lower_ru_ascii_checked(cleaned);
        if (!lowered.has_value()) return -2;
        std::string raw = collapse_spaces(*lowered);
        // trim leading/trailing spaces after collapse
        raw = utf8_trim(raw);
        if (raw.empty()) return 0;

        std::vector<std::string> words = split_spaces(raw);
        std::vector<std::string> variants;
        variants.reserve(16);

        auto norm_yo = [&](const std::string& s) -> std::string {
            // also trim
            std::string t = utf8_trim(s);
            // replace ё -> e
            return normalize_yo_e(t);
        };

        auto add = [&](const std::string& vraw) {
            std::string v = norm_yo(vraw);
            if (v.size() < 2) return; // Python checks len(v) >= 2 (bytes/chars roughly; ascii+ё normalized)
            // Python: len(v) >= 2 and not v.startswith('.')
            // Use char count for Cyrillic safety? Python uses len() on str (codepoints).
            if (utf8_char_count(v) < 2) return;
            if (!v.empty() && v[0] == '.') return;
            for (const auto& x : variants) { if (x == v) return; }
            variants.push_back(v);
        };

        // base
        variants.push_back(norm_yo(raw));

        // 1) transliteration whole query and words
        {
            auto ru = ru_to_lat_str_checked(raw);
            if (!ru.has_value()) return -2;
            add(*ru);
        }
        {
            auto lr = lat_to_ru_str_checked(raw);
            if (!lr.has_value()) return -2;
            add(*lr);
        }
        if (words.size() > 1) {
            for (const auto& w : words) {
                auto ru = ru_to_lat_str_checked(w);
                if (!ru.has_value()) return -2;
                add(*ru);
                auto lr = lat_to_ru_str_checked(w);
                if (!lr.has_value()) return -2;
                add(*lr);
            }
        }

        // 2) layout swap
        {
            auto sw = swap_layout_str_checked(raw);
            if (!sw.has_value()) return -2;
            if (*sw != raw) {
                add(*sw);
                auto ru = ru_to_lat_str_checked(*sw);
                if (!ru.has_value()) return -2;
                add(*ru);
            }
            for (const auto& w : words) {
                auto sw_w = swap_layout_str_checked(w);
                if (!sw_w.has_value()) return -2;
                if (*sw_w != w) add(*sw_w);
            }
        }

        // 3) Russian endings/stems
        for (const auto& w : words) {
            auto st = stems_ru(w);
            for (const auto& stem : st) {
                add(stem);
                auto ru = ru_to_lat_str_checked(stem);
                if (!ru.has_value()) return -2;
                add(*ru);
            }
        }

        // 4) plural latin s-tail
        if (!variants.empty()) {
            const std::string& first = variants[0];
            if (utf8_char_count(first) >= 4) {
                bool ascii_alpha = !first.empty();
                for (unsigned char c : first) {
                    if (!( (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') )) { ascii_alpha = false; break; }
                }
                // Python checks: first.isascii() and first.isalpha() (on str)
                // our first is already lowercased ascii/russian; but isascii() in python is true for ascii.
                // so only pure a-z qualifies.
                if (ascii_alpha) add(first + "s");
            }
        }

        // limit 9
        if (variants.size() > 9) variants.resize(9);

        // pack as NUL-separated
        std::int32_t needed = 0;
        for (const auto& v : variants) needed += static_cast<std::int32_t>(v.size()) + 1;
        if (needed > out_cap) return -1;
        std::int32_t offset = 0;
        for (const auto& v : variants) {
            std::memcpy(out_buf + offset, v.data(), v.size());
            offset += static_cast<std::int32_t>(v.size());
            out_buf[offset++] = '\0';
        }
        return static_cast<std::int32_t>(variants.size());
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
