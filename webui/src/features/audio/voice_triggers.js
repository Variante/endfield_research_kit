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
    let catalog = {};
    let duplicateNames = new Set();
    let preview = null;
    const skillIndex = new Map();
    const channelMatches = new Map();
    const templateLinks = new Map();
    const delayed = new Map();
    const typeConflicts = new Map();
    const oneShots = new Map();
    const oneShotKeys = new Set();
    const stemMatches = new Map();
    const soundEvents = new Set();
    const mappedOwners = new Map();
    const prefixOf = a => a.candidate || channelMatches.get(a)?.id;
    const linksFor = a => [...new Set([prefixOf(a), ...(templateLinks.get(a) || []).map(r => r.id)].filter(Boolean))];
    const candidateOf = a => {
      const ids = linksFor(a);
      return ids.length === 1 ? ids[0] : undefined;
    };
    const bundlesFor = name => {
      const evidence = catalog.skillActions?.templates;
      return evidence?.status === "checked" ? evidence.bySkill?.[name] || [] : [];
    };
    let selectedSkill = "";
    const format = value => Number.isFinite(value) ? String(Number(value.toFixed(4))) : dash;
    const time = value => Number.isFinite(value) ? format(value) + " s" : dash;
    const percent = value => Number.isFinite(value) ? format(value * 100) + "%" : dash;
    const boolean = value => value === true ? tr("Yes", "是") : value === false ? tr("No", "否") : dash;

    const mixer = window.WebUI.createSkillPreview({ tr, node, link, time, playableRecords, stopAll: stop });
    const checks = window.WebUI.createVoiceChecks({ tr, node, field, time, percent });

    function read(payload, language) {
      if (!/^endfield\.audio-voice-triggers\.v[12]$/.test(payload?.schema) || payload.language !== language || !Array.isArray(payload.voices)) {
        throw new Error(tr("Invalid voice trigger data", "语音触发数据无效"));
      }
      stop();
      pinned = null;
      catalog = payload;
      skillIndex.clear();
      selectedSkill = "";
      // Keep channel aliases separate from a direct skill namespace match.
      // A shared trigger key alone cannot select a speaker or gameplay owner.
      channelMatches.clear();
      oneShots.clear();
      oneShotKeys.clear();
      stemMatches.clear();
      soundEvents.clear();
      const templates = payload.skillActions?.templates;
      if (templates?.status === "checked") {
        for (const list of Object.values(templates.sounds || {})) {
          for (const sound of list) soundEvents.add(sound.event);
        }
      }
      mappedOwners.clear();
      const stems = new Map();
      for (const [speaker, aliases] of Object.entries(payload.channelMappings || {})) {
        for (const alias of aliases) mappedOwners.set(alias, mappedOwners.has(alias) ? null : speaker);
      }
      templateLinks.clear();
      delayed.clear();
      typeConflicts.clear();
      const byTrigger = new Map();
      const mapped = new Map();
      for (const row of payload.voices) {
        if (!row.sentenceTypes.includes("1")) continue;
        oneShotKeys.add(row.trigger);
        for (const line of row.responses) {
          const stem = line.path?.split(/[\\/]/).pop().replace(/\.wem$/i, "");
          if (!stem?.startsWith(row.speaker + "_")) continue;
          const suffix = stem.slice(row.speaker.length + 1);
          if (suffix === row.trigger) continue;
          if (!stems.has(suffix)) stems.set(suffix, new Map());
          stems.get(suffix).set(row.id + "/" + line.voiceId, { row, line });
        }
        const key = row.speakerType + "/" + row.trigger;
        if (!oneShots.has(key)) oneShots.set(key, []);
        oneShots.get(key).push(row);
        if (!byTrigger.has(row.trigger)) byTrigger.set(row.trigger, []);
        byTrigger.get(row.trigger).push(row);
        for (const alias of payload.channelMappings?.[row.speaker] || []) {
          if (!alias) continue;
          if (!mapped.has(key)) mapped.set(key, []);
          mapped.get(key).push({ alias, id: row.id, speaker: row.speaker });
        }
      }
      for (const [name, actions] of Object.entries(payload.skillActions?.skills || {})) {
        const owners = new Set(bundlesFor(name).map(b =>
          mappedOwners.has(b.speaker) ? mappedOwners.get(b.speaker) : b.speaker));
        for (const a of actions) {
          const key = a.speakerType + "/" + a.trigger;
          const matches = (mapped.get(key) || []).filter(row => name.startsWith(row.alias + "_"));
          if (!a.candidate && matches.length === 1) channelMatches.set(a, matches[0]);
          const templates = (oneShots.get(key) || []).filter(row => owners.has(row.speaker));
          if (templates.length) templateLinks.set(a, templates);
          const links = new Set(linksFor(a));
          if (!links.size && stems.has(a.trigger)) {
            const lines = [...stems.get(a.trigger).values()].filter(({ row }) =>
              owners.has(row.speaker) || name.startsWith(row.speaker + "_"));
            if (lines.length) stemMatches.set(a, lines);
          }
          const policies = (oneShots.get(key) || []).filter(r => links.has(r.id)).map(r => r.policy?.delay);
          if (policies.length === links.size && Number.isFinite(policies[0]) && policies[0] > 0 &&
              policies.every(value => value === policies[0])) delayed.set(a, policies[0]);
          const conflicts = (byTrigger.get(a.trigger) || []).filter(row =>
            row.speakerType !== a.speakerType && (owners.has(row.speaker) || name.startsWith(row.speaker + "_")));
          if (conflicts.length) typeConflicts.set(a, conflicts);
        }
        for (const id of new Set(actions.flatMap(linksFor))) {
          if (!skillIndex.has(id)) skillIndex.set(id, []);
          skillIndex.get(id).push(name);
        }
      }
      duplicateNames = new Set();
      const speakers = new Map();
      for (const row of payload.voices) {
        const name = row.speakerName || row.engName;
        if (speakers.has(name) && speakers.get(name) !== row.speaker) duplicateNames.add(name);
        speakers.set(name, row.speaker);
      }
      nativeStatus = payload.labels?.status;
      fields = { ...(nativeStatus === "validated" ? payload.labels.fields : {}),
        sentence: payload.routes?.sentence, voType: payload.routes?.voType,
        devStage: payload.routes?.devStage, ...payload.routes?.bark };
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
        "audio-sort-title": tr("Trigger name", "触发键"),
        "audio-sort-purpose-priority": tr("Highest priority first", "高优先级在前"),
      };
    }

    function allLines(raw) {
      return [...raw.responses.flatMap(slot => slot.variants ? slot.variants.flatMap(v => v.lines) : [slot]),
        ...Object.values(raw.tones).flat()];
    }

    function speakerLabel(row) {
      const name = row.speakerName || row.engName;
      return name && duplicateNames.has(name) ? name + " · " + row.speaker : name || row.speaker || dash;
    }

    function sentences(raw) {
      return raw.sentenceTypes.map(id => field("sentence", Number(id))).join(", ");
    }

    function listsSequence(row) {
      const values = fields.barkVoType?.values;
      if (!values || !Object.values(values).includes("Sequence") || !Array.isArray(row.barkVoTypes)) return null;
      return row.barkVoTypes.some(id => values[id] === "Sequence");
    }

    function normalize(raw) {
      const policy = raw.policy;
      const speaker = speakerLabel(raw);
      const lines = allLines(raw);
      const requests = catalog.requests?.[raw.trigger] || [];
      const caller = catalog.callers?.[raw.trigger];
      const sequences = raw.responses.filter(slot => slot.variants);
      const category = field("speakerType", raw.speakerType);
      const contextTags = [field("cdType", policy.cdType)];
      const relationTags = [field("interruptType", policy.interruptType)];
      const scope = field("voLimitType", policy.voLimitType);
      const recoveryTags = new Set();
      const skills = skillIndex.get(raw.id) || [];
      if (skills.length) recoveryTags.add("voiceSkill");
      for (const name of skills) {
        for (const a of catalog.skillActions.skills[name]) {
          if (delayed.has(a) && linksFor(a).includes(raw.id)) recoveryTags.add("voiceDelayedSkill");
          if (!templateLinks.get(a)?.some(group => group.id === raw.id)) continue;
          recoveryTags.add("voiceTemplateSkill");
          if (!prefixOf(a)) recoveryTags.add("voiceTemplateOnly");
          if (linksFor(a).length > 1) recoveryTags.add("voiceSharedSkill");
        }
      }
      if (skills.some(name => catalog.skillActions.skills[name].some(a => channelMatches.get(a)?.id === raw.id))) {
        recoveryTags.add("voiceMappedSkill");
      }
      if (skills.some(name => catalog.skillActions.skills[name].length > 1)) recoveryTags.add("voiceMultiSkill");
      for (const line of lines) {
        if (sameIdFiles(line)) recoveryTags.add("voiceSharedId");
        const playlist = playlistFor(line);
        if (playlist) {
          recoveryTags.add("voicePlaylist");
          if (playlist.randomMode === "shuffle") recoveryTags.add("voiceShuffle");
        }
        if (line.direct?.length) recoveryTags.add("voiceDirect");
        if (line.eventId) recoveryTags.add("voiceEvent");
        if (!line.direct?.length && !line.candidates?.length) recoveryTags.add("voiceMissing");
        if (line.gap) recoveryTags.add(line.gap);
        const gap = gapFor(line);
        if (gap) recoveryTags.add(gap.reason);
      }
      if (lines.length && lines.every(line => !line.direct?.length && !line.candidates?.length)) recoveryTags.add("voiceEmpty");
      if (sequences.length) recoveryTags.add("voiceSequence");
      if (requests.some(r => r.barkId)) recoveryTags.add("voiceBark");
      if (sequences.length && requests.some(listsSequence)) recoveryTags.add("voiceSequenceBark");
      if (caller) recoveryTags.add("voiceCaller");
      if (Object.keys(raw.tones).length) recoveryTags.add("voiceTones");
      if (raw.weights.length) recoveryTags.add("voiceWeighted");
      if (raw.rules?.length) recoveryTags.add("voiceRules");
      const summary = [speaker, "#" + raw.triggerTypeId, percent(policy.probability), time(policy.cdTime), "P" + (policy.priority ?? dash)];
      if (sequences.length) summary[0] = [...new Set(lines.map(l => l.speakerName || l.speaker).filter(Boolean))].join(" / ") || speaker;
      const title = raw.trigger;
      const containers = lines.map(playlistFor).filter(Boolean);
      const search = [raw.id, ...skills, ...containers.flatMap(p => [p.container, p.actionId, ...p.children]), raw.engName, speaker, category, scope, ...contextTags, ...relationTags,
        policy.eventTemplate, field("invalidStates", policy.invalidStates), ...summary,
        sentences(raw), ...(catalog.channelMappings?.[raw.speaker] || []), ...Object.values(caller || {}),
        ...requests.flatMap(row => [row.category, row.field, row.barkId, field("barkType", row.barkType),
          field("barkSpeakerType", row.speakerType), ...(row.barkVoTypes || []).map(v => field("barkVoType", v))]),
        ...sequences.flatMap(slot => [slot.sequenceId, slot.sequenceId >>> 0]),
        ...lines.flatMap(line => [line.voiceId, line.voiceId >>> 0, line.path, line.text, line.eventId,
          line.speaker, line.speakerName, line.engName, line.gap, line.nameHash,
          ...Object.values(gapFor(line) || {}),
          field("voType", line.voType), field("devStage", line.devStage),
          ...[...(line.direct || []), ...(line.candidates || [])].map(m => m.src)]),
        ...(raw.rules || []).flatMap(rule => [rule.id, rule.targetTriggerKey, field("operation", rule.operation)]),
      ].join("\n").toLowerCase();
      return { raw, kind: "voices", key: raw.id, title, category, scope, source: speaker,
        contextTags, relationTags, recoveryTags: [...recoveryTags], search,
        listMeta: summary.join(" · "), meta: [...new Set([raw.speakerName, raw.engName, raw.speaker, category].filter(Boolean))].join(" · ") };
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

    function sameIdFiles(line) {
      const clips = line.candidates;
      return clips?.length > 1 && Number.isInteger(clips[0].mediaId) &&
        clips.every(m => m.mediaId === clips[0].mediaId) && new Set(clips.map(m => m.src)).size > 1;
    }

    function playlistFor(line) {
      const p = catalog.playlists?.byVoice?.[line.voiceId];
      if (!p || p.bankId !== (line.voiceId >>> 0) || !Array.isArray(p.media) ||
          p.media.length !== line.candidates?.length || p.media.length !== p.weights?.length ||
          p.media.length !== p.children?.length || new Set(p.media).size !== p.media.length ||
          !p.media.every(id => line.candidates.some(m => m.mediaId === id))) return null;
      return p;
    }

    function playlistPanel(panel, line, p) {
      const box = node("section", "audio-voice-playlist");
      const mode = p.mode === "sequence" ? tr("Sequence", "顺序") :
        p.randomMode === "shuffle" ? tr("Shuffle", "随机洗牌") : tr("Random", "随机");
      const label = tr("Wwise playlist", "Wwise 播放列表");
      box.append(node("h4", "", label + " · " + mode + " · " + p.media.length));
      box.append(node("div", "audio-voice-path", [
        tr("Avoid last ", "避免重复最近 ") + p.avoid,
        p.globalScope ? tr("Global", "全局") : tr("Per object", "按对象"),
        p.resetOnPlay ? tr("Reset on play", "播放时重置") : tr("Keep position", "保留位置"),
        p.continuous ? tr("Continuous", "连续") : tr("Step", "单步"),
      ].join(" · ")));
      const extra = node("details", "audio-voice-extra");
      extra.append(node("summary", "", tr("Bank and container", "音频库和容器") + " · " + p.container),
        node("div", "audio-voice-path", p.package),
        node("div", "audio-voice-path", "BKHD " + p.bankId + " → Play " + p.actionId + " → " + p.container),
        node("div", "audio-voice-path", "Sound · " + p.children.join(" / ") + " · flags " + p.flags));
      box.append(extra);
      const players = playableRecords({ media: p.media.map(id => line.candidates.find(m => m.mediaId === id)) }, "voices");
      players.forEach((player, i) => {
        player.title = "#" + (i + 1) + " · " + player.id + " · " + tr("Weight ", "权重 ") + p.weights[i];
      });
      if (p.mode === "random" && p.randomMode === "standard" && p.avoid === 1 &&
          !p.continuous && p.weights[0] > 0 && p.weights.every(w => w === p.weights[0])) {
        const control = node("label", "audio-check-input", tr("Assume previous clip", "假设上一条音频"));
        const select = node("select");
        select.append(new Option(tr("No previous clip", "无历史记录"), ""));
        p.media.forEach((id, i) => select.append(new Option("#" + (i + 1) + " · " + id, String(id))));
        const result = node("div", "audio-check-chain");
        result.setAttribute("aria-live", "polite");
        const update = () => {
          const remaining = p.media.length - Number(!!select.value);
          result.replaceChildren(...p.media.map((id, i) => {
            const skip = String(id) === select.value;
            return node("span", skip ? "is-skipped" : "is-eligible",
              "#" + (i + 1) + " · " + (skip ? tr("Excluded", "排除") : percent(1 / remaining)));
          }));
        };
        select.addEventListener("change", update);
        control.append(select);
        box.append(control, result, node("p", "audio-detail-note", tr(
          "Example with equal weights and one remembered clip. Playback history and the actual draw are unknown.",
          "示例假设等权抽取，保留上一条记录。实际播放历史与抽取结果未知。")));
        update();
      } else if (p.mode === "random" && p.randomMode === "shuffle" && !p.continuous &&
                 p.media.length === 3 && p.avoid === 2 && p.weights[0] > 0 &&
                 p.weights.every(w => w === p.weights[0])) {
        const label = node("label", "audio-check-input", tr("Assume last two clips", "假设最近两条音频"));
        const select = node("select", "audio-shuffle-history");
        select.add(new Option(tr("Unknown history", "历史未知"), ""));
        for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) {
          if (i !== j) select.add(new Option("#" + (i + 1) + " → #" + (j + 1), i + "," + j));
        }
        const result = node("div", "audio-check-chain");
        result.setAttribute("aria-live", "polite");
        select.onchange = () => {
          const history = select.value.split(",").map(Number);
          result.replaceChildren(...(select.value ? p.media.map((id, i) => {
            const skip = history.includes(i);
            return node("span", skip ? "is-skipped" : "is-eligible", "#" + (i + 1) + " · " + id +
              " · " + (skip ? tr("Excluded", "排除") : tr("Remaining", "剩余")));
          }) : []));
        };
        label.append(select);
        box.append(label, result, node("p", "audio-detail-note", tr(
          "If both clips are still remembered, avoiding both leaves one file. The shuffle position and reset timing are unknown.",
          "若仍保留两条历史，避开它们后只剩一个文件。实际洗牌位置和重置时机未知。")));
      } else {
        box.append(node("p", "audio-detail-note", tr(
          "Stored order and weights. The next selection depends on runtime state.",
          "按存储顺序展示权重。下一次选择取决于运行时状态。")));
      }
      panel.append(box);
      renderPlayers(panel, players, { routeLabel: tr("Playlist order", "播放列表顺序") });
    }

    function missingPolicy(action, group) {
      const evidence = catalog.skillActions.templates;
      const lookup = evidence?.route?.lookup;
      const ids = evidence?.policyIds;
      return evidence?.status === "checked" && evidence.route?.status === "validated" &&
        lookup?.status === "validated" && lookup.policy === "requestSpeakerType" &&
        lookup.onMiss === "removeRequest" && ids && Number.isInteger(action.speakerType) &&
        !(ids[action.speakerType] || []).includes(group.triggerTypeId);
    }

    function soundsFor(name) {
      const templates = catalog.skillActions?.templates;
      return templates?.status === "checked" ? templates.sounds?.[name] || [] : [];
    }

    function landingSkills(name) {
      return [...new Set(bundlesFor(name).map(b => b.plungeEnd).filter(id => id && soundsFor(id).length))];
    }

    function skillSounds(rows, name, landing) {
      const sounds = soundsFor(name);
      if (!sounds.length) return;
      const panel = node("details", "audio-voice-extra audio-skill-sounds");
      const title = landing ? tr("Plunge end sounds", "下落攻击结束音效") : tr("Sound actions on this skill", "本技能的声音动作");
      panel.append(node("summary", "", title + " · " + sounds.length));
      if (landing) panel.append(node("div", "audio-voice-path", "plungingAttackEndId · " + name));
      panel.append(node("p", "audio-detail-note", landing ? tr(
        "This template lists a separate landing skill. Frames start again in that skill.",
        "同一模板中另列了落地技能。帧号从该技能开始重新计算。") : tr(
        "These PlaySoundAction requests are separate from voice triggers. Open an Event to inspect conditions and media.",
        "这些 PlaySoundAction 请求独立于语音触发。可打开事件查看条件和媒体。")));
      for (const sound of sounds) {
        const row = node("div", "audio-voice-step");
        const frame = Number.isInteger(sound.start) ? sound.start + "–" + sound.end + tr(" frames", " 帧") : dash;
        row.append(node("span", "audio-voice-position", frame + (sound.enabled ? "" : tr(" · Disabled", " · 未启用"))),
          link("events", sound.event, sound.event + " →"));
        panel.append(row);
      }
      rows.append(panel);
    }

    function skillPanel(raw, query = "") {
      const names = raw ? skillIndex.get(raw.id) : Object.keys(catalog.skillActions?.skills || {});
      const search = query.trim().toLowerCase();
      const preferred = (search && names?.find(name => name.toLowerCase().includes(search))) ||
        (names?.includes(selectedSkill) && selectedSkill) || names?.[0];
      if (!names?.length) return null;
      const { consumer, skills } = catalog.skillActions;
      const rate = consumer?.status === "validated" && consumer.framesPerSecond;
      const box = node("section", "audio-voice-timeline");
      box.append(node("h3", "", tr("Skill voice timeline", "技能语音时间线") +
        (rate ? " · " + rate + tr(" frames/s", " 帧/秒") : "")));
      const rows = node("div", "audio-voice-steps");
      const show = name => {
        mixer.stop();
        selectedSkill = name;
        const actions = skills[name];
        rows.replaceChildren();
        const bundles = bundlesFor(name);
        if (bundles.length) {
          const section = node("details", "audio-voice-extra audio-skill-owners");
          section.open = bundles.length === 1;
          section.append(node("summary", "", tr("Templates listing this skill", "包含此技能的模板") + " · " + bundles.length));
          for (const bundle of bundles) {
            const channel = mappedOwners.get(bundle.speaker);
            section.append(node("div", "audio-voice-path", bundle.speaker + (channel ? " → " + channel : "") + " · " + bundle.type +
              " · AbilitySystemData.skillDataBundle · " + bundle.fields.join(", ")));
          }
          rows.append(section);
          rows.append(node("p", "audio-detail-note", tr(
            "A template lists this skill. Its entity can speak only if targeted. Other runtime targets remain possible.",
            "模板中包含该技能。该实体需成为语音目标才可能发声，运行时也可能选中其他目标。")));
        }
        const voices = actions.map(action => {
          const owners = templateLinks.get(action) || [];
          return [action, owners.length === 1 ? owners[0] : null];
        });
        mixer.render(rows, soundsFor(name), catalog.skillActions.templates?.soundPrograms, voices, rate);
        skillSounds(rows, name, false);
        for (const end of landingSkills(name)) skillSounds(rows, end, true);
        for (const a of actions) {
          const candidate = candidateOf(a);
          const alias = channelMatches.get(a);
          const templates = templateLinks.get(a) || [];
          const active = raw && linksFor(a).includes(raw.id);
          const row = node("div", "audio-voice-step" + (active ? " is-current" : ""));
          const valid = a.scope === "timeline";
          const position = node("div", "audio-voice-position", valid
            ? tr("Frame ", "帧 ") + a.startFrame : a.scope === "nested" ? tr("Nested", "嵌套动作") : tr("Reversed", "区间倒置"));
          if (valid && rate) position.append(node("div", "audio-voice-path", time(a.startFrame / rate)));
          const detail = node("div", "");
          detail.append(candidate && !active ? link("voices", candidate, a.trigger + " →") :
            node("strong", "", a.trigger));
          const info = [
            a.startFrame != null && a.startFrame + "–" + a.endFrame + tr(" frames", " 帧"),
            !a.enabled && tr("Disabled", "未启用"), a.guard && tr("Guard", "条件标记"),
            a.mainCharacter && tr("Main character flag", "主角标记"),
            a.seekMs && tr("Seek ", "跳转 ") + a.seekMs + " ms",
            tr("Speaker type ", "动作说话人类型 ") + field("speakerType", a.speakerType),
            templates.length === 1 && candidate && tr("Template + OneShot · ", "模板与单次响应匹配 · ") + templates[0].speaker,
            !templates.length && a.candidate && tr("Skill prefix match", "技能前缀匹配"),
            !candidate && tr("No unique speaker match", "无唯一说话人匹配"),
            alias && tr("Channel mapping ", "频道映射 ") + alias.alias + " → " + alias.speaker,
            "SkillData +0x" + a.offset.toString(16),
          ].filter(Boolean);
          detail.append(node("div", "audio-voice-path", info.join(" · ")));
          if (delayed.has(a)) {
            const delay = delayed.get(a);
            const verified = consumer?.status === "validated" &&
              catalog.skillActions.templates?.route?.delayQueue?.positiveDelay === "deferUntilDeadline";
            const msg = tr("Trigger delay · ", "触发延迟 · ") + format(delay * 1000) + " ms";
            detail.append(node("p", "audio-detail-note audio-voice-delay", verified && valid && rate
              ? msg + tr(" · If requested at this frame, eligible from ", " · 若在此帧请求，最早可处理时间为 ") +
                time(a.startFrame / rate + delay) + tr(" if both clocks advance together. Playback still depends on admission.",
                  "（假设两个时钟同步推进）。实际播放仍取决于准入检查。")
              : msg));
          }
          if (templates.length > 1 || (templates.length && !candidate)) {
            const choices = node("details", "audio-voice-extra audio-template-links");
            choices.append(node("summary", "", tr("Template and OneShot matches", "模板与单次响应匹配") + " · " + templates.length));
            for (const group of templates) {
              const title = speakerLabel(group) + " · " + group.speaker;
              choices.append(group.id === raw?.id ? node("strong", "", title) : link("voices", group.id, title + " →"));
            }
            if (prefixOf(a) && !templates.some(t => t.id === prefixOf(a))) {
              choices.append(link("voices", prefixOf(a), tr("Prefix match only →", "仅前缀匹配 →")));
            }
            detail.append(choices);
          }
          for (const rule of catalog.skillActions.templates?.globalRules || []) {
            if (rule.sourceTriggerKey !== a.trigger) continue;
            detail.append(node("p", "audio-detail-note", tr("Rule with no speaker restriction", "未指定说话人的规则") +
              " · " + rule.id + " · " + tr("Activation unknown", "启用状态未知")));
          }
          if (soundEvents.has(a.trigger)) {
            const matched = soundsFor(name).filter(sound => sound.event === a.trigger);
            const group = node("div", "audio-trigger-event");
            group.append(link("events", a.trigger, tr("Compare Wwise Event", "对照 Wwise 事件") + " →"),
              node("p", "audio-detail-note", matched.length
                ? tr("A separate sound action names this Event on the same skill.", "同一技能的独立声音动作引用了该事件。")
                : tr("The name matches an Event on another skill. No direct sound action here establishes that request.",
                  "名称与其他技能的事件相同。当前技能没有已确认的直接声音动作可证明此请求。")));
            for (const sound of matched) {
              const delta = sound.start - a.startFrame;
              const timing = Number.isFinite(delta) && valid
                ? (delta === 0 ? tr("Same start frame", "起始帧相同")
                  : tr("Start relative to voice ", "相对语音起始帧 ") + (delta > 0 ? "+" : "") + delta + tr(" frames", " 帧"))
                : "";
              group.append(node("div", "audio-voice-path", ["PlaySoundAction",
                sound.start != null && sound.start + "–" + sound.end, timing, !sound.enabled && tr("Disabled", "未启用")
              ].filter(Boolean).join(" · ")));
            }
            detail.append(group);
          }
          if (stemMatches.has(a)) {
            const matches = node("details", "audio-voice-extra audio-stem-matches");
            matches.append(node("summary", "", tr("Matching audio name only", "仅音频名称匹配")),
              node("p", "audio-detail-note", tr(
                "This key matches a file or Event name after the speaker prefix. The line belongs to another OneShot key.",
                "该键与去除说话人前缀后的文件名或事件名一致。这条语音属于另一个单次响应键。")));
            for (const { row, line } of stemMatches.get(a)) {
              matches.append(link("voices", row.id, row.speaker + " · " + row.trigger + " →"),
                linePanel(line, tr("Compare line", "对照语音")));
            }
            detail.append(matches);
          }
          if (typeConflicts.has(a)) {
            const conflicts = node("details", "audio-voice-extra audio-type-conflict");
            conflicts.append(node("summary", "", tr("Speaker type differs", "说话人类型不一致")),
              node("p", "audio-detail-note", tr(
                "The same key exists under another channel type. Compare its response without assigning it to this action.",
                "相同触发键出现在其他频道类型下。仅供对照，未将该响应分配给此动作。")));
            for (const group of typeConflicts.get(a)) {
              if (missingPolicy(a, group)) {
                conflicts.open = true;
                conflicts.append(node("p", "audio-detail-note audio-policy-miss",
                  "ResponsiveTriggers[" + a.speakerType + "].triggerTypes[" + group.triggerTypeId + "] · " +
                  tr("Missing policy. If this speaker and key reach lookup unchanged, the game removes the request before playback.",
                    "缺少策略。若该说话人与键未经改写进入查找，游戏会在播放前移除此请求。")));
              }
              conflicts.append(link("voices", group.id, group.speaker + " · " + field("speakerType", group.speakerType) + " →"));
            }
            detail.append(conflicts);
          }
          if (!candidate && !templates.length) {
            const others = oneShots.get(a.speakerType + "/" + a.trigger) || [];
            if (others.length) {
              const options = node("details", "audio-voice-extra");
              options.append(node("summary", "", tr("Key and type only", "仅键名和类型相同") + " · " + others.length),
                node("p", "audio-detail-note", tr(
                  "These records share a key and speaker type. No skill prefix or unique channel mapping connects them.",
                  "这些记录具有相同触发键与说话人类型。未找到对应技能前缀或唯一的频道映射。")));
              for (const other of others) options.append(link("voices", other.id, other.speaker + " →"));
              detail.append(options);
            } else detail.append(node("div", "audio-voice-path", tr(
              oneShotKeys.has(a.trigger) ? "No OneShot with this key and speaker type" : "No OneShot under this key for any speaker",
              oneShotKeys.has(a.trigger) ? "没有相同触发键与说话人类型的单次响应" : "所有说话人均无此键的单次响应")));
          }
          row.append(position, detail);
          rows.append(row);
        }
      };
      if (names.length > 1) {
        const label = node("label", "audio-check-input", tr("Matching skills", "匹配技能") + " · " + names.length);
        const select = node("select", "audio-skill-name");
        const populate = list => {
          select.replaceChildren(...list.map(name => new Option(name, name)));
          if (list.includes(preferred)) select.value = preferred;
        };
        populate(names);
        if (!raw) {
          const scope = node("label", "audio-check-input", tr("Show skills", "技能筛选"));
          const filter = node("select");
          const subsets = [
            [tr("All skills with voice actions", "全部含语音动作的技能"), names],
            [tr("No speaker link", "无说话人关联"), names.filter(n => skills[n].some(a => !linksFor(a).length))],
            [tr("Nested actions", "嵌套动作"), names.filter(n => skills[n].some(a => a.scope === "nested"))],
            [tr("Reversed frame range", "帧区间倒置"), names.filter(n => skills[n].some(a => a.scope === "reversed"))],
          ];
          subsets.push(
            [tr("Template links beyond prefixes", "由模板补充关联"), names.filter(n =>
              skills[n].some(a => templateLinks.has(a) && !prefixOf(a)))],
            [tr("Multiple possible speakers", "多个可能的说话人"), names.filter(n => skills[n].some(a => linksFor(a).length > 1))],
            [tr("Speaker type differs", "说话人类型不一致"), names.filter(n => skills[n].some(a => typeConflicts.has(a)))],
            [tr("Skill listed by multiple templates", "多个模板含同一技能"), names.filter(n => bundlesFor(n).length > 1)],
            [tr("Delayed voice requests", "延迟语音请求"), names.filter(n => skills[n].some(a => delayed.has(a)))],
          );
          subsets.push(
            [tr("Enemy template", "敌人模板"), names.filter(n => bundlesFor(n).some(b => b.type === "EnemyTemplateData"))],
            [tr("No OneShot key", "无单次响应键"), names.filter(n => skills[n].some(a => !oneShotKeys.has(a.trigger)))],
            [tr("Missing request policy", "请求缺少策略"), names.filter(n => skills[n].some(a =>
              typeConflicts.get(a)?.some(group => missingPolicy(a, group))))],
            [tr("Audio name only", "仅音频名称匹配"), names.filter(n => skills[n].some(a => stemMatches.has(a)))],
          );
          subsets.push(
            [tr("Direct sound actions", "直接声音动作"), names.filter(n => soundsFor(n).length)],
            [tr("Linked plunge end sounds", "关联落地音效"), names.filter(n => landingSkills(n).length)],
            [tr("Trigger matches a sound Event name", "触发键与声音事件同名"),
              names.filter(n => skills[n].some(a => soundEvents.has(a.trigger)))],
          );
          const programs = catalog.skillActions.templates?.soundPrograms;
          if (rate && programs) subsets.push(
            [tr("Layered skill preview", "多层技能试听"), names.filter(n =>
              soundsFor(n).filter(s => s.timeline && s.enabled && programs[s.event]).length > 1)],
            [tr("Controller motion", "手柄振动"), names.filter(n => soundsFor(n).some(s =>
              s.timeline && s.enabled && programs[s.event]?.files.some(f => f.output === "control")))],
            [tr("Nested switches", "嵌套开关"), names.filter(n => soundsFor(n).some(s => {
              const p = programs[s.event];
              return s.timeline && s.enabled && p?.groups.some(g =>
                p.switches?.filter(b => g.via.includes(b.node)).length > 1);
            }))]);
          subsets.forEach(([title, list], i) => {
            if (list.length) filter.append(new Option(title + " · " + list.length, String(i)));
          });
          const searchLabel = node("label", "audio-check-input", tr("Find a skill, template, trigger or Event", "搜索技能、模板、触发键或事件"));
          const input = node("input", "audio-skill-search");
          input.type = "search";
          input.placeholder = tr("Type part of an ID or trigger", "输入部分 ID 或触发键");
          searchLabel.append(input);
          const update = () => {
            mixer.stop();
            const term = input.value.trim().toLowerCase();
            const list = subsets[Number(filter.value)][1].filter(n => !term ||
              [n, ...bundlesFor(n).map(b => b.speaker), ...skills[n].map(a => a.trigger),
                ...landingSkills(n), ...[n, ...landingSkills(n)].flatMap(id => soundsFor(id).map(r => r.event))]
                .some(value => value.toLowerCase().includes(term)));
            populate(list);
            label.firstChild.textContent = tr("Matching skills", "匹配技能") + " · " + list.length;
            select.disabled = !list.length;
            if (list.length) {
              if (list.includes(selectedSkill)) select.value = selectedSkill;
              show(select.value);
            } else rows.replaceChildren(node("p", "audio-detail-note", tr(
              "No matching skills in this filter.", "当前筛选下没有匹配的技能。")));
          };
          filter.addEventListener("change", update);
          input.addEventListener("input", update);
          scope.append(filter);
          box.append(scope, searchLabel);
        }
        select.addEventListener("change", () => show(select.value));
        label.append(select);
        box.append(label);
      } else box.append(node("div", "audio-voice-path", names[0]));
      show(preferred);
      box.append(rows, node("p", "audio-detail-note", tr(
        "Links require a matching key and speaker type plus a template, skill prefix or channel mapping. The live target and execution are unknown.",
        "链接需匹配触发键、说话人类型以及模板、技能前缀或频道映射。实际目标与动作是否执行未知。")));
      return box;
    }

    function gapFor(line) {
      const audit = catalog.gapEvidence;
      if (!line.gap || audit?.status !== "checked") return;
      const row = audit.byVoice?.[line.voiceId];
      if (!row) return;
      if (row.reason === "voiceExternalAbsent") {
        if (line.gap === "noDirectMedia" && typeof row.externalId === "string" && /^\d+$/.test(row.externalId)) return row;
        return;
      }
      if (row.eventHash !== (line.voiceId >>> 0)) return;
      if (row.reason === "voiceStemCandidate" && line.gap === "noDefinition"
          && typeof row.candidateStem === "string" && typeof row.eventPresent === "boolean") return row;
      if (row.reason === "voiceEventAbsent") return line.gap === "noVerifiedEvent" ? row : undefined;
      if (line.gap === "noEventMedia" && ["voiceTargetAbsent", "voiceEmptyPlaylist"].includes(row.reason)
          && [row.bankId, row.actionId, row.targetId].every(Number.isInteger)) return row;
    }

    function auditScope() {
      const { packages: available, excludedPackages, banks } = catalog.gapEvidence;
      return tr(`Checked ${banks.toLocaleString("en")} banks in ${available} available packages. ${excludedPackages} unavailable packages were excluded. Live loading is unknown.`,
        `已检查 ${available} 个可用音频包中的 ${banks.toLocaleString("zh")} 个音频库，排除 ${excludedPackages} 个不可用的音频包。实际加载情况未知。`);
    }

    function gapPanel(panel, row) {
      const box = node("section", "audio-voice-playlist audio-voice-gap");
      if (row.reason === "voiceStemCandidate") {
        box.append(node("h4", "", tr("Missing AudioDialog row · possible name", "缺少 AudioDialog 行 · 候选名称")));
        box.append(node("div", "audio-voice-path", row.candidateStem + " → " + row.eventHash));
        box.append(node("p", "audio-detail-note", tr(
          "A speaker and trigger name, optionally ending in _sv, hashes to this voice ID. A hash match alone cannot identify the original line.",
          "说话人和触发键组合（可带 _sv 后缀）的哈希与该语音 ID 一致。仅凭哈希无法确定原语音。")));
        box.append(node("div", "audio-voice-path", row.eventPresent
          ? tr("An Event has this ID.", "有相同 ID 的事件。") : tr("No Event has this ID.", "未找到相同 ID 的事件。")));
        if (row.candidatePath && typeof row.externalKeyPresent === "boolean") {
          box.append(node("p", "audio-detail-note", tr(
            "If the numbered lines share a folder, the expected path is", "如果同系列编号语音共用目录，则推测路径为")));
          box.append(node("div", "audio-voice-path", row.candidatePath));
          box.append(node("div", "audio-voice-path", "AKPK · " + row.externalId + (row.externalKeyPresent
            ? tr(" · Key found", " · 找到此键") : tr(" · Key absent", " · 未找到此键"))));
        }
        box.append(node("p", "audio-detail-note", auditScope()));
        panel.append(box);
        return;
      }
      const labels = {
        voiceEventAbsent: tr("No Event object has this hash in the checked banks.", "已检查的音频库中没有此哈希的事件对象。"),
        voiceTargetAbsent: tr("Play points to an object ID absent from every checked bank.", "播放动作指向的对象 ID 在所有已检查的音频库中均未出现。"),
        voiceEmptyPlaylist: tr("The Play target stores zero children and zero playlist entries.", "播放目标包含 0 个子对象和 0 条播放列表记录。"),
        voiceExternalAbsent: tr("The external WEM key for this language is absent from the checked packages.", "已检查的音频包中没有当前语种的外部 WEM 键。"),
      };
      box.append(node("h4", "", labels[row.reason]));
      const path = row.externalId ? "AKPK · " + row.externalId :
        row.targetId ? `Event ${row.eventHash} → Play ${row.actionId} → ${row.targetId}` : "Event · " + row.eventHash;
      box.append(node("div", "audio-voice-path", path));
      if (row.package) box.append(node("div", "audio-voice-path", row.package + " · BKHD " + row.bankId));
      box.append(node("p", "audio-detail-note", auditScope()));
      panel.append(box);
    }

    function linePanel(line, title) {
      const panel = node("section", "audio-panel audio-voice-line");
      panel.append(node("h3", "", title + "  ·  " + line.voiceId));
      if (line.text) panel.append(node("p", "audio-voice-text", line.text));
      if (line.path) panel.append(node("div", "audio-voice-path", line.path));
      if (Number.isInteger(line.voType)) {
        const definition = ["VoiceData", field("voType", line.voType)];
        if (Number.isInteger(line.devStage)) definition.push(field("devStage", line.devStage));
        panel.append(node("div", "audio-voice-path", definition.join(" · ")));
      }
      if (line.eventId) panel.append(link("events", line.eventId, tr("Open Wwise Event", "查看 Wwise 事件") + " →"));
      for (const clip of line.direct || []) {
        panel.append(link("media", clip.id, tr("Open media", "查看媒体") + " → " + clip.id));
      }
      for (const [media, routeLabel] of [
        [line.direct, tr("Direct dialog", "直接对话媒体")],
        [line.candidates, tr("Wwise alternatives", "Wwise 候选媒体")],
      ]) {
        if (!media?.length) continue;
        const playlist = media === line.candidates && playlistFor(line);
        if (playlist) playlistPanel(panel, line, playlist);
        else if (media === line.candidates && sameIdFiles(line)) {
          panel.append(node("p", "audio-detail-note", tr(
            "One media ID points to different files. Compare the paths and durations. The loaded package is unknown.",
            "同一个媒体 ID 对应不同文件。请比较路径与时长。实际加载的音频包未知。")));
          const players = playableRecords({ media }, "voices");
          for (const player of players) {
            const path = player.src.split("/game/Audio/").pop();
            player.title = path + " · " + time(player.raw.duration);
          }
          renderPlayers(panel, players, { routeLabel: tr("Files sharing a media ID", "共享媒体 ID 的文件") });
        } else renderPlayers(panel, playableRecords({ media }, "voices"), { routeLabel });
      }
      if (!line.direct?.length && !line.candidates?.length) {
        const gaps = {
          noDefinition: tr("No matching AudioDialog definition", "没有对应的 AudioDialog 定义"),
          noDirectMedia: tr("No decoded clip matches both the ID and path", "未找到 ID 与路径均匹配的已解码音频"),
          noVerifiedEvent: tr("No verified Wwise Event alias for this definition", "此定义没有已验证的 Wwise 事件别名"),
          noEventMedia: tr("The Event has no linked decoded clip", "此事件未关联已解码音频"),
        };
        const audit = gapFor(line);
        if (audit) gapPanel(panel, audit);
        else panel.append(node("p", "audio-detail-note", gaps[line.gap] || tr("No decoded clip linked", "没有关联的已解码音频")));
        if (!audit && Number.isInteger(line.nameHash)) panel.append(node("p", "audio-voice-path",
          tr("Name hash ", "名称哈希 ") + line.nameHash + (line.nameHash === (line.voiceId >>> 0)
            ? tr(" matches the unsigned voice ID. Event identity remains unverified.", " 与无符号语音 ID 相同。事件身份仍未验证。")
            : tr(" differs from the unsigned voice ID.", " 与无符号语音 ID 不同。"))));
        const evidence = Object.entries({ ...(audit ? {} : line.traversal), ...line.durations });
        if (evidence.length) panel.append(node("div", "audio-voice-path",
          evidence.map(([k, v]) => k + " " + (k.startsWith("wavDuration") ? time(v) : v)).join(" · ")));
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
        ["AudioSpeakerTypeWeights", catalog.speakerWeights?.[fields.speakerType?.values?.[raw.speakerType]]],
        ["baseTriggerType", p.baseTriggerType], ["eventTemplate", p.eventTemplate],
      ];
    }

    function comparison(raw, rows, onPin) {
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
          const label = speakerLabel(item) + " · #" + item.triggerTypeId;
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
        onPin();
      });
      update();
      return box;
    }

    function stop() {
      mixer.stop();
      if (!preview) return;
      const current = preview;
      preview = null;
      current.controller.abort();
      current.observer.disconnect();
      current.active?.pause();
      current.row?.classList.remove("is-playing");
      current.button.textContent = current.label;
    }

    function previewButton(parts) {
      const label = tr("Play conversation", "按顺序播放对话");
      const button = node("button", "audio-voice-preview", label);
      button.type = "button";
      button.addEventListener("click", () => {
        const cancel = preview?.button === button;
        stop();
        if (cancel) return;
        const controller = new AbortController();
        const { signal } = controller;
        const observer = new MutationObserver(() => {
          if (!button.isConnected || document.body.dataset.activeView !== "audio") stop();
        });
        observer.observe(document.body, { attributes: true, attributeFilter: ["data-active-view"] });
        const session = { button, label, controller, observer };
        preview = session;
        window.addEventListener("pagehide", stop, { signal });
        document.addEventListener("play", event => {
          if (event.target !== session.active) stop();
        }, { capture: true, signal });
        const next = i => {
          if (signal.aborted) return;
          if (i === parts.length || !button.isConnected) return stop();
          session.row?.classList.remove("is-playing");
          const { row, audio } = parts[i];
          session.row = row;
          session.active = audio;
          row.classList.add("is-playing");
          button.textContent = tr("Stop", "停止") + " · " + (i + 1) + " / " + parts.length;
          const failed = () => {
            if (signal.aborted) return;
            stop();
            button.textContent = tr("Playback failed · Retry", "播放失败 · 重试");
          };
          audio.addEventListener("ended", () => next(i + 1), { once: true, signal });
          audio.addEventListener("pause", () => {
            if (!audio.ended && session.active === audio) stop();
          }, { once: true, signal });
          audio.addEventListener("error", failed, { once: true, signal });
          audio.currentTime = 0;
          audio.play().catch(failed);
        };
        next(0);
      });
      return button;
    }

    function groupLabel(group) {
      const check = catalog.routes?.playerGroups;
      const title = tr("Group ", "组 ") + group;
      if (check?.equalGroup === group) return title + tr(" · Player gender = ", " · 玩家性别 = ") + check.equals;
      if (check?.otherGroup === group) return title + tr(" · Player gender ≠ ", " · 玩家性别 ≠ ") + check.equals;
      return title;
    }

    function conversation(slot, title) {
      const section = node("section", "audio-panel audio-voice-line");
      section.append(node("h3", "", title + "  ·  AudioSequenceDialog " + slot.sequenceId));
      for (const variant of slot.variants) {
        const header = node("div", "audio-sequence-head");
        const groups = variant.groups.map(groupLabel).join(" / ");
        header.append(node("strong", "", groups), node("span", "", tr("Sequence cooldown ", "对话冷却 ") + time(variant.cdTime)));
        section.append(header);
        const parts = [];
        for (const [i, line] of variant.lines.entries()) {
          const name = (i + 1) + " · " + speakerLabel(line);
          const direct = line.direct?.length === 1 && playableRecords({ media: line.direct }, "voices")[0];
          if (!direct || line.candidates?.length) {
            section.append(linePanel(line, name));
            continue;
          }
          const row = node("div", "audio-sequence-line");
          const identity = node("div", "audio-sequence-head");
          identity.append(node("strong", "", name), link("media", line.direct[0].id,
            tr("Media", "媒体") + " · " + line.voiceId + " →"));
          const audio = node("audio");
          audio.preload = "none";
          audio.src = direct.src;
          row.append(identity, node("p", "audio-voice-text", line.text || line.path || dash),
            window.WebUI.createMediaPlayer(audio, { waveform: true }));
          section.append(row);
          parts.push({ row, audio });
        }
        if (parts.length && parts.length === variant.lines.length) header.append(previewButton(parts));
      }
      return section;
    }

    function relatedPanel(raw) {
      const sameType = row => Number.isInteger(raw.speakerType) && row.speakerType === raw.speakerType;
      const base = raw.policy.baseTriggerType;
      const cast = new Set([raw.speaker, ...allLines(raw).map(l => l.speaker)].filter(Boolean));
      const groups = [
        [tr("Same trigger key", "相同触发键"), row => row.trigger === raw.trigger],
        [tr("Same policy for this speaker", "同一说话人的相同策略"), row =>
          row.speaker === raw.speaker && sameType(row) && row.triggerTypeId === raw.triggerTypeId],
        [tr("Base and derived policies for this speaker", "同一说话人的基础与派生策略"), row =>
          row.speaker === raw.speaker && sameType(row) && (row.policy.baseTriggerType === raw.triggerTypeId ||
            (base >= 0 && (row.triggerTypeId === base || row.policy.baseTriggerType === base)))],
        [tr("Other conversations with these speakers", "含相同说话人的其他对话"), row =>
          row.responses.some(slot => slot.variants?.some(v => v.lines.some(line => cast.has(line.speaker))))],
      ];
      const used = new Set([raw.id]);
      const box = node("details", "audio-voice-extra");
      box.append(node("summary", "", tr("Related triggers", "关联触发")));
      for (const [label, test] of groups) {
        const matches = catalog.voices.filter(row => !used.has(row.id) && test(row));
        if (!matches.length) continue;
        const wrapper = node("label", "audio-voice-related");
        const select = node("select");
        select.append(new Option(label + " · " + matches.length, ""));
        for (const row of matches) {
          used.add(row.id);
          const name = row.speaker === "any" ? sentences(row) : speakerLabel(row);
          select.append(new Option([name, row.trigger, "#" + row.triggerTypeId, row.sentenceTypes.join("/"),
            time(row.policy.cdTime), "P" + (row.policy.priority ?? dash)].join(" · "), row.id));
        }
        select.setAttribute("aria-label", label);
        select.addEventListener("change", () => { if (select.value) openRecord("voices", select.value); });
        wrapper.append(select);
        box.append(wrapper);
      }
      return used.size > 1 ? box : null;
    }

    function requestPanel(raw) {
      const rows = catalog.requests?.[raw.trigger] || [];
      const caller = catalog.callers?.[raw.trigger];
      const seq = raw.responses.some(r => r.variants);
      const calls = Object.entries(catalog.routes?.calls || {}).filter(([name]) =>
        name.includes("VoiceSequenceBarker") === seq);
      if (!rows.length && !caller && !calls.length) return null;
      const box = node("details", "audio-voice-extra");
      const names = [];
      if (seq && catalog.routes?.playerGroups) {
        const check = catalog.routes.playerGroups;
        names.push(tr("Player group lookup", "玩家分组判定"));
        box.append(node("div", "audio-voice-path", check.field + " = " + check.equals + " (" + check.value + ") → "
          + check.equalGroup + tr(" · Otherwise → ", " · 否则 → ") + check.otherGroup));
      }
      if (caller) names.push(caller.consumerMethod);
      if (rows.length) names.push(tr("Request rows", "请求配置") + " " + rows.length);
      if (calls.length) names.push(tr("Native calls", "原生调用"));
      box.prepend(node("summary", "", names.join(" · ")));
      if (caller) box.append(node("p", "audio-voice-path", caller.consumerType + "." + caller.consumerMethod + " → " + caller.playbackCall));
      if (rows.length || caller) box.append(node("p", "audio-detail-note", tr(
        "These requests share the trigger key. The active speaker, sentence type and response are unknown.",
        "以下请求使用相同触发键。实际说话人、语句类型和响应尚未确定。")));
      for (const row of rows) {
        if (row.category) {
          box.append(node("p", "audio-voice-path", "GameMechanicCategoryVoiceTable · " + row.category + "." + row.field));
          continue;
        }
        const listed = seq ? listsSequence(row) : null;
        const hint = listed === null ? "" : listed ? tr(" · Lists Sequence", " · 含 Sequence") :
          tr(" · Sequence absent from voType", " · voType 未列出 Sequence");
        box.append(node("strong", "audio-voice-path", "AIBark · " + row.barkId + " [" + row.rowIndex + "]" + hint));
        box.append(facts([
          ["BarkType", field("barkType", row.barkType)], ["BarkSpeakerType", field("barkSpeakerType", row.speakerType)],
          ["BarkVoType", row.barkVoTypes.map(v => field("barkVoType", v)).join(" / ")],
          ["barkOdd", row.barkOdds.join(" / ")], ["triggerOdd", row.triggerOdd],
          ["delay", time(row.delay)], ["isShuffle", boolean(row.isShuffle)], ["isEnabled", boolean(row.isEnabled)],
        ]));
      }
      if (calls.length) {
        box.append(node("p", "audio-detail-note", tr(
          "Direct calls in the processor. Branches and execution order depend on game state.",
          "处理器内的直接调用。实际分支与执行顺序取决于游戏状态。")));
        const short = name => name.replace(/^Beyond\.(?:Gameplay\.Audio\.|Cfg\.)?/, "");
        for (const [name, targets] of calls) {
          const line = node("div", "audio-voice-path");
          line.append(node("strong", "", short(name)), node("div", "", targets.map(short).join(" · ")));
          box.append(line);
        }
      }
      return box;
    }

    function overview() {
      const result = [];
      const timeline = skillPanel(null);
      if (timeline) result.push(timeline);
      const actions = catalog.skillActions;
      const playlists = catalog.playlists;
      const note = node("div", "audio-panel audio-voice-detail");
      note.append(node("h3", "", tr("Evidence coverage", "证据覆盖范围")));
      const all = Object.values(actions?.skills || {}).flat();
      note.append(facts([
        [tr("Stored actions", "已存储动作"), timeline ? all.length : dash],
        [tr("Direct prefix matches", "直接前缀匹配"), timeline ? all.filter(a => a.candidate).length : dash],
        [tr("Mapped channel matches", "映射频道匹配"), timeline ? channelMatches.size : dash],
        [tr("Template matches", "模板匹配动作"), actions?.templates?.status === "checked" ? templateLinks.size : dash],
        [tr("Multiple speaker links", "多个说话人关联"), timeline ? all.filter(a => linksFor(a).length > 1).length : dash],
        [tr("No speaker link", "无说话人关联"), timeline ? all.filter(a => !linksFor(a).length).length : dash],
        [tr("Verified playlists", "已验证播放列表"), playlists?.status === "checked" ? Object.keys(playlists.byVoice).length : dash],
        [tr("Voice IDs without clips", "未关联音频的语音 ID"), catalog.counts?.voiceIdsWithoutClips],
      ]));
      if (catalog.gapEvidence?.status === "checked") {
        const n = Object.values(catalog.gapEvidence.byVoice).filter(r => r.reason !== "voiceStemCandidate").length;
        note.append(node("p", "audio-detail-note", tr(
          `The package audit explains ${n} unlinked voice IDs. `, `音频包检查已说明 ${n} 个未关联音频的语音 ID 的情况。`) + auditScope()));
      }
      if (actions?.templates?.route?.status === "validated") note.append(node("p", "audio-detail-note", tr(
        "The skill uses the locked entity’s template ID as the OneShot speaker and passes the action’s speaker type. Template counts cover character and ability entity bundles with exact references. Counts overlap.",
        "技能使用锁定实体的模板 ID 作为单次响应说话人，并传递动作中存储的说话人类型。统计仅涵盖引用明确的角色和技能实体技能组，各项可重叠。")));
      else if (actions?.consumer?.status === "validated") note.append(node("p", "audio-detail-note", tr(
        "The checked skill handler reads the trigger key and speaker type before calling VoiceManager.ResponseOnEntity. The target is resolved at runtime.",
        "已验证技能处理函数在调用 VoiceManager.ResponseOnEntity 前读取触发键与说话人类型。目标在运行时确定。")));
      if (actions?.unsupported?.length) note.append(node("p", "audio-detail-note",
        tr("Incomplete skill records excluded · ", "已排除不完整的技能记录 · ") + actions.unsupported.length));
      if (!timeline || playlists?.status !== "checked" || catalog.gapEvidence?.status !== "checked") note.append(node("p", "audio-detail-note",
        tr("Some optional evidence is unavailable. Missing rows do not prove absence.",
          "部分可选证据不可用。未列出的记录不代表不存在。")));
      result.push(note);
      return result;
    }

    function panel(record, query) {
      const raw = record.raw;
      const p = raw.policy;
      const root = node("div", "audio-voice-detail");
      const timeline = skillPanel(raw, query);
      if (timeline) root.append(timeline);
      const settings = node("section", "audio-panel audio-voice-policy");
      settings.append(node("h3", "", tr("Trigger settings", "触发设置") + "  ·  #" + raw.triggerTypeId));
      if (Object.keys(p).length) {
        const rows = policyRows(raw);
        const buildChecks = () => checks(raw, pinned, catalog.routes, fields, catalog.voices);
        let rules = buildChecks();
        settings.append(comparison(raw, rows, () => {
          if (!rules) return;
          const replacement = buildChecks();
          replacement.open = rules.open;
          rules.replaceWith(replacement);
          rules = replacement;
        }), facts(rows.slice(0, 8)));
        if (rules) settings.append(rules);
        const extra = node("details", "audio-voice-extra");
        extra.append(node("summary", "", tr("Limits, channel and base trigger", "限制、频道与基础触发类型")));
        extra.append(facts(rows.slice(8)));
        const template = catalog.templates?.[p.eventTemplate];
        if (template) extra.append(link("events", template, tr("Open template Event", "查看模板事件") + " → " + template));
        const mappings = catalog.channelMappings?.[raw.speaker];
        if (mappings?.length) extra.append(node("p", "audio-voice-path", "AudioDialogChannelMappings · " + mappings.join(", ") + " → " + raw.speaker));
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
      const related = relatedPanel(raw);
      if (related) settings.append(related);
      const requests = requestPanel(raw);
      if (requests) settings.append(requests);
      const sequence = raw.responses.some(slot => slot.variants);
      if (sequence) {
        if (raw.policySource === "sequenceLookup") settings.append(node("p", "audio-detail-note",
          tr("DoBark looks up any / Sequence in the Characters trigger group. Trigger chat cooldown ",
            "DoBark 以 any / Sequence 查询 Characters 触发组。触发聊天冷却 ") + time(p.chatCd)));
        settings.append(node("p", "audio-detail-note", tr(
          "Preview follows the stored line order. Live selection, pauses and interruptions are unknown.",
          "预览按表中台词顺序播放。实际选择、间隔与打断情况未知。")));
      } else settings.append(node("p", "audio-detail-note", tr(
        "ResponsiveDialog → AudioDialogChannel → ResponsiveTriggers. Authored values only. Live checks, rule activation and playback are unobserved.",
        "ResponsiveDialog → AudioDialogChannel → ResponsiveTriggers。这里展示配置值，尚未观测运行时判定、规则生效或实际播放。")));
      root.append(settings);
      root.append(node("h3", "audio-voice-heading", tr("Response slots", "响应槽位") + " · " + raw.responses.length
        + "   /   " + tr("Sentence types", "语句类型") + " " + sentences(raw)));
      const aligned = raw.weights.length === raw.responses.length;
      if (raw.weights.length && !aligned) root.append(node("p", "audio-detail-note",
        tr("Unpaired weights", "权重数量不匹配") + " · " + raw.weights.join(", ")));
      const seen = new Map();
      const total = aligned && raw.weights.every(w => w >= 0) ? raw.weights.reduce((sum, w) => sum + w, 0) : 0;
      if (total && raw.responses.length > 1) root.append(node("p", "audio-detail-note",
        tr("Weights are shown against their sum. Live selection can depend on previously played lines.",
          "权重按总和展示。实际选择可能受之前播放的台词影响。")));
      raw.responses.forEach((line, i) => {
        const share = total && raw.responses.length > 1 ? " / " + total : "";
        const title = "#" + (i + 1) + (aligned ? "  ·  " + tr("Weight ", "权重 ") + raw.weights[i] + share : "");
        if (line.variants) {
          root.append(conversation(line, title));
          return;
        }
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
    return { read, labels, normalize, panel, overview, allLines, stop };
  };
})();
