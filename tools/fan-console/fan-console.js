(() => {
  function ids(prefix, i) {
    if (!/^[a-z0-9_]+$/.test(prefix) || ![1, 2, 3, 4].includes(i))
      throw Error("Invalid fan");
    const p = prefix + "_fan_" + i,
      n = "number." + p;
    return {
      fan: "fan." + p,
      rpm: "sensor." + p + "_rpm",
      source: "select." + p + "_temp_source_f" + i + "_src",
      low: n + "_start_temp_t_min",
      high: n + "_full_speed_temp_t_max",
      min: n + "_min_speed_f_min",
      max: n + "_max_speed_f_max",
    };
  }
  function curve(a, b, c, d) {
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
      [Math.max(60, b), d],
    ];
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { ids, curve };
    return;
  }
  const style = `
:host{display:block;color:#eff5fc;--a:#53e4c4;--muted:#a1afc2;font:14px/1.35 var(--primary-font-family,sans-serif);font-variant-numeric:tabular-nums}
*{box-sizing:border-box}main{max-width:1440px;margin:auto;padding:18px;container-type:inline-size}header,section,footer{background:#121c29;border:1px solid #2c3a4a;border-radius:18px;padding:18px 22px}
header,nav,.row,.meter,.title,.pair,footer{display:flex;align-items:center;gap:12px}header,.row,footer{justify-content:space-between}header,footer{flex-wrap:wrap}header{margin-bottom:14px}footer{margin-top:14px;color:var(--muted)}h2{margin:0;font-size:21px;letter-spacing:-.5px}small,label{color:var(--muted);font-size:12px}label{font-weight:600;letter-spacing:1.4px;text-transform:uppercase}button,select{color:inherit;background:#1c2a3b;cursor:pointer;padding:8px 12px;border:1px solid #354559;border-radius:11px;min-height:44px;font:inherit}button:hover,select:hover{border-color:var(--a)}button:disabled,input:disabled,select:disabled{opacity:.55;cursor:not-allowed}button[aria-pressed=true]{background:var(--a);color:#072921;border-color:transparent;font-weight:700}button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid #ffcb79}nav{gap:5px;flex-wrap:wrap}.boards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.power{padding:0;width:46px;display:grid;place-items:center}.body{display:grid;grid-template-columns:38% 1fr;gap:22px;align-items:center;margin:14px 0 8px}.meter{gap:10px}.dial{width:40%;max-width:94px;flex-shrink:0}.spin{transform-origin:50% 50%;animation:turn var(--duration) linear infinite}@keyframes turn{to{transform:rotate(360deg)}}@media(prefers-reduced-motion:reduce){.spin{animation:none}}
strong{font-size:clamp(24px,2.5cqw,36px);font-weight:600;letter-spacing:-1px}b{color:var(--a)}input{width:100%;margin:0;height:44px;accent-color:var(--a);cursor:pointer}article{border-left:1px solid #304054;padding-left:18px;min-width:0}article svg{width:100%;height:106px;display:block;overflow:visible}.params{display:grid;grid-template-columns:repeat(4,1fr);gap:7px}.params button{display:grid;text-align:left;gap:3px;padding:9px 12px;font-size:17px;font-weight:600}.params small{font-weight:400}.status{color:var(--muted)}.active{color:var(--a)}.warn{color:#ffcb79}.source{display:flex;align-items:center;gap:8px}.source select{font-size:13px;max-width:116px}.tip{margin:8px auto;text-align:center;color:#ffcb79}summary{padding:14px;cursor:pointer}details{margin-top:12px;color:var(--secondary-text-color)}
@container(max-width:1040px){.boards{grid-template-columns:1fr}}@container(max-width:555px){section,header,footer{padding:14px}.boards{grid-template-columns:minmax(0,1fr)}.body{grid-template-columns:1fr;gap:0}article{border-left:0;padding:0}.params{grid-template-columns:repeat(2,1fr)}.meter{gap:18px}.dial{width:64px}.row{gap:5px;flex-wrap:wrap}.title{gap:6px}.source select{padding:5px}.source small{max-width:67px}.pair{gap:6px}header nav{width:100%}nav button{flex:1}label{font-size:11px}}@media(max-width:600px){main{padding:6px}}
`;
  const rotor = `<svg class="dial" viewBox="0 0 100 100" aria-hidden="true"><circle cx="50" cy="50" r="46" fill="#0c1521" stroke="#344359" stroke-width="4"/><circle class="arc" cx="50" cy="50" r="46" fill="none" stroke="var(--a)" stroke-width="4" pathLength="100" transform="rotate(-90 50 50)" stroke-linecap="round"/><g class="blades" fill="currentColor">${Array.from({ length: 7 }, (_, i) => `<path transform="rotate(${(i * 360) / 7} 50 50)" d="M47 43 Q28 27 47 14 Q63 9 58 23 Q52 29 53 42Z"/>`).join("")}<circle cx="50" cy="50" r="7"/></g></svg>`;
  class FanConsole extends HTMLElement {
    constructor() {
      super();
      this.root = this.attachShadow({ mode: "open" });
      this.index = 0;
    }
    setConfig(config) {
      if (!config.boards?.length) throw Error("Missing boards");
      for (const b of config.boards) ids(b.prefix, 1);
      this.config = config;
      this.index = 0;
      this.build();
    }
    getCardSize() {
      return 15;
    }
    build() {
      const root = this.root,
        board = this.config.boards[this.index];
      root.innerHTML = `<style>${style}</style><main><header><div><label>YUAXI &nbsp; / &nbsp; 22810</label><h2>Ventoinhas e curvas térmicas</h2></div><nav></nav><div class="net"></div></header><div role="alert" class="tip"></div><div class="boards"></div><footer></footer><details><summary>Histórico de rotação · 6 horas</summary></details></main>`;
      this.config.boards.forEach((b, i) => {
        const el = document.createElement("button");
        el.textContent = b.name || b.prefix;
        el.setAttribute("aria-pressed", i === this.index);
        el.onclick = () => {
          this.index = i;
          this.build();
        };
        root.querySelector("nav").append(el);
      });
      this.channels = [1, 2, 3, 4].map((i) => {
        const keys = ids(board.prefix, i),
          el = document.createElement("section");
        el.innerHTML = `<div class="row"><div class="title"><button aria-label="Ligar ou desligar FAN ${i}" class="power"><ha-icon icon="mdi:power"></ha-icon></button><div><label>FAN 0${i}</label><div class="status"></div></div></div><div class="source"><small></small><select aria-label="Sensor da FAN ${i}"></select></div></div>
    <div class="body"><div><div class="meter">${rotor}<div><strong></strong><br><label>RPM</label></div></div><div class="row"><small>Velocidade PWM</small><b></b></div><input aria-label="PWM da FAN ${i}" type="range" min="1" max="100"></div>
    <article><div class="row"><label>Curva térmica</label><small>°C → PWM</small></div><div class="plot"></div></article></div>
    <div class="params">${["Início", "Plena", "PWM mín.", "PWM máx."].map((t) => `<button><small>${t}</small><span></span></button>`).join("")}</div>`;
        const q = (s) => el.querySelector(s),
          slider = q("input"),
          source = q("select");
        const send = async (domain, service, entity_id, data = {}) => {
          if (!el.isConnected) return;
          try {
            root.querySelector(".tip").textContent = "";
            await this.h.callService(domain, service, { entity_id, ...data });
          } catch {
            root.querySelector(".tip").textContent =
              "Falha no comando. Confira a conexão com a placa.";
            this.update();
          }
        };
        q(".power").onclick = () =>
          send(
            "fan",
            this.h.states[keys.fan]?.state === "on" ? "turn_off" : "turn_on",
            keys.fan,
          );
        slider.oninput = () => {
          slider.dragging = true;
          q("b").textContent = slider.value + "%";
        };
        slider.onchange = () => {
          slider.dragging = false;
          send("fan", "set_percentage", keys.fan, {
            percentage: Number(slider.value),
          });
        };
        slider.onpointercancel = slider.onblur = () => {
          slider.dragging = false;
          this.update();
        };
        source.onchange = () =>
          send("select", "select_option", keys.source, {
            option: source.value,
          });
        const params = [...el.querySelectorAll(".params button")];
        params.forEach((btn, j) => {
          btn.onclick = () => this.more(keys[["low", "high", "min", "max"][j]]);
        });
        root.querySelector(".boards").append(el);
        return { keys, q, params, slider, source };
      });
      const detail = root.querySelector("details");
      this.history = null;
      detail.ontoggle = async () => {
        if (!detail.open || this.history) return;
        const helpers = await window.loadCardHelpers();
        if (!detail.isConnected) return;
        this.history = helpers.createCardElement({
          type: "history-graph",
          hours_to_show: 6,
          entities: this.channels.map(({ keys }, i) => ({
            entity: keys.rpm,
            name: "FAN 0" + (i + 1),
          })),
        });
        this.history.hass = this.h;
        detail.append(this.history);
      };
      this.update();
    }
    more(entityId) {
      this.dispatchEvent(
        new CustomEvent("hass-more-info", {
          detail: { entityId },
          bubbles: true,
          composed: true,
        }),
      );
    }
    set hass(h) {
      this.h = h;
      this.update();
    }
    update() {
      if (!this.h || !this.channels) return;
      const state = (k) => this.h.states[k]?.state,
        board = this.config.boards[this.index],
        read = (k) => state("sensor." + board.prefix + "_" + k);
      if (this.history) this.history.hass = this.h;
      const count = this.channels.filter(
        ({ keys }) => state(keys.fan) === "on",
      ).length;
      this.root.querySelector(".net").textContent =
        `${count} / 4 ligadas  ·  ${read("wi_fi_signal") || "—"} dBm`;
      this.root.querySelector("footer").textContent = [
        board.name,
        read("ip_address"),
        read("wi_fi_ssid"),
        "ESPHome " + (read("esphome_version") || "—").split(" ")[0],
      ].join("   ·   ");
      for (const { keys: k, q, params, slider, source } of this.channels) {
        const f = state(k.fan),
          on = f === "on",
          ok = on || f === "off",
          rpm = Number(state(k.rpm)),
          pct = on ? Number(this.h.states[k.fan].attributes.percentage) : 0;
        const valid = Number.isFinite(pct) && ok;
        q(".power").disabled = !ok;
        q(".power").setAttribute("aria-pressed", on);
        q(".status").textContent = !ok
          ? "Offline"
          : !on
            ? "Desligada"
            : rpm > 0
              ? "Girando"
              : rpm === 0
                ? "Sem rotação"
                : "Sem leitura";
        q(".status").className =
          "status " + (!ok || (on && !(rpm > 0)) ? "warn" : on ? "active" : "");
        q("strong").textContent = Number.isFinite(rpm) ? Math.round(rpm) : "—";
        q(".arc").style.visibility = valid && pct > 0 ? "visible" : "hidden";
        q(".arc").setAttribute("stroke-dasharray", `${valid ? pct : 0} 100`);
        q(".blades").classList.toggle("spin", rpm > 0);
        q(".dial").style.setProperty(
          "--duration",
          Math.max(0.45, 800 / Math.max(1, rpm)) + "s",
        );
        q(".dial").style.color = rpm > 0 ? "var(--a)" : "#63768e";
        slider.disabled = !ok;
        if (!slider.dragging) {
          if (
            this.root.activeElement !== slider ||
            Number(slider.value) !== pct
          )
            slider.value = valid ? pct : 1;
          q("b").textContent = valid ? pct + "%" : "—";
        }
        const s = state(k.source),
          options = this.h.states[k.source]?.attributes.options || [];
        if (source.dataset.list !== JSON.stringify(options)) {
          source.replaceChildren(
            ...options.map(
              (v) => new Option(v === "Unbound" ? "Manual" : v, v),
            ),
          );
          source.dataset.list = JSON.stringify(options);
        }
        if (source.value !== s) source.value = s;
        source.disabled = !options.includes(s);
        const t = Number(read((s || "").toLowerCase().replace(" ", "_")));
        q(".source small").textContent =
          s === "Unbound"
            ? "Sem vínculo"
            : Number.isFinite(t)
              ? t.toFixed(1) + " °C"
              : "Sem leitura";
        const vals = [k.low, k.high, k.min, k.max].map((x) => Number(state(x)));
        params.forEach((btn, j) => {
          btn.disabled = !Number.isFinite(vals[j]);
          btn.querySelector("span").textContent = btn.disabled
            ? "—"
            : vals[j] + (j < 2 ? " °C" : "%");
        });
        const pts = curve(...vals),
          plot = q(".plot");
        const sig = JSON.stringify([vals, t]);
        if (plot.dataset.sig === sig) continue;
        plot.dataset.sig = sig;
        if (!pts) {
          plot.textContent = vals.every(Number.isFinite)
            ? "Revise os limites da curva"
            : "Curva indisponível";
          continue;
        }
        const right = pts.at(-1)[0],
          x = (v) => 26 + (208 * (v - 10)) / (right - 10),
          y = (v) => 74 - v * 0.61;
        const line = pts.map(([a, b]) => `${x(a)},${y(b)}`).join(" ");
        plot.innerHTML = `<svg viewBox="0 0 255 98" role="img" aria-label="Curva configurada: ${vals.join(", ")}"><g fill="#a1afc2" font-size="10">${[0, 50, 100].map((n) => `<path d="M26 ${y(n)} H234" stroke="#304054" stroke-dasharray="3 3"/><text y="${y(n) + 3}" x="1">${n}</text>`).join("")}${[10, 10 + (right - 10) / 2, right].map((n) => `<text text-anchor="middle" x="${x(n)}" y="91">${n}°</text>`).join("")}</g><polygon points="26,74 ${line} 234,74" fill="#53e4c4" opacity=".10"/><polyline points="${line}" fill="none" stroke="var(--a)" stroke-width="2.5" stroke-linejoin="round"/>${pts
          .slice(2, 4)
          .map(
            ([a, b]) =>
              `<circle cx="${x(a)}" cy="${y(b)}" r="4" stroke="#121c29" fill="var(--a)"/>`,
          )
          .join(
            "",
          )}${t >= 10 && t <= right ? `<path d="M${x(t)} 10 V76" stroke="#ffcb79" stroke-dasharray="4 2"/>` : ""}</svg>`;
      }
    }
  }
  if (!customElements.get("yuaxi-fan-console"))
    customElements.define("yuaxi-fan-console", FanConsole);
})();
