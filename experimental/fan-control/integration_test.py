"""Run with the ESPHome environment Python; no device or network access."""

from pathlib import Path
import tempfile
import unittest

import generate

import os

SCRATCH = Path(tempfile.gettempdir())


class GeneratorTests(unittest.TestCase):
    def test_factory_topology_and_single_owner(self):
        with tempfile.TemporaryDirectory(prefix="sol-generator-test-", dir=SCRATCH) as tmp:
            path = generate.generate(Path(tmp), dummy_secrets=True)
            text = path.read_text(encoding="utf-8")
            config = generate.load_generated(text)
            self.assertEqual(len(config["fan"]), 4)
            self.assertEqual([x["pin"] for x in config["output"][:4]],
                             ["GPIO16", "GPIO17", "GPIO18", "GPIO19"])
            self.assertEqual([x["name"] for x in config["fan"]], [f"Fan {n}" for n in range(1, 5)])
            self.assertEqual([x["pin"] for x in config["switch"][:4]],
                             ["GPIO21", "GPIO22", "GPIO23", "GPIO13"])
            for n in range(1, 5):
                self.assertIn(f"id(fan{n}_pwm).set_level", text)
                self.assertEqual(text.count(f"id(fan{n}_pwm).set_level"), 1)
                self.assertIn(f"id(f{n}_request).stopped = !id(my_fan{n}).state", text)
            self.assertNotIn("make_call()", text)
            self.assertEqual(len([x for x in config["switch"] if x["platform"] == "template"]), 16)
            self.assertEqual(len(config["number"]), 32)
            self.assertEqual(config["ota"][0]["platform"], "esphome")
            self.assertEqual(config["api"]["encryption"]["key"], generate.Secret("api_encryption_key"))
            self.assertIsInstance(config["api"]["encryption"]["key"], generate.Secret)
            self.assertEqual(config["ota"][0]["password"], generate.Secret("ota_password"))
            self.assertEqual(config["wifi"]["password"], generate.Secret("wifi_password"))
            self.assertEqual(config["esphome"]["name"], generate.Secret("device_name"))
            self.assertTrue((Path(tmp) / "supervisor.h").is_file())
            self.assertTrue((Path(tmp) / "secrets.yaml").is_file())
            self.assertEqual(config["esp32"]["variant"], "ESP32")
            self.assertEqual(config["interval"][0]["interval"], "5s")
            self.assertEqual(config["interval"][1]["interval"], "100ms")
            self.assertEqual(len([x for x in config["sensor"] if x["platform"] == "dallas_temp"]), 4)
            curve = config["interval"][0]["then"][0]["lambda"]
            self.assertIn("!std::isfinite(current_t)", curve)
            for n in range(1, 5):
                self.assertIn(f"id(f{n}_curve) = v{n}", curve)
                self.assertNotIn(f"id(f{n}_manual) =", curve)
                self.assertIn(f"request.bound ? id(f{n}_curve) : id(f{n}_manual)", text)
            for item in config["globals"]:
                if item["type"].startswith("yuaxi::"):
                    self.assertEqual(item["initial_value"], item["type"] + "{}")

    def test_refuse_repository_output(self):
        with self.assertRaises(ValueError):
            generate.generate(Path(__file__).parent / "generated")

    def test_no_secret_overwrite(self):
        with tempfile.TemporaryDirectory(prefix="sol-generator-secret-test-", dir=SCRATCH) as tmp:
            secret = Path(tmp) / "secrets.yaml"
            secret.write_text("sentinel: do-not-overwrite\n", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                generate.generate(Path(tmp), dummy_secrets=True)
            self.assertEqual(secret.read_text(encoding="utf-8"), "sentinel: do-not-overwrite\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)