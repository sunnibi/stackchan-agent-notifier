#include <unity.h>
#include "notifier_core.hpp"

using namespace notifier;

void setUp() {}
void tearDown() {}

std::string payload(const std::string& title = "tests passed", const std::string& state = "done") {
    return "{\"source\":\"grok\",\"state\":\"" + state + "\",\"title\":\"" + title + "\"}";
}
void json_validation() {
    Event event;
    TEST_ASSERT_TRUE(parse_event(payload(), event));
    TEST_ASSERT_EQUAL_STRING("grok", event.source.c_str());
    for (const auto& state : {"working", "done", "needs_input", "error"})
        TEST_ASSERT_TRUE(parse_event(payload("ok", state), event));
    for (const auto& invalid : {"{}", "[]", "null", "{'source':'grok'}", "{source:\"grok\"}",
            "{\"source\":\"grok\",}", "{\"source\":\"grok\",\"state\":\"done\",\"title\":3}",
            "{\"source\":\"grok\",\"source\":\"codex\",\"state\":\"done\",\"title\":\"ok\"}"})
        TEST_ASSERT_FALSE(parse_event(invalid, event));
    TEST_ASSERT_FALSE(parse_event(payload() + "garbage", event));
    TEST_ASSERT_FALSE(parse_event(payload() + "{}", event));
    TEST_ASSERT_FALSE(parse_event(payload("ok", "unknown"), event));
    auto extra = payload(); extra.insert(extra.size() - 1, ",\"extra\":\"field\"");
    TEST_ASSERT_FALSE(parse_event(extra, event));
}
void limits_and_unicode() {
    Event event;
    TEST_ASSERT_TRUE(parse_event(payload(std::string(40, 'a')), event));
    TEST_ASSERT_FALSE(parse_event(payload(std::string(41, 'a')), event));
    TEST_ASSERT_FALSE(parse_event(std::string(1025, ' '), event));
    auto body = payload(); body.append(1024 - body.size(), ' ');
    TEST_ASSERT_TRUE(parse_event(body, event));
    std::string korean;
    for (int i = 0; i < 40; ++i) korean += "한";
    TEST_ASSERT_TRUE(parse_event(payload(korean), event));
    TEST_ASSERT_FALSE(parse_event(payload(korean + "글"), event));
    TEST_ASSERT_TRUE(parse_event(payload("\\ud83d\\ude00"), event));
    TEST_ASSERT_EQUAL_STRING("😀", event.title.c_str());
    TEST_ASSERT_TRUE(parse_event(payload("\\uD55C"), event));
    for (const auto& title : {"\\u0000", "\\u007f", "\\u0085", "\\n", "\\ud800", "\\udc00", "\\ud800\\u0041"})
        TEST_ASSERT_FALSE(parse_event(payload(title), event));
    for (const auto& bad : {std::string("\xc0\xaf"), std::string("\xed\xa0\x80"),
                           std::string("\xf4\x90\x80\x80"), std::string("\xe3\x81")})
        TEST_ASSERT_FALSE(parse_event(payload(bad), event));
    TEST_ASSERT_EQUAL_STRING("한😀", truncate_utf8("한😀abc", 2).c_str());
    TEST_ASSERT_EQUAL_STRING("", truncate_utf8("한", 0).c_str());
    TEST_ASSERT_EQUAL_STRING("a", truncate_utf8(std::string("a\xff"), 3).c_str());
    auto with_id = payload(); with_id.insert(with_id.size() - 1, ",\"id\":\"" + std::string(64, 'a') + "\"");
    TEST_ASSERT_TRUE(parse_event(with_id, event));
    with_id.insert(with_id.size() - 2, "a");
    TEST_ASSERT_FALSE(parse_event(with_id, event));
}
void authentication() {
    const std::string secret(64, 'a');
    TEST_ASSERT_TRUE(authorized("Bearer " + secret, secret));
    TEST_ASSERT_FALSE(authorized("bearer " + secret, secret));
    TEST_ASSERT_FALSE(authorized("Bearer " + secret + "a", secret));
    TEST_ASSERT_FALSE(authorized("Bearer " + secret.substr(1), secret));
    TEST_ASSERT_FALSE(authorized("Bearer b" + secret.substr(1), secret));
    TEST_ASSERT_FALSE(authorized("Bearer " + secret.substr(1) + "b", secret));
    TEST_ASSERT_FALSE(authorized("", secret));
    TEST_ASSERT_FALSE(authorized("Bearer ", ""));
}
void transitions_and_acknowledgement() {
    Model model;
    TEST_ASSERT_EQUAL_INT(static_cast<int>(State::idle), static_cast<int>(model.agents[0]));
    for (auto state : {State::working, State::done, State::needs_input, State::error}) {
        TEST_ASSERT_TRUE(model.enqueue({"grok", "test", "", state}) == Model::Result::accepted);
        TEST_ASSERT_EQUAL_UINT(1, model.queued());
        TEST_ASSERT_TRUE(model.advance());
        TEST_ASSERT_TRUE(model.agents[0] == state);
        TEST_ASSERT_TRUE(model.agents[1] == State::idle);
        TEST_ASSERT_EQUAL(state == State::needs_input || state == State::error, model.balloon);
        model.acknowledge();
        TEST_ASSERT_FALSE(model.balloon);
        TEST_ASSERT_TRUE(model.agents[0] == state);
    }
    TEST_ASSERT_FALSE(model.advance());
}
void deduplication_and_queue() {
    Model model;
    Event event{"codex", "ok", "same", State::done};
    TEST_ASSERT_TRUE(model.enqueue(event) == Model::Result::accepted);
    TEST_ASSERT_TRUE(model.enqueue(event) == Model::Result::duplicate);
    model.advance();
    TEST_ASSERT_TRUE(model.enqueue(event) == Model::Result::duplicate);
    for (int i = 0; i < 32; ++i) {
        event.id = std::to_string(i);
        TEST_ASSERT_TRUE(model.enqueue(event) == Model::Result::accepted);
        model.advance();
    }
    event.id = "same";
    TEST_ASSERT_TRUE(model.enqueue(event) == Model::Result::accepted);
    for (int i = 0; i < 7; ++i) {
        event.id = "";
        TEST_ASSERT_TRUE(model.enqueue(event) == Model::Result::accepted);
    }
    event.id = "retry-after-full";
    TEST_ASSERT_TRUE(model.enqueue(event) == Model::Result::full);
    model.advance();
    TEST_ASSERT_TRUE(model.enqueue(event) == Model::Result::accepted);
}
int main() {
    UNITY_BEGIN();
    RUN_TEST(json_validation);
    RUN_TEST(limits_and_unicode);
    RUN_TEST(authentication);
    RUN_TEST(transitions_and_acknowledgement);
    RUN_TEST(deduplication_and_queue);
    return UNITY_END();
}
