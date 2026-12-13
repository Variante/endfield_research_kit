// A local audition of chosen files on one skill clock. No live branch inference.
(() => {
  "use strict";
  window.WebUI.createSkillPreview = ({ tr, node, link, time, playableRecords, stopAll }) => {
    let current;
    function stop() {
      const s = current;
      if (!s) return;
      current = null;
      s.controller.abort();
      s.observer.disconnect();
      cancelAnimationFrame(s.raf);
      s.ctx.close().catch(() => {});
      s.reset();
    }

    // Match the battle simulator's example draw, independent of the voice
    // controls. Authoring evidence supplies the pool, never the live history.
    function standard(group) {
      return group.mode === "random" && group.randomMode === "standard" &&
        group.avoid === 1 && group.continuous === false && group.loops === 1 &&
        group.transition === 0 && group.flags === 18 && group.media.length > 1 &&
        group.weights?.length === group.media.length && group.weights[0] > 0 &&
        group.weights.every(w => w === group.weights[0]);
    }

    function drawPool(program, group, gates) {
      if (!standard(group)) return null;
      if (!gates.length) return { key: group.container, ids: group.media };
      if (gates.length !== 1) return null;
      const { branch } = gates[0];
      if (group.via.at(-1) !== branch.node || branch.values.length < 2 ||
          !branch.values.some(v => v.value === branch.default)) return null;
      // Direct switch children with one common pool may have different orders.
      const ids = [...group.media].sort((a, b) => a - b);
      for (const v of branch.values) {
        if (v.children.length !== 1) return null;
        const matches = program.groups.filter(g =>
          g.container === v.children[0] && g.via.at(-1) === branch.node);
        if (matches.length !== 1 || !standard(matches[0]) || matches[0].media.length !== ids.length ||
            ids.some(id => !matches[0].media.includes(id))) return null;
      }
      return { key: branch.node, ids };
    }

    function draw(history, { key, ids }) {
      const prior = history.get(key);
      let state = prior?.state ?? (key || 1);
      state ^= state << 13;
      state ^= state >>> 17;
      state ^= state << 5;
      const choices = ids.filter(id => id !== prior?.id);
      const id = choices[(state >>> 0) % choices.length];
      history.set(key, { state, id });
      return id;
    }

    function render(rows, sounds, programs, voices, rate) {
      if (!rate || !programs || !sounds.length) return;
      const tracks = [], excluded = [];
      const switches = new Map();
      let included = 0;
      for (const sound of sounds) {
        const program = programs[sound.event];
        if (!sound.enabled || !sound.timeline || !program?.groups?.length) continue;
        if (!Array.isArray(program.switches) || program.groups.some(g => !Array.isArray(g.via))) continue;
        const branches = new Map();
        for (const branch of program.switches) {
          const key = branch.kind + " " + branch.group;
          const pools = branch.values.map(v => v.children.flatMap(id => program.groups.filter(g => {
            const i = g.via.indexOf(branch.node);
            return i >= 0 && id === (g.via[i + 1] ?? g.container ?? g.children[0]);
          }).flatMap(g => g.media)));
          const same = arrays => new Set(arrays.map(pool => pool.join(","))).size === 1;
          const comparison = same(pools) ? tr("Same media order", "各取值媒体顺序相同") :
            same(pools.map(pool => [...pool].sort((a, b) => a - b))) ?
              tr("Same files, different order", "各取值文件相同，顺序不同") :
              tr("Different media by value", "各取值媒体不同");
          branches.set(branch.node, { key, comparison, branch });
        }
        const byId = new Map(program.files.map(f => [f.mediaId, f]));
        const groups = program.groups.map(group => {
          const files = group.media.map(id => byId.get(id));
          if (files.some(f => !f)) return null;
          const options = playableRecords({ media: files }, "events");
          if (options.length !== files.length) return null;
          const gates = [];
          const route = [group.actionId, ...group.via, group.container ?? group.children[0]];
          for (const [i, id] of group.via.entries()) {
            if (!branches.has(id)) continue;
            const state = branches.get(id);
            const values = state.branch.values.filter(v => v.children.includes(route[i + 2])).map(v => v.value);
            if (!values.length) return null;
            gates.push({ ...state, values });
          }
          const policy = [group.mode, group.randomMode, "Play " + route.join(" → "),
            group.avoid && tr("Avoid ", "避免重复 ") + group.avoid,
            group.loops > 1 && tr("Loops ", "循环 ") + group.loops].filter(Boolean).join(" · ");
          const speaker = files.every(f => ["sfx", "ui"].includes(f.output));
          return { speaker, files, frame: sound.start, at: sound.start / rate, options, policy,
            end: sound.end / rate, fade: sound.fadeMs, weights: group.weights,
            gates, pool: files.every(f => f.output === "sfx") ? drawPool(program, group, gates) : null,
            title: link("events", sound.event, sound.event + " →") };
        });
        if (groups.some(g => !g)) continue;
        if (groups.some(g => g.speaker)) included++;
        for (const group of groups) {
          if (!group.speaker) {
            excluded.push(group);
            continue;
          }
          for (const { key, branch } of group.gates) {
            if (!switches.has(key)) switches.set(key, new Map());
            for (const value of branch.values) switches.get(key).set(value.value, value.hashMatch);
          }
          tracks.push(group);
        }
      }
      if (!tracks.length && !excluded.length) return;
      for (const [action, response] of voices) {
        if (!response || !action.enabled || action.scope !== "timeline" || action.guard !== false ||
            action.mainCharacter !== false || action.seekMs !== 0 || action.startFrame < 0) continue;
        const delay = response.policy?.delay;
        if (!Number.isFinite(delay) || delay < 0) continue;
        const clips = [];
        for (const line of response.responses) {
          if (line.variants) continue;
          for (const file of [...(line.direct || []), ...(line.candidates || [])]) {
            const player = playableRecords({ media: [file] }, "voices")[0];
            if (player) clips.push({ ...player, id: line.voiceId + " · " + player.id });
          }
        }
        if (clips.length) tracks.push({ voice: true, frame: action.startFrame,
          at: action.startFrame / rate + delay, options: clips,
          title: link("voices", response.id, response.speaker + " · " + action.trigger + " →"),
          policy: tr("Voice candidate", "候选语音") + (delay ? " · +" + time(delay) : "") });
      }
      tracks.sort((a, b) => a.at - b.at);
      const panel = node("section", "audio-skill-mix");
      const bar = node("div", "audio-sequence-head");
      const label = tr("Play selection", "播放所选");
      const play = node("button", "audio-voice-preview", label);
      play.type = "button";
      const status = node("span", "audio-voice-position");
      const next = node("button", "audio-voice-link", tr("Next variants", "切换候选"));
      next.type = "button";
      bar.append(play, status);
      if (tracks.some(t => t.options.length > 1)) bar.append(next);
      panel.append(node("strong", "", tr("Skill preview", "技能试听") + " · " + included + " / " + sounds.length +
        tr(" sound actions", " 个声音动作")), bar,
        node("p", "audio-detail-note", tr(
          "Choose one file per row. Rows can overlap. This preview assumes each selected request passes, uses one play per clip and leaves out unresolved branches. Voice delay is included. Live choices and levels are unknown.",
          "每行选一个文件，可同时播放。试听假设所选请求均通过，每段播放一次，略过未解析分支。已计入语音延迟。实际选择与音量未知。")));
      if (excluded.length) {
        const details = node("details", "audio-skill-excluded");
        details.append(node("summary", "", tr("Excluded from speaker mix", "扬声器试听已排除") + " · " + excluded.length));
        for (const t of excluded) {
          const motion = t.files.every(f => f.output === "control");
          const info = [motion ? tr("Controller motion", "手柄振动") : tr("Unresolved output", "输出未解析"),
            "F" + t.frame, t.policy,
            ...t.gates.map(g => g.key + " → " + g.values.join(" / ")),
            ...t.files.map(f => f.mediaId + " → " + tr("Bus ", "总线 ") + (f.outputBuses?.join(" / ") || "?"))];
          details.append(t.title, node("small", "audio-voice-path", info.join(" · ")));
        }
        panel.append(details);
      }
      const drawButton = node("button", "audio-voice-link", tr("Draw effects", "抽取音效"));
      const reset = node("button", "audio-voice-link", tr("Reset draws", "重置抽取"));
      drawButton.type = reset.type = "button";
      const history = new Map();
      const counter = node("span", "audio-voice-position");
      counter.setAttribute("aria-live", "polite");
      let draws = 0;
      if (tracks.some(t => t.pool)) {
        const controls = node("div", "audio-sequence-head audio-skill-draw");
        controls.append(drawButton, counter, reset);
        panel.append(controls, node("p", "audio-detail-note", tr(
          "Each draw steps through enabled equal-weight effects in frame order, skipping the last clip in each pool. This uses the battle simulator’s repeatable example with a fresh history for this skill. Voices and manual choices do not advance it.",
          "每次按帧顺序抽取已启用的等权音效，同一组避开上一条。使用战斗模拟器的可复现示例，从本技能的空历史开始。语音和手动选择不影响抽取记录。")));
      }
      const controls = new Map();
      if (switches.size) {
        panel.append(node("p", "audio-detail-note", tr(
          "Switches start unset. Choose values across the skill. A row needs every switch on its path. Local and remote are hash matches. The stored default does not establish the live value.",
          "开关初始未设置。所选取值须满足行内全部开关条件才能试听。local 和 remote 为哈希匹配，存储的默认值不能证明实时取值。")));
        for (const [key, values] of switches) {
          const label = node("label", "audio-check-input", key);
          const select = node("select", "audio-skill-switch");
          select.add(new Option(tr("Unset · skip", "未设置 · 略过"), ""));
          for (const [value, name] of values) select.add(new Option((name ? name + " · " : "") + value, value));
          controls.set(key, select);
          label.append(select);
          panel.append(label);
        }
      }
      const satisfied = gate => gate.values.some(v => String(v) === controls.get(gate.key).value);
      const eligible = t => !t.gates || t.gates.every(satisfied);
      const enabled = t => eligible(t) && t.toggle.checked;
      const choice = t => t.options[Number(t.select.value)];
      const length = t => Math.max(0, Math.min(Number(choice(t)?.raw.duration) || 0,
        t.fade == null ? Infinity : t.end - t.at + t.fade / 1000));
      function refresh() {
        const duration = Math.max(.001, ...tracks.map(t => t.at + length(t)));
        for (const t of tracks) {
          t.strip.style.marginLeft = (100 * t.at / duration) + "%";
          t.strip.style.width = (100 * length(t) / duration) + "%";
          for (const gate of t.gates || []) gate.note.classList.toggle("is-active", satisfied(gate));
          t.toggle.disabled = t.select.disabled = !eligible(t);
          t.row.classList.toggle("is-muted", !enabled(t));
        }
        drawButton.disabled = !tracks.some(t => t.pool && enabled(t));
        reset.disabled = !draws;
        counter.textContent = tr("Draws ", "抽取次数 ") + draws;
        play.disabled = !tracks.some(enabled);
        status.textContent = tracks.filter(enabled).length + " / " + tracks.length + " · " +
          time(Math.max(0, ...tracks.filter(enabled).map(t => t.at + length(t))));
      }
      for (const t of tracks) {
        t.row = node("div", "audio-skill-track" + (t.voice ? " is-voice" : ""));
        const start = node("label", "audio-voice-position");
        t.toggle = node("input");
        t.toggle.type = "checkbox";
        t.toggle.checked = true;
        t.toggle.setAttribute("aria-label", t.title.textContent);
        start.append(t.toggle, " F" + t.frame, node("small", "audio-voice-path", time(t.at)));
        const optionsBox = node("div", "audio-skill-options");
        t.select = node("select");
        t.select.setAttribute("aria-label", t.title.textContent);
        t.options.forEach((file, i) => t.select.add(new Option(file.id + " · " + time(file.raw.duration) +
          (t.weights ? " · " + tr("weight ", "权重 ") + t.weights[i] : ""), i)));
        const info = t.policy + (t.pool ? tr(" · Draw pool ", " · 抽取组 ") + t.pool.key : "") +
          (t.fade == null ? "" : tr(" · Stop ", " · 停止 ") + time(t.end) +
          tr(" · Fade ", " · 淡出 ") + t.fade + " ms");
        for (const gate of t.gates || []) {
          gate.note = node("small", "audio-voice-path audio-skill-gate", gate.key + " → " + gate.values.join(" / ") +
            tr(" · Stored default ", " · 存储默认值 ") + gate.branch.default + " · " + gate.comparison);
        }
        const rail = node("div", "audio-skill-rail");
        t.strip = node("div");
        rail.append(t.strip);
        optionsBox.append(t.title, node("small", "audio-voice-path", info),
          ...(t.gates || []).map(gate => gate.note), t.select, rail);
        t.row.append(start, optionsBox);
        panel.append(t.row);
      }
      panel.onchange = () => { stop(); refresh(); };
      drawButton.onclick = () => {
        stop();
        for (const t of tracks) if (t.pool && enabled(t)) {
          const id = draw(history, t.pool);
          t.select.selectedIndex = t.files.findIndex(file => file.mediaId === id);
        }
        draws++;
        refresh();
      };
      reset.onclick = () => {
        stop();
        history.clear();
        draws = 0;
        refresh();
      };
      next.onclick = () => {
        stop();
        for (const t of tracks) if (enabled(t)) t.select.selectedIndex = (t.select.selectedIndex + 1) % t.options.length;
        refresh();
      };
      play.onclick = async () => {
        const cancel = current?.play === play;
        stopAll();
        if (cancel) return;
        const active = tracks.filter(enabled);
        const controller = new AbortController();
        const { signal } = controller;
        const observer = new MutationObserver(() => {
          if (!panel.isConnected || document.body.dataset.activeView !== "audio") stop();
        });
        const reset = () => {
          play.textContent = label;
          for (const t of tracks) t.row.classList.remove("is-playing");
          refresh();
        };
        try {
          const ctx = new AudioContext();
          const session = current = { ctx, controller, observer, reset, play };
          observer.observe(document.body, { attributes: true, attributeFilter: ["data-active-view"] });
          document.addEventListener("play", stop, { capture: true, signal });
          window.addEventListener("pagehide", stop, { signal });
          for (const player of document.querySelectorAll("#audio audio, [data-view=audio] audio")) if (!player.paused) player.pause();
          play.textContent = tr("Stop", "停止");
          status.textContent = tr("Loading…", "加载中…");
          await ctx.resume();
          const buffers = new Map();
          for (const t of active) {
            const src = choice(t).src;
            if (!buffers.has(src)) buffers.set(src, fetch(src, { signal }).then(res => {
              if (!res.ok) throw Error(String(res.status));
              return res.arrayBuffer();
            }).then(data => ctx.decodeAudioData(data)));
          }
          await Promise.all(buffers.values());
          if (signal.aborted) return;
          const start = ctx.currentTime + .08;
          let left = active.length;
          for (const t of active) {
            const source = ctx.createBufferSource();
            source.buffer = await buffers.get(choice(t).src);
            if (signal.aborted) return;
            const gain = ctx.createGain();
            const level = .7 / Math.sqrt(active.length);
            gain.gain.setValueAtTime(level, start + t.at);
            source.connect(gain).connect(ctx.destination);
            t.until = t.at + source.buffer.duration;
            if (t.fade != null && t.end < t.until) {
              gain.gain.setValueAtTime(level, start + t.end);
              gain.gain.linearRampToValueAtTime(0, start + t.end + t.fade / 1000);
              t.until = Math.min(t.until, t.end + t.fade / 1000);
            }
            source.onended = () => { if (!signal.aborted && !--left) stop(); };
            source.start(start + t.at, 0, Math.max(0, t.until - t.at));
          }
          const tick = () => {
            if (signal.aborted) return;
            if (!panel.isConnected) return stop();
            const elapsed = Math.max(0, ctx.currentTime - start);
            status.textContent = "F" + Math.floor(elapsed * rate) + " · " + time(elapsed);
            for (const t of active) t.row.classList.toggle("is-playing", elapsed >= t.at && elapsed < t.until);
            session.raf = requestAnimationFrame(tick);
          };
          tick();
        } catch {
          if (signal.aborted) return;
          stop();
          status.textContent = tr("Could not load this selection", "无法加载所选音频");
        }
      };
      refresh();
      rows.append(panel);
    }
    return { render, stop };
  };
})();
