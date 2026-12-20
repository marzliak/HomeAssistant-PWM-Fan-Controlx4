# Fan Control — embedded web UI (experimental)

For the English YUAXI V2 dual-core DS18B20 config. No third-party assets. One native EventSource stream; the browser draws the curve and animates the rotor when RPM is nonzero. This replaces the stock dashboard, not the firmware control loop. It does not display the stock log viewer or entities from unrelated variants.

Copy `fan-web.js` beside your **private** build YAML. Keep your own network and OTA credentials, pins, access restrictions and other settings. Merge these keys into the existing `web_server` block; do not add a duplicate block or enable a new OTA endpoint:

```yaml
web_server:
  port: 80
  version: 2
  js_url: ""
  css_url: ""
  js_include: fan-web.js
```

ESPHome compresses the file into flash. Keep the device on a trusted network: the page adds no access control. Slider changes may start a stopped fan. The sensor selector and numeric settings send commands on change; a bound sensor may override manual speed. The graph shows configured limits, not RPM history. Offline snapshots disable commands. The OTA form only appears when advertised; file suffix checks are not a substitute for verifying hardware and image integrity.

Tests: `node --test tools/fan-web/web.test.cjs`. Run `esphome compile --only-generate` on the private YAML first. Check actual firmware size against the device partition before flashing. Validate readback, disconnects, one channel at a time on a noncritical bench and restore the previous official firmware if necessary. Reverting the JS keys requires rebuilding firmware.
