#pragma once

#include <cmath>
#include <cstdint>

namespace yuaxi {

struct BoostResult {
  float pwm;
  bool boosting;
  bool exhausted;
  unsigned attempts;
};

class Boost {
 public:
  // Call from the same serialized context as tick(), once per channel.
  void reset() { *this = Boost{}; }

  BoostResult tick(uint32_t now, bool enabled, float demand, bool stalled,
                   float strength = 100.0f, uint32_t duration_ms = 1500) {
    demand = percent(demand, 0.0f);
    strength = percent(strength, 100.0f);
    if (!enabled || demand == 0.0f) {
      reset();
      return {demand, false, false, 0};
    }
    if (!started_) {
      started_ = true;
      begin(now, strength, duration_ms);
    }
    if (active_ && uint32_t(now - since_) >= duration_) {
      active_ = false;
      // Start at the observed output transition, not the nominal deadline.
      cooling_ = true;
      cooled_since_ = now;
    }
    if (cooling_ && uint32_t(now - cooled_since_) >= 8000) cooling_ = false;

    // Recovery is observed only outside a kick; a toggling fault never rearms.
    if (active_ || stalled) {
      recovering_ = false;
    } else {
      if (!recovering_) {
        recovering_ = true;
        recovery_since_ = now;
      }
      if (uint32_t(now - recovery_since_) >= 12000) attempts_ = 0;
    }
    if (!active_ && !cooling_ && stalled && attempts_ < 2 && duration_ms != 0) {
      ++attempts_;
      recovering_ = false;
      begin(now, strength, duration_ms);
    }
    return {active_ && strength_ > demand ? strength_ : demand,
            active_, attempts_ == 2 && !active_, attempts_};
  }

 private:
  void begin(uint32_t now, float strength, uint32_t duration_ms) {
    active_ = duration_ms != 0;
    since_ = now;
    duration_ = duration_ms > 10000 ? 10000 : duration_ms;
    strength_ = strength;
  }

  static float percent(float value, float invalid) {
    if (!std::isfinite(value)) return invalid;
    return value < 0.0f ? 0.0f : (value > 100.0f ? 100.0f : value);
  }

  bool started_ = false;
  bool active_ = false;
  bool cooling_ = false;
  bool recovering_ = false;
  unsigned attempts_ = 0;
  uint32_t since_ = 0;
  uint32_t cooled_since_ = 0;
  uint32_t recovery_since_ = 0;
  uint32_t duration_ = 0;
  float strength_ = 100.0f;
};

}  // namespace yuaxi
