#include "supervisor.h"
#include <cassert>
#include <cmath>
#include <cstdio>
#include <limits>

int main() {
  yuaxi::Supervisor s;
  yuaxi::SupervisorInput i;
  i.demand = 42;
  auto r = s.tick(0, i);
  assert(r.pwm == 42 && !r.boosting);
  i.boost_enabled = true;
  r = s.tick(1, i);
  assert(r.pwm == 100 && r.boosting);
  i.stopped = true;
  r = s.tick(2, i);
  assert(r.pwm == 0 && !r.boosting && !r.stalled);
  r = s.tick(50000, i);
  assert(r.pwm == 0);
  std::puts("supervisor: passthrough, startup boost, explicit stop PASS");
  s.reset();
  i = {};
  i.bound = true;
  i.demand = 0;
  i.boost_enabled = i.stall_enabled = i.rpm_enabled = true;
  i.target = 1500;
  for (uint32_t t = 0; t <= 40000; t += 1000) {
    i.rpm_fresh = t % 4000 == 0;
    r = s.tick(t, i);
    assert(r.pwm == 0 && !r.boosting && !r.stalled && r.mode_conflict);
  }
  i.thermal_enabled = true;
  i.safe_floor = 80;
  s.tick(41000, i);
  r = s.tick(56000, i);
  assert(r.pwm == 80 && r.thermal_fault && !r.boosting);
  i.stopped = true;
  r = s.tick(56001, i);
  assert(r.pwm == 0 && !r.thermal_fault);
  std::puts("supervisor: curve/RPM conflict, cutoff, thermal override, stop priority PASS");

  s.reset();
  i = {};
  i.demand = 40;
  i.rpm_enabled = true;
  i.target = 2000;
  i.rpm = 1000;
  i.rpm_fresh = true;
  r = s.tick(0, i);
  assert(r.pwm == 40);
  r = s.tick(4000, i);
  assert(r.pwm > 40 && r.limited);
  i.rpm_fresh = false;
  r = s.tick(4100, i);
  assert(r.limited);  // Diagnostics describe the latest real control sample.
  i.target = 0;
  i.boost_enabled = true;
  r = s.tick(4101, i);
  assert(r.pwm == 0 && !r.boosting);
  std::puts("supervisor: real PI, saturation, target zero stop PASS");

  s.reset();
  i = {};
  i.demand = 40;
  i.boost_enabled = true;
  r = s.tick(UINT32_MAX - 499, i);
  assert(r.boosting);
  i.demand = 60;
  r = s.tick(1000, i);
  assert(!r.boosting && r.pwm == 60);
  i.demand = std::numeric_limits<float>::quiet_NaN();
  r = s.tick(1001, i);
  assert(r.pwm == 0);
  std::puts("supervisor: rollover, latest demand, nonfinite command PASS");

  s.reset();
  i = {};
  i.demand = 40;
  i.stall_enabled = i.boost_enabled = true;
  for (uint32_t t = 0; t <= 50000; t += 1000) {
    i.rpm_fresh = t % 4000 == 0;
    r = s.tick(t, i);
  }
  assert(r.stalled && r.exhausted && r.attempts == 2 && !r.boosting);
  i.rpm_fresh = false;
  r = s.tick(65000, i);
  assert(r.missing && r.stalled);
  i.stopped = true;
  r = s.tick(65001, i);
  assert(!r.stalled && !r.exhausted && r.pwm == 0);
  std::puts("supervisor: real stall latch, bounded retries, stale tach, reset PASS");

  s.reset();
  i = {};
  i.demand = 0;
  i.rpm_enabled = true;
  i.target = 2000;
  i.rpm_fresh = true;
  r = s.tick(0, i);
  assert(r.pwm >= 15);
  i.boost_enabled = true;
  r = s.tick(4000, i);
  assert(r.boosting);
  const float before = r.pwm;
  i.stopped = true;
  r = s.tick(4001, i);
  assert(before > 0 && r.pwm == 0);
  std::puts("supervisor: RPM zero fallback startup PASS");
}
