// noah_native_index.cpp — Clean-room C++20 fast filesystem scanner & string matcher.
#include <cctype>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <string_view>

#ifdef _WIN32
  #define NOAH_EXPORT extern "C" __declspec(dllexport)
#else
  #define NOAH_EXPORT extern "C" __attribute__((visibility("default")))
#endif

namespace fs = std::filesystem;

namespace {
bool is_ignored_dir(std::string_view name) noexcept {
    return name == ".git" || name == ".venv" || name == "node_modules" ||
           name == "__pycache__" || name == ".pytest_cache" || name == "build" || name == "dist";
}
}  // namespace

NOAH_EXPORT std::int32_t noah_index_abi_version() noexcept {
    return 20260701;
}

NOAH_EXPORT std::uint64_t noah_index_fast_fnv1a(const char* data, std::int32_t length) noexcept {
    std::uint64_t h = 14695981039346656037ULL;
    if (!data || length <= 0) return h;
    for (std::int32_t i = 0; i < length; ++i) {
        h ^= static_cast<unsigned char>(data[i]);
        h *= 1099511628211ULL;
    }
    return h;
}

NOAH_EXPORT std::int32_t noah_index_contains_ci_ascii(const char* haystack, const char* needle) noexcept {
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

NOAH_EXPORT std::int64_t noah_index_count_files(const char* root_utf8, std::int32_t max_depth) noexcept {
    if (!root_utf8 || !*root_utf8) return -1;
    std::error_code ec;
    const fs::path root = fs::u8path(root_utf8);
    if (!fs::exists(root, ec) || !fs::is_directory(root, ec)) return -1;

    std::int64_t total = 0;
    fs::recursive_directory_iterator it(
        root,
        fs::directory_options::skip_permission_denied,
        ec
    );
    fs::recursive_directory_iterator end;
    for (; it != end; it.increment(ec)) {
        if (ec) {
            ec.clear();
            continue;
        }
        if (max_depth > 0 && it.depth() > max_depth) {
            it.disable_recursion_pending();
            continue;
        }
        const fs::directory_entry& ent = *it;
        if (ent.is_directory(ec)) {
            const std::string fname = ent.path().filename().string();
            if (is_ignored_dir(fname)) {
                it.disable_recursion_pending();
            }
        } else if (ent.is_regular_file(ec)) {
            ++total;
        }
    }
    return total;
}
