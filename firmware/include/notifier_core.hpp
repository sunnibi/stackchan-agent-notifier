#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <map>
#include <string>

namespace notifier {
constexpr const char* version = "0.1.0";
constexpr std::size_t max_body = 1024;

// Reject overlong forms, surrogates, truncated sequences and non-Unicode values.
inline bool codepoint(const std::string& text, std::size_t& offset, uint32_t& cp) {
    if (offset >= text.size()) return false;
    const auto first = static_cast<unsigned char>(text[offset++]);
    unsigned count = 0;
    if (first < 0x80) { cp = first; return true; }
    if (first >= 0xc2 && first <= 0xdf) { count = 1; cp = first & 31; }
    else if (first >= 0xe0 && first <= 0xef) { count = 2; cp = first & 15; }
    else if (first >= 0xf0 && first <= 0xf4) { count = 3; cp = first & 7; }
    else return false;
    for (unsigned i = 0; i < count; ++i) {
        if (offset >= text.size()) return false;
        auto byte = static_cast<unsigned char>(text[offset++]);
        if ((byte & 0xc0) != 0x80) return false;
        cp = (cp << 6) | (byte & 63);
    }
    return !(cp < (count == 1 ? 0x80u : count == 2 ? 0x800u : 0x10000u)
             || cp > 0x10ffff || (cp >= 0xd800 && cp <= 0xdfff));
}

inline bool text_valid(const std::string& text, std::size_t limit, bool controls = false) {
    std::size_t offset = 0, count = 0;
    uint32_t cp = 0;
    while (offset < text.size()) {
        if (!codepoint(text, offset, cp) || ++count > limit) return false;
        if (!controls && (cp < 32 || (cp >= 127 && cp <= 159))) return false;
    }
    return true;
}

inline std::string truncate_utf8(const std::string& text, std::size_t limit) {
    std::size_t offset = 0, end = 0;
    uint32_t cp = 0;
    for (std::size_t n = 0; n < limit && offset < text.size(); ++n) {
        if (!codepoint(text, offset, cp)) break;
        end = offset;
    }
    return text.substr(0, end);
}

inline void append_utf8(std::string& out, uint32_t cp) {
    if (cp < 0x80) out += static_cast<char>(cp);
    else {
        if (cp >= 0x10000) out += static_cast<char>(0xf0 | (cp >> 18));
        else if (cp >= 0x800) out += static_cast<char>(0xe0 | (cp >> 12));
        else out += static_cast<char>(0xc0 | (cp >> 6));
        if (cp >= 0x10000) out += static_cast<char>(0x80 | ((cp >> 12) & 63));
        if (cp >= 0x800) out += static_cast<char>(0x80 | ((cp >> 6) & 63));
        out += static_cast<char>(0x80 | (cp & 63));
    }
}

// A deliberately small strict JSON parser: flat objects containing strings only.
// No permissive extensions, duplicate keys, embedded NULs or trailing input.
class StringObject {
    const std::string& input;
    std::size_t pos = 0;
    void whitespace() {
        while (pos < input.size() && (input[pos] == ' ' || input[pos] == '\n'
               || input[pos] == '\r' || input[pos] == '\t')) ++pos;
    }
    bool take(char c) {
        whitespace();
        if (pos >= input.size() || input[pos] != c) return false;
        ++pos;
        return true;
    }
    bool hex4(uint32_t& cp) {
        cp = 0;
        for (unsigned i = 0; i < 4; ++i) {
            if (pos >= input.size()) return false;
            char c = input[pos++];
            int n = c >= '0' && c <= '9' ? c - '0' :
                    c >= 'a' && c <= 'f' ? c - 'a' + 10 :
                    c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
            if (n < 0) return false;
            cp = (cp << 4) | static_cast<uint32_t>(n);
        }
        return true;
    }
    bool string(std::string& out) {
        if (!take('"')) return false;
        while (pos < input.size()) {
            char c = input[pos++];
            if (c == '"') return text_valid(out, max_body);
            if (static_cast<unsigned char>(c) < 32) return false;
            if (c != '\\') { out += c; continue; }
            if (pos >= input.size()) return false;
            c = input[pos++];
            if (c == '"' || c == '\\' || c == '/') out += c;
            else if (c == 'u') {
                uint32_t cp = 0, low = 0;
                if (!hex4(cp)) return false;
                if (cp >= 0xd800 && cp <= 0xdbff) {
                    if (input.substr(pos, 2) != "\\u") return false;
                    pos += 2;
                    if (!hex4(low) || low < 0xdc00 || low > 0xdfff) return false;
                    cp = 0x10000 + ((cp - 0xd800) << 10) + low - 0xdc00;
                } else if (cp >= 0xdc00 && cp <= 0xdfff) return false;
                append_utf8(out, cp);
            } else return false;  // All escaped control characters are forbidden.
        }
        return false;
    }
public:
    explicit StringObject(const std::string& value) : input(value) {}
    bool parse(std::map<std::string, std::string>& fields) {
        fields.clear();
        if (input.size() > max_body || !text_valid(input, max_body, true) || !take('{')) return false;
        if (!take('}')) {
            do {
                std::string key, value;
                if (!string(key) || !take(':') || !string(value) || fields.count(key)) return false;
                fields[key] = value;
                if (take('}')) break;
                if (!take(',')) return false;
            } while (true);
        }
        whitespace();
        return pos == input.size();
    }
};

enum class State { idle, working, done, needs_input, error };
inline const char* state_name(State state) {
    switch (state) {
        case State::working: return "working";
        case State::done: return "done";
        case State::needs_input: return "needs_input";
        case State::error: return "error";
        default: return "idle";
    }
}
inline int source_index(const std::string& source) {
    const char* names[] = {"grok", "claude", "codex", "other"};
    for (int i = 0; i < 4; ++i) if (source == names[i]) return i;
    return -1;
}
struct Event { std::string source, title, id; State state = State::idle; };
inline bool parse_event(const std::string& json, Event& out) {
    std::map<std::string, std::string> fields;
    if (!StringObject(json).parse(fields)) return false;
    for (const auto& field : fields)
        if (field.first != "source" && field.first != "state" && field.first != "title" && field.first != "id") return false;
    if (!fields.count("source") || !fields.count("state") || !fields.count("title")) return false;
    if (source_index(fields["source"]) < 0 || !text_valid(fields["title"], 40)
        || !text_valid(fields["id"], 64)) return false;
    State state = State::idle;
    for (auto candidate : {State::working, State::done, State::needs_input, State::error})
        if (fields["state"] == state_name(candidate)) state = candidate;
    if (state == State::idle) return false;
    out = {fields["source"], fields["title"], fields["id"], state};
    return true;
}

// Fixed work for the device's 64-character tokens. Never compare secret bytes
// using a string equality function that returns on the first mismatch.
inline bool authorized(const std::string& header, const std::string& token) {
    const std::string prefix = "Bearer ";
    const bool prefix_ok = header.compare(0, prefix.size(), prefix) == 0;
    const std::string supplied = prefix_ok ? header.substr(prefix.size()) : "";
    volatile std::size_t diff = supplied.size() ^ token.size();
    for (std::size_t i = 0; i < 64; ++i) {
        auto a = i < supplied.size() ? static_cast<unsigned char>(supplied[i]) : 0;
        auto b = i < token.size() ? static_cast<unsigned char>(token[i]) : 0;
        diff |= a ^ b;
    }
    return prefix_ok && !token.empty() && token.size() <= 64 && diff == 0;
}

class Model {
    std::array<Event, 8> pending{};
    std::array<std::string, 32> recent{};
    std::size_t begin = 0, count = 0, next_id = 0;
public:
    enum class Result { accepted, duplicate, full };
    std::array<State, 4> agents{{State::idle, State::idle, State::idle, State::idle}};
    Event current;
    bool balloon = false;
    std::size_t queued() const { return count; }
    Result enqueue(const Event& event) {
        if (!event.id.empty())
            for (const auto& id : recent) if (event.id == id) return Result::duplicate;
        if (count == pending.size()) return Result::full;
        pending[(begin + count++) % pending.size()] = event;
        if (!event.id.empty()) { recent[next_id] = event.id; next_id = (next_id + 1) % recent.size(); }
        return Result::accepted;
    }
    bool advance() {
        if (!count) return false;
        current = pending[begin];
        begin = (begin + 1) % pending.size();
        --count;
        agents[source_index(current.source)] = current.state;
        balloon = current.state == State::needs_input || current.state == State::error;
        return true;
    }
    void acknowledge() { balloon = false; }
};
}  // namespace notifier
