#pragma once

#include <cmath>
#include <cstddef>
#include <cstdint>

namespace yuaxi {

struct RpmResult { float pwm; bool limited; bool missing; };
struct RpmCalibrationPoint { float pwm; float rpm; };

class Rpm {
 public:
  void reset() {
    clear_runtime();
    calibration_count_ = 0;
    for (auto &point : calibration_) point = {0, 0};
  }

  // Configuration only; call between control runs, not concurrently with tick.
  // Rejected tables leave the preceding configuration unchanged.
  bool set_calibration(const RpmCalibrationPoint *points, std::size_t count) {
    if (count == 0) { calibration_count_ = 0; return true; }
    if (!points || count < 2 || count > 16) return false;
    for (std::size_t i = 0; i < count; ++i) {
      if (!std::isfinite(points[i].pwm) || !std::isfinite(points[i].rpm) ||
          points[i].pwm < 0 || points[i].pwm > 100 || points[i].rpm < 0 ||
          (i && (points[i].pwm <= points[i - 1].pwm ||
                 points[i].rpm <= points[i - 1].rpm))) return false;
    }
    for (std::size_t i = 0; i < count; ++i) calibration_[i] = points[i];
    calibration_count_ = count;
    return true;
  }

  RpmResult tick(uint32_t now, bool enabled, float target, float rpm,
                 bool fresh, float fallback, bool freeze,
                 float min_pwm = 15.0f, float max_pwm = 100.0f) {
    if (!enabled || target == 0.0f) {
      clear_runtime();
      const float value = enabled ? 0.0f : clamp(finite_or(fallback, 100.0f), 0, 100);
      return {value, !enabled && value != fallback, false};
    }
    float low = clamp(finite_or(min_pwm, 15.0f), 0, 100);
    float high = clamp(finite_or(max_pwm, 100.0f), 0, 100);
    if (low > high) { const float temp = low; low = high; high = temp; }
    const float safe = clamp(finite_or(fallback, 100.0f), low, high);
    const bool invalid_target = !std::isfinite(target) || target < 0;
    const bool invalid_sample = fresh && (!std::isfinite(rpm) || rpm < 0);
    const bool stale = have_sample_ && uint32_t(now - sample_time_) > 12000u;
    if (stale) { active_ = false; have_sample_ = false; }
    if (invalid_target || invalid_sample || (!fresh && !have_sample_)) {
      clear_runtime();
      return {safe, safe != fallback, true};
    }
    if (!fresh) {
      const float next = clamp(pwm_, low, high);
      const bool limited = next != pwm_;
      pwm_ = next;
      return {pwm_, limited, false};
    }
    float error = target - rpm;
    const float feedforward = lookup(target);
    if (std::fabs(error) <= std::fmax(20.0f, target * 0.02f)) error = 0;
    if (!active_) {
      pwm_ = safe;
      previous_error_ = error;
      previous_feedforward_ = feedforward;
      sample_time_ = now;
      active_ = true;
      have_sample_ = true;
      return {pwm_, pwm_ != fallback, false};
    }
    const float dt = std::fmin(static_cast<float>(uint32_t(now - sample_time_)) * 0.001f, 4.0f);
    sample_time_ = now;
    // Track applied output: no hidden integral debt behind slew/saturation.
    const float requested = pwm_ + feedforward - previous_feedforward_ +
                            0.01f * (error - previous_error_) + 0.005f * error * dt;
    previous_error_ = error;
    previous_feedforward_ = feedforward;
    const float bounded = clamp(pwm_, low, high);
    if (freeze) {
      const bool limited = bounded != pwm_;
      pwm_ = bounded;
      return {pwm_, limited, false};
    }
    const float step = 2.0f * dt;
    const float next = clamp(clamp(requested, pwm_ - step, pwm_ + step), low, high);
    pwm_ = next;
    return {pwm_, next != requested, false};
  }

 private:
  void clear_runtime() {
    active_ = have_sample_ = false;
    pwm_ = previous_error_ = previous_feedforward_ = 0;
    sample_time_ = 0;
  }
  float lookup(float target) const {
    if (!calibration_count_) return 0;
    if (target <= calibration_[0].rpm) return calibration_[0].pwm;
    for (std::size_t i = 1; i < calibration_count_; ++i) {
      if (target <= calibration_[i].rpm) {
        const auto &a = calibration_[i - 1];
        const auto &b = calibration_[i];
        return a.pwm + (b.pwm - a.pwm) * ((target - a.rpm) / (b.rpm - a.rpm));
      }
    }
    return calibration_[calibration_count_ - 1].pwm;
  }
  static float finite_or(float value, float otherwise) {
    return std::isfinite(value) ? value : otherwise;
  }
  static float clamp(float value, float low, float high) {
    return std::fmax(low, std::fmin(high, value));
  }
  bool active_ = false;
  bool have_sample_ = false;
  float pwm_ = 0.0f;
  float previous_error_ = 0.0f;
  float previous_feedforward_ = 0.0f;
  uint32_t sample_time_ = 0;
  RpmCalibrationPoint calibration_[16] = {};
  std::size_t calibration_count_ = 0;
};

}  // namespace yuaxi
