#pragma once

#include <cmath>
#include <cstdint>

namespace yuaxi {

struct ThermalResult {
    float pwm;
    bool fault;
};

class Thermal {
public:
    void reset() { *this = Thermal{}; }

    ThermalResult tick(uint32_t now, bool enabled, bool bound, float temp,
                       bool fresh, float demand, float safe_floor = 100.0f) {
        demand = percent(demand);
        safe_floor = percent(safe_floor);
        if (!enabled || !bound) {
            reset();
            return {demand, false};
        }
        if (!active_) {
            active_ = true;
            last_valid_ = now;
            last_tick_ = now;
        }
        const uint32_t dt = elapsed(now, last_tick_);
        last_tick_ = now;
        bool was_releasing = releasing_;
        // Check age before accepting a sample: a late sample cannot erase an outage.
        if (elapsed(now, last_valid_) >= kGraceMs) {
            latch_fault();
            was_releasing = false;
        }
        if (fresh) {
            const bool valid = valid_temperature(now, temp);
            if (valid) {
                last_valid_ = now;
                last_temp_ = temp;
                have_sample_ = true;
                if (fault_ && !releasing_) {
                    if (recovery_count_ == 0) {
                        recovery_since_ = now;
                        recovery_sample_ = now;
                        recovery_count_ = 1;
                    } else if (elapsed(now, recovery_sample_) >= kRecoverySpacingMs) {
                        recovery_sample_ = now;
                        if (recovery_count_ < 3) ++recovery_count_;
                    }
                    if (recovery_count_ >= 3 &&
                        elapsed(now, recovery_since_) >= kRecoveryMs) {
                        releasing_ = true;
                        release_floor_ = safe_floor;
                        release_target_ = demand;
                    }
                }
            } else {
                recovery_count_ = 0;
                if (fault_) {
                    releasing_ = false;
                    was_releasing = false;
                }
            }
        }
        if (!fault_) return {demand, false};

        if (!releasing_) {
            release_floor_ = safe_floor;
        } else if (was_releasing) {
            if (safe_floor > previous_safe_floor_) {
                if (safe_floor > release_floor_) release_floor_ = safe_floor;
            } else {
                release_floor_ -= kReleasePerSecond * (static_cast<float>(dt) / 1000.0f);
                if (release_floor_ < 0.0f) release_floor_ = 0.0f;
            }
        }
        previous_safe_floor_ = safe_floor;
        if (releasing_ && release_floor_ <= demand && release_floor_ <= release_target_) {
            fault_ = false;
            releasing_ = false;
            recovery_count_ = 0;
        }
        return {fault_ && release_floor_ > demand ? release_floor_ : demand, fault_};
    }

private:
    static constexpr uint32_t kGraceMs = 15000;
    static constexpr uint32_t kRecoveryMs = 10000;
    static constexpr uint32_t kRecoverySpacingMs = 1000;
    static constexpr float kReleasePerSecond = 5.0f;

    bool valid_temperature(uint32_t now, float temp) const {
        if (!std::isfinite(temp) || temp < -55.0f || temp > 125.0f || temp == 85.0f)
            return false;
        // A 10 C allowance plus 5 C/s since the last accepted sample.
        const float allowance = 10.0f + 5.0f *
            (static_cast<float>(elapsed(now, last_valid_)) / 1000.0f);
        return !have_sample_ || std::fabs(temp - last_temp_) <= allowance;
    }
    void latch_fault() {
        fault_ = true;
        releasing_ = false;
        recovery_count_ = 0;
    }
    static uint32_t elapsed(uint32_t now, uint32_t then) { return now - then; }
    static float percent(float value) {
        if (!std::isfinite(value)) return 100.0f;
        return value < 0.0f ? 0.0f : (value > 100.0f ? 100.0f : value);
    }
    bool active_ = false;
    bool have_sample_ = false;
    bool fault_ = false;
    bool releasing_ = false;
    uint32_t last_valid_ = 0;
    uint32_t last_tick_ = 0;
    uint32_t recovery_since_ = 0;
    uint32_t recovery_sample_ = 0;
    unsigned recovery_count_ = 0;
    float last_temp_ = 0.0f;
    float release_floor_ = 0.0f;
    float release_target_ = 0.0f;
    float previous_safe_floor_ = 0.0f;
};

}  // namespace yuaxi
