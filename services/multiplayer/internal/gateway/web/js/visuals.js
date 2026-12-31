import { el, state, hooks, withProjectQuery, formatApiError, showToast, injectAIPrompt } from "./state.js";

let currentProfile = null;
let loadedProjectKey = "";
let previewAnimFrame = 0;
let previewWeatherOverride = ""; // "" means follow default_weather
let previewDayFrac = 0.16; // 0.0 dawn, 0.25 noon, 0.5 dusk, 0.75 midnight
let previewMoonPhase = 0;
let previewCloudScroll = 0;
let previewFlash = 0;
let lastAnimTs = 0;

const WEATHER_PRESETS = {
  sunlit_clear: {
    label: "阳光晴空",
    previewDay: 0.20,
    previewWeather: "clear",
    patch: {
      preset_name: "sunlit_cedar",
      lighting: { sun_energy_day: 1.40 },
      post_process: { exposure: 1.06, color_temperature: 0.10, saturation: 1.12, distance_fog_density: 0.0018 },
      weather: {
        enabled: true,
        default_weather: "clear",
        auto_cycle_enabled: true,
        clouds_enabled: true,
        cloud_height: 68,
        cloud_coverage: 0.48,
        cloud_speed: 0.55,
        stars_enabled: true,
        star_density: 0.78,
        moon_phases_enabled: true,
        rain_intensity: 1.0,
        wet_ground_enabled: true,
        wet_ground_gloss: 0.82,
        lightning_enabled: true,
      },
    },
  },
  misty_rain: {
    label: "细雨林地",
    previewDay: 0.25,
    previewWeather: "rain",
    patch: {
      preset_name: "misty_grove_rain",
      lighting: { sun_energy_day: 1.15 },
      post_process: { exposure: 1.02, color_temperature: -0.06, saturation: 1.04, distance_fog_density: 0.0042 },
      weather: {
        enabled: true,
        default_weather: "rain",
        auto_cycle_enabled: true,
        clouds_enabled: true,
        cloud_height: 64,
        cloud_coverage: 0.78,
        cloud_speed: 0.85,
        stars_enabled: true,
        star_density: 0.72,
        moon_phases_enabled: true,
        rain_intensity: 1.15,
        wet_ground_enabled: true,
        wet_ground_gloss: 0.92,
        lightning_enabled: true,
      },
    },
  },
  thunderstorm: {
    label: "雷雨风暴",
    previewDay: 0.35,
    previewWeather: "thunder",
    patch: {
      preset_name: "cedar_thunderstorm",
      lighting: { sun_energy_day: 1.05 },
      post_process: { exposure: 0.98, color_temperature: -0.14, saturation: 0.96, distance_fog_density: 0.0058 },
      weather: {
        enabled: true,
        default_weather: "thunder",
        auto_cycle_enabled: true,
        clouds_enabled: true,
        cloud_height: 58,
        cloud_coverage: 0.90,
        cloud_speed: 1.35,
        stars_enabled: true,
        star_density: 0.75,
        moon_phases_enabled: true,
        rain_intensity: 1.55,
        wet_ground_enabled: true,
        wet_ground_gloss: 0.96,
        lightning_enabled: true,
      },
    },
  },
  starry_night: {
    label: "澄澈星夜",
    previewDay: 0.76,
    previewWeather: "clear",
    patch: {
      preset_name: "starlit_cedar_night",
      lighting: { sun_energy_day: 1.35 },
      post_process: { exposure: 1.08, color_temperature: -0.04, saturation: 1.10, bloom_intensity: 0.95, distance_fog_density: 0.0016 },
      weather: {
        enabled: true,
        default_weather: "clear",
        auto_cycle_enabled: true,
        clouds_enabled: true,
        cloud_height: 76,
        cloud_coverage: 0.28,
        cloud_speed: 0.35,
        stars_enabled: true,
        star_density: 1.25,
        moon_phases_enabled: true,
        rain_intensity: 0.9,
        wet_ground_enabled: true,
        wet_ground_gloss: 0.80,
        lightning_enabled: true,
      },
    },
  },
};

function deepMerge(base, patch) {
  const out = structuredClone(base || {});
  Object.entries(patch || {}).forEach(([k, v]) => {
    if (v && typeof v === "object" && !Array.isArray(v) && out[k] && typeof out[k] === "object") {
      out[k] = deepMerge(out[k], v);
    } else {
      out[k] = structuredClone(v);
    }
  });
  return out;
}

function getField(section, key, fallback) {
  if (!currentProfile) return fallback;
  if (!section) return currentProfile[key] ?? fallback;
  return currentProfile[section]?.[key] ?? fallback;
}

function setField(section, key, value) {
  if (!currentProfile) return;
  if (!section) {
    currentProfile[key] = value;
    return;
  }
  if (!currentProfile[section] || typeof currentProfile[section] !== "object") {
    currentProfile[section] = {};
  }
  currentProfile[section][key] = value;
}

const FIELD_BINDINGS = [
  // Weather & Sky
  { id: "vis-weather-enabled", sec: "weather", key: "enabled", type: "bool" },
  { id: "vis-weather-default", sec: "weather", key: "default_weather", type: "select" },
  { id: "vis-weather-autocycle", sec: "weather", key: "auto_cycle_enabled", type: "bool" },
  { id: "vis-weather-clear-sec", sec: "weather", key: "clear_duration_sec", type: "int" },
  { id: "vis-weather-rain-sec", sec: "weather", key: "rain_duration_sec", type: "int" },
  { id: "vis-weather-thunder-chance", sec: "weather", key: "thunder_chance", type: "float" },
  { id: "vis-weather-clouds", sec: "weather", key: "clouds_enabled", type: "bool" },
  { id: "vis-weather-cloud-height", sec: "weather", key: "cloud_height", type: "float", digits: 0 },
  { id: "vis-weather-cloud-cov", sec: "weather", key: "cloud_coverage", type: "float" },
  { id: "vis-weather-cloud-speed", sec: "weather", key: "cloud_speed", type: "float" },
  { id: "vis-weather-stars", sec: "weather", key: "stars_enabled", type: "bool" },
  { id: "vis-weather-star-density", sec: "weather", key: "star_density", type: "float" },
  { id: "vis-weather-moon-phases", sec: "weather", key: "moon_phases_enabled", type: "bool" },
  { id: "vis-weather-rain-intensity", sec: "weather", key: "rain_intensity", type: "float" },
  { id: "vis-weather-wet-ground", sec: "weather", key: "wet_ground_enabled", type: "bool" },
  { id: "vis-weather-wet-gloss", sec: "weather", key: "wet_ground_gloss", type: "float" },
  { id: "vis-weather-lightning", sec: "weather", key: "lightning_enabled", type: "bool" },

  // Lighting, Post, Water & Feel
  { id: "vis-quality-tier", sec: "", key: "quality_tier", type: "select" },
  { id: "vis-tonemap", sec: "post_process", key: "tonemap_mode", type: "select" },
  { id: "vis-exposure", sec: "post_process", key: "exposure", type: "float" },
  { id: "vis-sun-energy", sec: "lighting", key: "sun_energy_day", type: "float" },
  { id: "vis-shadow-softness", sec: "lighting", key: "shadow_softness", type: "float" },
  { id: "vis-fog-density", sec: "post_process", key: "distance_fog_density", type: "float", digits: 4 },
  { id: "vis-contrast", sec: "post_process", key: "contrast", type: "float" },
  { id: "vis-saturation", sec: "post_process", key: "saturation", type: "float" },
  { id: "vis-color-temp", sec: "post_process", key: "color_temperature", type: "float" },
  { id: "vis-bloom-enabled", sec: "post_process", key: "bloom_enabled", type: "bool" },
  { id: "vis-bloom-intensity", sec: "post_process", key: "bloom_intensity", type: "float" },
  { id: "vis-water-wave", sec: "water", key: "wave_amplitude", type: "float", digits: 3 },
  { id: "vis-water-caustics", sec: "water", key: "caustics_strength", type: "float" },
  { id: "vis-foliage-density", sec: "ecology", key: "foliage_density", type: "float" },
  { id: "vis-rim-strength", sec: "character_and_feel", key: "fresnel_rim_strength", type: "float" },
  { id: "vis-hit-stop", sec: "character_and_feel", key: "hit_stop_ms", type: "float", digits: 0 },
];

function formatReadout(val, type, digits) {
  if (type === "int") return String(Math.round(Number(val)));
  const d = typeof digits === "number" ? digits : 2;
  return Number(val).toFixed(d);
}

function syncFormFromProfile() {
  if (!currentProfile) return;
  FIELD_BINDINGS.forEach(({ id, sec, key, type, digits }) => {
    const ctrl = el(id);
    if (!ctrl) return;
    const val = getField(sec, key, undefined);
    if (type === "bool") {
      ctrl.checked = Boolean(val);
    } else if (val !== undefined && val !== null) {
      ctrl.value = String(val);
    }
    const readout = el(`${id}-val`);
    if (readout && type !== "bool" && val !== undefined) {
      readout.textContent = formatReadout(val, type, digits);
    }
  });
}

function readFormIntoProfile() {
  if (!currentProfile) return;
  FIELD_BINDINGS.forEach(({ id, sec, key, type, digits }) => {
    const ctrl = el(id);
    if (!ctrl) return;
    let val;
    if (type === "bool") val = Boolean(ctrl.checked);
    else if (type === "int") val = Math.round(Number(ctrl.value || 0));
    else if (type === "float") val = Number(ctrl.value || 0);
    else val = String(ctrl.value || "");
    setField(sec, key, val);
    const readout = el(`${id}-val`);
    if (readout && type !== "bool") {
      readout.textContent = formatReadout(val, type, digits);
    }
  });
}

export async function loadVisualProfile(force = false) {
  const pid = state.activeProjectId || "__repo__";
  if (!force && currentProfile && loadedProjectKey === pid) {
    syncFormFromProfile();
    startPreviewLoop();
    return;
  }
  const statusEl = el("vis-source-badge");
  if (statusEl) statusEl.textContent = "正在读取视觉与天气配置...";
  try {
    const resp = await fetch(withProjectQuery("/api/v1/workbench/visual-profile"));
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      throw new Error(formatApiError(data, `HTTP ${resp.status}`));
    }
    currentProfile = data.profile || {};
    loadedProjectKey = pid;
    if (statusEl) {
      const targetTag = data.is_repo_root ? "仓库基础包 (data/visual_profile.json)" : "当前项目 (visual_profile.json)";
      statusEl.textContent = `当前配置来源：${targetTag}`;
    }
    syncFormFromProfile();
    startPreviewLoop();
  } catch (err) {
    if (statusEl) statusEl.textContent = `读取失败：${err.message}`;
    showToast(`读取画面与天气配置失败：${err.message}`);
  }
}

async function saveVisualProfile() {
  if (!currentProfile) return;
  readFormIntoProfile();
  const btn = el("btn-visuals-save");
  if (btn) btn.disabled = true;
  try {
    const resp = await fetch("/api/v1/workbench/visual-profile", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        project_id: state.activeProjectId || "",
        profile: currentProfile,
      }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      throw new Error(formatApiError(data, `HTTP ${resp.status}`));
    }
    currentProfile = data.profile || currentProfile;
    syncFormFromProfile();
    showToast("已保存画面与天气配置，试玩及 Godot 视口将自动生效");
  } catch (err) {
    showToast(`保存失败：${err.message}`);
  } finally {
    if (btn) btn.disabled = false;
  }
}

function lerp(a, b, t) {
  return a + (b - a) * t;
}

function lerpColor(c1, c2, t) {
  const ct = Math.max(0, Math.min(1, t));
  return [
    Math.round(lerp(c1[0], c2[0], ct)),
    Math.round(lerp(c1[1], c2[1], ct)),
    Math.round(lerp(c1[2], c2[2], ct)),
  ];
}

function rgbStr(c, a = 1) {
  return `rgba(${c[0]}, ${c[1]}, ${c[2]}, ${a})`;
}

function drawWeatherPreview(ts) {
  const panel = el("panel-visuals");
  const canvas = el("visual-weather-canvas");
  if (!panel || panel.hidden || !canvas) {
    previewAnimFrame = 0;
    return;
  }
  const dt = lastAnimTs ? Math.min(0.05, (ts - lastAnimTs) / 1000) : 0.016;
  lastAnimTs = ts;

  const ctx = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;
  const horizonY = Math.round(H * 0.68);

  const wEnabled = Boolean(getField("weather", "enabled", true));
  const wKind = wEnabled ? (previewWeatherOverride || String(getField("weather", "default_weather", "clear"))) : "clear";
  const rainAmt = wKind === "clear" ? 0 : 1;
  const thunderAmt = wKind === "thunder" ? 1 : 0;
  const cloudsOn = Boolean(getField("weather", "clouds_enabled", true));
  const cloudCov = Number(getField("weather", "cloud_coverage", 0.48));
  const cloudSpd = Number(getField("weather", "cloud_speed", 0.55));
  const starsOn = Boolean(getField("weather", "stars_enabled", true));
  const starDens = Number(getField("weather", "star_density", 0.78));
  const moonPhasesOn = Boolean(getField("weather", "moon_phases_enabled", true));
  const rainInt = Number(getField("weather", "rain_intensity", 1.0));
  const wetOn = Boolean(getField("weather", "wet_ground_enabled", true));
  const wetGloss = Number(getField("weather", "wet_ground_gloss", 0.82));
  const lightningOn = Boolean(getField("weather", "lightning_enabled", true));

  previewCloudScroll += dt * (18 * cloudSpd * (1 + rainAmt * 0.7));
  if (thunderAmt > 0 && lightningOn) {
    previewFlash = Math.max(0, previewFlash - dt * 3.8);
    if (previewFlash <= 0 && Math.random() < dt * 0.35) {
      previewFlash = 1.0;
    }
  } else {
    previewFlash = 0;
  }

  // Daylight curve from previewDayFrac (0 = sunrise, 0.25 = noon, 0.5 = sunset, 0.75 = midnight)
  const sunAngle = previewDayFrac * Math.PI * 2;
  const sunSin = Math.sin(sunAngle);
  const tDay = Math.max(0, Math.min(1, (sunSin + 0.18) / 1.05));
  const dusk = Math.max(
    0,
    Math.min(1, 1 - Math.abs(previewDayFrac - 0.5) * 9)
  ) + Math.max(0, Math.min(1, 1 - Math.min(previewDayFrac, 1 - previewDayFrac) * 9));
  const duskClamped = Math.min(1, dusk) * (1 - rainAmt * 0.8);

  let topC = lerpColor([10, 16, 38], [62, 138, 218], tDay);
  let horC = lerpColor([22, 30, 56], [190, 218, 240], tDay);
  horC = lerpColor(horC, [248, 148, 86], duskClamped * 0.72);
  if (rainAmt > 0) {
    topC = lerpColor(topC, lerpColor([16, 22, 32], [86, 102, 118], tDay), 0.78);
    horC = lerpColor(horC, lerpColor([24, 30, 42], [134, 148, 162], tDay), 0.82);
  }
  if (thunderAmt > 0) {
    topC = lerpColor(topC, [24, 30, 42], 0.55);
    horC = lerpColor(horC, [52, 60, 74], 0.55);
  }
  if (previewFlash > 0.02) {
    topC = lerpColor(topC, [215, 232, 255], previewFlash * 0.65);
    horC = lerpColor(horC, [225, 240, 255], previewFlash * 0.55);
  }

  const skyGrad = ctx.createLinearGradient(0, 0, 0, horizonY);
  skyGrad.addColorStop(0, rgbStr(topC));
  skyGrad.addColorStop(1, rgbStr(horC));
  ctx.fillStyle = skyGrad;
  ctx.fillRect(0, 0, W, horizonY);

  // Night pixelated stars
  const nightVis = Math.max(0, Math.min(1, (0.52 - tDay) / 0.45));
  if (starsOn && starDens > 0.02 && nightVis > 0.02 && rainAmt < 0.85) {
    const count = Math.round(90 * starDens);
    for (let i = 0; i < count; i++) {
      const sx = ((i * 733 + 97) % W);
      const sy = ((i * 317 + 23) % (horizonY - 14)) + 4;
      const tw = 0.55 + 0.45 * Math.sin(ts * 0.003 + i * 1.9);
      const sz = i % 7 === 0 ? 3 : 2;
      ctx.fillStyle = `rgba(244, 248, 255, ${(tw * nightVis * (1 - rainAmt * 0.85)).toFixed(2)})`;
      ctx.fillRect(sx, sy, sz, sz);
    }
  }

  // Square Sun / 8-phase Moon
  const arcX = W * 0.5 - Math.cos(sunAngle) * (W * 0.38);
  const arcY = horizonY - sunSin * (horizonY * 0.78);
  if (sunSin > -0.15 && rainAmt < 0.9) {
    const alpha = Math.max(0, Math.min(1, (sunSin + 0.15) * 3)) * (1 - rainAmt * 0.75);
    ctx.fillStyle = `rgba(255, 224, 140, ${(alpha * 0.25).toFixed(2)})`;
    ctx.fillRect(arcX - 18, arcY - 18, 36, 36);
    ctx.fillStyle = `rgba(255, 247, 206, ${alpha.toFixed(2)})`;
    ctx.fillRect(arcX - 10, arcY - 10, 20, 20);
  }
  const moonSin = -sunSin;
  const moonX = W * 0.5 + Math.cos(sunAngle) * (W * 0.38);
  const moonY = horizonY - moonSin * (horizonY * 0.76);
  if (moonSin > -0.1 && rainAmt < 0.9) {
    const mAlpha = Math.max(0, Math.min(1, (moonSin + 0.1) * 3)) * (1 - rainAmt * 0.75);
    ctx.fillStyle = `rgba(40, 52, 76, ${(mAlpha * 0.85).toFixed(2)})`;
    ctx.fillRect(moonX - 9, moonY - 9, 18, 18);
    ctx.fillStyle = `rgba(228, 238, 255, ${mAlpha.toFixed(2)})`;
    const p = moonPhasesOn ? (previewMoonPhase & 7) : 0;
    if (p === 0) ctx.fillRect(moonX - 9, moonY - 9, 18, 18);
    else if (p === 1) ctx.fillRect(moonX - 9, moonY - 9, 13, 18);
    else if (p === 2) ctx.fillRect(moonX - 9, moonY - 9, 9, 18);
    else if (p === 3) ctx.fillRect(moonX - 9, moonY - 9, 5, 18);
    else if (p === 5) ctx.fillRect(moonX + 4, moonY - 9, 5, 18);
    else if (p === 6) ctx.fillRect(moonX, moonY - 9, 9, 18);
    else if (p === 7) ctx.fillRect(moonX - 4, moonY - 9, 13, 18);
  }

  // 3D blocky voxel clouds
  if (cloudsOn && cloudCov > 0.01) {
    const effCov = Math.min(0.95, cloudCov + rainAmt * 0.32 + thunderAmt * 0.12);
    const numClouds = Math.max(2, Math.round(effCov * 11));
    let cTop = lerpColor([58, 70, 96], [252, 248, 240], tDay);
    cTop = lerpColor(cTop, [255, 188, 138], duskClamped * 0.55);
    if (rainAmt > 0) cTop = lerpColor(cTop, lerpColor([38, 44, 58], [142, 152, 166], tDay), 0.85);
    if (thunderAmt > 0) cTop = lerpColor(cTop, [68, 76, 92], 0.65);
    if (previewFlash > 0.05) cTop = lerpColor(cTop, [235, 244, 255], previewFlash * 0.6);
    const cSide = cTop.map((v) => Math.round(v * 0.78));

    for (let i = 0; i < numClouds; i++) {
      const cw = 54 + ((i * 29) % 52);
      const ch = 12 + (i % 2) * 4;
      const cx = (((i * 97 + previewCloudScroll) % (W + 120)) - 60);
      const cy = 18 + ((i * 23) % Math.max(24, Math.round(horizonY * 0.42)));
      ctx.fillStyle = rgbStr(cSide, 0.9);
      ctx.fillRect(Math.round(cx), cy + 5, cw, ch);
      ctx.fillStyle = rgbStr(cTop, 0.94);
      ctx.fillRect(Math.round(cx), cy, cw, ch - 3);
    }
  }

  // Lightning bolt in thunderstorm preview
  if (previewFlash > 0.45 && thunderAmt > 0 && lightningOn) {
    ctx.strokeStyle = `rgba(235, 246, 255, ${previewFlash.toFixed(2)})`;
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    let lx = W * 0.72;
    ctx.moveTo(lx, 24);
    for (let s = 1; s <= 6; s++) {
      lx += (s % 2 === 0 ? -9 : 11);
      ctx.lineTo(lx, 24 + ((horizonY - 24) * s) / 6);
    }
    ctx.stroke();
  }

  // Ground meadow & rain-wetness / puddles preview
  const wetFactor = rainAmt > 0 && wetOn ? wetGloss : 0;
  let grassBase = lerpColor([24, 52, 24], [108, 174, 72], tDay);
  if (wetFactor > 0) {
    grassBase = grassBase.map((v) => Math.round(v * (1 - wetFactor * 0.24)));
  }
  ctx.fillStyle = rgbStr(grassBase);
  ctx.fillRect(0, horizonY, W, H - horizonY);

  // Voxel grass stripes + glossy rain puddles
  ctx.fillStyle = rgbStr(grassBase.map((v) => Math.round(v * 0.88)));
  for (let x = 0; x < W; x += 24) {
    ctx.fillRect(x, horizonY, 12, 10);
  }
  if (wetFactor > 0.05) {
    const puddleCol = lerpColor(horC, [110, 145, 178], 0.35);
    const puddles = [
      [W * 0.16, horizonY + 18, 86, 14],
      [W * 0.48, horizonY + 26, 112, 18],
      [W * 0.78, horizonY + 16, 74, 13],
    ];
    puddles.forEach(([px, py, pw, ph], idx) => {
      ctx.fillStyle = rgbStr(puddleCol, 0.42 + wetFactor * 0.35);
      ctx.beginPath();
      ctx.ellipse(px, py, pw * 0.5, ph * 0.5, 0, 0, Math.PI * 2);
      ctx.fill();
      // Expanding raindrop ring inside puddle
      const phase = ((ts * 0.0014 + idx * 0.37) % 1);
      ctx.strokeStyle = `rgba(220, 238, 255, ${((1 - phase) * 0.65).toFixed(2)})`;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.ellipse(px, py, phase * pw * 0.32, phase * ph * 0.36, 0, 0, Math.PI * 2);
      ctx.stroke();
    });
  }

  // Falling rain streaks
  if (rainAmt > 0 && rainInt > 0.02) {
    const drops = Math.round(65 * rainInt);
    ctx.strokeStyle = `rgba(195, 222, 252, ${Math.min(0.75, 0.32 + rainInt * 0.25).toFixed(2)})`;
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    for (let i = 0; i < drops; i++) {
      const rx = ((i * 41 + ts * (thunderAmt ? 0.16 : 0.07)) % (W + 40)) - 20;
      const ry = ((i * 67 + ts * 0.42) % (H + 20)) - 10;
      ctx.moveTo(rx, ry);
      ctx.lineTo(rx - (thunderAmt ? 5 : 2), ry + 13);
    }
    ctx.stroke();
  }

  previewAnimFrame = requestAnimationFrame(drawWeatherPreview);
}

function startPreviewLoop() {
  if (!previewAnimFrame) {
    lastAnimTs = 0;
    previewAnimFrame = requestAnimationFrame(drawWeatherPreview);
  }
}

export function initVisuals() {
  hooks.loadVisualProfile = loadVisualProfile;

  FIELD_BINDINGS.forEach(({ id }) => {
    const ctrl = el(id);
    if (!ctrl) return;
    ctrl.addEventListener("input", () => readFormIntoProfile());
    ctrl.addEventListener("change", () => readFormIntoProfile());
  });

  el("btn-visuals-save")?.addEventListener("click", saveVisualProfile);
  el("btn-visuals-reload")?.addEventListener("click", () => loadVisualProfile(true));
  el("btn-ask-ai-visuals")?.addEventListener("click", () => {
    injectAIPrompt(
      "请根据当前项目风格调整 visual_profile.json 中的天气系统（晴天云层、黑夜星空月相、雨天湿润水洼、雷暴闪电）与光影调色参数：",
      "visuals"
    );
  });

  // Preview time & weather test buttons
  const timeSlider = el("vis-preview-time");
  const timeLbl = el("vis-preview-time-val");
  const updateTimeLabel = () => {
    if (!timeLbl) return;
    const f = previewDayFrac;
    if (f < 0.12 || f > 0.90) timeLbl.textContent = "黎明/清晨";
    else if (f < 0.42) timeLbl.textContent = "晴朗正午";
    else if (f < 0.58) timeLbl.textContent = "黄昏晚霞";
    else timeLbl.textContent = "午夜星空";
  };
  timeSlider?.addEventListener("input", () => {
    previewDayFrac = Number(timeSlider.value || 16) / 100;
    updateTimeLabel();
  });
  updateTimeLabel();

  document.querySelectorAll("[data-vis-preview-weather]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-vis-preview-weather]").forEach((b) => b.classList.toggle("active", b === btn));
      previewWeatherOverride = btn.getAttribute("data-vis-preview-weather") || "";
    });
  });

  el("vis-preview-moon-phase")?.addEventListener("input", (e) => {
    previewMoonPhase = Number(e.target.value || 0);
  });

  // One-click atmosphere presets
  document.querySelectorAll("[data-vis-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.getAttribute("data-vis-preset");
      const preset = WEATHER_PRESETS[key];
      if (!preset || !currentProfile) return;
      currentProfile = deepMerge(currentProfile, preset.patch);
      previewDayFrac = preset.previewDay;
      previewWeatherOverride = preset.previewWeather;
      if (timeSlider) timeSlider.value = String(Math.round(previewDayFrac * 100));
      updateTimeLabel();
      document.querySelectorAll("[data-vis-preview-weather]").forEach((b) => {
        b.classList.toggle("active", (b.getAttribute("data-vis-preview-weather") || "") === previewWeatherOverride);
      });
      syncFormFromProfile();
      showToast(`已载入氛围预设「${preset.label}」，点击「保存配置」后生效`);
    });
  });
}
