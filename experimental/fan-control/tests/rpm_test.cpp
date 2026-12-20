#include "../rpm.h"
#include <cassert>
#include <cmath>
#include <cstdio>
#include <initializer_list>
#include <limits>

static bool near(float a, float b, float tolerance = 0.01f) {
  return std::fabs(a - b) <= tolerance;
}

static void modes() {
  yuaxi::Rpm r;
  auto v = r.tick(0, false, 1000, 0, false, 37, false);
  assert(near(v.pwm, 37) && !v.limited && !v.missing);
  v = r.tick(1, true, 0, 0, false, 37, true);
  assert(v.pwm == 0 && !v.missing);
  v = r.tick(2, true, 1000, 1000, true, 37, false);
  assert(near(v.pwm, 37));
  r.reset();
  v = r.tick(3, true, 1000, 1000, true, 42, false);
  assert(near(v.pwm, 42));
}

static void feedback_and_timing() {
  yuaxi::Rpm r;
  auto v = r.tick(0, true, 1200, 600, true, 30, false);
  assert(near(v.pwm, 30));
  v = r.tick(4000, true, 1200, 600, true, 90, false);
  assert(v.pwm > 30 && v.pwm <= 38 && v.limited);
  const float held = v.pwm;
  v = r.tick(8000, true, 1200, 600, false, 90, false);
  assert(near(v.pwm, held));
  v = r.tick(8000, true, 1200, 600, true, 90, true);
  assert(near(v.pwm, held));
  v = r.tick(12000, true, 1200, 600, true, 90, false);
  assert(v.pwm > held && v.pwm <= held + 8.01f);
  r.reset();
  r.tick(0, true, 1000, 1005, true, 50, false);
  assert(near(r.tick(4000, true, 1000, 1005, true, 50, false).pwm, 50));
}

static void safety_and_limits() {
  const float nan = std::numeric_limits<float>::quiet_NaN();
  const float inf = std::numeric_limits<float>::infinity();
  yuaxi::Rpm r;
  auto v = r.tick(0, true, 1000, 0, false, 40, false);
  assert(v.missing && near(v.pwm, 40));
  r.tick(100, true, 1000, 500, true, 40, false);
  assert(!r.tick(12100, true, 1000, nan, false, 40, false).missing);
  v = r.tick(12101, true, 1000, 500, false, 45, false);
  assert(v.missing && near(v.pwm, 45));
  v = r.tick(13000, true, 1000, nan, true, 42, true);
  assert(v.missing && near(v.pwm, 42));
  v = r.tick(14000, true, 1000, 500, true, 42, false);
  assert(!v.missing && near(v.pwm, 42));
  v = r.tick(18000, true, 1000, -1, true, 41, false);
  assert(v.missing && near(v.pwm, 41));
  v = r.tick(22000, true, inf, 500, true, nan, false);
  assert(v.missing && near(v.pwm, 100));
  v = r.tick(23000, true, 0, nan, false, nan, true);
  assert(v.pwm == 0 && !v.missing);
  v = r.tick(24000, false, inf, nan, true, -20, false);
  assert(v.pwm == 0 && !v.missing && v.limited);
  v = r.tick(25000, true, 1000, 1000, true, 90, false, 20, 60);
  assert(near(v.pwm, 60) && v.limited);
  for (uint32_t t = 29000; t < 200000; t += 4000) {
    v = r.tick(t, true, 10000, 1000, true, 40, false, 20, 60);
    assert(v.pwm >= 20 && v.pwm <= 60);
  }
  assert(near(v.pwm, 60));
  v = r.tick(201000, true, 500, 1000, true, 40, false, 20, 60);
  assert(v.pwm < 60);  // No accumulated saturation debt.
  v = r.tick(205000, true, 500, 1000, true, 40, false, 30, 30);
  assert(near(v.pwm, 30));
  v = r.tick(209000, true, 500, 1000, true, 40, false, nan, inf);
  assert(std::isfinite(v.pwm) && v.pwm >= 15 && v.pwm <= 100);
}

static void calibration() {
  yuaxi::Rpm r, plain;
  yuaxi::RpmCalibrationPoint points[] = {{20, 400}, {40, 1000}, {80, 2000}};
  assert(r.set_calibration(points, 3));
  points[1].pwm = 99;  // The table is copied, not borrowed.
  r.tick(0, true, 1000, 1000, true, 40, false);
  plain.tick(0, true, 1000, 1000, true, 40, false);
  const auto calibrated = r.tick(4000, true, 1100, 1000, true, 40, false);
  const auto linear = plain.tick(4000, true, 1100, 1000, true, 40, false);
  assert(near(calibrated.pwm, 47) && near(linear.pwm, 43));
  const yuaxi::RpmCalibrationPoint bad[] = {{20, 400}, {10, 1000}};
  assert(!r.set_calibration(bad, 2));
  assert(!r.set_calibration(nullptr, 2));
  assert(!r.set_calibration(points, 1));
  const yuaxi::RpmCalibrationPoint duplicate[] = {{20, 400}, {40, 400}};
  assert(!r.set_calibration(duplicate, 2));
  const yuaxi::RpmCalibrationPoint invalid[] = {{20, 400}, {101, 1000}};
  assert(!r.set_calibration(invalid, 2));
  const yuaxi::RpmCalibrationPoint nonfinite[] = {
      {20, 400}, {40, std::numeric_limits<float>::infinity()}};
  assert(!r.set_calibration(nonfinite, 2));
  assert(near(r.tick(8000, true, 1200, 1100, true, 40, false).pwm, 53));
  yuaxi::RpmCalibrationPoint too_many[17] = {};
  assert(!r.set_calibration(too_many, 17));
  r.reset();  // Clears calibration as well as runtime history.
  r.tick(0, true, 1000, 1000, true, 40, false);
  assert(near(r.tick(4000, true, 1100, 1000, true, 40, false).pwm, linear.pwm));
  assert(r.set_calibration(nullptr, 0));
}

static void rollover_and_isolation() {
  yuaxi::Rpm a, b;
  const uint32_t start = UINT32_MAX - 1999u;
  a.tick(start, true, 1000, 500, true, 40, false);
  b.tick(start, true, 1000, 1000, true, 65, false);
  auto v = a.tick(uint32_t(start + 4000u), true, 1000, 500, true, 40, false);
  assert(v.pwm > 40 && v.pwm <= 48 && !v.missing);
  assert(near(b.tick(uint32_t(start + 4000u), true, 1000, 1000, true, 65, false).pwm, 65));
  assert(!a.tick(uint32_t(start + 16000u), true, 1000, 0, false, 44, false).missing);
  v = a.tick(uint32_t(start + 16001u), true, 1000, 0, false, 44, false);
  assert(v.missing && near(v.pwm, 44));
  a.reset();
  assert(near(b.tick(uint32_t(start + 8000u), true, 1000, 1000, true, 65, false).pwm, 65));
  a.tick(0, true, 1000, 500, true, 40, false);
  assert(near(a.tick(1000, true, 1000, 500, true, 40, false).pwm, 42));
  assert(near(a.tick(1000, true, 1000, 0, true, 40, false).pwm, 42));
}

// Synthetic plants are test fixtures, not device calibration measurements.
static void simulated_plants() {
  for (float slope : {20.0f, 35.0f, 50.0f}) {
    yuaxi::Rpm r;
    float pwm = 40, rpm = slope * pwm;
    uint32_t now = UINT32_MAX - 10000u;
    for (unsigned i = 0; i < 240; ++i) {
      const auto v = r.tick(now, true, 1200, rpm, true, 40, false);
      assert(!v.missing && std::isfinite(v.pwm));
      assert(v.pwm >= 15 && v.pwm <= 100);
      assert(std::fabs(v.pwm - pwm) <= 8.01f);
      pwm = v.pwm;
      rpm += 0.6f * (slope * pwm - rpm);
      now += 4000;
    }
    assert(std::fabs(rpm - 1200) < 50);
    const float held = pwm;
    for (unsigned i = 0; i < 100; ++i) {
      auto v = r.tick(now, true, 5000, 6000, true, 40, true);
      assert(near(v.pwm, held));
      now += 4000;
    }
    auto v = r.tick(now, true, 1200, rpm, true, 40, false);
    assert(std::fabs(v.pwm - held) <= 8.01f);
    now += 4000;
    for (unsigned i = 0; i < 100; ++i) {
      v = r.tick(now, true, 10000, rpm, true, 40, false);
      pwm = v.pwm;
      rpm += 0.6f * (slope * pwm - rpm);
      now += 4000;
    }
    assert(near(v.pwm, 100) && v.limited);
    v = r.tick(now, true, 1000, rpm, true, 40, false);
    assert(v.pwm < 100 && v.pwm >= 92);
    std::printf("synthetic slope %.0f: convergence, freeze, saturation passed\n", slope);
  }
}

static void transitions_and_edges() {
  yuaxi::Rpm r;
  auto v = r.tick(0, true, 1000, 0, true, 50, false);
  assert(!v.missing && near(v.pwm, 50));  // Zero RPM is real telemetry.
  v = r.tick(11000, true, 1000, 0, true, 50, false);
  assert(v.pwm <= 58);  // Delayed samples do not create an eleven-second step.
  v = r.tick(11001, false, 1000, 0, false, 33, false);
  assert(near(v.pwm, 33));
  v = r.tick(12000, true, 1000, 1000, true, 33, false);
  assert(near(v.pwm, 33));
  v = r.tick(25001, true, 1000, 1000, false, 44, true);
  assert(v.missing && near(v.pwm, 44));  // Freeze cannot hide stale telemetry.
  v = r.tick(26000, true, 1000, 1000, true, 44, true);
  assert(!v.missing && near(v.pwm, 44));
  v = r.tick(30000, true, 1000, std::numeric_limits<float>::infinity(), true, 41, false);
  assert(v.missing && near(v.pwm, 41));
  v = r.tick(34000, true, -1, 1000, true, 41, false);
  assert(v.missing && near(v.pwm, 41));
  r.reset();
  r.tick(0, true, 100, 1000, true, 40, false, 60, 20);
  for (uint32_t t = 4000; t <= 120000; t += 4000)
    v = r.tick(t, true, 100, 1000, true, 40, false, 60, 20);
  assert(near(v.pwm, 20) && v.limited);
  v = r.tick(124000, true, 2000, 1000, true, 40, false, 20, 60);
  assert(v.pwm > 20 && v.pwm <= 28);
  v = r.tick(128000, true, 2000, 1000, false, 40, false, 30, 60);
  assert(near(v.pwm, 30) && v.limited);  // New hard bounds precede slew.
  r.reset();
  assert(r.tick(130000, true, 1000, 1000, false, 40, false).missing);
}

int main() {
  modes();
  feedback_and_timing();
  safety_and_limits();
  calibration();
  rollover_and_isolation();
  simulated_plants();
  transitions_and_edges();
  std::puts("rpm tests passed");
}
