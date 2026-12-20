"""Derive an opt-in standalone ESPHome config without changing upstream files.

Requires PyYAML (included in the pinned ESPHome environment). Generated artifacts
and explicitly requested dummy credentials are allowed only outside the repo.
"""
import argparse
from pathlib import Path
import shutil

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE = ROOT / "firmware/en/v2.0/dual-core/ds18b20/config.yaml"
HEADERS = ("stall.h", "boost.h", "thermal.h", "rpm.h", "supervisor.h")


class Secret(str):
    pass


class Dumper(yaml.SafeDumper):
    pass


def represent_secret(dumper, value):
    return dumper.represent_scalar("!secret", str(value))


def represent_string(dumper, value):
    return dumper.represent_scalar("tag:yaml.org,2002:str", value,
                                   style="|" if "\n" in value else None)


Dumper.add_representer(Secret, represent_secret)
Dumper.add_representer(str, represent_string)


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor("!secret", lambda loader, node: Secret(loader.construct_scalar(node)))


def load_generated(text):
    return yaml.load(text, Loader=Loader)


def add_global(config, name, kind, initial):
    config.setdefault("globals", []).append({"id": name, "type": kind,
                                             "restore_value": False, "initial_value": initial})


def generate(output, dummy_secrets=False):
    output = Path(output).resolve()
    if output == ROOT or ROOT in output.parents:
        raise ValueError("Generated output must be outside the repository")
    for name in HEADERS:
        if not (HERE / name).is_file():
            raise FileNotFoundError(f"Required header missing: {name}")
    if dummy_secrets and (output / "secrets.yaml").exists():
        raise FileExistsError("Refusing to overwrite secrets.yaml")
    config = yaml.safe_load(SOURCE.read_text(encoding="utf-8"))
    # Replace all source credential fields before serializing anything.
    config["esphome"]["name"] = Secret("device_name")
    config["esphome"]["friendly_name"] = Secret("device_friendly_name")
    config["esphome"]["min_version"] = "2026.6.5"
    config["esphome"]["build_path"] = str(output / "build")
    config["esphome"]["includes"] = ["supervisor.h", "stall.h", "boost.h", "thermal.h", "rpm.h"]
    config["api"]["encryption"]["key"] = Secret("api_encryption_key")
    config["ota"][0]["password"] = Secret("ota_password")
    config["wifi"] = {"ssid": Secret("wifi_ssid"), "password": Secret("wifi_password"),
                      "ap": {"ssid": Secret("fallback_ssid"), "password": Secret("fallback_password")}}
    add_global(config, "supervisor_ready", "bool", "false")
    boot = []
    apply = []
    curve = config["interval"][0]["then"][0]["lambda"]
    # Fail closed if upstream changes the known arbitration topology.
    if len(config["fan"]) != 4 or curve.count("make_call()") != 12:
        raise ValueError("Unsupported upstream fan control topology; review generator")
    curve = curve.replace("std::isnan(current_t)", "!std::isfinite(current_t)")
    for index, letter in enumerate("abcd"):
        sensor = next(s for s in config["sensor"] if s.get("id") == f"temp_{letter}")
        add_global(config, f"temp_{letter}_sequence", "uint32_t", "0")
        sensor["on_value"] = [{"lambda": f"++id(temp_{letter}_sequence);"}]
    for n in range(1, 5):
        prefix = f"f{n}"
        request = f"id({prefix}_request)"
        result = f"id({prefix}_result)"
        add_global(config, f"{prefix}_supervisor", "yuaxi::Supervisor", "yuaxi::Supervisor{}")
        add_global(config, f"{prefix}_request", "yuaxi::SupervisorInput", "yuaxi::SupervisorInput{}")
        add_global(config, f"{prefix}_result", "yuaxi::SupervisorResult", "yuaxi::SupervisorResult{}")
        add_global(config, f"{prefix}_source_index", "int", "-2")
        add_global(config, f"{prefix}_sequence", "uint32_t", "0")
        add_global(config, f"{prefix}_manual", "float", "0.0f")
        add_global(config, f"{prefix}_curve", "float", "0.0f")
        # The speed entity is a demand input. It never writes physical PWM.
        config["output"].append({"platform": "template", "type": "float",
                                 "id": f"{prefix}_demand_sink", "write_action": [{"lambda": "(void) state;"}]})
        fan = config["fan"][n - 1]
        fan["output"] = f"{prefix}_demand_sink"
        fan.pop("on_turn_on", None)
        fan.pop("on_turn_off", None)
        fan["on_state"] = [{"lambda": f"""if (!id(supervisor_ready)) return;
{request}.stopped = !id(my_fan{n}).state;
id({prefix}_manual) = id(my_fan{n}).state ? id(my_fan{n}).speed : 0.0f;
id({prefix}_curve) = id({prefix}_manual);"""},
                           {"script.execute": "apply_supervisors"}]
        boot.append(f"id({prefix}_manual) = id(my_fan{n}).state ? id(my_fan{n}).speed : 0.0f;\nid({prefix}_curve) = id({prefix}_manual);")
        tach = next(s for s in config["sensor"] if s.get("id") == f"fan{n}_rpm")
        tach["on_value"] = [{"lambda": f"{request}.rpm_fresh = true;"}]
        for feature, label in (("stall", "Stall Detection"), ("boost", "Kick Boost"),
                               ("thermal", "Thermal Failsafe"), ("rpm", "RPM Control")):
            config["switch"].append({"platform": "template", "name": f"Fan {n} {label}",
                "id": f"{prefix}_{feature}_enable", "optimistic": True,
                "restore_mode": "ALWAYS_OFF", "entity_category": "config"})
        for key, label, minimum, maximum, step, initial, unit in (
            ("target", "RPM Target", 0, 20000, 10, 0, "RPM"),
            ("safe_floor", "Thermal Safe Floor", 0, 100, 1, 100, "%"),
            ("boost_strength", "Boost Strength", 0, 100, 1, 100, "%"),
            ("boost_duration", "Boost Duration", 0, 10000, 100, 1500, "ms")):
            config["number"].append({"platform": "template", "id": f"{prefix}_{key}",
                "name": f"Fan {n} {label}", "optimistic": True, "restore_value": True,
                "min_value": minimum, "max_value": maximum, "step": step,
                "initial_value": initial, "unit_of_measurement": unit, "entity_category": "config"})
        for field, label in (("stalled", "Stalled"), ("missing", "Tach Missing"),
                ("exhausted", "Kick Attempts Exhausted"), ("thermal_fault", "Thermal Fault"),
                ("limited", "RPM Limited"), ("boosting", "Boost Active"), ("mode_conflict", "Mode Conflict")):
            config["binary_sensor"].append({"platform": "template", "name": f"Fan {n} {label}",
                "id": f"{prefix}_{field}", "entity_category": "diagnostic",
                "lambda": f"return {result}.{field};"})
        for field, label, unit in (("pwm", "Applied PWM", "%"), ("attempts", "Kick Attempts", "")):
            config["sensor"].append({"platform": "template", "name": f"Fan {n} {label}",
                "entity_category": "diagnostic", "unit_of_measurement": unit,
                "accuracy_decimals": 0, "update_interval": "1s",
                "lambda": f"return {result}.{field};"})
        curve = curve.replace(f'if (s{n} != "Unbound")',
                              f'if (s{n} != "Unbound" && !{request}.stopped)')
        curve = curve.replace(f"id(my_fan{n}).make_call().set_state(false).perform();", f"id({prefix}_curve) = 0.0f;")
        curve = curve.replace(f"id(my_fan{n}).make_call().set_state(true).perform();", "// Curve demand only; the supervisor owns output.")
        curve = curve.replace(f"id(my_fan{n}).make_call().set_speed(v{n}).perform();",
                              f"id({prefix}_curve) = v{n} > 0 ? v{n} : 1; // Factory FanCall speed clamp")
        # Each channel independently consumes the selected temperature event sequence.
        apply.append(f"""{{
  auto &request = {request};
  const auto source = id({prefix}_source).current_option();
  int selected = -1;
  float temperature = NAN;
  uint32_t sequence = 0;
""")
        for idx, letter in enumerate("abcd"):
            apply.append(f'  if (source == "Temp {letter.upper()}") {{ selected = {idx}; temperature = id(temp_{letter}).state; sequence = id(temp_{letter}_sequence); }}')
        apply.append(f"""  if (selected != id({prefix}_source_index)) {{
    id({prefix}_supervisor).reset();
    id({prefix}_source_index) = selected;
    id({prefix}_sequence) = sequence;
  }}
  request.bound = selected >= 0;
  request.demand = request.bound ? id({prefix}_curve) : id({prefix}_manual);
  request.temperature = temperature;
  request.temperature_fresh = request.bound && sequence != id({prefix}_sequence);
  id({prefix}_sequence) = sequence;
  request.rpm = id(fan{n}_rpm).state;
  request.stall_enabled = id({prefix}_stall_enable).state;
  request.boost_enabled = id({prefix}_boost_enable).state;
  request.thermal_enabled = id({prefix}_thermal_enable).state;
  request.rpm_enabled = id({prefix}_rpm_enable).state;
  request.target = id({prefix}_target).state;
  request.safe_floor = id({prefix}_safe_floor).state;
  request.boost_strength = id({prefix}_boost_strength).state;
  request.boost_duration_ms = static_cast<uint32_t>(id({prefix}_boost_duration).state);
  {result} = id({prefix}_supervisor).tick(millis(), request);
  request.rpm_fresh = false;
  request.temperature_fresh = false;
  const float pwm = {result}.pwm;
  id(fan{n}_pwm).set_level(pwm / 100.0f);
  if (pwm > 0.0f) {{
    if (!id(fan{n}_pwr).state) id(fan{n}_pwr).turn_on();
  }} else {{
    if (id(fan{n}_pwr).state) id(fan{n}_pwr).turn_off();
  }}
}}""")
    # Single physical writer per output, including immediate operator OFF calls.

    config["script"] = [{"id": "apply_supervisors", "mode": "single", "then": [
        {"lambda": "if (!id(supervisor_ready)) return;\n" + "\n".join(apply)}]}]
    config["esphome"]["on_boot"] = [{"priority": -100, "then": [
        {"lambda": "\n".join(boot) + "\nid(supervisor_ready) = true;"}]}]
    config["interval"][0]["then"] = [{"lambda": curve}, {"script.execute": "apply_supervisors"}]
    config["interval"].append({"interval": "100ms", "then": [{"script.execute": "apply_supervisors"}]})
    output.mkdir(parents=True, exist_ok=True)
    for name in HEADERS:
        shutil.copyfile(HERE / name, output / name)
    if dummy_secrets:
        dummy = {"device_name": "sol-fan-test", "device_friendly_name": "Sol Fan Test",
                 "api_encryption_key": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
                 "ota_password": "DUMMY-OTA-NOT-FOR-DEPLOYMENT", "wifi_ssid": "DUMMY-NO-NETWORK",
                 "wifi_password": "DUMMY-NOT-FOR-DEPLOYMENT", "fallback_ssid": "Sol-Dummy-Test",
                 "fallback_password": "DUMMY-AP-NOT-FOR-DEPLOYMENT"}
        (output / "secrets.yaml").write_text(yaml.safe_dump(dummy), encoding="utf-8")
    target = output / "fan-control.yaml"
    target.write_text("# GENERATED experimental opt-in configuration; do not deploy dummy secrets.\n" +
                      yaml.dump(config, Dumper=Dumper, sort_keys=False), encoding="utf-8")
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--dummy-secrets", action="store_true", help="Create test-only secrets; never deploy")
    args = parser.parse_args()
    print(f"Generated standalone configuration: {generate(args.output, args.dummy_secrets)}")


if __name__ == "__main__":
    main()
