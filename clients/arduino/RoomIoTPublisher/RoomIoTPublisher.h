#ifndef ROOMIOT_PUBLISHER_H
#define ROOMIOT_PUBLISHER_H

#include <PubSubClient.h>
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <type_traits>

namespace roomiot_detail {

// Fixed-size JSON object writer. Any error sticks until clear().
template <size_t N>
class JsonObject {
 public:
  JsonObject() { clear(); }

  void clear() {
    buf_[0] = '{';
    buf_[1] = '}';
    buf_[2] = '\0';
    len_ = 1;
    count_ = 0;
    ok_ = true;
  }

  bool ok() const { return ok_; }
  const char* c_str() const { return buf_; }
  size_t length() const { return len_ + 1; }
  void invalidate() { ok_ = false; }

  void number(const char* key, double value, int decimals) {
    if (!isfinite(value)) {
      ok_ = false;
      return;
    }
    if (decimals < 0) decimals = 0;
    if (decimals > 9) decimals = 9;
    char text[64];
    int n = snprintf(text, sizeof(text), "%.*f", decimals, value);
    if (n < 0 || (size_t)n >= sizeof(text)) {
      ok_ = false;
      return;
    }
    start(key);
    append(text);
    finish();
  }

  void integer(const char* key, long long value) {
    char text[32];
    snprintf(text, sizeof(text), "%lld", value);
    start(key);
    append(text);
    finish();
  }

  void unsignedInteger(const char* key, unsigned long long value) {
    char text[32];
    snprintf(text, sizeof(text), "%llu", value);
    start(key);
    append(text);
    finish();
  }

  void text(const char* key, const char* value) {
    start(key);
    if (value) quoted(value);
    else append("null");
    finish();
  }

  void boolean(const char* key, bool value) {
    start(key);
    append(value ? "true" : "false");
    finish();
  }

 private:
  void put(char c) {
    // Reserve one byte for the closing brace and one for the terminator.
    if (!ok_) return;
    if (len_ + 2 >= N) {
      ok_ = false;
      return;
    }
    buf_[len_++] = c;
  }

  void append(const char* s) {
    while (*s && ok_) put(*s++);
  }

  void quoted(const char* s) {
    static const char hex[] = "0123456789abcdef";
    put('"');
    for (const unsigned char* p = (const unsigned char*)s; *p && ok_; ++p) {
      if (*p == '"' || *p == '\\') {
        put('\\');
        put((char)*p);
      } else if (*p < 0x20) {
        append("\\u00");
        put(hex[*p >> 4]);
        put(hex[*p & 15]);
      } else {
        put((char)*p);
      }
    }
    put('"');
  }

  void start(const char* key) {
    if (!key) {
      ok_ = false;
      return;
    }
    if (count_++) put(',');
    quoted(key);
    put(':');
  }

  void finish() {
    buf_[len_] = '}';
    buf_[len_ + 1] = '\0';
  }

  char buf_[N];
  size_t len_;
  size_t count_;
  bool ok_;
};

}  // namespace roomiot_detail

// Builds a flat JSON object without heap allocation.
//   RoomIoTPayload p;
//   p.add("temp", 22.4, 2).add("hum", 51.0, 1);
// If the buffer overflows or a value is NaN/infinite, ok() becomes false and publish() sends nothing.
template <size_t N = 192>
class RoomIoTPayloadBuffer {
  static_assert(N >= 3, "payload buffer is too small");

 public:
  RoomIoTPayloadBuffer& add(const char* key, double value, int decimals = 2) {
    json_.number(key, value, decimals);
    return *this;
  }
  RoomIoTPayloadBuffer& add(const char* key, float value, int decimals = 2) {
    json_.number(key, value, decimals);
    return *this;
  }
  RoomIoTPayloadBuffer& add(const char* key, bool value) {
    json_.boolean(key, value);
    return *this;
  }
  RoomIoTPayloadBuffer& add(const char* key, const char* value) {
    json_.text(key, value);
    return *this;
  }
  RoomIoTPayloadBuffer& add(const char* key, char* value) {
    json_.text(key, value);
    return *this;
  }
  RoomIoTPayloadBuffer& add(const char* key, std::nullptr_t) {
    json_.text(key, nullptr);
    return *this;
  }

  template <typename T, typename std::enable_if<std::is_integral<T>::value && !std::is_same<T, bool>::value, int>::type = 0>
  RoomIoTPayloadBuffer& add(const char* key, T value) {
    if (std::is_signed<T>::value) json_.integer(key, (long long)value);
    else json_.unsignedInteger(key, (unsigned long long)value);
    return *this;
  }

  RoomIoTPayloadBuffer& clear() {
    json_.clear();
    return *this;
  }
  bool ok() const { return json_.ok(); }
  const char* c_str() const { return json_.c_str(); }
  size_t length() const { return json_.length(); }

 private:
  roomiot_detail::JsonObject<N> json_;
};

typedef RoomIoTPayloadBuffer<192> RoomIoTPayload;

// The caller owns the Wi-Fi and MQTT connection. Call begin() after every MQTT connect/reconnect.
// begin() and publish() do not use the optional timer.
class RoomIoTPublisher {
 public:
  RoomIoTPublisher(PubSubClient& mqtt, const char* topic, uint32_t samplingIntervalS = 60,
                   const char* nodeName = nullptr)
      : mqtt_(mqtt), interval_(samplingIntervalS), valid_(true), announced_(false),
        lwtEnabled_(true), timerStarted_(false), lastSample_(0) {
    topic_[0] = '\0';
    node_[0] = '\0';
    driver_[0] = '\0';
    if (!topic || !topic[0] || strlen(topic) + sizeof("/availability") > sizeof(topic_) ||
        strpbrk(topic, "+#")) {
      valid_ = false;
    } else {
      strcpy(topic_, topic);
    }
    if (nodeName) {
      if (strlen(nodeName) >= sizeof(node_)) valid_ = false;
      else strcpy(node_, nodeName);
    }
    if (samplingIntervalS == 0 || samplingIntervalS > 86400) valid_ = false;
  }

  // Optional descriptor field stored by RoomIoT. Call before begin().
  bool setDriverId(const char* driverId) {
    if (!driverId || strlen(driverId) >= sizeof(driver_)) return false;
    strcpy(driver_, driverId);
    return true;
  }

  // Enable or disable LWT (<topic>/availability = "online"/"offline"). Call before connect()/begin().
  void setLwt(bool enabled) { lwtEnabled_ = enabled; }

  // Write "<topic>/availability" into buf. Returns false if invalid or buf is too small.
  bool availabilityTopic(char* buf, size_t bufSize) const {
    if (!valid_ || !buf) return false;
    size_t need = strlen(topic_) + sizeof("/availability");
    if (need > bufSize) return false;
    strcpy(buf, topic_);
    strcat(buf, "/availability");
    return true;
  }

  // Convenience MQTT connect with optional username/password and LWT ("offline" retained on drop),
  // followed by begin(). Backward-compatible: callers may still call mqtt.connect(...) + begin().
  bool connect(const char* clientId, const char* username = nullptr, const char* password = nullptr,
               bool useLwt = true) {
    if (!valid_ || !clientId || !clientId[0]) return false;
    lwtEnabled_ = useLwt;
    bool ok = false;
    if (useLwt) {
      char availTopic[sizeof(topic_)];
      if (!availabilityTopic(availTopic, sizeof(availTopic))) return false;
      ok = mqtt_.connect(clientId, username, password, availTopic, 0, true, "offline");
    } else if (username) {
      ok = mqtt_.connect(clientId, username, password);
    } else {
      ok = mqtt_.connect(clientId);
    }
    return ok && begin();
  }

  // Publish the retained descriptor to <topic>/meta (and "online" to <topic>/availability if LWT enabled).
  bool begin() {
    announced_ = false;
    if (!valid_ || !mqtt_.connected()) return false;
    roomiot_detail::JsonObject<384> meta;
    meta.integer("schema_version", 1);
    if (node_[0]) meta.text("node", node_);
    meta.unsignedInteger("sampling_interval_s", interval_);
    meta.text("transport", "mqtt");
    if (driver_[0]) meta.text("driver_id", driver_);
    if (!meta.ok()) return false;
    char metaTopic[sizeof(topic_)];
    strcpy(metaTopic, topic_);
    strcat(metaTopic, "/meta");
    announced_ = mqtt_.publish(metaTopic, meta.c_str(), true);
    if (announced_ && lwtEnabled_) {
      char availTopic[sizeof(topic_)];
      if (availabilityTopic(availTopic, sizeof(availTopic))) {
        mqtt_.publish(availTopic, "online", true);
      }
    }
    return announced_;
  }

  // Publish a raw JSON object to <topic> (QoS 0, not retained).
  bool publishJson(const char* jsonPayload) {
    if (!valid_ || !jsonPayload) return false;
    if (!mqtt_.connected()) {
      announced_ = false;
      return false;
    }
    if (!announced_ && !begin()) return false;
    return mqtt_.publish(topic_, jsonPayload, false);
  }

  template <size_t N>
  bool publish(const RoomIoTPayloadBuffer<N>& payload) {
    if (!payload.ok()) return false;
    return publishJson(payload.c_str());
  }

  // Optional non-blocking timer. True on the first call, then once per sampling interval.
  // Handles millis() rollover.
  bool shouldSample(unsigned long nowMs) {
    if (!timerStarted_) {
      timerStarted_ = true;
      lastSample_ = nowMs;
      return true;
    }
    unsigned long period = (unsigned long)interval_ * 1000UL;
    unsigned long elapsed = nowMs - lastSample_;
    if (elapsed < period) return false;
    // Skip missed periods instead of publishing a burst.
    lastSample_ = (elapsed - period >= period) ? nowMs : lastSample_ + period;
    return true;
  }

  // Start a new interval from nowMs; the next shouldSample() is true after a full interval.
  void resetTimer(unsigned long nowMs) {
    timerStarted_ = true;
    lastSample_ = nowMs;
  }

 private:
  RoomIoTPublisher(const RoomIoTPublisher&) = delete;
  RoomIoTPublisher& operator=(const RoomIoTPublisher&) = delete;

  PubSubClient& mqtt_;
  char topic_[128];
  char node_[81];
  char driver_[81];
  uint32_t interval_;
  bool valid_;
  bool announced_;
  bool lwtEnabled_;
  bool timerStarted_;
  unsigned long lastSample_;
};

#endif  // ROOMIOT_PUBLISHER_H
