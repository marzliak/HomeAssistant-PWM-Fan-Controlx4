#include "../boost.h"

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <limits>
#include <type_traits>

static unsigned checks = 0;
static void check(bool condition, const char* label) {
  ++checks;
  if (!condition) {
    std::fprintf(stderr, "FAIL: %s\n", label);
    std::exit(1);
  }
}

static void startup() {
  yuaxi::Boost b;
  auto r = b.tick(10, true, 30, false);
  check(r.boosting && r.pwm == 100 && r.attempts == 0 && !r.exhausted,
        "startup is separate from retries");
  r = b.tick(1509, true, 45, false);
  check(r.boosting, "startup lasts until deadline");
  r = b.tick(1510, true, 45, false);
  check(!r.boosting && r.pwm == 45, "startup returns latest demand");
  r = b.tick(50000, true, 60, false);
  check(!r.boosting && r.pwm == 60, "healthy demand changes do not restart");
}

static void bounded_retries() {
  yuaxi::Boost b;
  b.tick(0, true, 25, true);
  b.tick(1500, true, 25, true);
  check(!b.tick(9499, true, 25, true).boosting, "startup cooldown");
  auto r = b.tick(9500, true, 25, true);
  check(r.boosting && r.attempts == 1, "first stall retry");
  r = b.tick(11000, true, 35, true);
  check(!r.boosting && r.pwm == 35, "retry finishes");
  check(!b.tick(18999, true, 35, true).boosting, "full tach cooldown");
  r = b.tick(19000, true, 35, true);
  check(r.boosting && r.attempts == 2, "second stall retry");
  r = b.tick(20500, true, 35, true);
  check(!r.boosting && r.exhausted && r.attempts == 2, "exhausted after second");
  for (uint32_t t = 20501; t < 100000; ++t) {
    r = b.tick(t, true, 35, (t % 2) == 0);
    check(!r.boosting && r.exhausted && r.attempts == 2,
          "stall toggles cannot rearm exhausted fault");
  }
  b.tick(100000, true, 35, false);
  check(b.tick(111998, true, 35, false).exhausted,
        "brief recovery does not rearm");
  r = b.tick(111999, true, 35, false);
  check(!r.exhausted && r.attempts == 0 && !r.boosting,
        "sustained recovery rearms retries only");
  r = b.tick(112000, true, 35, true);
  check(r.boosting && r.attempts == 1, "new fault gets retry budget");
}

static void cancellation_and_reset() {
  yuaxi::Boost b;
  auto r = b.tick(0, false, 37, true);
  check(r.pwm == 37 && !r.boosting && r.attempts == 0 && !r.exhausted,
        "disabled passes fallback without startup");
  check(b.tick(1, true, 37, true).boosting, "enable starts startup");
  r = b.tick(2, true, 0, true);
  check(r.pwm == 0 && !r.boosting && r.attempts == 0, "OFF cancels immediately");
  check(b.tick(3, true, 37, false).boosting, "OFF rearms startup");
  r = b.tick(4, false, 29, true);
  check(!r.boosting && r.pwm == 29, "disable cancels immediately");
  check(b.tick(5, true, 37, false).boosting, "disable clears startup state");
  b.reset();
  r = b.tick(6, true, 37, false);
  check(r.boosting && r.attempts == 0 && !r.exhausted, "explicit reset clears state");
}

static void limits() {
  yuaxi::Boost b;
  check(b.tick(0, true, 30, false, 200, UINT32_MAX).pwm == 100,
        "strength upper clamp");
  check(b.tick(9999, true, 30, false, 1, 1).boosting,
        "duration snapshot cannot be shortened mid-kick");
  check(!b.tick(10000, true, 30, false).boosting, "duration capped at ten seconds");
  b.reset();
  check(b.tick(0, true, 60, false, -1).pwm == 60, "weak kick never lowers demand");
  check(b.tick(1, true, 90, false).pwm == 90, "latest demand wins over snapshot");
  b.reset();
  auto r = b.tick(0, true, 150, false);
  check(r.pwm == 100, "demand upper clamp");
  r = b.tick(1, true, -1, true);
  check(r.pwm == 0 && !r.boosting, "negative demand means OFF");
  const float invalid[] = {std::numeric_limits<float>::quiet_NaN(),
                           std::numeric_limits<float>::infinity(),
                           -std::numeric_limits<float>::infinity()};
  for (float value : invalid) {
    b.reset();
    r = b.tick(0, true, 30, false, value);
    check(r.pwm == 100, "invalid strength uses safe default");
    r = b.tick(1, true, value, true);
    check(r.pwm == 0 && !r.boosting && r.attempts == 0,
          "nonfinite demand cancels and resets");
    r = b.tick(2, false, value, true);
    check(r.pwm == 0 && !r.boosting, "disabled output remains finite");
  }
  b.reset();
  r = b.tick(0, true, 40, true, 100, 0);
  check(!r.boosting && r.pwm == 40 && r.attempts == 0, "zero duration disables kicks");
  r = b.tick(50000, true, 40, true, 100, 0);
  check(!r.boosting && r.attempts == 0, "zero duration consumes no retry budget");
  r = b.tick(50001, true, 40, true, 80, 1);
  check(r.boosting && r.attempts == 1 && r.pwm == 80,
        "nonzero duration permits retry without delayed startup");
  check(!b.tick(50002, true, 40, true).boosting, "one millisecond duration supported");
}

static void rollover_and_isolation() {
  const uint32_t start = UINT32_MAX - 999;
  yuaxi::Boost a;
  yuaxi::Boost b;
  a.tick(start, true, 20, true);
  check(a.tick(uint32_t(start + 1499), true, 20, true).boosting,
        "startup survives timestamp rollover");
  check(!a.tick(uint32_t(start + 1500), true, 20, true).boosting,
        "startup expires across rollover");
  check(!a.tick(uint32_t(start + 9499), true, 20, true).boosting,
        "cooldown before rollover deadline");
  auto r = a.tick(uint32_t(start + 9500), true, 20, true);
  check(r.boosting && r.attempts == 1, "retry deadline across rollover");
  check(b.tick(100, true, 55, false, 70).pwm == 70, "second channel starts independently");
  b.reset();
  check(a.tick(uint32_t(start + 9501), true, 20, true).attempts == 1,
        "second channel reset cannot affect first");

  // A late tick must not retroactively assume unboosted tach observation.
  a.reset();
  a.tick(0, true, 20, true);
  check(!a.tick(50000, true, 20, true).boosting, "late tick ends kick first");
  check(!a.tick(57999, true, 20, true).boosting, "late tick starts full cooldown");
  check(a.tick(58000, true, 20, true).boosting, "late tick cooldown eventually expires");

  a.reset();
  a.tick(start, true, 20, true, 100, 1);
  a.tick(uint32_t(start + 1), true, 20, true);
  a.tick(uint32_t(start + 8001), true, 20, true, 100, 1);
  a.tick(uint32_t(start + 8002), true, 20, true);
  a.tick(uint32_t(start + 16002), true, 20, true, 100, 1);
  a.tick(uint32_t(start + 16003), true, 20, true);
  const uint32_t recovery = UINT32_MAX - 6000;
  a.tick(recovery, true, 20, false);
  check(a.tick(uint32_t(recovery + 11999), true, 20, false).exhausted,
        "recovery delay across rollover");
  check(!a.tick(uint32_t(recovery + 12000), true, 20, false).exhausted,
        "sustained recovery deadline across rollover");
}

int main() {
  static_assert(std::is_aggregate<yuaxi::BoostResult>::value, "aggregate result");
  startup();
  bounded_retries();
  cancellation_and_reset();
  limits();
  rollover_and_isolation();
  std::printf("PASS: %u checks\n", checks);
}
