"""Repeatable offline host tests and ESPHome 2026.6.5 code generation only.

Run using the fanesphome environment Python with -B. No flash, device discovery,
HA access, full PlatformIO build, or installed configuration changes occur.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import generate

SCRATCH = Path(tempfile.gettempdir())
COMPILER = os.environ.get("ZIG_PYTHON", sys.executable)
ESPHOME = os.environ.get("ESPHOME_BIN", "esphome")


def run(output):
    version = subprocess.run([str(ESPHOME), "version"], check=True, capture_output=True, text=True)
    if "2026.6.5" not in version.stdout + version.stderr:
        raise RuntimeError("This integration requires ESPHome 2026.6.5")
    print("ESPHome version: 2026.6.5", flush=True)
    if output is None:
        output = Path(tempfile.mkdtemp(prefix="sol-esptest-", dir=SCRATCH))
    else:
        output = output.resolve()
    config = generate.generate(output, dummy_secrets=True)
    for name in ("stall", "boost", "thermal", "rpm", "supervisor"):
        source = generate.HERE / ("supervisor_test.cpp" if name == "supervisor" else f"tests/{name}_test.cpp")
        exe = output / f"sol-{name}-test.exe"
        subprocess.run([str(COMPILER), "-m", "ziglang", "c++", "-std=c++17", "-Wall", "-Wextra",
                        "-Werror", "-fno-exceptions", str(source), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
    for name in ("integration_test.py", "wiring_test.py"):
        subprocess.run([sys.executable, "-B", str(generate.HERE / name)], check=True)
    for name, arguments in (("validation", ["config"]), ("generate", ["compile", "--only-generate"])):
        log = output / f"{name}.log"
        with log.open("w", encoding="utf-8") as stream:
            result = subprocess.run([str(ESPHOME), *arguments, str(config)], stdout=stream, stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError(f"ESPHome {name} failed (exit {result.returncode}); local log: {log}")
        expected = "Configuration is valid!" if name == "validation" else "Successfully generated source code."
        if expected not in log.read_text(encoding="utf-8"):
            raise RuntimeError(f"ESPHome success marker missing; local log: {log}")
        print(f"ESPHome {name}: {expected}", flush=True)
    source_directory = output / "build/src"
    for name in generate.HEADERS:
        if (source_directory / name).read_bytes() != (generate.HERE / name).read_bytes():
            raise RuntimeError(f"Generated source header mismatch: {name}")
    main = (source_directory / "main.cpp").read_text(encoding="utf-8")
    if "GlobalsComponent<yuaxi::Supervisor>({})" in main:
        raise RuntimeError("Ambiguous ESPHome globals initializer")
    print("Generated C++ and all five copied headers verified; no target compilation performed.", flush=True)
    print(f"Artifacts and test-only dummy credentials: {output}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="New output directory outside git; default: unique scratch directory")
    run(parser.parse_args().output)