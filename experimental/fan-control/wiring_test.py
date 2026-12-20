"""Execute generated ESPHome lambdas on a small host I/O facade, not ESP-IDF.

This checks wiring behavior with the four real algorithms. It does not replace
ESPHome schema/code generation or an actual ESP32 firmware link/hardware test.
"""
import argparse
import os
import sys
from pathlib import Path
import subprocess
import tempfile

import generate

SCRATCH = Path(tempfile.gettempdir())
COMPILER = os.environ.get("ZIG_PYTHON", sys.executable)


def run():
    with tempfile.TemporaryDirectory(prefix="sol-wiring-", dir=SCRATCH) as tmp:
        directory = Path(tmp)
        config = generate.load_generated(generate.generate(directory).read_text(encoding="utf-8"))
        declarations = [f'{g["type"]} {g["id"]} = {g["initial_value"]};' for g in config["globals"]]
        for key, kind in (("sensor", "Scalar"), ("number", "Scalar"), ("switch", "Switch"),
                          ("select", "Select"), ("fan", "Fan"), ("output", "Output")):
            for item in config[key]:
                if "id" in item:
                    declarations.append(f'{kind} {item["id"]};')
        source = r'''
#include "supervisor.h"
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <string>
#define id(x) x
uint32_t fake_now = 0;
uint32_t millis() { return fake_now; }
struct Scalar { float state = 0; };
struct Switch { bool state = false; void turn_on() { state = true; } void turn_off() { state = false; } };
struct Select { std::string value = "Unbound"; std::string current_option() const { return value; } };
struct Fan { bool state = false; int speed = 37; };
struct Output { float level = 0; void set_level(float x) { level = x; } };
'''
        source += "\n".join(declarations)
        source += "\nvoid apply() {\n" + config["script"][0]["then"][0]["lambda"] + "\n}\n"
        source += "void curve() {\n" + config["interval"][0]["then"][0]["lambda"] + "\n}\n"
        source += "void boot() {\n" + config["esphome"]["on_boot"][0]["then"][0]["lambda"] + "\n}\n"
        for n in range(1, 5):
            source += f"void command{n}() {{\n" + config["fan"][n - 1]["on_state"][0]["lambda"] + "\napply();\n}\n"
        source += r'''
int main() {
  boot();
  my_fan1.state = true; command1();
  assert(fan1_pwm.level == 0.37f && fan1_pwr.state);
  f1_source.value = "Temp A";
  f1_t_min.state = 30; f1_t_max.state = 50;
  f1_f_min.state = 0; f1_f_max.state = 100;
  temp_a.state = 40; ++temp_a_sequence;
  curve(); apply();
  assert(fan1_pwm.level == 0.5f && f1_manual == 37 && my_fan1.speed == 37);
  temp_a.state = 30.01f; curve(); apply();
  assert(fan1_pwm.level == 0.01f && fan1_pwr.state);  // Factory speed_count clamps zero to 1.
  temp_a.state = 30; curve(); apply();
  assert(fan1_pwm.level == 0 && !fan1_pwr.state);
  temp_a.state = 40; curve(); apply();
  temp_a.state = INFINITY; curve(); apply();
  assert(fan1_pwm.level == 0.5f);
  temp_a.state = -INFINITY; curve(); apply();
  assert(fan1_pwm.level == 0.5f);
  f1_source.value = "Unbound"; apply();
  assert(fan1_pwm.level == 0.37f);
  f1_boost_enable.state = true; f1_boost_strength.state = 100; f1_boost_duration.state = 1500;
  apply(); assert(fan1_pwm.level == 1 && f1_result.boosting);
  fake_now = 1500; apply();
  assert(fan1_pwm.level == 0.37f && !f1_result.boosting && my_fan1.speed == 37);
  my_fan1.state = false; command1();
  assert(fan1_pwm.level == 0 && !fan1_pwr.state);
  f1_source.value = "Temp A"; temp_a.state = 90;
  fake_now = 50000; curve(); apply();
  assert(fan1_pwm.level == 0 && f1_request.stopped);
  my_fan1.state = true; command1();
  assert(fan1_pwm.level == 1 && !f1_request.stopped);
  std::puts("wiring: curve, nonfinite samples, manual isolation, boost, explicit stop PASS");

  f1_source.value = "Unbound";
  f1_stall_enable.state = true; f1_boost_enable.state = false;
  fake_now = 100000; apply();
  for (fake_now = 108000; fake_now < 112000; fake_now += 100) apply();
  assert(!f1_result.stalled);
  fan1_rpm.state = 0; f1_request.rpm_fresh = true; apply();
  for (; fake_now < 116000; fake_now += 100) apply();
  assert(!f1_result.stalled);
  f1_request.rpm_fresh = true; apply();
  for (; fake_now < 120000; fake_now += 100) apply();
  assert(!f1_result.stalled);
  f1_request.rpm_fresh = true; apply();
  assert(f1_result.stalled);
  fake_now = 133000; apply();
  assert(f1_result.missing && f1_result.stalled);
  std::puts("wiring: fresh tach event consumption, duplicate rejection, stale telemetry PASS");

  f1_source.value = "Temp A"; f1_thermal_enable.state = true; f1_safe_floor.state = 80;
  temp_a.state = 20; ++temp_a_sequence; curve(); apply();
  assert(fan1_pwm.level == 0 && !f1_result.boosting && !f1_result.stalled);
  fake_now += 15000; apply();
  assert(f1_result.thermal_fault && fan1_pwm.level == 0.8f);
  temp_a.state = 25; ++temp_a_sequence; apply();
  for (unsigned k = 0; k < 100; ++k) { fake_now += 100; apply(); }
  assert(f1_result.thermal_fault && fan1_pwm.level == 0.8f);
  my_fan1.state = false; command1();
  assert(fan1_pwm.level == 0 && !f1_result.thermal_fault);
  std::puts("wiring: cutoff clears stall, thermal grace, fresh temperature events, stop priority PASS");

  f2_t_min.state = f3_t_min.state = f4_t_min.state = 30;
  f2_t_max.state = f3_t_max.state = f4_t_max.state = 50;
  f2_f_max.state = f3_f_max.state = f4_f_max.state = 100;
  f2_source.value = "Temp B"; f3_source.value = "Temp C"; f4_source.value = "Temp D";
  temp_b.state = 20; temp_c.state = 40; temp_d.state = 60;
  curve(); apply();
  assert(fan2_pwm.level == 0 && fan3_pwm.level == 0.5f && fan4_pwm.level == 1);
  assert(!fan1_pwr.state && !fan2_pwr.state && fan3_pwr.state && fan4_pwr.state);
  std::puts("wiring: all four factory temperature curves, independent channel outputs PASS");
}
'''
        cpp = directory / "wiring_test.cpp"
        cpp.write_text(source, encoding="utf-8")
        exe = directory / "sol-wiring-test.exe"
        subprocess.run([str(COMPILER), "-m", "ziglang", "c++", "-std=c++17", "-Wall", "-Wextra",
                        "-Werror", "-fno-exceptions", str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    run()