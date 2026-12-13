// Explore individual declarations. A graph walk can include transition-only
// segments and omitted Children, so only ordered playlist rows are slots.
(() => {
  "use strict";

  const typed = n => [10, 12, 13].includes(n.objectType) && n.structureStatus?.startsWith("typedExactV150");
  const rows = a => Array.isArray(a) ? a : [];
  const idText = n => n === 0xffffffff ? "0xffffffff" : String(n);
  const seconds = ms => Number.isFinite(ms) ? (ms / 1000).toFixed(3) + " s" : "—";

  function indexBank(bank, media) {
    const nodes = new Map();
    const files = new Map();
    const paths = new Map();
    const key = (root, id) => root + "/" + id;
    for (const node of bank.musicNodeEvidence) {
      const k = key(node.rootActionId, node.objectId);
      // Never pick an arbitrary declaration when an ID repeats.
      nodes.set(k, nodes.has(k) ? null : node);
    }
    for (const clip of media) {
      for (const evidence of rows(clip.wwiseMediaEvidence)) {
        if (evidence.bank !== bank.bank || evidence.bankId !== bank.bankId) continue;
        for (const path of rows(evidence.selectionNodePaths)) {
          if (!Array.isArray(path) || path.length < 3) continue;
          const [root] = path;
          for (const id of path.slice(1)) {
            const k = key(root, id);
            if (!paths.has(k)) paths.set(k, new Set());
            paths.get(k).add(clip.mediaId);
          }
          const track = nodes.get(key(root, path.at(-1)));
          if (track?.objectType !== 11 || track.parentId !== path.at(-2) ||
              !rows(track.sources).some(s => s.mediaId === clip.mediaId)) continue;
          const k = key(root, track.objectId);
          if (!files.has(k)) files.set(k, new Set());
          files.get(k).add(clip);
        }
      }
    }
    const choices = [];
    const incoming = new Map();
    for (const parent of nodes.values()) {
      if (!parent || !typed(parent) || parent.objectType !== 12) continue;
      for (const leaf of rows(parent.treeLeaves)) {
        if (leaf.ownershipStatus !== "directReciprocalChild" || !parent.childIds.includes(leaf.audioNodeId) ||
            leaf.pathKeys?.length !== parent.arguments?.length) continue;
        const child = key(parent.rootActionId, leaf.audioNodeId);
        if (!incoming.has(child)) incoming.set(child, []);
        incoming.get(child).push({ parent, leaf });
      }
    }
    for (const node of nodes.values()) {
      if (!node || !typed(node) || node.objectType === 10) continue;
      const k = key(node.rootActionId, node.objectId);
      const rules = rows(node.transitionRules);
      const tracks = rows(node.childIds).flatMap(id => {
        const child = nodes.get(key(node.rootActionId, id));
        return child?.objectType === 10 ? rows(child.childIds) : [];
      });
      const search = [node.objectId, node.rootActionId, ...rows(node.childIds), ...tracks,
        ...rows(node.arguments).map(arg => arg.groupId),
        ...rows(node.treeLeaves).flatMap(leaf => [leaf.audioNodeId, ...rows(leaf.pathKeys)]),
        ...rows(node.playlistItems).map(slot => slot.playlistItemId),
        ...rules.flatMap(rule => [...rule.sourceIds, ...rule.destinationIds, rule.transitionSegmentId]),
        ...(paths.get(k) || [])].filter(Number.isInteger);
      choices.push({ k, node, rules, search: [...new Set(search)].map(id => id + " 0x" + id.toString(16).padStart(8, "0")).join(" ") });
    }
    return { choices, nodes, files, incoming, key };
  }

  window.WebUI.musicExplorer = (record, { locale, playableRecords, renderPlayers }) => {
    const tr = (en, zh) => locale() === "zh" ? zh : en;
    const banks = rows(record.evidence).filter(bank =>
      rows(bank.musicNodeEvidence).some(n => typed(n) && n.objectType !== 10));
    if (!banks.length) return null;
    function el(tag, cls, text) {
      const element = document.createElement(tag);
      if (cls) element.className = cls;
      if (text !== undefined) element.textContent = text;
      return element;
    }
    const box = el("details", "audio-music-tree audio-music-explorer");
    box.append(el("summary", "", tr("Music playlists and transitions", "音乐播放列表与过渡规则")));
    const body = el("div", "audio-music-tree-body");
    box.append(body);
    const cache = new Map();
    const input = el("input");
    input.type = "search";
    input.placeholder = tr("Media, node, group or value ID", "媒体、节点、组或取值 ID");
    const source = el("select", "audio-music-bank");
    const mode = el("select", "audio-music-filter");
    const list = el("select", "audio-music-node");
    const notice = el("small", "audio-music-tree-results");
    const view = el("div", "audio-music-tree-list");
    const label = (title, control) => {
      const wrapper = el("label", "audio-check-input", title);
      wrapper.append(control);
      return wrapper;
    };
    banks.forEach((bank, i) => source.add(new Option(bank.bank.split(/[\\/]/).pop() + " · " + bank.bankId, i)));
    [tr("All", "全部"), tr("Playlists", "播放列表"), tr("Switches", "切换容器"),
      tr("With transition segment", "含过渡片段"), tr("Random selection", "随机选择"),
      tr("Multiple slots", "多个播放项")].forEach((title, i) => mode.add(new Option(title, i)));
    body.append(label(tr("Bank", "音频库"), source), label(tr("Find ID", "查找 ID"), input),
      label(tr("Filter", "筛选"), mode), label(tr("Music node", "音乐节点"), list), notice, view,
      el("p", "audio-detail-note", tr(
        "Stored rules, in bank order. Players preview whole files. Numeric settings describe the bank. Live state, rule precedence and audible timing are unknown.",
        "按音频库顺序列出存储的规则。播放器预览完整文件。数值为音频库配置。运行时状态、规则优先级与实际播放时机未知。")));
    let bank, current;
    const describe = node => (node.objectType === 13 ? tr("Playlist", "播放列表") : "Switch") + " " + node.objectId;
    const get = id => bank.nodes.get(bank.key(current.node.rootActionId, id));
    const navigate = id => {
      const target = get(id);
      if (!target || !typed(target) || target.objectType === 10) return el("span", "", idText(id));
      const link = el("button", "audio-voice-link", describe(target));
      link.type = "button";
      link.onclick = () => {
        mode.value = "0";
        input.value = String(id);
        update(bank.key(target.rootActionId, id));
        list.focus();
      };
      return link;
    };
    function segment(id, parent) {
      const segment = get(id);
      if (segment?.objectType !== 10 || !typed(segment)) return;
      const clips = new Set();
      for (const trackId of segment.childIds) {
        const track = get(trackId);
        if (track?.objectType !== 11 || track.parentId !== id) continue;
        for (const slot of rows(track.playlistItems)) {
          if (!slot.timing) continue;
          const time = slot.timing;
          const label = [tr("Track ", "音轨 ") + trackId, slot.mediaId || ("Event " + slot.eventId),
            tr("Place ", "放置 ") + seconds(time.playAtMs), tr("Trim ", "裁剪 ") + seconds(time.beginTrimMs) +
              " / " + seconds(time.endTrimMs), tr("Source ", "源时长 ") + seconds(time.sourceDurationMs)];
          parent.append(el("div", "audio-voice-path", label.join(" · ")));
        }
        for (const clip of bank.files.get(bank.key(track.rootActionId, trackId)) || []) clips.add(clip);
      }
      const info = [seconds(segment.duration), segment.tempo + " BPM",
        segment.timeSignatureNumerator + "/" + segment.timeSignatureBeat,
        ...rows(segment.markers).map(m => (m.name || m.id) + " @ " + seconds(m.position))];
      parent.append(el("div", "audio-voice-path", info.join(" · ")));
      const players = playableRecords({ media: [...clips] }, "events");
      if (players.length) renderPlayers(parent, players, { routeLabel: tr("Segment ", "片段 ") + id });
      else parent.append(el("small", "", tr("No file verified for this bank path", "此音频库路径无已验证文件")));
    }
    function endpoints(ids, parent) {
      ids.forEach((id, i) => {
        if (i) parent.append(" / ");
        parent.append(navigate(id));
      });
    }
    function timings(row, settings) {
      if (!settings) return;
      const { source, destination, segment } = settings;
      const fade = v => v.timeMs + " ms · " + tr("offset ", "偏移 ") + v.offsetMs + " ms · " + tr("curve ", "曲线 ") + v.curve;
      const flag = (value, en, zh) => tr(en, zh) + " " + Number(value);
      const line = (...parts) => row.append(el("div", "audio-voice-path", parts.join(" · ")));
      line(tr("Out", "源"), fade(source.fade), "Sync " + source.syncType,
        flag(source.playPostExit, "Post-exit", "退出后播放"));
      line(tr("In", "目标"), fade(destination.fade), "Entry " + destination.entryType,
        flag(destination.playPreEntry, "Pre-entry", "进入前播放"));
      if (source.cueFilterHash || destination.cueFilterHash || destination.matchSourceCueName ||
          destination.jumpToType || destination.jumpToId) {
        line("Cue " + source.cueFilterHash + " → " + destination.cueFilterHash,
          "Jump " + destination.jumpToType + " / " + destination.jumpToId,
          flag(destination.matchSourceCueName, "Match cue", "匹配提示点"));
      }
      if (segment) line(tr("Bridge in", "过渡淡入"), fade(segment.fadeIn), tr("Out", "淡出"), fade(segment.fadeOut),
        flag(segment.playPreEntry, "Pre-entry", "进入前播放"), flag(segment.playPostExit, "Post-exit", "退出后播放"));
    }
    function condition(node, leaf) {
      const keys = node.arguments.map((arg, i) => arg.groupId + " = " + leaf.pathKeys[i]);
      if (Number.isFinite(leaf.weight)) keys.push(tr("Weight ", "权重 ") + leaf.weight);
      if (Number.isFinite(leaf.probability)) keys.push(tr("Probability ", "概率 ") + leaf.probability);
      return keys.join(" · ");
    }
    const draw = () => {
      for (const audio of view.querySelectorAll("audio")) audio.pause();
      view.replaceChildren();
      current = bank.choices.find(x => x.k === list.value);
      if (!current) return;
      const { node, rules } = current;
      const heading = text => view.append(el("strong", "", text));
      const item = () => {
        const row = el("div", "audio-music-tree-row");
        view.append(row);
        return row;
      };
      heading(describe(node) + " · Play " + node.rootActionId);
      for (const { parent, leaf } of bank.incoming.get(current.k) || []) {
        const row = item();
        row.append(tr("From ", "来自 "), navigate(parent.objectId),
          el("small", "", condition(parent, leaf)));
      }
      if (node.objectType === 13) {
        for (const slot of rows(node.playlistItems)) {
          const row = item();
          const facts = ["#" + slot.index, slot.parentIndex != null && "↳ #" + slot.parentIndex,
            slot.segmentId ? tr("Segment ", "片段 ") + slot.segmentId : slot.selectionTypeLabel,
            tr("Loop ", "循环 ") + slot.loop, tr("Weight ", "权重 ") + slot.weight,
            slot.shuffle && tr("Shuffle", "洗牌"), slot.avoidRepeatCount && tr("Avoid ", "避免重复 ") + slot.avoidRepeatCount];
          row.append(el("strong", "", facts.filter(Boolean).join(" · ")));
          if (slot.segmentId && node.childIds.includes(slot.segmentId)) segment(slot.segmentId, row);
        }
        const outside = node.childIds.filter(id => !node.playlistItems.some(s => s.segmentId === id));
        if (outside.length) view.append(el("div", "audio-voice-path",
          tr("Owned outside playlist", "属于容器但未列入播放列表") + " · " + outside.join(", ")));
      } else {
        for (const leaf of rows(node.treeLeaves)) {
          if (leaf.pathKeys?.length !== node.arguments?.length) continue;
          const row = item();
          row.append(el("small", "", condition(node, leaf)));
          if (leaf.ownershipStatus === "directReciprocalChild" && node.childIds.includes(leaf.audioNodeId)) {
            row.append(navigate(leaf.audioNodeId));
            segment(leaf.audioNodeId, row);
          } else row.append(el("span", "", leaf.audioNodeId + " · " + leaf.ownershipStatus));
        }
      }
      if (rules.length) heading(tr("Transition rules", "过渡规则") + " · " + rules.length);
      rules.forEach((rule, i) => {
        const row = item();
        const pair = el("div");
        pair.append("#" + (i + 1) + "  ");
        endpoints(rule.sourceIds, pair);
        pair.append(" → ");
        endpoints(rule.destinationIds, pair);
        row.append(pair);
        timings(row, rule.settings);
        if (rule.transitionSegmentId != null) {
          row.append(el("strong", "", tr("Transition segment ", "过渡片段 ") + rule.transitionSegmentId));
          segment(rule.transitionSegmentId, row);
        }
      });
    };
    function update(preferred) {
      if (!cache.has(source.value)) cache.set(source.value, indexBank(banks[Number(source.value)], rows(record.media)));
      bank = cache.get(source.value);
      const term = input.value.trim().toLowerCase();
      const matches = bank.choices.filter(({ node, rules, search }) => {
        if (term && !search.includes(term)) return false;
        switch (mode.value) {
          case "1": return node.objectType === 13;
          case "2": return node.objectType === 12;
          case "3": return rules.some(rule => rule.transitionSegmentId != null);
          case "4": return rows(node.playlistItems).some(slot => /random/i.test(slot.selectionTypeLabel));
          case "5": return rows(node.playlistItems).filter(slot => slot.segmentId).length > 1;
          default: return true;
        }
      });
      list.replaceChildren(...matches.map(({ node, k, rules }) =>
        new Option(describe(node) + " · " + rules.length + tr(" rules", " 条规则"), k)));
      list.disabled = !matches.length;
      const exact = matches.find(x => String(x.node.objectId) === term ||
        "0x" + x.node.objectId.toString(16).padStart(8, "0") === term);
      if (preferred && matches.some(x => x.k === preferred)) list.value = preferred;
      else if (exact) list.value = exact.k;
      else if (term && mode.value === "0") {
        // A media or track hit usually has several ancestor switches. Open
        // the playlist first so typing a prefix doesn't draw a whole bank.
        const playlist = matches.find(x => x.node.objectType === 13);
        if (playlist) list.value = playlist.k;
      } else if (!term && mode.value === "0") {
        const example = matches.find(x => x.node.objectType === 13 && x.rules.some(r => r.transitionSegmentId));
        if (example) list.value = example.k;
      }
      notice.textContent = matches.length + " / " + bank.choices.length;
      draw();
    }
    input.oninput = () => update();
    mode.onchange = () => update();
    source.onchange = () => update(list.value);
    list.onchange = draw;
    box.ontoggle = () => {
      if (box.open && !bank) update();
      if (!box.open) for (const audio of view.querySelectorAll("audio")) audio.pause();
    };
    return box;
  };
})();
