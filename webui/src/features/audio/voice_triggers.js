// ResponsiveDialog slots are ordered. A repeated ID can carry its own weight.
// Values come from the authored tables. Native labels describe stored fields,
// never live arbitration, cooldown expiry, state or a chosen tone or clip.
(() => {
  "use strict";

  window.WebUI.createVoiceTriggers = ({ locale, factNode, playableRecords, renderPlayers, openRecord }) => {
    const tr = (en, zh) => locale() === "zh" ? zh : en;
    const dash = "—";
    let fields = {};
    let pinned = null;
    let threshold;
    let nativeStatus;
    const format = value => Number.isFinite(value) ? String(Number(value.toFixed(4))) : dash;
    const time = value => Number.isFinite(value) ? format(value) + " s" : dash;
    const percent = value => Number.isFinite(value) ? format(value * 100) + "%" : dash;
    const boolean = value => value === true ? tr("Yes", "是") : value === false ? tr("No", "否") : dash;

    function read(payload, language) {
      if (payload?.schema !== "endfield.audio-voice-triggers.v1" || payload.language !== language || !Array.isArray(payload.voices)) {
        throw new Error(tr("Invalid voice trigger data", "语音触发数据无效"));
      }
      pinned = null;
      nativeStatus = payload.labels?.status;
      fields = nativeStatus === "validated" ? payload.labels.fields || {} : {};
      threshold = payload.noisyThreshold;
      return payload.voices;
    }

    function field(key, value) {
      if (!Number.isInteger(value)) return dash;
      const values = fields[key]?.values || {};
      if (values[value]) return values[value] + " (" + value + ")";
      if (key === "invalidStates" && value > 0) {
        const bits = Object.keys(values).map(Number).filter(bit => bit > 0 && !(bit & (bit - 1)) && (value & bit));
        if (bits.reduce((mask, bit) => mask | bit, 0) === value) {
          return bits.map(bit => values[bit]).join(" + ") + " (" + value + ")";
        }
      }
      return String(value);
    }

    function labels() {
      return {
        "audio-category-label": tr("Speaker type", "说话人类型"),
        "audio-context-label": tr("Cooldown scope", "冷却范围"),
        "audio-relation-label": tr("Interruption", "打断类型"),
        "audio-recovery-label": tr("Response links", "响应关联"),
        "audio-scope-label": tr("Voice limit", "语音限制"),
        "audio-source-label": tr("Speaker", "说话人"),
        "audio-sort-purpose-priority": tr("Highest priority first", "高优先级在前"),
      };
    }

    function normalize(raw) {
      const policy = raw.policy;
      const speaker = raw.speakerName || raw.engName || raw.speaker;
      const lines = [...raw.responses, ...Object.values(raw.tones).flat()];
      const category = field("speakerType", raw.speakerType);
      const contextTags = [field("cdType", policy.cdType)];
      const relationTags = [field("interruptType", policy.interruptType)];
      const scope = field("voLimitType", policy.voLimitType);
      const recoveryTags = new Set();
      for (const line of lines) {
        if (line.direct?.length) recoveryTags.add("voiceDirect");
        if (line.eventId) recoveryTags.add("voiceEvent");
        if (!line.direct?.length && !line.candidates?.length) recoveryTags.add("voiceMissing");
      }
      if (Object.keys(raw.tones).length) recoveryTags.add("voiceTones");
      if (raw.weights.length) recoveryTags.add("voiceWeighted");
      if (raw.rules?.length) recoveryTags.add("voiceRules");
      const summary = [speaker, "#" + raw.triggerTypeId, percent(policy.probability), time(policy.cdTime), "P" + (policy.priority ?? dash)];
      const title = raw.trigger;
      const search = [raw.id, raw.engName, speaker, category, scope, ...contextTags, ...relationTags,
        policy.eventTemplate, field("invalidStates", policy.invalidStates), ...summary,
        ...lines.flatMap(line => [line.voiceId, line.voiceId >>> 0, line.path, line.text, line.eventId,
          ...[...(line.direct || []), ...(line.candidates || [])].map(m => m.src)]),
        ...(raw.rules || []).flatMap(rule => [rule.id, rule.targetTriggerKey, field("operation", rule.operation)]),
      ].join("\n").toLowerCase();
      return { raw, kind: "voices", key: raw.id, title, category, scope, source: speaker,
        contextTags, relationTags, recoveryTags: [...recoveryTags], search,
        listMeta: summary.join(" · "), meta: [...new Set([speaker, raw.engName, raw.speaker, category].filter(Boolean))].join(" · ") };
    }

    function node(tag, className, text) {
      const el = document.createElement(tag);
      if (className) el.className = className;
      if (text !== undefined) el.textContent = text;
      return el;
    }

    function link(kind, key, text) {
      const button = node("button", "audio-voice-link", text);
      button.type = "button";
      button.addEventListener("click", () => openRecord(kind, key));
      return button;
    }

    function facts(rows) {
      const grid = node("div", "audio-facts");
      for (const [label, value] of rows) grid.append(factNode(label, value ?? dash));
      return grid;
    }

    function linePanel(line, title) {
      const panel = node("section", "audio-panel audio-voice-line");
      panel.append(node("h3", "", title + "  ·  " + line.voiceId));
      if (line.text) panel.append(node("p", "audio-voice-text", line.text));
      if (line.path) panel.append(node("div", "audio-voice-path", line.path));
      if (line.eventId) panel.append(link("events", line.eventId, tr("Open Wwise Event", "查看 Wwise 事件") + " →"));
      for (const clip of line.direct || []) {
        panel.append(link("media", clip.id, tr("Open media", "查看媒体") + " → " + clip.id));
      }
      for (const [media, routeLabel] of [
        [line.direct, tr("Direct dialog", "直接对话媒体")],
        [line.candidates, tr("Wwise alternatives", "Wwise 候选媒体")],
      ]) {
        if (media?.length) renderPlayers(panel, playableRecords({ media }, "voices"), { routeLabel });
      }
      if (!line.direct?.length && !line.candidates?.length) {
        panel.append(node("p", "audio-detail-note", tr("No decoded clip linked", "没有关联的已解码音频")));
      }
      return panel;
    }

    function policyRows(raw) {
      const p = raw.policy;
      return [
        [tr("Probability", "触发概率"), percent(p.probability), p.probability],
        [tr("Cooldown", "冷却时间"), time(p.cdTime), p.cdTime],
        [tr("Priority", "优先级"), p.priority],
        [tr("Delay", "延迟"), time(p.delay), p.delay],
        [tr("Cooldown scope", "冷却范围"), field("cdType", p.cdType)],
        [tr("Interruption", "打断类型"), field("interruptType", p.interruptType)],
        [tr("Equal priority interrupt", "同优先级打断"), boolean(p.samePriorityInterrupt)],
        [tr("Invalid states", "无效状态"), field("invalidStates", p.invalidStates)],
        [tr("Voice limit", "语音限制"), field("voLimitType", p.voLimitType)],
        ["bandLimitCount", p.bandLimitCount], ["chatCd", time(p.chatCd), p.chatCd],
        ["noisyThreshold", threshold], ["AudioDialogChannel.cdTime", time(raw.channelCd), raw.channelCd],
        ["baseTriggerType", p.baseTriggerType], ["eventTemplate", p.eventTemplate],
      ];
    }

    function comparison(raw, rows) {
      const box = node("div", "audio-voice-comparison");
      const action = node("button", "audio-voice-link");
      action.type = "button";
      function update() {
        action.textContent = pinned ? tr("Clear comparison", "取消对比") : tr("Pin to compare", "固定以对比");
        box.replaceChildren(action);
        if (!pinned) return;
        if (pinned === raw) {
          box.append(node("p", "audio-detail-note", tr("Select another trigger to compare settings.", "选择另一条语音触发记录以对比设置。")));
          return;
        }
        const baseline = policyRows(pinned);
        const table = node("table", "audio-voice-diff");
        const header = table.createTHead().insertRow();
        header.append(node("th", "", tr("Changed settings", "差异项")));
        for (const item of [pinned, raw]) {
          const label = (item.speakerName || item.speaker) + " · #" + item.triggerTypeId;
          const cell = node("th", "", label);
          cell.append(node("div", "audio-voice-path", item.trigger));
          header.append(cell);
        }
        const body = table.createTBody();
        rows.forEach(([name, value, exact = value], i) => {
          const [, other, previous = other] = baseline[i];
          if (exact === previous) return;
          const row = body.insertRow();
          const rounded = value === other;
          row.append(node("th", "", name), node("td", "", (rounded ? previous : other) ?? dash),
            node("td", "", (rounded ? exact : value) ?? dash));
        });
        box.append(table);
        if (!body.rows.length) box.append(node("p", "audio-detail-note", tr("All displayed settings match.", "所列设置均相同。")));
      }
      action.addEventListener("click", () => {
        pinned = pinned ? null : raw;
        update();
      });
      update();
      return box;
    }

    function panel(record) {
      const raw = record.raw;
      const p = raw.policy;
      const root = node("div", "audio-voice-detail");
      const settings = node("section", "audio-panel audio-voice-policy");
      settings.append(node("h3", "", tr("Trigger settings", "触发设置") + "  ·  #" + raw.triggerTypeId));
      if (Object.keys(p).length) {
        const rows = policyRows(raw);
        settings.append(comparison(raw, rows), facts(rows.slice(0, 8)));
        const extra = node("details", "audio-voice-extra");
        extra.append(node("summary", "", tr("Limits, channel and base trigger", "限制、频道与基础触发类型")));
        extra.append(facts(rows.slice(8)));
        if (raw.basePolicy) {
          extra.append(node("p", "audio-detail-note", tr("Base row, shown separately", "基础行单独展示") + " #" + p.baseTriggerType));
          extra.append(facts([["cdTime", time(raw.basePolicy.cdTime)], ["priority", raw.basePolicy.priority],
            ["eventTemplate", raw.basePolicy.eventTemplate]]));
        }
        settings.append(extra);
      } else {
        settings.append(node("p", "audio-detail-note", tr("No matching speaker channel and trigger policy.", "未匹配到说话人频道和触发设置。")));
      }
      for (const rule of raw.rules || []) {
        settings.append(node("p", "audio-voice-path", ["VoiceTriggerRuntimeRule", rule.id, field("operation", rule.operation),
          rule.sourceSpeaker.length ? rule.sourceSpeaker.join(", ") : "sourceSpeaker = []", rule.targetTriggerKey].filter(Boolean).join(" · ")));
      }
      if (nativeStatus !== "validated") settings.append(node("p", "audio-detail-note",
        tr("Native enum labels unavailable", "原生枚举标签不可用") + " · " + (nativeStatus || dash)));
      settings.append(node("p", "audio-detail-note", tr(
        "ResponsiveDialog → AudioDialogChannel → ResponsiveTriggers. Authored values only. Live checks, rule activation and playback are unobserved.",
        "ResponsiveDialog → AudioDialogChannel → ResponsiveTriggers。这里展示配置值，尚未观测运行时判定、规则生效或实际播放。")));
      root.append(settings);
      root.append(node("h3", "audio-voice-heading", tr("Response slots", "响应槽位") + " · " + raw.responses.length
        + "   /   " + tr("Sentence types", "语句类型") + " " + raw.sentenceTypes.join(", ")));
      const aligned = raw.weights.length === raw.responses.length;
      if (raw.weights.length && !aligned) root.append(node("p", "audio-detail-note",
        tr("Unpaired weights", "权重数量不匹配") + " · " + raw.weights.join(", ")));
      const seen = new Map();
      raw.responses.forEach((line, i) => {
        const title = "#" + (i + 1) + (aligned ? "  ·  " + tr("Weight ", "权重 ") + raw.weights[i] : "");
        if (seen.has(line.voiceId)) {
          root.append(node("div", "audio-panel audio-voice-path", title + "  ·  " + line.voiceId + "  ·  "
            + tr("Same voice as slot ", "与槽位相同 ") + "#" + seen.get(line.voiceId)));
          return;
        }
        seen.set(line.voiceId, i + 1);
        root.append(linePanel(line, title));
        const tones = raw.tones[line.voiceId];
        if (tones?.length) {
          const variants = node("details", "audio-voice-extra");
          variants.append(node("summary", "", tr("Tone options", "语气选项") + " · " + tones.length));
          variants.addEventListener("toggle", () => {
            if (!variants.open || variants.childElementCount > 1) return;
            tones.forEach((tone, index) => variants.append(linePanel(tone, "AudioVoTone #" + (index + 1))));
          });
          root.append(variants);
        }
      });
      return root;
    }
    return { read, labels, normalize, panel };
  };
})();
