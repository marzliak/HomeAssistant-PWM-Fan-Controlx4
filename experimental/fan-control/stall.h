#pragma once

#include <cmath>
#include <cstdint>

namespace yuaxi {

struct StallResult {
  bool stalled;
  bool missing;
  bool recovered;
};

class Stall {
 public:
  void reset() { *this = Stall{}; }

  StallResult tick(uint32_t now, bool enabled, float demand, float rpm,
                   bool fresh, float floor = 15.0f) {
    if (!std::isfinite(floor)) floor = 15.0f;
    if (floor < 0.0f) floor = 0.0f;
    if (floor > 100.0f) floor = 100.0f;
    if (!enabled || !std::isfinite(demand) || demand <= 0.0f ||
        demand < floor) {
      reset();
      return {false, false, false};
    }
    if (!active_) {
      active_ = true;
      started_ = now;
    }
    if (static_cast<uint32_t>(now - started_) >= kGraceMs)
      grace_complete_ = true;
    // Expire evidence before accepting a new sample, even if no intervening
    // tick reported the gap. Missing telemetry is never a synthetic zero.
    const uint32_t reference = have_valid_ ? valid_time_ : started_;
    if (static_cast<uint32_t>(now - reference) >= kStaleMs) {
      missing_ = true;
      low_count_ = 0;
      high_count_ = 0;
    }
    const bool new_sample = fresh && (!seen_sample_ || now != sample_time_);
    bool valid_sample = false;
    if (new_sample) {
      seen_sample_ = true;
      sample_time_ = now;
      valid_sample = std::isfinite(rpm) && rpm >= 0.0f;
      if (valid_sample) {
        have_valid_ = true;
        valid_time_ = now;
        missing_ = false;
      } else {
        missing_ = true;
        low_count_ = 0;
        high_count_ = 0;
      }
    }
    bool recovered = false;
    if (valid_sample && grace_complete_) {
      if (!stalled_) {
        low_count_ = rpm <= kLowRpm ? low_count_ + 1 : 0;
        if (low_count_ >= 3) stalled_ = true;
      } else {
        high_count_ = rpm >= kRecoveryRpm ? high_count_ + 1 : 0;
        if (high_count_ >= 2) {
          stalled_ = false;
          low_count_ = 0;
          high_count_ = 0;
          recovered = true;
        }
      }
    }
    return {stalled_, missing_, recovered};
  }

 private:
  static constexpr uint32_t kGraceMs = 8000;
  static constexpr uint32_t kStaleMs = 12000;
  static constexpr float kLowRpm = 60.0f;
  static constexpr float kRecoveryRpm = 120.0f;
  bool active_ = false;
  bool grace_complete_ = false;
  bool seen_sample_ = false;
  bool stalled_ = false;
  bool have_valid_ = false;
  bool missing_ = false;
  uint32_t started_ = 0;
  uint32_t sample_time_ = 0;
  uint32_t valid_time_ = 0;
  unsigned low_count_ = 0;
  unsigned high_count_ = 0;
};

}  // namespace yuaxi
