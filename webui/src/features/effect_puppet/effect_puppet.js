// Effect puppets: flipbook VFX whose frame switching lives in ParticleSystem
// components the exporter does not decode (for example Adaxier's talking ink
// painting in dlg_e11m1_6). A reviewed recipe in overrides/effect_puppets.json
// names the frame textures, the decoded material parameters and the decoded
// timeline curves; this module plays them back over the voice line. Frame
// selection is driven by voice loudness, which the recipe lists as an
// assumption rather than recovered data.
(() => {
  const RECIPE_URL = "overrides/effect_puppets.json";
  const FPS = 30;
  const TEXT = {
    en: {
      title: "Talking puppet",
      play: "Play line",
      stop: "Stop",
      loop: "Loop",
      paper: "Scroll paper",
      mouth: "Mouth",
      auto: "Auto (voice)",
      rest: "007 rest",
      open: "008 open",
      round: "009 round",
      glance: "010 glance",
      pupils: "Pupils",
      loading: "Loading puppet...",
      noVoice: "Voice line unavailable; mouth cycles from a timer.",
      missing: "Missing textures: {list}",
      assumptions: "Not recovered from the build",
    },
    zh: {
      title: "说话画像",
      play: "播放台词",
      stop: "停止",
      loop: "循环",
      paper: "卷轴纸面",
      mouth: "口型",
      auto: "自动（按语音）",
      rest: "007 闭口",
      open: "008 张口",
      round: "009 圆口",
      glance: "010 斜视",
      pupils: "瞳孔",
      loading: "正在加载画像…",
      noVoice: "无法加载语音，口型按计时循环。",
      missing: "缺少贴图：{list}",
      assumptions: "未从游戏数据恢复的部分",
    },
  };

  let recipePromise = null;
  let active = null;
  let generation = 0;

  function text(locale, key, values = {}) {
    const table = TEXT[locale] || TEXT.en;
    return (table[key] || TEXT.en[key] || key).replace(/\{(\w+)\}/g, (_, k) => values[k] ?? "");
  }

  function loadRecipes() {
    if (!recipePromise) {
      recipePromise = fetch(RECIPE_URL, { cache: "no-cache" })
        .then((response) => (response.ok ? response.json() : { puppets: [] }))
        .catch(() => ({ puppets: [] }));
    }
    return recipePromise;
  }

  function baseName(rel) {
    const parts = String(rel || "").split("/");
    return parts[parts.length - 1] || "";
  }

  function matchesPrefix(name, prefix) {
    return name === prefix || name.startsWith(`${prefix}_p`) || name.startsWith(`${prefix}.`);
  }

  function recipeMatches(recipe, entry) {
    const name = baseName(entry?.rel);
    const match = recipe.match || {};
    if (entry?.kind === "image" && (match.texturePrefixes || []).some((prefix) => matchesPrefix(name, prefix))) return true;
    if (entry?.kind === "model") {
      return (match.models || []).some((model) => matchesPrefix(name, model.prefix)
        && (!model.sceneRoot || entry.sceneRoot === model.sceneRoot));
    }
    return false;
  }

  function resolveTexture(entries, stem) {
    const found = entries.find((entry) => entry.kind === "image" && matchesPrefix(baseName(entry.rel), stem));
    return found ? found.rel : null;
  }

  function loadImage(url) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => reject(new Error(`image ${url}`));
      img.src = url;
    });
  }

  function resolveAudioSource(value) {
    const raw = String(value || "").trim().replace(/\\/g, "/");
    if (!raw) return "";
    if (/^(?:https?:|blob:|data:)/i.test(raw) || raw.startsWith("/")) return raw;
    const normalized = raw.replace(/^\.\//, "").replace(/^\/+/, "");
    if (normalized.startsWith("export_full/")) return `/${normalized}`;
    if (normalized.startsWith("game/Audio/")) return `/export_full/${normalized}`;
    return raw;
  }

  async function loadVoice(voice) {
    // The Audio page publishes conversation voice sidecars; read its last publication.
    const url = `data/lang/${encodeURIComponent(voice.language || "CN")}/audio/conv/${encodeURIComponent(voice.conv)}.json`;
    const response = await fetch(url);
    if (!response.ok) throw new Error(`voice sidecar ${response.status}`);
    const data = await response.json();
    const lines = Array.isArray(data) ? data : data.lines || data.entries || [];
    const line = lines.find((item) => item && item.id === voice.line);
    const src = resolveAudioSource(line?.audioSrc);
    if (!src) throw new Error(`voice line ${voice.line} has no audio`);
    const audio = await fetch(src);
    if (!audio.ok) throw new Error(`voice audio ${audio.status}`);
    const context = new (window.AudioContext || window.webkitAudioContext)();
    const buffer = await context.decodeAudioData(await audio.arrayBuffer());
    return { context, buffer, envelope: loudnessEnvelope(buffer) };
  }

  // RMS per animation frame, normalised by the 95th percentile.
  function loudnessEnvelope(buffer) {
    const data = buffer.getChannelData(0);
    const step = Math.max(1, Math.round(buffer.sampleRate / FPS));
    const values = [];
    for (let start = 0; start < data.length; start += step) {
      let sum = 0;
      const end = Math.min(data.length, start + step);
      for (let i = start; i < end; i += 1) sum += data[i] * data[i];
      values.push(Math.sqrt(sum / Math.max(1, end - start)));
    }
    const sorted = values.slice().sort((a, b) => a - b);
    const reference = sorted[Math.floor(sorted.length * 0.95)] || 1;
    return values.map((value) => Math.min(1, value / reference));
  }

  // Quiet = rest, mid = round, loud = open, holding each shape for >= 2 frames.
  function mouthTrack(envelope) {
    const track = [];
    let current = "rest";
    let held = 0;
    for (const level of envelope) {
      const wanted = level > 0.55 ? "open" : level > 0.2 ? "round" : "rest";
      if (wanted !== current && held >= 2) {
        current = wanted;
        held = 0;
      }
      held += 1;
      track.push(current);
    }
    return track;
  }

  function sampleCurve(keys, t) {
    if (!keys.length) return 0;
    if (t <= keys[0][0]) return keys[0][1];
    for (let i = 1; i < keys.length; i += 1) {
      if (t <= keys[i][0]) {
        const [t0, v0] = keys[i - 1];
        const [t1, v1] = keys[i];
        return v0 + (v1 - v0) * ((t - t0) / Math.max(1e-6, t1 - t0));
      }
    }
    return keys[keys.length - 1][1];
  }

  // Timeline clips hold their last key after the clip (PostExtrapolation Infinity
  // on the track), so the latest clip that has started wins.
  function eyeAngle(recipe, node, time) {
    let angle = 0;
    for (const clip of recipe.timeline?.eyeClips || []) {
      if (time < clip.start) continue;
      const keys = clip.curves?.[node];
      if (keys) angle = sampleCurve(keys, time - clip.start);
    }
    return angle;
  }

  const VERTEX = `
    attribute vec2 aPos;
    uniform vec4 uRect;
    uniform vec2 uCanvas;
    uniform float uAngle;
    uniform vec2 uPivot;
    varying vec2 vUv;
    void main() {
      vUv = vec2(aPos.x, aPos.y);
      vec2 p = uRect.xy + aPos * uRect.zw;
      float c = cos(uAngle), s = sin(uAngle);
      vec2 d = p - uPivot;
      p = uPivot + vec2(c * d.x - s * d.y, s * d.x + c * d.y);
      vec2 ndc = p / uCanvas * 2.0 - 1.0;
      gl_Position = vec4(ndc.x, -ndc.y, 0.0, 1.0);
    }`;
  // VFXBaseV2 disturb chain: offset = (noise * 2 - 1) * intensity scales the
  // _MainTex lookup; premultiplied output for One/OneMinusSrcAlpha blending.
  const FRAGMENT = `
    precision mediump float;
    varying vec2 vUv;
    uniform sampler2D uMain;
    uniform sampler2D uDisturb;
    uniform vec4 uMainST;
    uniform vec4 uDisturbST;
    uniform vec2 uDisturbIntensity;
    uniform float uTime;
    uniform float uUseDisturb;
    void main() {
      vec2 uv = vUv;
      vec2 offset = vec2(0.0);
      if (uUseDisturb > 0.5) {
        float n = texture2D(uDisturb, fract(uv * uDisturbST.xy + uDisturbST.zw * uTime)).r;
        offset = (n * 2.0 - 1.0) * uDisturbIntensity;
      }
      vec2 mainUv = uv * uMainST.xy + uMainST.zw + offset;
      if (mainUv.x < 0.0 || mainUv.x > 1.0 || mainUv.y < 0.0 || mainUv.y > 1.0) discard;
      vec4 c = texture2D(uMain, mainUv);
      gl_FragColor = vec4(c.rgb * c.a, c.a);
    }`;

  function createRenderer(canvas) {
    const gl = canvas.getContext("webgl", { premultipliedAlpha: true, alpha: true });
    if (!gl) return null;
    const compile = (type, source) => {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
      return shader;
    };
    const program = gl.createProgram();
    gl.attachShader(program, compile(gl.VERTEX_SHADER, VERTEX));
    gl.attachShader(program, compile(gl.FRAGMENT_SHADER, FRAGMENT));
    gl.linkProgram(program);
    gl.useProgram(program);
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]), gl.STATIC_DRAW);
    const aPos = gl.getAttribLocation(program, "aPos");
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);
    const u = {};
    for (const name of ["uRect", "uCanvas", "uAngle", "uPivot", "uMain", "uDisturb", "uMainST", "uDisturbST", "uDisturbIntensity", "uTime", "uUseDisturb"]) {
      u[name] = gl.getUniformLocation(program, name);
    }
    gl.uniform1i(u.uMain, 0);
    gl.uniform1i(u.uDisturb, 1);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

    const textures = new Map();
    function texture(img, repeat) {
      if (!img) return null;
      if (textures.has(img)) return textures.get(img);
      const tex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
      const wrap = repeat ? gl.REPEAT : gl.CLAMP_TO_EDGE;
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, wrap);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, wrap);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      textures.set(img, tex);
      return tex;
    }

    function draw({ img, rect, canvasSize, angle = 0, pivot = [0, 0], mainST = [1, 1, 0, 0], disturb = null, time = 0 }) {
      // Create (and so bind) both textures before choosing units for this draw.
      const tex = texture(img, false);
      if (!tex) return;
      const disturbTex = disturb ? texture(disturb.img, true) : null;
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, disturbTex || tex);
      gl.uniform4f(u.uRect, rect[0], rect[1], rect[2], rect[3]);
      gl.uniform2f(u.uCanvas, canvasSize[0], canvasSize[1]);
      gl.uniform1f(u.uAngle, angle);
      gl.uniform2f(u.uPivot, pivot[0], pivot[1]);
      gl.uniform4f(u.uMainST, mainST[0], mainST[1], mainST[2], mainST[3]);
      gl.uniform1f(u.uUseDisturb, disturbTex ? 1 : 0);
      if (disturb) {
        gl.uniform4f(u.uDisturbST, disturb.scale[0], disturb.scale[1], disturb.speed[0], disturb.speed[1]);
        gl.uniform2f(u.uDisturbIntensity, disturb.intensity[0], disturb.intensity[1]);
      }
      gl.uniform1f(u.uTime, time);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    }

    function clear() {
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
    }

    return { draw, clear };
  }

  function unmount() {
    if (!active) return;
    active.stop();
    active.root.remove();
    active = null;
  }

  async function mount({ entry, entries, host, href, locale = "en" }) {
    unmount();
    const ticket = ++generation;
    if (!host || !entry) return;
    const { puppets = [] } = await loadRecipes();
    if (ticket !== generation) return;
    const recipe = puppets.find((item) => recipeMatches(item, entry));
    if (!recipe) return;
    active = { root: document.createElement("section"), stop() {} };
    const state = active;
    const root = state.root;
    root.className = "effect-puppet";
    const label = recipe.label?.[locale] || recipe.label?.en || recipe.id;
    root.innerHTML = `
      <h3 class="effect-puppet-title"></h3>
      <div class="effect-puppet-body">
        <canvas class="effect-puppet-canvas"></canvas>
        <div class="effect-puppet-controls">
          <div class="effect-puppet-buttons">
            <button type="button" data-action="play"></button>
            <label><input type="checkbox" data-control="loop"> <span data-text="loop"></span></label>
            <label><input type="checkbox" data-control="paper" checked> <span data-text="paper"></span></label>
            <label><input type="checkbox" data-control="pupils" checked> <span data-text="pupils"></span></label>
          </div>
          <label class="effect-puppet-mouth"><span data-text="mouth"></span>
            <select data-control="mouth">
              <option value="auto"></option><option value="rest"></option><option value="open"></option>
              <option value="round"></option><option value="glance"></option>
            </select>
          </label>
          <input type="range" data-control="time" step="0.001">
          <div class="effect-puppet-time"></div>
          <div class="effect-puppet-note" aria-live="polite"></div>
          <details class="effect-puppet-assumptions"><summary></summary><ul></ul></details>
        </div>
      </div>`;
    root.querySelector(".effect-puppet-title").textContent = `${text(locale, "title")} · ${label}`;
    root.querySelectorAll("[data-text]").forEach((node) => { node.textContent = text(locale, node.dataset.text); });
    root.querySelectorAll("select[data-control=mouth] option").forEach((option) => {
      option.textContent = text(locale, option.value);
    });
    root.querySelector(".effect-puppet-assumptions summary").textContent = text(locale, "assumptions");
    const list = root.querySelector(".effect-puppet-assumptions ul");
    for (const item of recipe.assumptions || []) {
      const li = document.createElement("li");
      li.textContent = item;
      list.append(li);
    }
    host.append(root);

    const note = root.querySelector(".effect-puppet-note");
    note.textContent = text(locale, "loading");
    const canvas = root.querySelector("canvas");
    const size = [recipe.canvas?.width || 1024, recipe.canvas?.height || 2048];
    canvas.width = 512;
    canvas.height = Math.round(512 * (size[1] / size[0]));

    // Textures.
    const stems = new Set([
      ...Object.values(recipe.frames || {}).map((frame) => frame.texture),
      recipe.pupil?.texture,
      recipe.bodyMaterial?.disturbTexture,
      recipe.background?.texture,
    ].filter(Boolean));
    const images = {};
    const missing = [];
    await Promise.all(Array.from(stems).map(async (stem) => {
      const rel = resolveTexture(entries, stem);
      if (!rel) {
        missing.push(stem);
        return;
      }
      try {
        images[stem] = await loadImage(href(rel));
      } catch {
        missing.push(stem);
      }
    }));
    if (state !== active) return;

    let voice = null;
    let voiceError = "";
    if (recipe.voice) {
      try {
        voice = await loadVoice(recipe.voice);
      } catch (error) {
        voiceError = text(locale, "noVoice");
        console.warn("Effect puppet voice", error);
      }
    }
    if (state !== active) {
      voice?.context.close();
      return;
    }
    const track = voice ? mouthTrack(voice.envelope) : null;
    note.textContent = [missing.length ? text(locale, "missing", { list: missing.join(", ") }) : "", voiceError]
      .filter(Boolean).join(" ") || "";

    const renderer = createRenderer(canvas);
    const timeline = recipe.timeline || {};
    const voiceStart = recipe.voice?.timelineStart ?? timeline.clipStart ?? 0;
    const voiceEnd = voice ? voiceStart + voice.buffer.duration : voiceStart + (recipe.voice?.lipSyncDuration || 3);
    const start = Math.min(timeline.clipStart ?? voiceStart, voiceStart);
    const end = Math.max(timeline.clipEnd ?? voiceEnd, voiceEnd);
    const slider = root.querySelector("input[data-control=time]");
    slider.min = String(start);
    slider.max = String(end);
    slider.value = String(start);
    const timeLabel = root.querySelector(".effect-puppet-time");
    const control = (name) => root.querySelector(`[data-control=${name}]`);

    const disturb = images[recipe.bodyMaterial?.disturbTexture] ? {
      img: images[recipe.bodyMaterial.disturbTexture],
      scale: recipe.bodyMaterial.disturbScale || [1, 1],
      speed: recipe.bodyMaterial.disturbSpeed || [0, 0],
      intensity: recipe.bodyMaterial.disturbIntensity || [0, 0],
    } : null;
    const mainOffset = recipe.bodyMaterial?.mainTexOffset || [0, 0];

    function mouthAt(time) {
      const choice = control("mouth").value;
      if (choice !== "auto") return choice;
      if (time < voiceStart || time >= voiceEnd) return "rest";
      if (!track) return ["rest", "round", "open", "round"][Math.floor((time - voiceStart) * 8) % 4];
      return track[Math.min(track.length - 1, Math.floor((time - voiceStart) * FPS))] || "rest";
    }

    function render(time, clock) {
      if (!renderer) return;
      renderer.clear();
      const W = size[0];
      const H = size[1];
      const crop = recipe.background?.cropPx;
      const paper = images[recipe.background?.texture];
      if (control("paper").checked && paper && crop) {
        const pw = paper.naturalWidth;
        const ph = paper.naturalHeight;
        // Fill the canvas with the scroll's blank paper panel.
        renderer.draw({
          img: paper,
          rect: [0, 0, W, H],
          canvasSize: size,
          mainST: [(crop[2] - crop[0]) / pw, (crop[3] - crop[1]) / ph, crop[0] / pw, crop[1] / ph],
        });
      }
      const frameKey = mouthAt(time);
      const frame = recipe.frames?.[frameKey] || recipe.frames?.rest;
      const body = images[frame?.texture];
      if (body) {
        renderer.draw({ img: body, rect: [0, 0, W, H], canvasSize: size, mainST: [1, 1, mainOffset[0], mainOffset[1]], disturb, time: clock });
      }
      const pupil = images[recipe.pupil?.texture];
      if (pupil && control("pupils").checked && !frame?.pupilsDrawn) {
        const s = recipe.pupil.sizePx || 40;
        for (const [node, eye] of Object.entries(recipe.pupil.eyes || {})) {
          const [cx, cy] = eye.centerPx;
          const [ox, oy] = eye.restOffsetPx || [0, 0];
          const angle = (eyeAngle(recipe, node, time) * Math.PI) / 180;
          renderer.draw({ img: pupil, rect: [cx + ox - s / 2, cy + oy - s / 2, s, s], canvasSize: size, angle, pivot: [cx, cy] });
        }
      }
      timeLabel.textContent = `${time.toFixed(2)} s · ${frame?.texture || ""}`;
    }

    let raf = 0;
    let source = null;
    let playStarted = 0;
    let playFrom = start;
    const playButton = root.querySelector("button[data-action=play]");
    playButton.textContent = text(locale, "play");

    function stopPlayback() {
      cancelAnimationFrame(raf);
      raf = 0;
      if (source) {
        try { source.stop(); } catch { /* already ended */ }
        source = null;
      }
      playButton.textContent = text(locale, "play");
    }

    function now() {
      return voice ? voice.context.currentTime : performance.now() / 1000;
    }

    function tick() {
      const time = playFrom + (now() - playStarted);
      if (time >= end) {
        if (control("loop").checked) {
          startPlayback(start);
          return;
        }
        stopPlayback();
        slider.value = String(end);
        render(end, now());
        return;
      }
      slider.value = String(time);
      render(time, time);
      raf = requestAnimationFrame(tick);
    }

    function startPlayback(from) {
      stopPlayback();
      playFrom = from;
      if (voice) {
        voice.context.resume();
        source = voice.context.createBufferSource();
        source.buffer = voice.buffer;
        source.connect(voice.context.destination);
        const offset = Math.max(0, from - voiceStart);
        const when = voice.context.currentTime + Math.max(0, voiceStart - from);
        if (offset < voice.buffer.duration) source.start(when, offset);
      }
      playStarted = now();
      playButton.textContent = text(locale, "stop");
      raf = requestAnimationFrame(tick);
    }

    playButton.addEventListener("click", () => {
      if (raf) stopPlayback();
      else startPlayback(Number(slider.value) >= end ? start : Number(slider.value));
    });
    slider.addEventListener("input", () => {
      stopPlayback();
      render(Number(slider.value), Number(slider.value));
    });
    root.querySelectorAll("[data-control=paper], [data-control=pupils], [data-control=mouth]").forEach((node) => {
      node.addEventListener("change", () => { if (!raf) render(Number(slider.value), Number(slider.value)); });
    });

    state.stop = () => {
      stopPlayback();
      voice?.context.close();
    };
    render(start, start);
  }

  window.WebUI = window.WebUI || {};
  window.WebUI.effectPuppet = { mount, unmount };
})();
