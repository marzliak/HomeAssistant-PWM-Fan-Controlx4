#pragma once

#include <cmath>
#include <cstdint>
#include "stall.h"
#include "boost.h"
#include "thermal.h"
#include "rpm.h"

namespace yuaxi {

struct SupervisorInput {
  bool stopped = false;
  float demand = 0.0f;
  bool bound = false;
  float temperature = 0.0f;
  bool temperature_fresh = false;
  float rpm = 0.0f;
  bool rpm_fresh = false;
  bool stall_enabled = false;
  bool boost_enabled = false;
  bool thermal_enabled = false;
  bool rpm_enabled = false;
  float target = 0.0f;
  float safe_floor = 100.0f;
  float boost_strength = 100.0f;
  uint32_t boost_duration_ms = 1500;
};

struct SupervisorResult {
  float pwm = 0.0f;
  bool stalled = false;
  bool missing = false;
  bool exhausted = false;
  bool thermal_fault = false;
  bool limited = false;
  bool boosting = false;
  unsigned attempts = 0;
  bool mode_conflict = false;
};

// Serialized tick owner; one instance per channel. No hardware or allocation.
class Supervisor {
 public:
  void reset() { *this = Supervisor{}; }

  SupervisorResult tick(uint32_t now, const SupervisorInput &in) {
    if (in.stopped) {
      reset();
      return {};
    }
    const bool rpm_mode = in.rpm_enabled && !in.bound;
    const bool conflict = in.rpm_enabled && in.bound;
    if (rpm_mode && in.target == 0.0f) {
      reset();
      SupervisorResult out;
      out.mode_conflict = conflict;
      return out;
    }
    const float demand = percent(in.demand);
    const auto thermal = thermal_.tick(now, in.thermal_enabled, in.bound,
        in.temperature, in.temperature_fresh, demand, in.safe_floor);
    const bool protection = thermal.fault;
    // A valid thermal cutoff is not a stalled fan. Never kick or let PI lift it.
    const bool cutoff = in.bound && demand == 0.0f && !protection;
    const float steady = protection ? thermal.pwm :
        (rpm_mode && have_pwm_ ? previous_pwm_ : demand);
    const auto stall = stall_.tick(now, in.stall_enabled && !cutoff,
        steady, in.rpm, in.rpm_fresh);
    const auto boost = boost_.tick(now, in.boost_enabled && !cutoff && !protection,
        cutoff ? 0.0f : steady, stall.stalled, in.boost_strength,
        in.boost_duration_ms);
    const auto rpm = rpm_.tick(now, rpm_mode && !cutoff, in.target, in.rpm,
        in.rpm_fresh, demand, protection || boost.boosting);
    if (!rpm_mode || cutoff || rpm.missing || in.rpm_fresh)
      limited_ = rpm.limited;
    float pwm = cutoff ? 0.0f : rpm.pwm;
    if (protection && thermal.pwm > pwm) pwm = thermal.pwm;
    if (boost.boosting && boost.pwm > pwm) pwm = boost.pwm;
    previous_pwm_ = rpm.pwm;
    have_pwm_ = rpm_mode;
    return {percent(pwm), stall.stalled, stall.missing || rpm.missing,
        boost.exhausted, thermal.fault, limited_, boost.boosting,
        boost.attempts, conflict};
  }

 private:
  static float percent(float value) {
    if (!std::isfinite(value)) return 0.0f;
    return value < 0.0f ? 0.0f : (value > 100.0f ? 100.0f : value);
  }
  Stall stall_;
  Boost boost_;
  Thermal thermal_;
  Rpm rpm_;
  float previous_pwm_ = 0.0f;
  bool have_pwm_ = false;
  bool limited_ = false;
};

}  // namespace yuaxi
