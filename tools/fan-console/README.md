# Fan Console (experimental)

A single Home Assistant panel for one or more YUAXI 22810 boards. Portuguese UI. Targets the English v2 DS18B20 firmware and its default ESPHome entity IDs. No HACS dependencies. This is a frontend card, not a firmware build.

1. Copy `fan-console.js` to `/config/www/` and add `/local/fan-console.js` as a JavaScript module in dashboard resources. Reload the browser. Use a versioned filename for updates.
2. Back up your dashboard. In a panel view, use this card configuration, replacing each example prefix with the part before `_fan_1` in your `fan` entity. Remove the second board if not needed. Keep prefixes unique. Renamed entities and non-English firmware are not mapped automatically.

```yaml
type: custom:yuaxi-fan-console
boards:
  - name: Board A
    prefix: esp32pwm22810_aaaaaa
  - name: Board B
    prefix: esp32pwm22810_bbbbbb
```

Selection stays in this browser. Verify the board name and IP before changing a setting. The power button and sensor selector send commands immediately. The slider requests 1–100% and can start a stopped fan. Use the power button for off. Use Manual to unbind the thermal source; a bound source with a valid temperature can override manual speed. Click a limit to edit it in Home Assistant. Keep start below full temperature. The graph shows the **configured** relationship, not a temperature measurement. Its horizontal axis adapts to the upper limit. The rotor represents measured motion, not literal angular speed. Missing telemetry is not proof of a stalled fan.

Use only on a noncritical bench until tested. Verify each channel, sensor binding, and restart behavior before relying on it. Restore the previous dashboard before removing the resource and file. No controller settings are reverted by uninstalling the card.

Run `node --test tools/fan-console/fan-console.test.cjs` from the repository root. Test both board selections, narrow widths, and sensor-unavailable states in HA without actuating production fans.
