(() => {
  const fields = {
    low: ["Start Temp T-Min", 10, 60, "Start °C"],
    high: ["Full Speed Temp T-Max", 40, 90, "Full °C"],
    min: ["Min Speed F-Min", 0, 50, "Min %"],
    max: ["Max Speed F-Max", 50, 100, "Max %"],
  };
  const sources = ["Unbound", "Temp A", "Temp B", "Temp C", "Temp D"];
  function command(i, key, v) {
    const id = "Fan%20" + i;
    if ([1, 2, 3, 4].includes(i)) {
      if (["on", "off"].includes(key) && v === undefined)
        return `/fan/${id}/turn_${key}`;
      if (key === "source" && sources.includes(v))
        return `/select/${id}%20Temp%20Source%20F${i}-Src/set?option=${encodeURIComponent(v)}`;
      if (Number.isInteger(v)) {
        if (key === "speed" && v > 0 && v <= 100)
          return `/fan/${id}/turn_on?speed_level=${v}`;
        if (Object.hasOwn(fields, key)) {
          const [name, lo, hi] = fields[key];
          if (v >= lo && v <= hi)
            return `/number/${id}%20${encodeURIComponent(name)}/set?value=${v}`;
        }
      }
    }
    throw Error("Invalid command");
  }
  function points(a, b, c, d) {
    if (
      ![a, b, c, d].every(Number.isFinite) ||
      a < 10 ||
      b > 90 ||
      a >= b ||
      c < 0 ||
      d > 100 ||
      c > d
    )
      return null;
    return [
      [10, 0],
      [a, 0],
      [a, c],
      [b, d],
      [90, d],
    ];
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { command, points };
    return;
  }
  const snapshot = window.FAN_SNAPSHOT,
    app = document.querySelector("esp-app");
  document.title = "Fan Control";
  const vp = document.createElement("meta");
  vp.name = "viewport";
  vp.content = "width=device-width, initial-scale=1";
  document.head.append(vp);
  app.innerHTML = `<style>
*{box-sizing:border-box}body{margin:0;background:#101416;color:#f2f6f6;font:15px/1.4 system-ui,sans-serif;color-scheme:dark;--mint:#9de9bc;--dim:#a6b4b8;font-variant-numeric:tabular-nums}esp-app{display:block;margin:auto;max-width:1120px;padding:22px}header,.line,footer,.meter,.thermal,.left{display:flex;align-items:center;justify-content:space-between;gap:10px}header,footer{flex-wrap:wrap}header{margin:6px 0 22px}h1,h2{margin:0;letter-spacing:-.04em}h1{font-size:29px}h2{font-size:19px}small,.info,footer,label{font-size:13px;color:var(--dim)}strong{font-size:35px;letter-spacing:-.045em;line-height:1}b,.live{color:var(--mint)}.net,.info{font:13px ui-monospace,monospace}main{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}section{background:#1a2124;border-radius:16px;padding:20px;border:1px solid #2e393c}section.running{border-color:#507360}section.running .status{color:var(--mint)}.left{justify-content:start}.meter{justify-content:start;margin:17px 0;gap:16px}.knob{width:70px;flex-shrink:0}.spinning{animation:spin var(--speed) linear infinite;transform-origin:center}@keyframes spin{to{transform:rotate(360deg)}}@media(prefers-reduced-motion:reduce){.spinning{animation:none}}.slide{flex:1;min-width:90px}.reading{min-width:84px}.thermal{padding:14px 0 10px;border-top:1px solid #354045}.thermal svg{width:43%;height:68px}.params{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}button,input,select{min-height:44px;font:inherit;max-width:100%;border:1px solid #415054;border-radius:9px;color:inherit;background:#111719;padding:6px 10px}button,select,input[type=range],summary{cursor:pointer}button{min-width:75px;font-weight:650}button[aria-pressed=true]{background:var(--mint);color:#11251a}button:hover,input:focus,select:focus{border-color:var(--mint)}input{width:100%;margin:0;accent-color:var(--mint)}input[type=range]{padding:0;display:block}input[type=number]{font-size:16px;margin-top:4px;color:#f2f6f6}select{display:block;margin-top:4px}button:disabled,input:disabled,select:disabled{cursor:default;opacity:.68}.status{font-size:12px;color:var(--dim)}.issue,[role=alert]{color:#ffc88c}footer{padding:19px 0}details{border-top:1px solid #354045;padding:14px 0;color:var(--dim)}summary{padding:6px 0}p{margin:6px 0}output{color:var(--mint);font-weight:600}form{max-width:450px}form input{margin:10px 0} @media(max-width:900px){main{grid-template-columns:1fr}esp-app{max-width:620px;padding:14px}}@media(max-width:460px){section{padding:14px}.knob{width:48px}.meter{gap:9px}.params{gap:5px}.params input{padding:5px}label{font-size:12px}.thermal{gap:4px}.thermal svg{width:40%}strong{font-size:29px}.reading{min-width:68px}.net{font-size:12px}}@media(max-width:350px){.params{grid-template-columns:1fr 1fr}.knob{display:none}}
</style><header><div><h1>Fan Control</h1><div class="info">YUAXI 22810</div></div><div class="net" role="status">Connecting…</div></header><p role="alert"></p><main></main><footer><span></span><span></span></footer><details><summary>Device & maintenance</summary><p class="fw"></p><p>Changing PWM can start a fan. A bound sensor can override manual speed. Choose Manual to unbind it.</p><form hidden action="/update" method="post" enctype="multipart/form-data"><label>OTA firmware (.ota.bin only)<input type="file" required name="update" accept=".ota.bin"></label><button>Upload firmware</button></form></details>`;
  const get = (s) => app.querySelector(s),
    data = Object.create(null),
    net = get(".net"),
    error = get("[role=alert]");
  let connected = false,
    frame = 0;
  const form = get("form");
  form.onsubmit = (e) => {
    if (
      !connected ||
      snapshot ||
      !form.elements.update.files[0]?.name.endsWith(".ota.bin") ||
      !confirm("Install firmware and restart this controller?")
    )
      e.preventDefault();
  };
  const entries = Object.entries(fields);
  const channels = [1, 2, 3, 4].map((i) => {
    const el = document.createElement("section"),
      q = (s) => el.querySelector(s);
    el.innerHTML = `<div class="line"><div class="left"><h2>Fan 0${i}</h2><span class="status"></span></div><button disabled aria-label="Power for fan ${i}">—</button></div>
 <div class="meter"><svg class="knob" viewBox="0 0 100 100" aria-hidden="true"><circle cx="50" cy="50" r="47" fill="#101618" stroke="#455459" stroke-width="3"/><circle class="arc" cx="50" cy="50" r="47" pathLength="100" stroke="var(--mint)" stroke-width="4" fill="none" transform="rotate(-90 50 50)"/><g fill="currentColor">${Array.from({ length: 7 }, (_, j) => `<path transform="rotate(${(j * 360) / 7} 50 50)" d="M46 41Q25 22 47 14Q67 10 57 25Q52 35 54 42Z"/>`).join("")}<circle cx="50" cy="50" r="7"/></g></svg><div class="reading"><strong>—</strong><br><small>RPM</small></div><div class="slide"><div class="line"><small>PWM</small><output>—</output></div><input disabled type="range" min="1" max="100" aria-label="Fan ${i} speed"></div></div>
 <div class="thermal"><label>Sensor<select disabled aria-label="Fan ${i} sensor">${sources.map((v) => `<option value="${v}">${v === "Unbound" ? "Manual" : v}</option>`).join("")}</select></label><small class="temp"></small><svg viewBox="0 0 160 68" role="img" aria-label="Configured thermal curve"><path stroke="#3c494e" fill="none" d="M8 6H152M8 26H152M8 46H152"/><polyline fill="none" stroke="var(--mint)" stroke-width="2.5" stroke-linejoin="round"/><g fill="#a6b4b8" font-size="10"><text x="5" y="62">10°</text><text x="70" y="62">50°</text><text x="134" y="62">90°</text></g></svg></div>
 <div class="params">${entries.map(([key, [, lo, hi, label]]) => `<label>${label}<input disabled type="number" required min="${lo}" max="${hi}" step="1" data-key="${key}"></label>`).join("")}</div>`;
    get("main").append(el);
    const fan = "fan-fan_" + i,
      btn = q("button"),
      bar = q("input"),
      source = q("select"),
      nums = [...el.querySelectorAll("input[type=number]")];
    let busy = false,
      drag = false;
    async function send(key, v) {
      if (snapshot || !connected || busy) return;
      busy = true;
      error.textContent = "";
      render();
      try {
        const res = await fetch(command(i, key, v), {
          method: "POST",
          redirect: "error",
          signal: AbortSignal.timeout(6000),
        });
        if (!res.ok) throw Error();
      } catch {
        error.textContent = `Fan ${i}: command not confirmed. Check the connection.`;
      } finally {
        busy = false;
        render();
      }
    }
    btn.onclick = () => send(data[fan]?.state === "ON" ? "off" : "on");
    bar.oninput = () => {
      drag = true;
      q("output").textContent = bar.value + "%";
    };
    bar.onchange = () => {
      drag = false;
      send("speed", +bar.value);
    };
    bar.onpointercancel = bar.onblur = () => {
      drag = false;
      render();
    };
    source.onchange = () => send("source", source.value);
    nums.forEach((n) => {
      n.onchange = () => {
        const vals = nums.map((x) => x.valueAsNumber);
        if (!n.checkValidity() || !points(...vals)) {
          error.textContent = `Fan ${i}: check limits. Start must be below full speed.`;
          n.blur();
          render();
          return;
        }
        send(n.dataset.key, n.valueAsNumber);
      };
    });
    function render() {
      const f = data[fan],
        on = f?.state === "ON",
        ok = on || f?.state === "OFF",
        rpm = data[`sensor-fan_${i}_rpm`]?.value,
        pwm = on ? f.speed_level : 0,
        locked = !!snapshot || busy || !connected || !ok;
      const spinning = Number.isFinite(rpm) && rpm > 0;
      el.classList.toggle("running", on);
      q(".status").textContent = !ok
        ? "Unavailable"
        : !on
          ? "Off"
          : spinning
            ? "Running"
            : rpm === 0
              ? "No rotation"
              : "No RPM";
      btn.disabled = locked;
      btn.setAttribute("aria-pressed", on);
      btn.textContent = ok ? (on ? "Turn off" : "Turn on") : "—";
      bar.disabled = locked;
      if (!drag) {
        bar.value = pwm || 1;
        q("output").textContent = ok ? pwm + "%" : "—";
      }
      q("strong").textContent = Number.isFinite(rpm) ? Math.round(rpm) : "—";
      const g = q("g");
      g.classList.toggle("spinning", spinning);
      g.style.color = spinning ? "var(--mint)" : "#607176";
      g.style.setProperty(
        "--speed",
        (spinning ? Math.max(0.45, 800 / rpm) : 1) + "s",
      );
      q(".arc").setAttribute("stroke-dasharray", `${pwm || 0} 100`);
      const src = data[`select-fan_${i}_temp_source_f${i}-src`]?.value;
      source.disabled = locked || !sources.includes(src);
      if (source.value !== src) source.value = src || "";
      const temp =
        data["sensor-" + String(src).toLowerCase().replace(" ", "_")]?.value;
      q(".temp").textContent =
        src === "Unbound"
          ? "Manual"
          : Number.isFinite(temp)
            ? temp.toFixed(1) + " °C"
            : "No reading";
      const vals = entries.map(([, [name]], j) => {
        const raw =
            data[`number-fan_${i}_` + name.toLowerCase().replaceAll(" ", "_")]
              ?.value,
          v = raw == null || raw === "" ? NaN : Number(raw);
        nums[j].disabled = locked || !Number.isFinite(v);
        if (document.activeElement !== nums[j])
          nums[j].value = Number.isFinite(v) ? v : "";
        return v;
      });
      const p = points(...vals);
      q("polyline").setAttribute(
        "points",
        p
          ? p.map(([x, y]) => `${8 + (x - 10) * 1.8},${46 - y * 0.4}`).join(" ")
          : "",
      );
    }
    return render;
  });
  function draw() {
    frame = 0;
    channels.forEach((fn) => fn());
    const ping = data.ping,
      fw = data["text_sensor-esphome_version"]?.state;
    get(".info").textContent = ping?.title || "YUAXI 22810";
    get(".fw").textContent = "ESPHome " + (fw || "—");
    form.hidden = !!snapshot || !connected || !ping?.ota;
    net.textContent = snapshot
      ? "Read-only snapshot"
      : connected
        ? "● Live"
        : "Reconnecting · controls locked";
    net.classList.toggle("live", connected);
    get("footer span").textContent = [
      data["text_sensor-wi-fi_ssid"]?.state,
      data["sensor-wi-fi_signal"]?.state,
      data["text_sensor-ip_address"]?.state,
    ]
      .filter(Boolean)
      .join("  ·  ");
    get("footer span:last-child").textContent =
      "ESPHome " + (fw || "—").split(" ")[0];
  }
  if (snapshot) {
    Object.assign(data, snapshot);
    draw();
    return;
  }
  const stream = new EventSource("/events");
  stream.onopen = () => {
    connected = true;
    draw();
  };
  stream.onerror = () => {
    connected = false;
    for (const k of Object.keys(data)) delete data[k];
    draw();
  };
  for (const type of ["ping", "state"])
    stream.addEventListener(type, (e) => {
      if (!e.data) return;
      let d;
      try {
        d = JSON.parse(e.data);
      } catch {
        return;
      }
      if (!d) return;
      const k = type === "ping" ? "ping" : d.id;
      if (!k) return;
      data[k] = { ...data[k], ...d };
      if (!frame) frame = requestAnimationFrame(draw);
    });
})();
