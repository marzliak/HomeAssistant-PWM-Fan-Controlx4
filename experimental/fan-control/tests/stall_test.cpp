#include "../stall.h"
#include <cstdio>
#include <cstdlib>
#include <limits>

namespace {
unsigned checks = 0;
void check(bool condition, const char *message) {
  ++checks;
  if (!condition) {
    std::fprintf(stderr, "FAIL: %s\n", message);
    std::exit(1);
  }
}
void startup_and_stall() {
  yuaxi::Stall s;
  check(!s.tick(0, true, 50, 0, true).stalled, "startup is not a stall");
  check(!s.tick(4000, true, 50, 0, true).stalled, "startup sample ignored");
  check(!s.tick(8000, true, 50, 0, true).stalled, "first eligible low");
  check(!s.tick(12000, true, 50, 0, true).stalled, "second eligible low");
  check(s.tick(16000, true, 50, 0, true).stalled, "third eligible low latches");
  check(s.tick(16001, true, 50, 500, false).stalled, "cached RPM cannot recover");
}
void recovery() {
  yuaxi::Stall s;
  s.tick(0, true, 50, 0, true);
  s.tick(8000, true, 50, 60, true);
  s.tick(12000, true, 50, 60, true);
  check(s.tick(16000, true, 50, 60, true).stalled, "low boundary included");
  check(!s.tick(20000, true, 50, 120, true).recovered, "one high not recovery");
  check(!s.tick(20000, true, 50, 120, true).recovered, "duplicate fresh ignored");
  check(s.tick(24000, true, 50, 119, true).stalled, "deadband interrupts recovery");
  s.tick(28000, true, 50, 120, true);
  auto r = s.tick(32000, true, 50, 120, true);
  check(!r.stalled && r.recovered && !r.missing, "two highs recover");
  check(!s.tick(32001, true, 50, 120, false).recovered, "recovered is one tick pulse");
}
void missing_samples() {
  yuaxi::Stall s;
  check(!s.tick(0, true, 50, 0, false).missing, "no sample startup grace");
  check(!s.tick(11999, true, 50, 0, false).missing, "before stale boundary");
  auto r = s.tick(12000, true, 50, 0, false);
  check(r.missing && !r.stalled, "missing does not imply zero RPM");
  check(!s.tick(12001, true, 50, 0, true).missing, "valid sample clears missing");
  s.tick(16001, true, 50, 0, true);
  const float invalid[] = {std::numeric_limits<float>::quiet_NaN(),
                           std::numeric_limits<float>::infinity(),
                           -std::numeric_limits<float>::infinity(), -1.0f};
  uint32_t now = 20001;
  for (float rpm : invalid) {
    r = s.tick(now, true, 50, rpm, true);
    check(r.missing && !r.stalled, "invalid is missing, breaks low sequence");
    now += 4000;
  }
  check(!s.tick(now, true, 50, 0, true).stalled, "first low after invalid starts again");
  s.tick(now + 4000, true, 50, 0, true);
  check(s.tick(now + 8000, true, 50, 0, true).stalled, "valid lows latch again");
  s.tick(now + 12000, true, 50, 200, true);
  r = s.tick(now + 24000, true, 50, 200, false);
  check(r.missing && r.stalled && !r.recovered, "stale retains stall");
  r = s.tick(now + 24001, true, 50, 200, true);
  check(r.stalled && !r.recovered && !r.missing, "stale breaks recovery sequence");
  check(s.tick(now + 28001, true, 50, 200, true).recovered, "fresh recovery after stale");
}
void limits_reset_and_isolation() {
  yuaxi::Stall a, b;
  const auto latch = [](yuaxi::Stall &s, uint32_t start, float demand,
                        float floor = 15.0f) {
    s.tick(start, true, demand, 0, true, floor);
    s.tick(start + 8000, true, demand, 0, true, floor);
    s.tick(start + 12000, true, demand, 0, true, floor);
    return s.tick(start + 16000, true, demand, 0, true, floor);
  };
  check(latch(a, 0, 15).stalled, "floor equality is eligible");
  auto r = a.tick(16001, false, 100, 0, true);
  check(!r.stalled && !r.missing && !r.recovered, "disable clears all without recovery");
  check(!a.tick(20000, false, 100, 0, true).stalled, "disabled cannot stall");
  check(latch(a, 24000, 100).stalled, "maximum demand eligible");
  check(!a.tick(40001, true, 0, 0, true, 0).stalled, "zero is off even at zero floor");
  check(!latch(a, 44000, 14.99f).stalled, "below floor never stalls");
  check(!latch(a, 64000, 49, 50).stalled, "custom floor respected");
  check(latch(a, 84000, 50, 50).stalled, "custom floor equality eligible");
  a.reset();
  check(!a.tick(100001, true, 50, 0, true).stalled, "reset clears latch and starts grace");
  a.reset();
  check(latch(a, 104000, 1, -20).stalled, "negative floor clamps to zero");
  a.reset();
  check(!latch(a, 124000, 99, 200).stalled, "oversize floor clamps to 100");
  check(latch(a, 144000, 100, 200).stalled, "clamped maximum floor equality");
  const float nan = std::numeric_limits<float>::quiet_NaN();
  check(!a.tick(160001, true, nan, 0, true).stalled, "nonfinite demand clears state");
  check(!latch(a, 164000, 14, nan).stalled, "nonfinite floor defaults to 15");
  check(latch(a, 184000, 15, nan).stalled, "default floor used for NaN");
  check(!b.tick(200000, true, 50, 500, true).stalled, "other channel not latched");
  b.reset();
  check(a.tick(200001, true, 50, 0, false).stalled, "other channel reset isolated");
  a.reset();
  check(!a.tick(204000, true, 50, 0, false).missing, "reset clears missing timers");
}
void timing_duplicates_and_rollover() {
  const uint32_t starts[] = {0u, UINT32_MAX - 6000u};
  for (uint32_t start : starts) {
    yuaxi::Stall s;
    s.tick(start, true, 50, 0, true);
    s.tick(start + 7999u, true, 50, 0, true);
    check(!s.tick(start + 8000u, true, 50, 0, true).stalled, "grace inclusive boundary");
    for (unsigned n = 0; n != 50; ++n)
      check(!s.tick(start + 8000u, true, 50, 0, true).stalled, "same timestamp deduplicated");
    check(!s.tick(start + 12000u, true, 50, 0, false).stalled, "cached low not counted");
    check(!s.tick(start + 12000u, true, 50, 0, true).stalled, "fresh after cached tick counts once");
    check(s.tick(start + 16000u, true, 50, 0, true).stalled, "stall timing across rollover");
    s.tick(start + 20000u, true, 50, 120, true);
    check(s.tick(start + 24000u, true, 50, 120, true).recovered, "recovery across rollover");
    check(!s.tick(start + 35999u, true, 50, 120, false).missing, "stale minus one across rollover");
    check(s.tick(start + 36000u, true, 50, 120, false).missing, "stale boundary across rollover");
  }
}
void interrupted_evidence() {
  yuaxi::Stall s;
  s.tick(0, true, 50, 0, true);
  s.tick(8000, true, 50, 0, true);
  s.tick(12000, true, 50, 61, true);
  s.tick(16000, true, 50, 0, true);
  check(!s.tick(20000, true, 50, 0, true).stalled, "above low boundary breaks sequence");
  check(!s.tick(32000, true, 50, 0, true).stalled, "unobserved stale gap breaks low sequence");
  s.tick(36000, true, 50, 0, true);
  check(s.tick(40000, true, 50, 0, true).stalled, "three after gap latch");
  s.tick(44000, true, 50, 200, true);
  auto r = s.tick(48000, true, 50, std::numeric_limits<float>::quiet_NaN(), true);
  check(r.missing && r.stalled && !r.recovered, "invalid retains latch");
  check(!s.tick(52000, true, 50, 200, true).recovered, "invalid breaks high sequence");
  check(s.tick(56000, true, 50, 200, true).recovered, "recovery requires two after invalid");
  s.reset();
  s.tick(0, true, 50, 0, true);
  s.tick(8000, true, 50, 0, true);
  s.tick(12000, true, 50, 0, true);
  check(!s.tick(12001, true, 14, 0, false).stalled, "below floor clears partial evidence");
  check(!s.tick(16000, true, 50, 0, true).stalled, "eligibility restart gets grace");
}
void long_running_channel() {
  yuaxi::Stall s;
  s.tick(0, true, 50, 500, true);
  s.tick(0x70000000u, true, 50, 500, true);
  s.tick(0xe0000000u, true, 50, 500, true);
  s.tick(0, true, 50, 0, true);
  s.tick(4000, true, 50, 0, true);
  check(s.tick(8000, true, 50, 0, true).stalled, "completed grace never repeats on clock wrap");
}
}
int main() {
  startup_and_stall();
  recovery();
  missing_samples();
  limits_reset_and_isolation();
  timing_duplicates_and_rollover();
  interrupted_evidence();
  long_running_channel();
  std::printf("PASS: %u checks\n", checks);
}
