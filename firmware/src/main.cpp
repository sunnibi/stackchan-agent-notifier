#include <Arduino.h>
#include <Avatar.h>
#include <DNSServer.h>
#include <ESPmDNS.h>
#include <M5Unified.h>
#include <Preferences.h>
#include <WiFi.h>
#include <esp_http_server.h>
#include <esp_system.h>
#include <esp_timer.h>
#include <esp_wifi.h>
#include <nvs.h>
#ifndef NOTIFIER_SCREEN_ONLY
#include <M5StackChan.h>
#endif
#include "notifier_core.hpp"

namespace {
Preferences preferences;
DNSServer dns;
httpd_handle_t server = nullptr;
notifier::Model model;
SemaphoreHandle_t lock;
m5avatar::Avatar avatar;
std::string token;
String ssid, password, ap_name, ap_password;
bool provisioning = false, token_visible = false, face_started = false;
bool switch_network = false;
uint32_t switch_at = 0, last_event = 0, gesture_until = 0;

struct Guard {
    Guard() { xSemaphoreTake(lock, portMAX_DELAY); }
    ~Guard() { xSemaphoreGive(lock); }
};

template<std::size_t bytes>
String random_hex() {
    static const char* hex = "0123456789abcdef";
    std::array<uint8_t, bytes> random{};
    esp_fill_random(random.data(), random.size());
    String value;
    value.reserve(bytes * 2);
    for (uint8_t byte : random) {
        value += hex[byte >> 4]; value += hex[byte & 15];
    }
    return value;
}

// Easy to type on a phone keypad: unbiased decimal digits from the hardware RNG.
String random_digits(std::size_t count) {
    String value;
    value.reserve(count);
    while (value.length() < count) {
        uint8_t byte = 0;
        esp_fill_random(&byte, 1);
        if (byte < 250) value += static_cast<char>('0' + byte % 10);
    }
    return value;
}

void screen_message(const String& message) {
    M5.Display.fillScreen(TFT_BLACK);
    M5.Display.setCursor(8, 8);
    M5.Display.setTextSize(1);
    M5.Display.setTextColor(TFT_WHITE, TFT_BLACK);
    M5.Display.print(message);
}

[[noreturn]] void halt(const String& message) {
    token.clear();  // A failed reset must never continue with the previous token.
    screen_message(message);
    while (true) delay(1000);
}

bool wifi_values_valid(const String& name, const String& pass) {
    return !name.isEmpty() && name.length() <= 32 && pass.length() <= 63
        && (pass.isEmpty() || pass.length() >= 8)
        && notifier::text_valid(std::string(name.c_str(), name.length()), 32)
        && notifier::text_valid(std::string(pass.c_str(), pass.length()), 63);
}

bool read_wifi_values(String& name, String& pass) {
    if (preferences.getType("ssid") != PT_STR
        || preferences.getType("wifi-pass") != PT_STR) return false;
    char stored_name[33]{}, stored_pass[64]{};
    const auto name_length = preferences.getString("ssid", stored_name, sizeof(stored_name));
    const auto pass_length = preferences.getString("wifi-pass", stored_pass, sizeof(stored_pass));
    // This overload counts the terminator: zero means a read error, while one
    // means a valid empty password for an open network.
    if (!name_length || !pass_length || name_length != strlen(stored_name) + 1
        || pass_length != strlen(stored_pass) + 1) return false;
    name = stored_name; pass = stored_pass;
    return wifi_values_valid(name, pass);
}

bool load_wifi(String& name, String& pass) {
    return preferences.getType("configured") == PT_U8
        && preferences.getUChar("configured", 0) == 1 && read_wifi_values(name, pass);
}

bool save_wifi(const String& name, const String& pass) {
    // Invalidate the old transaction before changing either value. Only the
    // final marker makes a complete, read-back-verified pair usable at boot.
    if (!wifi_values_valid(name, pass) || preferences.putBool("configured", false) != 1
        || preferences.putString("ssid", name) != name.length()
        || preferences.putString("wifi-pass", pass) != pass.length()) return false;
    String stored_name, stored_pass;
    if (!read_wifi_values(stored_name, stored_pass) || stored_name != name || stored_pass != pass
        || preferences.putBool("configured", true) != 1) return false;
    return load_wifi(stored_name, stored_pass) && stored_name == name && stored_pass == pass;
}

bool reset_credentials() {
    token.clear();
    const bool cleared = preferences.clear();
    preferences.end();
    // A fresh NVS handle distinguishes missing keys from read/type errors.
    nvs_handle_t stored;
    const auto opened = nvs_open("notifier", NVS_READONLY, &stored);
    bool absent = opened == ESP_ERR_NVS_NOT_FOUND;
    if (opened == ESP_OK) {
        absent = true;
        for (const char* key : {"token", "ssid", "wifi-pass", "configured"}) {
            std::size_t length = 0;
            if (nvs_get_str(stored, key, nullptr, &length) != ESP_ERR_NVS_NOT_FOUND) absent = false;
        }
        nvs_close(stored);
    }
    // Keep persistent storage enabled until the driver's flash configuration
    // has been erased and reloaded. disconnect() alone hides set_config errors
    // in the pinned Arduino core, so also check eraseAP() (esp_wifi_restore).
    if (!WiFi.mode(WIFI_STA)) return false;
    const bool disconnected = WiFi.disconnect(false, true);
    const bool erased = WiFi.eraseAP();
    if (!cleared || !absent || !disconnected || !erased
        || !WiFi.mode(WIFI_OFF) || !WiFi.mode(WIFI_STA)) return false;
    wifi_config_t wifi{};
    if (esp_wifi_get_config(WIFI_IF_STA, &wifi) != ESP_OK) return false;
    for (uint8_t byte : wifi.sta.ssid) if (byte) return false;
    for (uint8_t byte : wifi.sta.password) if (byte) return false;
    if (!WiFi.mode(WIFI_OFF)) return false;
    return preferences.begin("notifier", false);
}

void setup_screen() {
    // Show the digits in groups of four for typing; the password has no spaces.
    String grouped;
    for (std::size_t i = 0; i < ap_password.length(); i += 4) {
        if (i) grouped += ' ';
        grouped += ap_password.substring(i, i + 4);
    }
    String text = "Join " + ap_name + "\nAP password: " + grouped;
    text += "\nOpen http://" + WiFi.softAPIP().toString();
    if (token_visible) {
        text += "\n\nPairing token (shown once):\n";
        text += String(token.substr(0, 32).c_str()) + "\n" + token.substr(32).c_str();
        text += "\n\nSave token, then touch to hide.";
    } else text += "\n\nScan the code with a phone camera,\nthen enter Wi-Fi in the setup page.";
    screen_message(text);
    if (!token_visible) {
        // Standard Wi-Fi QR payload; the name and digits need no escaping.
        M5.Display.qrcode("WIFI:T:WPA;S:" + ap_name + ";P:" + ap_password + ";;", 100, 100, 120);
    }
}

esp_err_t reply(httpd_req_t* request, const char* status, const std::string& body,
                const char* type = "application/json") {
    httpd_resp_set_status(request, status);
    httpd_resp_set_type(request, type);
    httpd_resp_set_hdr(request, "Cache-Control", "no-store");
    httpd_resp_set_hdr(request, "Connection", "close");
    httpd_resp_set_hdr(request, "X-Content-Type-Options", "nosniff");
    return httpd_resp_send(request, body.data(), body.size());
}

bool read_body(httpd_req_t* request, std::string& body) {
    if (request->content_len > notifier::max_body) return false;
    body.resize(request->content_len);
    std::size_t offset = 0;
    while (offset < body.size()) {
        int got = httpd_req_recv(request, &body[offset], body.size() - offset);
        if (got <= 0) return false;
        offset += static_cast<std::size_t>(got);
    }
    return true;
}

// No token is ever returned by the portal, HTTP API, serial output or mDNS.
const char* portal = R"HTML(<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>StackChan Wi-Fi</title><h1>Connect StackChan</h1>
<form id="wifi"><label>Wi-Fi name <input id="ssid" maxlength="32" required></label><br>
<label>Password <input id="password" type="password" maxlength="63"></label><br>
<button>Save Wi-Fi</button></form><p id="result"></p>
<script>document.querySelector('#wifi').onsubmit=async e=>{e.preventDefault();
try{const r=await fetch('/configure',{method:'POST',headers:{'Content-Type':'application/json'},
body:JSON.stringify({ssid:document.querySelector('#ssid').value,password:document.querySelector('#password').value})});
document.querySelector('#result').textContent=r.ok?'Saved. Rejoin your LAN; pair using the token on the device.':'Invalid Wi-Fi settings.';
}catch(e){document.querySelector('#result').textContent='Connection failed. Reconnect to the setup network.';}};</script></html>)HTML";

esp_err_t handle(httpd_req_t* request) {
    if (request->content_len > notifier::max_body)
        return reply(request, "400 Bad Request", "{\"error\":\"body exceeds 1024 bytes\"}");
    const std::string path(request->uri);
    bool in_setup;
    { Guard guard; in_setup = provisioning; }
    if (in_setup) {
        if (request->method == HTTP_GET) return reply(request, "200 OK", portal, "text/html; charset=utf-8");
        if (path != "/configure") return reply(request, "404 Not Found", "{}");
        char type[64] = {};
        httpd_req_get_hdr_value_str(request, "Content-Type", type, sizeof(type));
        if (String(type) != "application/json")
            return reply(request, "400 Bad Request", "{\"error\":\"expected application/json\"}");
        std::string body;
        std::map<std::string, std::string> fields;
        if (!read_body(request, body) || !notifier::StringObject(body).parse(fields)
            || fields.size() != 2 || !fields.count("ssid") || !fields.count("password")
            || fields["ssid"].empty() || fields["ssid"].size() > 32
            || fields["password"].size() > 63
            || (!fields["password"].empty() && fields["password"].size() < 8))
            return reply(request, "400 Bad Request", "{\"error\":\"invalid Wi-Fi settings\"}");
        Guard guard;
        if (!provisioning || switch_network) return reply(request, "409 Conflict", "{}");
        const String next_ssid = fields["ssid"].c_str(), next_password = fields["password"].c_str();
        if (!save_wifi(next_ssid, next_password))
            return reply(request, "500 Internal Server Error", "{\"error\":\"storage failure\"}");
        ssid = next_ssid; password = next_password;
        switch_at = millis() + 1500;
        switch_network = true;
        return reply(request, "200 OK", "{\"ok\":true}");
    }

    char authorization[129] = {};
    const auto length = httpd_req_get_hdr_value_len(request, "Authorization");
    if (length < sizeof(authorization))
        httpd_req_get_hdr_value_str(request, "Authorization", authorization, sizeof(authorization));
    if (!notifier::authorized(authorization, token)) {
        vTaskDelay(pdMS_TO_TICKS(35));
        return reply(request, "401 Unauthorized", "{\"error\":\"unauthorized\"}");
    }
    if (path == "/status" && request->method == HTTP_GET) {
        Guard guard;
        const char* names[] = {"grok", "claude", "codex", "other"};
        std::string body = "{\"version\":\"" + std::string(notifier::version) + "\",\"uptime_s\":"
                         + std::to_string(esp_timer_get_time() / 1000000) + ",\"agents\":{";
        for (int i = 0; i < 4; ++i) {
            if (i) body += ',';
            body += "\"" + std::string(names[i]) + "\":\"" + notifier::state_name(model.agents[i]) + "\"";
        }
        return reply(request, "200 OK", body + "},\"queue\":" + std::to_string(model.queued()) + "}");
    }
    if (path != "/event" || request->method != HTTP_POST)
        return reply(request, "404 Not Found", "{}");
    char content_type[64] = {};
    httpd_req_get_hdr_value_str(request, "Content-Type", content_type, sizeof(content_type));
    if (String(content_type) != "application/json")
        return reply(request, "400 Bad Request", "{\"error\":\"expected application/json\"}");
    std::string body;
    notifier::Event event;
    if (!read_body(request, body) || !notifier::parse_event(body, event))
        return reply(request, "400 Bad Request", "{\"error\":\"invalid event\"}");
    Guard guard;
    auto result = model.enqueue(event);
    if (result == notifier::Model::Result::full)
        return reply(request, "429 Too Many Requests", "{\"error\":\"queue full\"}");
    return reply(request, "200 OK", result == notifier::Model::Result::duplicate
                  ? "{\"ok\":true,\"duplicate\":true}" : "{\"ok\":true,\"duplicate\":false}");
}

void join_lan() {
    { Guard guard; provisioning = false; }
    dns.stop();
    WiFi.softAPdisconnect(true);
    WiFi.mode(WIFI_STA);
    WiFi.begin(ssid.c_str(), password.c_str());
    screen_message("Connecting to Wi-Fi...\nHold screen at boot to reset.");
}

void start_face() {
    // The upstream balloon is fixed at y=220. Reserve separate regions for
    // chips and our bounded, UTF-8-aware balloon instead of clipping it.
    avatar.getFace()->getBoundingRect()->setSize(320, 180);
    avatar.setSpeechFont(&fonts::efontKR_12);
    avatar.start();
    face_started = true;
}

uint16_t state_color(notifier::State state) {
    switch (state) {
        case notifier::State::working: return TFT_CYAN;
        case notifier::State::done: return TFT_GREEN;
        case notifier::State::needs_input: return TFT_YELLOW;
        case notifier::State::error: return TFT_RED;
        default: return TFT_LIGHTGREY;
    }
}

void show_event(const notifier::Event& event) {
    using notifier::State;
    using m5avatar::Expression;
    avatar.setExpression(event.state == State::done ? Expression::Happy :
                         event.state == State::error ? Expression::Sad :
                         event.state == State::working ? Expression::Doubt : Expression::Neutral);
    avatar.setIsAutoBlink(event.state != State::needs_input);
    avatar.setEyeOpenRatio(event.state == State::working ? 0.65f : 1.0f);
    avatar.setMouthOpenRatio(event.state == State::needs_input ? 0.6f : 0.0f);
#ifndef NOTIFIER_SCREEN_ONLY
    if (event.state == State::done) M5StackChan.Motion.move(0, 350, 250);
    else if (event.state == State::needs_input) M5StackChan.Motion.move(100, 500, 250);
    gesture_until = millis() + 550;
#endif
}
}  // namespace

void setup() {
    auto config = M5.config();
    config.internal_mic = false; config.internal_spk = false;
    config.internal_imu = false; config.internal_rtc = false;
    M5.begin(config);
    lock = xSemaphoreCreateMutex();
    if (!lock || !preferences.begin("notifier", false)) {
        screen_message("Storage unavailable. Restart device.");
        while (true) delay(1000);
    }
    screen_message("Starting...\nHold screen for 5 seconds to reset.");
    const auto boot = millis();
    uint32_t held = 0;
    while (millis() - boot < 6500) {
        M5.update();
        if (M5.Touch.getCount()) {
            if (!held) held = millis();
            if (millis() - held >= 5000) {
                if (!reset_credentials()) halt("Factory reset failed. Restart and retry reset.");
                screen_message("Factory reset complete. Release screen.");
                do { delay(20); M5.update(); } while (M5.Touch.getCount());
                break;
            }
        } else { held = 0; if (millis() - boot > 1500) break; }
        delay(20);
    }
    WiFi.persistent(false);
    if (!load_wifi(ssid, password)) { ssid = ""; password = ""; }
    token = preferences.getString("token", "").c_str();
    // Wi-Fi enables the ESP hardware RNG entropy source before token generation.
    if (!WiFi.mode(ssid.isEmpty() ? WIFI_AP : WIFI_STA))
        halt("Wi-Fi activation failed. Restart device.");
    if (token.empty()) {
        token = random_hex<32>().c_str();
        if (preferences.putString("token", token.c_str()) != token.size()) {
            screen_message("Token storage failed. Restart device.");
            while (true) delay(1000);
        }
        token_visible = true;
    }
#ifndef NOTIFIER_SCREEN_ONLY
    M5StackChan.begin();
#endif
    if (ssid.isEmpty()) {
        provisioning = true;
        char suffix[5];
        snprintf(suffix, sizeof(suffix), "%04x", static_cast<unsigned>(ESP.getEfuseMac() & 0xffff));
        ap_name = String("StackChan-") + suffix;
        ap_password = random_digits(16);  // ~53 bits; the QR code avoids typing
        WiFi.softAP(ap_name.c_str(), ap_password.c_str());
        dns.start(53, "*", WiFi.softAPIP());
        setup_screen();
    } else join_lan();
    httpd_config_t http = HTTPD_DEFAULT_CONFIG();
    http.server_port = 80;
    http.max_open_sockets = 2;
    http.stack_size = 8192;
    http.recv_wait_timeout = 1;
    http.send_wait_timeout = 1;
    http.uri_match_fn = httpd_uri_match_wildcard;
    if (httpd_start(&server, &http) != ESP_OK) {
        screen_message("HTTP server failed. Restart device.");
        while (true) delay(1000);
    }
    for (auto method : {HTTP_GET, HTTP_POST}) {
        httpd_uri_t route = {};
        route.uri = "/*"; route.method = method; route.handler = handle;
        httpd_register_uri_handler(server, &route);
    }
}

void loop() {
    M5.update();
    bool in_setup, ready;
    { Guard guard;
      in_setup = provisioning;
      ready = switch_network && static_cast<int32_t>(millis() - switch_at) >= 0 && !token_visible;
      if (ready) { switch_network = false; provisioning = false; }
    }
    if (in_setup) {
        dns.processNextRequest();
        if (token_visible && M5.Touch.getDetail().wasPressed()) {
            token_visible = false; setup_screen();
        }
        if (ready) join_lan();
        delay(10);
        return;
    }
    if (WiFi.status() != WL_CONNECTED) { delay(20); return; }
    if (!face_started) {
        MDNS.begin("stackchan");
        start_face();
        M5.Display.fillRect(0, 180, 320, 60, TFT_BLACK);
    }
    if (M5.Touch.getDetail().wasPressed()) {
        { Guard guard; model.acknowledge(); }
    }
    notifier::Event event;
    bool changed = false;
    { Guard guard;
      if (millis() - last_event >= 1200 && model.advance()) {
          event = model.current; changed = true; last_event = millis();
      }
    }
    if (changed) show_event(event);
    const char* names[] = {"grok", "claude", "codex", "other"};
    std::array<notifier::State, 4> states;
    bool balloon;
    std::string title;
    { Guard guard; states = model.agents; balloon = model.balloon; title = model.current.title; }
    M5.Display.setTextSize(1);
    for (int i = 0; i < 4; ++i) {
        M5.Display.fillRoundRect(i * 80 + 2, 182, 76, 20, 4, state_color(states[i]));
        M5.Display.setTextColor(TFT_BLACK);
        M5.Display.drawCenterString(names[i], i * 80 + 40, 184, &fonts::Font2);
    }
    M5.Display.fillRect(0, 203, 320, 37, TFT_BLACK);
    if (balloon) {
        M5.Display.fillRoundRect(4, 208, 312, 31, 4, TFT_WHITE);
        M5.Display.fillTriangle(20, 208, 26, 203, 32, 208, TFT_WHITE);
        M5.Display.setTextColor(TFT_BLACK, TFT_WHITE);
        const auto first = notifier::truncate_utf8(title, 20);
        const auto second = title.substr(first.size());
        M5.Display.drawString(first.c_str(), 10, 210, &fonts::efontKR_12);
        M5.Display.drawString(second.c_str(), 10, 224, &fonts::efontKR_12);
    }
#ifndef NOTIFIER_SCREEN_ONLY
    if (gesture_until && static_cast<int32_t>(millis() - gesture_until) >= 0) {
        M5StackChan.Motion.move(0, 450, 250); gesture_until = 0;
    }
#endif
    delay(30);
}
