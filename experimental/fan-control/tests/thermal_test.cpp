#include "../thermal.h"

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <initializer_list>
#include <limits>
#include <type_traits>

static unsigned checks = 0;
#define CHECK(condition) do { ++checks; if (!(condition)) { \
    std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #condition); \
    std::exit(1); } } while (false)
static void near(float actual, float expected) {
    if (std::fabs(actual - expected) >= 0.001f)
        std::fprintf(stderr, "PWM actual=%g expected=%g\n", actual, expected);
    CHECK(std::fabs(actual - expected) < 0.001f);
}

static void passthrough() {
    yuaxi::Thermal channel;
    const auto disabled = channel.tick(0, false, true, NAN, true, 38);
    CHECK(!disabled.fault);
    near(disabled.pwm, 38);
    const auto unbound = channel.tick(100, true, false, NAN, true, 62);
    CHECK(!unbound.fault);
    near(unbound.pwm, 62);
    const auto valid = channel.tick(200, true, true, 30, true, 0);
    CHECK(!valid.fault);
    near(valid.pwm, 0);
}

static void grace_and_staleness() {
    yuaxi::Thermal channel;
    CHECK(!channel.tick(100, true, true, NAN, true, 20).fault);
    CHECK(!channel.tick(15099, true, true, NAN, true, 20).fault);
    auto failed = channel.tick(15100, true, true, NAN, true, 20);
    CHECK(failed.fault);
    near(failed.pwm, 100);
    channel.reset();
    CHECK(!channel.tick(0, true, true, 25, true, 20).fault);
    CHECK(!channel.tick(14999, true, true, 25, false, 20).fault);
    CHECK(channel.tick(15000, true, true, 25, false, 20).fault);
    channel.reset();
    for (uint32_t t = 0; t <= 120000; t += 5000) {
        CHECK(!channel.tick(t, true, true, 25, true, 20).fault);
    }
    // A transient invalid sample starts grace; valid telemetry cancels it.
    CHECK(!channel.tick(125000, true, true, NAN, true, 20).fault);
    CHECK(!channel.tick(130000, true, true, 25, true, 20).fault);
    CHECK(!channel.tick(140000, true, true, 25, true, 20).fault);
}

static void invalid_values_and_limits() {
    const float bad[] = {NAN, INFINITY, -INFINITY, -127, -55.01f,
                         125.01f, 85};
    for (float value : bad) {
        yuaxi::Thermal channel;
        CHECK(!channel.tick(0, true, true, value, true, 40).fault);
        CHECK(channel.tick(15000, true, true, value, true, 40).fault);
    }
    for (float value : {-55.0f, 0.0f, 84.9375f, 85.0625f, 125.0f}) {
        yuaxi::Thermal channel;
        channel.tick(0, true, true, value, true, 40);
        CHECK(!channel.tick(5000, true, true, value, true, 40).fault);
        CHECK(!channel.tick(15000, true, true, value, true, 40).fault);
    }
    yuaxi::Thermal channel;
    channel.tick(0, true, true, NAN, true, 40);
    auto result = channel.tick(15000, true, true, NAN, true, 90, 60);
    CHECK(result.fault);
    near(result.pwm, 90);
    near(channel.tick(15001, true, true, NAN, false, 0, 60).pwm, 60);
    near(channel.tick(15002, false, true, NAN, true, -10).pwm, 0);
    near(channel.tick(15003, false, true, NAN, true, 120).pwm, 100);
    near(channel.tick(15004, false, true, NAN, true, NAN).pwm, 100);
}

static void recovery_and_release() {
    yuaxi::Thermal channel;
    channel.tick(0, true, true, NAN, true, 20);
    CHECK(channel.tick(15000, true, true, NAN, true, 20).fault);
    CHECK(channel.tick(20000, true, true, 25, true, 20).fault);
    CHECK(channel.tick(25000, true, true, 25, true, 20).fault);
    auto confirmed = channel.tick(30000, true, true, 25, true, 20);
    CHECK(confirmed.fault);
    near(confirmed.pwm, 100);
    near(channel.tick(31000, true, true, 25, false, 20).pwm, 95);
    near(channel.tick(32000, true, true, 25, false, 98).pwm, 98);
    near(channel.tick(35000, true, true, 25, true, 20).pwm, 75);
    near(channel.tick(40000, true, true, 25, true, 20).pwm, 50);
    near(channel.tick(45000, true, true, 25, true, 20).pwm, 25);
    auto released = channel.tick(46000, true, true, 25, false, 20);
    CHECK(!released.fault);
    near(released.pwm, 20);
    // No elapsed tick time means no release progress.
    channel.reset();
    channel.tick(0, true, true, NAN, true, 0);
    channel.tick(15000, true, true, NAN, true, 0);
    for (unsigned i = 0; i < 20; ++i) {
        CHECK(channel.tick(20000, true, true, 25, true, 0).fault);
    }
    near(channel.tick(20000, true, true, 25, false, 0).pwm, 100);
}

static void plausibility_and_interrupted_recovery() {
    yuaxi::Thermal channel;
    channel.tick(0, true, true, 20, true, 10);
    // Physically implausible jump: 80 C in one second.
    channel.tick(1000, true, true, 100, true, 10);
    CHECK(channel.tick(15000, true, true, 100, false, 10).fault);
    channel.tick(20000, true, true, 25, true, 10);
    channel.tick(25000, true, true, 25, true, 10);
    channel.tick(30000, true, true, NAN, true, 10);
    channel.tick(35000, true, true, 25, true, 10);
    channel.tick(40000, true, true, 25, true, 10);
    near(channel.tick(44000, true, true, 25, false, 10).pwm, 100);
    channel.tick(45000, true, true, 25, true, 10);
    near(channel.tick(46000, true, true, 25, false, 10).pwm, 95);
    near(channel.tick(47000, true, true, NAN, true, 10).pwm, 100);
    // A fresh value at the stale boundary cannot hide the elapsed outage.
    channel.reset();
    channel.tick(0, true, true, 25, true, 10);
    CHECK(channel.tick(15000, true, true, 25, true, 10).fault);
}

static void rollover_reset_and_isolation() {
    const uint32_t start = 0xfffff000u;
    yuaxi::Thermal channel;
    yuaxi::Thermal other;
    CHECK(!channel.tick(start, true, true, NAN, false, 0).fault);
    CHECK(!channel.tick(start + 14999u, true, true, NAN, false, 0).fault);
    CHECK(channel.tick(start + 15000u, true, true, NAN, false, 0).fault);
    CHECK(!other.tick(start + 15000u, true, true, 30, true, 12).fault);
    channel.tick(start + 20000u, true, true, 30, true, 0);
    channel.tick(start + 25000u, true, true, 30, true, 0);
    channel.tick(start + 30000u, true, true, 30, true, 0);
    near(channel.tick(start + 31000u, true, true, 30, false, 0).pwm, 95);
    CHECK(!other.tick(start + 20000u, true, true, 30, true, 12).fault);
    // Explicit operator OFF is enabled=false, not demand=0.
    auto disabled = channel.tick(start + 32000u, false, true, NAN, true, 0);
    CHECK(!disabled.fault);
    near(disabled.pwm, 0);
    CHECK(!channel.tick(start + 33000u, true, true, NAN, false, 0).fault);
    CHECK(channel.tick(start + 48000u, true, true, NAN, false, 0).fault);
    auto unbound = channel.tick(start + 48001u, true, false, NAN, true, 35);
    CHECK(!unbound.fault);
    near(unbound.pwm, 35);
    CHECK(!channel.tick(start + 49000u, true, true, NAN, false, 0).fault);
    channel.reset();
    // Reset may start a new monotonic epoch and must forget all sample history.
    CHECK(!channel.tick(0, true, true, -40, true, 15).fault);
    CHECK(!channel.tick(5000, true, true, -40, true, 15).fault);
    // Recovery and release also cross rollover, not just the grace deadline.
    channel.reset();
    const uint32_t recovery_start = 0xffffc000u;
    channel.tick(recovery_start - 15000u, true, true, NAN, true, 0);
    channel.tick(recovery_start, true, true, NAN, true, 0);
    channel.tick(recovery_start + 5000u, true, true, 25, true, 0);
    channel.tick(recovery_start + 10000u, true, true, 25, true, 0);
    channel.tick(recovery_start + 15000u, true, true, 25, true, 0);
    near(channel.tick(recovery_start + 20000u, true, true, 25, true, 0).pwm, 75);
}

static void freshness_floor_and_recovery_edges() {
    yuaxi::Thermal channel;
    channel.tick(0, true, true, 25, true, 10);
    // Values without a fresh sample are deliberately ignored.
    CHECK(!channel.tick(5000, true, true, NAN, false, 10).fault);
    CHECK(!channel.tick(10000, true, true, 25, false, 10).fault);
    CHECK(channel.tick(15000, true, true, 25, false, 10).fault);
    near(channel.tick(15001, true, true, NAN, true, 20, -1).pwm, 20);
    near(channel.tick(15002, true, true, NAN, true, 20, 120).pwm, 100);
    near(channel.tick(15003, true, true, NAN, true, 20, NAN).pwm, 100);
    channel.tick(20000, true, true, 25, true, 0);
    channel.tick(25000, true, true, 25, true, 0);
    channel.tick(30000, true, true, 25, true, 0);
    near(channel.tick(35000, true, true, 25, true, 0).pwm, 75);
    near(channel.tick(36000, true, true, 25, false, 0, 80).pwm, 70);
    near(channel.tick(37000, true, true, 25, false, 0, 95).pwm, 95);
    // Stale telemetry during release restores the entire configured floor.
    near(channel.tick(50000, true, true, 25, false, 0, 95).pwm, 95);
    CHECK(channel.tick(50000, true, true, 25, false, 0, 95).fault);
}

static void output_invariants() {
    yuaxi::Thermal channel;
    uint32_t random = 17;
    uint32_t now = 0xffff0000u;
    for (unsigned i = 0; i < 12000; ++i) {
        random = random * 1664525u + 1013904223u;
        now += random % 2000u;
        const float demand = static_cast<float>((random >> 8) % 101u);
        const float floor = static_cast<float>((random >> 16) % 101u);
        const bool enabled = i % 101u != 0;
        const bool bound = i % 103u != 0;
        const float temp = i % 13u == 0 ? NAN : 25.0f;
        auto result = channel.tick(now, enabled, bound, temp, i % 5u == 0,
                                   demand, floor);
        CHECK(std::isfinite(result.pwm));
        CHECK(result.pwm >= demand);
        CHECK(result.pwm <= 100);
        if (!enabled || !bound) {
            CHECK(!result.fault);
            near(result.pwm, demand);
        }
    }
}

static void recovery_spacing_and_zero_release() {
    yuaxi::Thermal channel;
    channel.tick(0, true, true, NAN, true, 0);
    channel.tick(15000, true, true, NAN, true, 0);
    channel.tick(20000, true, true, 25, true, 0);
    channel.tick(29999, true, true, 25, true, 0);
    channel.tick(30000, true, true, 25, true, 0);
    near(channel.tick(30500, true, true, 25, false, 0).pwm, 100);
    channel.tick(31000, true, true, 25, true, 0);
    near(channel.tick(32000, true, true, 25, false, 0).pwm, 95);
    for (uint32_t now = 36000; now <= 46000; now += 5000)
        CHECK(channel.tick(now, true, true, 25, true, 0).fault);
    auto stopped = channel.tick(51000, true, true, 25, true, 0);
    CHECK(!stopped.fault);
    near(stopped.pwm, 0);
}

int main() {
    static_assert(std::is_aggregate<yuaxi::ThermalResult>::value, "aggregate result");
    passthrough();
    grace_and_staleness();
    invalid_values_and_limits();
    recovery_and_release();
    plausibility_and_interrupted_recovery();
    rollover_reset_and_isolation();
    freshness_floor_and_recovery_edges();
    recovery_spacing_and_zero_release();
    output_invariants();
    std::printf("thermal: %u checks passed\n", checks);
}
