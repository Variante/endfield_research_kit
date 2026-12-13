// Map-owned World Atlas enrichment, 6-category smart layer pills, Map Content
// Directory lens, and semantic Story / Document / Trigger / Item inspector cards.
// Consumes `webui/data/map_recovery/atlas/{index,<levelId>}.json` while keeping
// strict `maps/<levelId>.json` payloads and evidence tiers explicit.
(() => {
  const W = (window.WebUI = window.WebUI || {});
  const esc = (v) => (W.escapeHtml ? W.escapeHtml(v) : String(v ?? ""));
  const BASE = "data/map_recovery/atlas/";
  const SCHEMA = "endfield.webui.map-atlas.v1";

  const store = {
    index: null,
    shards: new Map(), // levelId -> shard object
    pending: new Map(),
    audioCache: new Map(), // convKey -> Map<lineId, audioUrl>
    error: "",
    serial: 0,
  };

  const zh = () =>
    String(window.WEBUI_UI_LOCALE || document.documentElement.lang || "zh")
      .toLowerCase()
      .startsWith("zh");
  const tr = (en, cn) => (zh() ? cn : en);
  const locText = (obj, fallback = "") => {
    if (!obj) return fallback;
    if (typeof obj === "string") return obj;
    return (zh() ? obj.zh || obj.en : obj.en || obj.zh) || fallback;
  };

  const GROUPS = [
    {
      id: "story_trigger",
      color: "#c8410f",
      zh: "剧情与触发",
      en: "Story & Triggers",
      kinds: ["trigger", "waypoint", "story"],
      excludeSubKinds: ["atmospheric_npc_cluster"],
    },
    {
      id: "lore_doc",
      color: "#a03c86",
      zh: "文献与环境语音",
      en: "Docs & World Lore",
      kinds: ["narrative", "story"],
      extraSubKinds: [["device", "reading_terminal"], ["device", "scan_trace"], ["story", "atmospheric_npc_cluster"]],
    },
    {
      id: "npc",
      color: "#4d8a1f",
      zh: "角色与 NPC",
      en: "Characters & NPCs",
      kinds: ["npc"],
    },
    {
      id: "travel_facility",
      color: "#2b6cb0",
      zh: "通行与基建",
      en: "Travel & Facilities",
      kinds: ["travel", "spawn"],
      extraSubKinds: [
        ["device", "power_supply"],
        ["device", "power_pole"],
        ["device", "protocol_core"],
        ["device", "logistics"],
        ["device", "gas_core"],
        ["device", "gas_device"],
        ["device", "shop"],
        ["device", "depot"],
        ["device", "dungeon_entry"],
      ],
    },
    {
      id: "device",
      color: "#a2660a",
      zh: "机关与交互设备",
      en: "Devices & Puzzles",
      kinds: ["device"],
    },
    {
      id: "item_combat",
      color: "#8a7b1f",
      zh: "宝箱、采集与敌人",
      en: "Chests, Resources & Enemies",
      kinds: ["collectible", "enemy"],
      extraSubKinds: [["scenery", "doodad"]],
    },
  ];

  const DOC_KIND_LABELS = {
    prts_document: () => tr("PRTS Document", "PRTS 档案文献"),
    reading_terminal: () => tr("Reading Terminal", "终端记录"),
    reading_popup: () => tr("Reading Popup", "阅读弹窗"),
    narrative_note: () => tr("Field Note", "调查笔记"),
    narrative_chip: () => tr("Audio / Narrative Chip", "叙事芯片 / 录音"),
    world_text: () => tr("World Investigation", "场景调查文本"),
  };

  async function fetchDoc(relPath) {
    const response = await fetch(BASE + relPath, { cache: "no-store" });
    if (!response.ok) throw new Error(`${response.status} ${relPath}`);
    const payload = await response.json();
    if (payload?.schema !== SCHEMA) {
      throw new Error(tr("Unsupported map-atlas schema", "地图图鉴侧车版本不兼容"));
    }
    return payload;
  }

  async function ensureShard(descriptor) {
    if (store.shards.has(descriptor.levelId)) {
      return store.shards.get(descriptor.levelId);
    }
    if (!store.pending.has(descriptor.levelId)) {
      const p = fetchDoc(descriptor.path)
        .then((val) => {
          store.shards.set(descriptor.levelId, val);
          store.pending.delete(descriptor.levelId);
          return val;
        })
        .catch((err) => {
          store.pending.delete(descriptor.levelId);
          throw err;
        });
      store.pending.set(descriptor.levelId, p);
    }
    return store.pending.get(descriptor.levelId);
  }

  async function load(levelIds) {
    const req = ++store.serial;
    store.error = "";
    try {
      const index = store.index || (await fetchDoc("index.json"));
      if (req !== store.serial) return false;
      store.index = index;
      const wanted = new Set((levelIds || []).filter(Boolean));
      const descriptors = (index.levels || []).filter((row) => wanted.has(row.levelId));
      await Promise.all(descriptors.map(ensureShard));
      return req === store.serial;
    } catch (err) {
      if (req !== store.serial) return false;
      store.error = String(err?.message || err);
      return false;
    }
  }

  function getNodeEnrichment(levelId, identity) {
    const shard = store.shards.get(levelId);
    return shard?.nodes?.[identity] || null;
  }

  function getPolylines(levelIds) {
    const out = [];
    for (const lvl of levelIds || []) {
      const shard = store.shards.get(lvl);
      for (const pl of shard?.polylines || []) {
        out.push({ ...pl, levelId: lvl });
      }
    }
    return out;
  }

  function getSceneCollectables(levelIds) {
    const seen = new Set();
    const out = [];
    for (const lvl of levelIds || []) {
      const shard = store.shards.get(lvl);
      for (const item of shard?.sceneCollectables || []) {
        const key = `${locText(item.label)}|${item.iconHref || ""}`;
        if (!seen.has(key) && locText(item.label)) {
          seen.add(key);
          out.push(item);
        }
      }
    }
    return out;
  }

  /**
   * Attach Atlas sidecar fields onto merged markers in-place without mutating
   * the cached raw `maps/<levelId>.json` payloads.
   */
  function hydrateMarkers(markers, defaultLevelId) {
    if (!Array.isArray(markers)) return markers;
    return markers.map((mk, idx) => {
      const lvl = mk.levelId || defaultLevelId || "";
      const idKey = mk.identity || `idx:${idx}`;
      const info = getNodeEnrichment(lvl, idKey);
      if (!info) return mk;

      const extraFiles = [...(mk.relatedFiles || [])];
      const extraSceneKeys = new Set(mk.sceneKeys || []);
      for (const st of info.stories || []) {
        if (st.key) extraSceneKeys.add(st.key);
        if (st.convPath && !extraFiles.some((f) => f.path === st.convPath)) {
          extraFiles.unshift({
            path: st.convPath,
            href: `/${String(st.convHref || "").replace(/^\/+/, "")}`,
            relation: st.evidence === "exact" ? "story_exact_atlas" : "story_script_context",
            strength: st.evidence === "exact" ? "strong" : "weak",
            note: st.preview || st.key,
          });
        }
      }
      for (const doc of info.documents || []) {
        if (doc.contentKey) extraSceneKeys.add(doc.contentKey);
        if (doc.convHref && !extraFiles.some((f) => f.href === `/${doc.convHref}`)) {
          const path = `webui/${String(doc.convHref).replace(/^\/+/, "")}`;
          extraFiles.unshift({
            path,
            href: `/${String(doc.convHref).replace(/^\/+/, "")}`,
            relation: "story_document",
            strength: "strong",
            note: locText(doc.title, doc.id),
          });
        }
      }

      return {
        ...mk,
        atlas: info,
        triggerShape: mk.triggerShape || info.shape || null,
        sceneKeys: [...extraSceneKeys],
        storyCount: Math.max(Number(mk.storyCount || 0), extraSceneKeys.size),
        relatedFiles: extraFiles,
      };
    });
  }

  function curatedDefaultSelection(mapData) {
    const kinds = new Set();
    const subKinds = new Set();
    const facets = mapData?.facets?.kinds || {};
    // Show all meaningful world items, chests, ore veins, plants/doodads, collectibles,
    // devices, ziplines, NPCs, documents, and enemies by default; hide only diagnostic empty slots.
    const skipKinds = new Set(["empty_slot", "script_target_candidate"]);
    const totalMarkers = Object.values(facets).reduce((acc, r) => acc + Number(r?.count || 0), 0);
    for (const [kind, kinfo] of Object.entries(facets)) {
      if (skipKinds.has(kind)) continue;
      const subs = Object.keys(kinfo?.subKinds || {});
      let added = false;
      for (const sub of subs) {
        if (sub === "stain" || sub === "footprint") continue;
        subKinds.add(sub);
        added = true;
      }
      if (added || !subs.length) kinds.add(kind);
    }
    return { kinds, subKinds, showQuests: totalMarkers <= 900 };
  }

  function groupPairsForMap(mapData, state = null) {
    const facets = mapData?.facets?.kinds || {};
    const missionId = state?.mission || "";
    const showWorldItems = state?.showWorldItems !== false;
    const scope = state?.activeMissionScope instanceof Set ? state.activeMissionScope : null;
    const isWorldFreeRoam = missionId === "__world__";
    const isNamedMission = Boolean(missionId && !isWorldFreeRoam && scope && scope.size > 0);
    const scopedMarkers = (isWorldFreeRoam || isNamedMission)
      ? (mapData?.markers || []).filter((mk) => {
          const ms = [...(mk.missions || []), ...(mk.missionContexts || [])];
          if (isWorldFreeRoam) return ms.length === 0;
          if (ms.some((m) => scope.has(m))) return true;
          return showWorldItems && ms.length === 0 && !["story", "trigger", "waypoint"].includes(mk.kind);
        })
      : null;
    const scopedCounts = new Map();
    if (scopedMarkers) {
      for (const mk of scopedMarkers) {
        const key = `${mk.kind}:${mk.subKind || mk.kind}`;
        scopedCounts.set(key, (scopedCounts.get(key) || 0) + 1);
      }
    }

    return GROUPS.map((grp) => {
      const pairs = [];
      let total = 0;
      for (const [kind, kinfo] of Object.entries(facets)) {
        for (const [sub, sinfo] of Object.entries(kinfo?.subKinds || {})) {
          let match = false;
          if (grp.extraSubKinds?.some(([k, s]) => k === kind && s === sub)) {
            match = true;
          } else if (grp.kinds.includes(kind)) {
            if (grp.excludeSubKinds?.includes(sub)) match = false;
            else if (
              grp.id === "device" &&
              GROUPS.some((other) => other.id !== "device" && other.extraSubKinds?.some(([k, s]) => k === kind && s === sub))
            ) {
              match = false;
            } else {
              match = true;
            }
          }
          if (match) {
            const cnt = scopedMarkers ? (scopedCounts.get(`${kind}:${sub}`) || 0) : Number(sinfo?.count || 0);
            if (scopedMarkers && cnt === 0) continue;
            pairs.push([kind, sub]);
            total += cnt;
          }
        }
      }
      if (grp.id === "story_trigger") {
        if (isWorldFreeRoam) {
          /* no quest points in missionless world mode */
        } else if (isNamedMission) {
          total += (mapData?.questPoints || []).filter((qp) => (qp.missions || []).some((m) => scope.has(m))).length;
        } else {
          total += Number((mapData?.questPoints || []).length);
        }
      }
      return { ...grp, pairs, total };
    }).filter((g) => g.total > 0);
  }

  function groupPillsHtml(mapData, state) {
    const groups = groupPairsForMap(mapData, state);
    if (!groups.length) return "";
    return `<div class="mr-atlas-pills" role="group" aria-label="${esc(tr("World Atlas Categories", "全图分类速选"))}">
      ${groups
        .map((grp) => {
          const activePairs = grp.pairs.filter(([k, s]) => state.kinds.has(k) && state.subKinds.has(s)).length;
          const questActive = grp.id === "story_trigger" && state.showQuests && (mapData?.questPoints || []).length > 0;
          const allOn = (grp.pairs.length ? activePairs === grp.pairs.length : true) && (grp.id !== "story_trigger" || !(mapData?.questPoints || []).length || state.showQuests);
          const someOn = activePairs > 0 || questActive;
          return `<button type="button" class="mr-atlas-pill${allOn ? " is-active" : someOn ? " is-partial" : ""}" data-atlas-group="${esc(grp.id)}" style="--pill-color:${esc(grp.color)}" aria-pressed="${someOn ? "true" : "false"}">
            <span class="mr-atlas-pill-dot"></span>
            <span class="mr-atlas-pill-name">${esc(zh() ? grp.zh : grp.en)}</span>
            <b class="mr-atlas-pill-count">${grp.total.toLocaleString()}</b>
          </button>`;
        })
        .join("")}
    </div>`;
  }

  function toggleGroup(mapData, state, groupId) {
    const groups = groupPairsForMap(mapData, state);
    const grp = groups.find((g) => g.id === groupId);
    if (!grp) return;
    const facets = mapData?.facets?.kinds || {};
    const activePairs = grp.pairs.filter(([k, s]) => state.kinds.has(k) && state.subKinds.has(s)).length;
    const allOn =
      (grp.pairs.length ? activePairs === grp.pairs.length : true) &&
      (grp.id !== "story_trigger" || !(mapData?.questPoints || []).length || state.showQuests);

    if (allOn) {
      for (const [k, s] of grp.pairs) {
        state.subKinds.delete(s);
        const subs = Object.keys(facets[k]?.subKinds || {});
        if (!subs.some((sub) => state.subKinds.has(sub))) state.kinds.delete(k);
      }
      if (grp.id === "story_trigger") state.showQuests = false;
    } else {
      for (const [k, s] of grp.pairs) {
        if (!state.kinds.has(k)) {
          for (const sub of Object.keys(facets[k]?.subKinds || {})) state.subKinds.delete(sub);
        }
        state.kinds.add(k);
        state.subKinds.add(s);
      }
      if (grp.id === "story_trigger" && (mapData?.questPoints || []).length) {
        state.showQuests = true;
      }
    }
  }

  /**
   * Build searchable directory entries across the current map (or stitched region)
   * covering Stories, World Documents, NPCs, Devices, and Chests/Resources.
   */
  function buildDirectoryEntries(mapData, activeLevels, missionScope = null, activeMission = "") {
    const rows = [];
    const seenStoryKeys = new Set();
    const markers = mapData?.markers || [];
    const isWorldFreeRoam = activeMission === "__world__";
    const hasScope = !isWorldFreeRoam && missionScope instanceof Set && missionScope.size > 0;

    for (const mk of markers) {
      const mkMissions = [...(mk.missions || []), ...(mk.missionContexts || [])];
      if (isWorldFreeRoam) {
        if (mkMissions.length > 0) continue;
      } else if (hasScope) {
        if (!mkMissions.some((m) => missionScope.has(m))) continue;
      }
      const nodeId = `m:${mk.levelId || mapData.levelId}:${mk.identity}`;
      const info = mk.atlas || {};
      const title = locText(info.displayLabel) || mk.interactive?.names?.[zh() ? "zh" : "en"] || mk.interactive?.labels?.[zh() ? "zh" : "en"] || mk.label || mk.identity;
      const subtitle = locText(info.subtitle) || mk.detailId || "";
      const pos = mk.position;

      // 1. Documents on marker
      for (const doc of info.documents || []) {
        rows.push({
          uid: `doc:${nodeId}:${doc.id}`,
          tab: "docs",
          badge: DOC_KIND_LABELS[doc.docKind]?.() || tr("Document", "文献"),
          badgeColor: "#a03c86",
          title: locText(doc.title, doc.id),
          subtitle: doc.preview || locText(doc.subtitle) || doc.id,
          meta: `${mk.levelId || mapData.levelId} · X ${Number(pos?.x || 0).toFixed(0)}, Z ${Number(pos?.z || 0).toFixed(0)}${doc.hasVoice ? ` · ${tr("Voice", "含语音")}` : ""}`,
          nodeId,
          markerKind: mk.kind,
          markerSubKind: mk.subKind,
          position: pos,
          convHref: doc.convHref ? `/${String(doc.convHref).replace(/^\/+/, "")}` : "",
          storyHref: doc.storyHref || "",
          search: `${locText(doc.title)} ${doc.id} ${doc.contentKey || ""} ${doc.preview || ""} ${mk.detailId || ""}`.toLowerCase(),
        });
        if (doc.contentKey) seenStoryKeys.add(doc.contentKey);
      }

      // 2. Stories / Triggers on marker
      if ((info.stories || []).length || mk.kind === "trigger") {
        if ((info.stories || []).length) {
          for (const st of info.stories) {
            if (hasScope && st.missionId && !missionScope.has(st.missionId)) continue;
            seenStoryKeys.add(st.key);
            const spk = (st.speakers || []).join(" / ");
            rows.push({
              uid: `story:${nodeId}:${st.key}`,
              tab: "stories",
              badge: st.kind === "cutscene" ? tr("Cutscene", "过场") : st.kind === "radio" ? tr("Radio", "通讯") : st.kind === "env" ? tr("Ambient", "环境") : tr("Dialog", "对话"),
              badgeColor: "#c8410f",
              title: `${st.key}${st.missionId ? ` · ${st.missionId}` : ""}`,
              subtitle: `${spk ? `${spk}: ` : ""}${st.preview || title}`,
              meta: `${locText(info.triggerRule?.when) || subtitle || mk.subKind}${st.hasVoice ? ` · 🔊 ${tr("Voice", "语音")}` : ""} · ${st.lineCount || 0} ${tr("lines", "行")}`,
              nodeId,
              markerKind: mk.kind,
              markerSubKind: mk.subKind,
              position: pos,
              convHref: st.convHref ? `/${String(st.convHref).replace(/^\/+/, "")}` : "",
              storyHref: st.storyHref || "",
              search: `${st.key} ${st.missionId || ""} ${spk} ${st.preview || ""} ${title} ${subtitle}`.toLowerCase(),
            });
          }
        } else if (mk.kind === "trigger") {
          rows.push({
            uid: `trig:${nodeId}`,
            tab: "stories",
            badge: tr("Trigger Zone", "触发区域"),
            badgeColor: "#7759a8",
            title,
            subtitle,
            meta: `X ${Number(pos?.x || 0).toFixed(1)}, Z ${Number(pos?.z || 0).toFixed(1)}`,
            nodeId,
            markerKind: mk.kind,
            markerSubKind: mk.subKind,
            position: pos,
            convHref: "",
            storyHref: "",
            search: `${title} ${subtitle} ${mk.identity} ${mk.detailId || ""}`.toLowerCase(),
          });
        }
      }

      // 3. NPCs
      if (mk.kind === "npc" || info.categoryGroup === "npc") {
        rows.push({
          uid: `npc:${nodeId}`,
          tab: "npcs",
          badge: "NPC",
          badgeColor: "#4d8a1f",
          title,
          subtitle: `${(mk.missions || []).join(", ") || mk.detailId || ""}`,
          meta: `X ${Number(pos?.x || 0).toFixed(0)}, Z ${Number(pos?.z || 0).toFixed(0)}${info.stories?.length ? ` · ${info.stories.length} ${tr("dialogues", "段对话")}` : ""}`,
          nodeId,
          markerKind: mk.kind,
          markerSubKind: mk.subKind,
          position: pos,
          convHref: info.stories?.[0]?.convHref ? `/${info.stories[0].convHref.replace(/^\/+/, "")}` : "",
          storyHref: info.character?.characterHref || "",
          search: `${title} ${mk.label || ""} ${mk.detailId || ""} ${(mk.missions || []).join(" ")}`.toLowerCase(),
        });
      }

      // 4. Items / Chests / Ore Veins
      if (mk.kind === "collectible" || (info.items && info.items.length) || info.categoryGroup === "item_combat") {
        if (mk.kind !== "enemy") {
          const itemNames = (info.items || []).map((it) => locText(it.name)).join("、");
          rows.push({
            uid: `item:${nodeId}`,
            tab: "items",
            badge: mk.subKind === "chest" ? tr("Chest", "宝箱") : mk.subKind === "shards" ? tr("Shard", "碎片") : tr("Resource", "采集/矿脉"),
            badgeColor: "#8a7b1f",
            title: title,
            subtitle: itemNames || subtitle || mk.detailId || "",
            iconHref: info.iconHref || "",
            meta: `X ${Number(pos?.x || 0).toFixed(0)}, Z ${Number(pos?.z || 0).toFixed(0)}`,
            nodeId,
            markerKind: mk.kind,
            markerSubKind: mk.subKind,
            position: pos,
            convHref: "",
            storyHref: info.items?.[0]?.gameplayHref || "",
            search: `${title} ${itemNames} ${subtitle} ${mk.detailId || ""}`.toLowerCase(),
          });
        }
      }

      // 5. Devices & Travel Facilities
      if (["device", "travel"].includes(mk.kind) && info.categoryGroup !== "lore_doc" && info.categoryGroup !== "npc") {
        rows.push({
          uid: `dev:${nodeId}`,
          tab: "devices",
          badge: mk.kind === "travel" ? tr("Travel", "通行") : tr("Device", "机关设施"),
          badgeColor: mk.kind === "travel" ? "#2b6cb0" : "#a2660a",
          title,
          subtitle: subtitle || mk.detailId || "",
          iconHref: info.iconHref || "",
          meta: `X ${Number(pos?.x || 0).toFixed(0)}, Z ${Number(pos?.z || 0).toFixed(0)}`,
          nodeId,
          markerKind: mk.kind,
          markerSubKind: mk.subKind,
          position: pos,
          convHref: "",
          storyHref: "",
          search: `${title} ${subtitle} ${mk.detailId || ""} ${mk.subKind || ""}`.toLowerCase(),
        });
      }
    }

    // Also include Mission Story Flow steps not already on direct markers (e.g. script_envelope & non_spatial HUD/SNS)
    if (!isWorldFreeRoam && W.mapStoryFlow?.missionsForLevels) {
      const flowMissions = W.mapStoryFlow.missionsForLevels(activeLevels);
      for (const mid of Object.keys(flowMissions)) {
        if (hasScope && !missionScope.has(mid)) continue;
        const flow = W.mapStoryFlow.resolveMissionFlow(mid, new Set([mid]), activeLevels);
        for (const step of flow?.steps || []) {
          if (seenStoryKeys.has(step.key) || step.placementTier === "cross_level") continue;
          seenStoryKeys.add(step.key);
          rows.push({
            uid: `flowstep:${mid}:${step.key}`,
            tab: "stories",
            badge: step.placementTier === "non_spatial" ? tr("HUD / SNS", "非空间剧情") : tr("Mission Flow", "任务剧情"),
            badgeColor: step.placementTier === "non_spatial" ? "#6f7780" : "#b75d12",
            title: `${step.key} · ${mid}`,
            subtitle: step.preview || step.title || step.key,
            meta: `${W.mapStoryFlow.tierLabel(step.placementTier)} · #${step.step}`,
            nodeId: step.stopId || "",
            flowMissionId: mid,
            position: step.position || null,
            convHref: step.convHref ? `/${String(step.convHref).replace(/^\/+/, "")}` : "",
            storyHref: step.storyHref || "",
            search: `${step.key} ${mid} ${step.preview || ""} ${step.title || ""}`.toLowerCase(),
          });
        }
      }
    }

    return rows;
  }

  function directoryHtml(entries, dirState) {
    const tab = dirState.tab || "stories";
    const q = String(dirState.query || "").trim().toLowerCase();
    const counts = { all: entries.length, stories: 0, docs: 0, npcs: 0, items: 0, devices: 0 };
    for (const r of entries) {
      if (counts[r.tab] !== undefined) counts[r.tab] += 1;
    }
    const filtered = entries.filter(
      (r) => (tab === "all" || r.tab === tab) && (!q || r.search.includes(q)),
    );
    const limit = dirState.limit || 120;
    const shown = filtered.slice(0, limit);

    const tabs = [
      ["stories", tr("Stories", "剧情触发"), counts.stories],
      ["docs", tr("Docs", "文献档案"), counts.docs],
      ["npcs", "NPC", counts.npcs],
      ["items", tr("Items", "宝箱采集"), counts.items],
      ["devices", tr("Devices", "机关设施"), counts.devices],
      ["all", tr("All", "全部"), counts.all],
    ];

    return `<section class="mr-directory">
      <div class="mr-dir-search-row">
        <input type="search" class="mr-dir-search" data-map-dir-search value="${esc(dirState.query || "")}" placeholder="${esc(tr("Search stories, docs, NPCs, items, devices…", "搜索本图对白、文献、NPC、宝箱矿产、机关或 ID…"))}" aria-label="${esc(tr("Search map directory", "搜索本图目录"))}">
      </div>
      <div class="mr-dir-tabs" role="tablist">
        ${tabs
          .map(
            ([id, label, count]) =>
              `<button type="button" class="mr-dir-tab${tab === id ? " is-active" : ""}" data-map-dir-tab="${id}" role="tab" aria-selected="${tab === id ? "true" : "false"}">${esc(label)} <b>${count}</b></button>`,
          )
          .join("")}
      </div>
      <div class="mr-dir-meta">${esc(tr(`Showing ${shown.length} of ${filtered.length}`, `显示 ${shown.length} / ${filtered.length} 条`))}</div>
      <div class="mr-dir-list">
        ${
          shown.length
            ? shown
                .map(
                  (r) => `<div class="mr-dir-item${dirState.activeUid === r.uid ? " is-active" : ""}">
                  <button type="button" class="mr-dir-pick" data-dir-uid="${esc(r.uid)}" data-dir-node="${esc(r.nodeId || "")}" data-dir-kind="${esc(r.markerKind || "")}" data-dir-subkind="${esc(r.markerSubKind || "")}" data-dir-mission="${esc(r.flowMissionId || "")}" data-dir-conv="${esc(r.convHref || "")}">
                    <div class="mr-dir-item-top">
                      ${r.iconHref ? `<img class="mr-dir-icon" src="${esc(r.iconHref)}" alt="" loading="lazy">` : ""}
                      <span class="mr-dir-badge" style="--dir-color:${esc(r.badgeColor)}">${esc(r.badge)}</span>
                      <b class="mr-dir-title">${esc(r.title)}</b>
                    </div>
                    ${r.subtitle ? `<p class="mr-dir-sub">${esc(r.subtitle)}</p>` : ""}
                    <span class="mr-dir-foot">${esc(r.meta)}</span>
                  </button>
                  ${r.storyHref ? `<a class="mr-dir-ext" href="${esc(r.storyHref)}" title="${esc(tr("Open linked page", "打开关联页面"))}">↗</a>` : ""}
                </div>`,
                )
                .join("")
            : `<p class="mr-note">${esc(tr("No matching entries on this map.", "当前地图没有匹配的内容。"))}</p>`
        }
        ${
          filtered.length > shown.length
            ? `<button type="button" class="mr-dir-more" data-map-dir-more>${esc(tr(`Load more (${filtered.length - shown.length} remaining)`, `加载更多（剩余 ${filtered.length - shown.length} 条）`))}</button>`
            : ""
        }
      </div>
    </section>`;
  }

  /**
   * Render rich semantic cards inside the Right Inspector Drawer for any pinned
   * or hovered marker / flow_stop node.
   */
  function inspectorCardsHtml(node, activeFileHref = "") {
    if (!node) return "";
    const info = node.atlas || {};
    const blocks = [];

    // 1. Trigger Rule Card (When -> Guard -> Fired Actions)
    if (info.triggerRule) {
      const trRule = info.triggerRule;
      const shapeTxt = locText(trRule.shapeSummary);
      const limitTxt =
        Number.isInteger(trRule.triggerCountLimit) && trRule.triggerCountLimit > 0
          ? tr(`Max triggers: ${trRule.triggerCountLimit}`, `触发次数上限: ${trRule.triggerCountLimit}`)
          : "";
      const metaPills = [shapeTxt, trRule.slotId ? `Slot #${trRule.slotId}` : "", limitTxt]
        .filter(Boolean)
        .map((m) => `<span class="mr-trig-pill">${esc(m)}</span>`)
        .join("");
      const actRows = (trRule.actions || [])
        .map((act) => {
          const href = act.convHref ? `/${String(act.convHref).replace(/^\/+/, "")}` : "";
          const active = href && href === activeFileHref;
          return `<div class="mr-trig-act${active ? " is-active" : ""}">
            ${
              href
                ? `<button type="button" class="mr-trig-act-btn" data-map-file="${esc(href)}" data-map-file-path="webui${esc(href)}">
                    <span class="mr-trig-verb">${esc(act.actionName || "Play")}</span>
                    <code>${esc(act.storyKey)}</code>
                    ${act.preview ? `<small>${esc(act.preview)}</small>` : ""}
                  </button>`
                : `<span><span class="mr-trig-verb">${esc(act.actionName || "Action")}</span> <code>${esc(act.storyKey)}</code></span>`
            }
            ${act.storyHref ? `<a class="mr-story-link" href="${esc(act.storyHref)}">${esc(tr("Story", "剧情页"))}</a>` : ""}
          </div>`;
        })
        .join("");

      blocks.push(`<section class="mr-rich-card mr-rich-trigger">
        <div class="mr-rich-head">
          <span class="mr-rich-kicker">${esc(tr("Event Trigger", "事件触发机制"))}</span>
          <span class="mr-evidence-pill is-${esc(trRule.evidence || "exact")}">${esc(trRule.evidence === "exact" ? tr("Exact", "精确") : tr("Conditional", "条件"))}</span>
        </div>
        <div class="mr-trig-when"><b>${esc(locText(trRule.when, trRule.eventName))}</b> ${metaPills}</div>
        ${actRows ? `<div class="mr-trig-actions">${actRows}</div>` : ""}
      </section>`);
    }

    // 2. Character / NPC Card
    if (info.character && (info.character.characterId || locText(info.character.name))) {
      const ch = info.character;
      blocks.push(`<section class="mr-rich-card mr-rich-char">
        <div class="mr-rich-head">
          <span class="mr-rich-kicker">${esc(tr("Character / NPC", "关联角色身份"))}</span>
          ${ch.characterHref ? `<a class="mr-story-link" href="${esc(ch.characterHref)}">${esc(tr("Open in Characters ↗", "在人物页查看 ↗"))}</a>` : ""}
        </div>
        <div class="mr-char-row">
          <b>${esc(locText(ch.name, ch.characterId))}</b>
          ${ch.characterId ? `<code>${esc(ch.characterId)}</code>` : ""}
        </div>
      </section>`);
    }

    // 3. World Documents & Readables Card
    if ((info.documents || []).length) {
      const docItems = info.documents
        .map((doc) => {
          const href = doc.convHref ? `/${String(doc.convHref).replace(/^\/+/, "")}` : "";
          const active = href && href === activeFileHref;
          const inlineBody = doc.inlineText ? locText(doc.inlineText) : "";
          return `<div class="mr-doc-card${active ? " is-active" : ""}">
            <div class="mr-doc-top">
              <span class="mr-doc-badge">${esc(DOC_KIND_LABELS[doc.docKind]?.() || doc.docKind)}</span>
              <b>${esc(locText(doc.title, doc.id))}</b>
              ${doc.hasVoice ? `<span class="mr-voice-pill">🔊 ${esc(tr("Voice", "语音"))}</span>` : ""}
            </div>
            ${locText(doc.subtitle) ? `<p class="mr-doc-sub">${esc(locText(doc.subtitle))}</p>` : ""}
            ${inlineBody ? `<div class="mr-doc-inline">${esc(inlineBody)}</div>` : doc.preview ? `<p class="mr-doc-preview">${esc(doc.preview)}</p>` : ""}
            <div class="mr-doc-actions">
              ${href ? `<button type="button" class="mr-inline-read-btn" data-map-file="${esc(href)}" data-map-file-path="webui${esc(href)}">${esc(active ? tr("Reading below", "正在下方阅读") : tr("Read full text", "展开全文"))}</button>` : ""}
              ${doc.storyHref ? `<a class="mr-story-link" href="${esc(doc.storyHref)}">${esc(tr("Open in Story ↗", "剧情页打开 ↗"))}</a>` : ""}
            </div>
          </div>`;
        })
        .join("");
      blocks.push(`<section class="mr-rich-card mr-rich-docs">
        <div class="mr-rich-head"><span class="mr-rich-kicker">${esc(tr("World Documents & Notes", "可读文献与调查记录"))} (${info.documents.length})</span></div>
        ${docItems}
      </section>`);
    }

    // 4. Linked Stories List (for Markers or Flow Stops!)
    const stories = node.type === "flow_stop"
      ? (node.stories || []).map((s) => ({
          key: s.key,
          kind: s.kind,
          preview: s.preview || s.title || "",
          convHref: s.convHref,
          storyHref: s.storyHref,
          step: s.step,
          tier: s.placementTier,
        }))
      : info.stories || [];
    if (stories.length) {
      const sRows = stories
        .map((st) => {
          const href = st.convHref ? `/${String(st.convHref).replace(/^\/+/, "")}` : "";
          const active = href && href === activeFileHref;
          const spk = (st.speakers || []).join("、");
          return `<div class="mr-story-card${active ? " is-active" : ""}">
            <button type="button" class="mr-story-card-btn" ${href ? `data-map-file="${esc(href)}" data-map-file-path="webui${esc(href)}"` : ""}>
              <div class="mr-story-card-top">
                ${st.step ? `<span class="mr-flow-step-num">#${st.step}</span>` : ""}
                <code>${esc(st.key)}</code>
                <span class="mr-story-kind-tag">${esc(st.kind || "dlg")}</span>
                ${st.hasVoice ? `<span class="mr-voice-pill">🔊</span>` : ""}
                ${st.lineCount ? `<small>${st.lineCount} ${esc(tr("lines", "行"))}</small>` : ""}
              </div>
              ${spk ? `<div class="mr-story-speakers">${esc(spk)}</div>` : ""}
              ${st.preview ? `<p class="mr-story-preview">${esc(st.preview)}</p>` : ""}
            </button>
            ${st.storyHref ? `<a class="mr-story-link" href="${esc(st.storyHref)}" title="${esc(tr("Open in Story", "在剧情页打开"))}">↗</a>` : ""}
          </div>`;
        })
        .join("");
      blocks.push(`<section class="mr-rich-card mr-rich-stories">
        <div class="mr-rich-head"><span class="mr-rich-kicker">${esc(tr("Triggered Conversations & Scenes", "触发剧情与对话"))} (${stories.length})</span></div>
        <div class="mr-story-card-list">${sRows}</div>
      </section>`);
    }

    // 5. Items / Resource Drops Card
    if ((info.items || []).length) {
      const itemCards = info.items
        .map(
          (it) => `<a class="mr-item-chip rarity-${Number(it.rarity || 0)}" href="${esc(it.gameplayHref || "#gameplay")}">
            ${it.iconHref ? `<img src="${esc(it.iconHref)}" alt="" loading="lazy">` : ""}
            <span><b>${esc(locText(it.name, it.itemId))}</b>${it.rarity ? `<small>★${it.rarity}</small>` : ""}</span>
          </a>`,
        )
        .join("");
      blocks.push(`<section class="mr-rich-card mr-rich-items">
        <div class="mr-rich-head"><span class="mr-rich-kicker">${esc(tr("Items & Resource Yields", "关联物品与产出"))}</span></div>
        <div class="mr-item-chips">${itemCards}</div>
      </section>`);
    }

    return blocks.join("");
  }

  /**
   * Fetch optional Audio voice sidecar for a Story conversation key so inline
   * dialogue lines in the Map drawer can play voice lines directly.
   */
  async function loadConvAudioMap(convKey, lang = "CN") {
    const cacheKey = `${lang}:${convKey}`;
    if (store.audioCache.has(cacheKey)) return store.audioCache.get(cacheKey);
    const result = { byLineId: new Map(), byIndexAndId: new Map(), sceneAudio: [] };
    store.audioCache.set(cacheKey, result);
    if (!convKey || /^(?:text|sns|doc|mail)_/i.test(String(convKey))) {
      return result;
    }
    try {
      const res = await fetch(`data/lang/${encodeURIComponent(lang)}/audio/conv/${encodeURIComponent(convKey)}.json`, {
        cache: "force-cache",
      });
      if (!res.ok) return result;
      const data = await res.json();
      for (const row of data?.lines || []) {
        const lid = row?.id || row?.lineId;
        const src = row?.audioSrc || row?.src;
        if (lid && src) {
          result.byLineId.set(String(lid), String(src));
          if (Number.isInteger(row.index)) result.byIndexAndId.set(`${row.index}:${lid}`, String(src));
        }
      }
      for (const row of data?.cutscene?.audioFiles || []) {
        if (row?.src) result.sceneAudio.push({ id: row.id || "audio", src: String(row.src) });
      }
    } catch {
      /* optional voice sidecar */
    }
    return result;
  }

  W.mapAtlas = {
    load,
    hydrateMarkers,
    getNodeEnrichment,
    getPolylines,
    getSceneCollectables,
    curatedDefaultSelection,
    groupPillsHtml,
    toggleGroup,
    buildDirectoryEntries,
    directoryHtml,
    inspectorCardsHtml,
    loadConvAudioMap,
    locText,
  };
})();
