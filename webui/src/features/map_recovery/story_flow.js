// Map-owned opt-in Mission Story Flow overlay and step-by-step walkthrough rail.
// Consumes `webui/data/map_recovery/story_flow/{index,<levelId>}.json` while
// keeping exact marker placements, conditional LevelScript envelopes, quest/chain
// anchors, cross-map portals, and non-spatial HUD/SNS beats visually distinct.
(() => {
  const W = (window.WebUI = window.WebUI || {});
  const esc = (v) => (W.escapeHtml ? W.escapeHtml(v) : String(v ?? ""));
  const BASE = "data/map_recovery/story_flow/";
  const SCHEMA = "endfield.webui.map-story-flow.v1";

  const store = {
    index: null,
    shards: new Map(), // levelId -> Promise<shard> | shard
    loadedLevels: new Set(),
    error: "",
    serial: 0,
  };

  const zh = () =>
    String(window.WEBUI_UI_LOCALE || document.documentElement.lang || "zh")
      .toLowerCase()
      .startsWith("zh");
  const tr = (en, cn) => (zh() ? cn : en);

  const TIER_COLORS = {
    exact: "#c8410f",
    script_envelope: "#b75d12",
    quest_anchor: "#2f7d4f",
    chained_anchor: "#7759a8",
    cross_level: "#2b6cb0",
    non_spatial: "#6f7780",
  };

  const tierLabel = (tier) =>
    ({
      exact: tr("Exact trigger", "精确触发"),
      script_envelope: tr("Script envelope (conditional)", "脚本范围（条件）"),
      quest_anchor: tr("Quest anchor (conditional)", "任务锚点（条件）"),
      chained_anchor: tr("Chained continuation", "同地串联"),
      cross_level: tr("Other map", "跨地图"),
      non_spatial: tr("HUD / non-spatial", "非空间 / 界面"),
    })[tier] || tier;

  const shortTierBadge = (tier) =>
    ({
      exact: tr("Exact", "精确"),
      script_envelope: tr("Script zone", "脚本区"),
      quest_anchor: tr("Quest", "任务点"),
      chained_anchor: tr("Chain", "串联"),
      cross_level: tr("Cross-map", "跨图"),
      non_spatial: tr("HUD", "界面"),
    })[tier] || tier;

  const kindBadge = (kind) =>
    ({
      cutscene: tr("Cutscene", "过场"),
      dlg: tr("Dialog", "对话"),
      radio: tr("Radio", "通讯"),
      sns: "SNS",
      black: tr("Blackscreen", "黑屏"),
      remotecomm: tr("Comm", "远程通讯"),
      video: tr("Video", "视频"),
      text: tr("Reading", "阅读物"),
    })[kind] || kind;

  async function fetchDoc(relPath) {
    const response = await fetch(BASE + relPath, { cache: "no-store" });
    if (!response.ok) throw new Error(`${response.status} ${relPath}`);
    const payload = await response.json();
    if (payload?.schema !== SCHEMA) {
      throw new Error(tr("Unsupported story-flow schema", "任务剧情流程数据版本不兼容"));
    }
    return payload;
  }

  async function ensureShard(descriptor) {
    if (!store.shards.has(descriptor.levelId)) {
      const pending = fetchDoc(descriptor.path).catch((err) => {
        store.shards.delete(descriptor.levelId);
        throw err;
      });
      store.shards.set(descriptor.levelId, pending);
    }
    return store.shards.get(descriptor.levelId);
  }

  async function load(levelIds) {
    const req = ++store.serial;
    const requested = new Set((levelIds || []).filter(Boolean));
    store.loadedLevels = requested;
    store.error = "";
    try {
      const index = store.index || (await fetchDoc("index.json"));
      if (req !== store.serial) return false;
      store.index = index;
      const descriptors = (index.levels || []).filter((row) => requested.has(row.levelId));
      await Promise.all(descriptors.map(ensureShard));
      if (req !== store.serial) return false;
      return true;
    } catch (err) {
      if (req !== store.serial) return false;
      store.error = String(err?.message || err);
      return false;
    }
  }

  function getLoadedShardSync(levelId) {
    const entry = store.shards.get(levelId);
    return entry && typeof entry.then !== "function" ? entry : null;
  }

  // Note: because `await Promise.all(descriptors.map(ensureShard))` resolves all
  // promises in `load()`, let's unwrap resolved promises into plain objects so
  // synchronous `render()` in `index.js` reads them with zero async lag.
  async function loadAndResolve(levelIds) {
    const req = ++store.serial;
    const requested = new Set((levelIds || []).filter(Boolean));
    store.loadedLevels = requested;
    store.error = "";
    try {
      const index = store.index || (await fetchDoc("index.json"));
      if (req !== store.serial) return false;
      store.index = index;
      const descriptors = (index.levels || []).filter((row) => requested.has(row.levelId));
      const loaded = await Promise.all(
        descriptors.map(async (desc) => {
          const val = await ensureShard(desc);
          store.shards.set(desc.levelId, val);
          return val;
        }),
      );
      if (req !== store.serial) return false;
      return loaded.length >= 0;
    } catch (err) {
      if (req !== store.serial) return false;
      store.error = String(err?.message || err);
      return false;
    }
  }

  function missionOtherLevels(missionId, currentLevels) {
    const allLevels = store.index?.missionLevels?.[missionId] || [];
    const currentSet = new Set(currentLevels || []);
    return allLevels.filter((lvl) => !currentSet.has(lvl));
  }

  function missionsForLevels(levelIds) {
    const out = {};
    for (const lvl of levelIds || []) {
      const shard = getLoadedShardSync(lvl);
      if (!shard?.missions) continue;
      for (const [mid, mdata] of Object.entries(shard.missions)) {
        const cur = (out[mid] ||= { name: "", placedSteps: 0, totalSteps: 0 });
        if (mdata.name && !cur.name) cur.name = mdata.name;
        cur.placedSteps += Number(mdata.counts?.placedSteps || 0);
        cur.totalSteps = Math.max(cur.totalSteps, Number(mdata.counts?.totalSteps || 0));
      }
    }
    return out;
  }

  /**
   * Build a merged MissionFlow view across `levelIds` (1 level in single-zone
   * mode, or all sibling zones in `All zones` regional mode) and `scopeIds`
   * (parent mission + unnamed `<id>d<N>` runtime stages).
   */
  function resolveMissionFlow(missionId, scopeIds, levelIds) {
    const activeMission = String(missionId || "").trim();
    if (!activeMission) return null;
    if (store.error || !store.index) {
      return {
        available: false,
        missionId: activeMission,
        error: store.error || tr("Story flow publication not loaded.", "任务剧情流程数据尚未加载。"),
      };
    }
    const levels = [...new Set((levelIds || []).filter(Boolean))];
    const scope = scopeIds?.size ? [...scopeIds] : [activeMission];
    const shards = levels.map((lvl) => getLoadedShardSync(lvl)).filter(Boolean);
    if (!shards.length) {
      return {
        available: false,
        missionId: activeMission,
        error: tr("No story flow shard published for this map.", "当前地图没有已发布的剧情流程分片。"),
      };
    }

    // Collect mission blocks across loaded levels & unnamed sub-missions
    const blocks = [];
    for (const mid of scope) {
      for (const shard of shards) {
        const mdata = shard.missions?.[mid];
        if (mdata) blocks.push({ levelId: shard.levelId, subMissionId: mid, data: mdata });
      }
    }
    if (!blocks.length) {
      return {
        available: true,
        empty: true,
        missionId: activeMission,
        datasets: store.index.datasets || [],
        frontierStatus: store.index.frontierStatus || "unavailable",
        boundary: store.index.boundary || "",
        stops: [],
        flowEdges: [],
        questEdges: [],
        steps: [],
        unusedCandidates: [],
        otherLevels: [],
        counts: { totalSteps: 0, placedSteps: 0, stopCount: 0, exact: 0, scriptEnvelope: 0, questAnchor: 0, chainedAnchor: 0, crossLevel: 0, nonSpatial: 0, unusedCandidates: 0 },
      };
    }

    // Single block fast path (most common: 1 mission on 1 map)
    if (blocks.length === 1) {
      const only = blocks[0];
      const stops = (only.data.stops || []).map((st) => ({ ...st, levelId: only.levelId }));
      return {
        available: true,
        empty: false,
        missionId: activeMission,
        name: only.data.name || "",
        datasets: store.index.datasets || [],
        frontierStatus: store.index.frontierStatus || "unavailable",
        boundary: store.index.boundary || "",
        stops,
        flowEdges: (only.data.flowEdges || []).map((e) => ({ ...e, fromLevelId: only.levelId, toLevelId: only.levelId })),
        questEdges: (only.data.questEdges || []).map((e) => ({ ...e, levelId: only.levelId })),
        steps: only.data.steps || [],
        unusedCandidates: only.data.unusedCandidates || [],
        otherLevels: only.data.otherLevels || [],
        counts: only.data.counts || {},
      };
    }

    // Multi-level / sub-mission stitched merge (e.g. All zones on map01/map02)
    const loadedSet = new Set(levels);
    const stepByKey = new Map();
    const stopList = [];
    const questEdges = [];
    const unusedMap = new Map();
    const otherLevelMap = new Map();

    for (const blk of blocks) {
      for (const st of blk.data.stops || []) {
        stopList.push({ ...st, levelId: blk.levelId, subMissionId: blk.subMissionId });
      }
      for (const qe of blk.data.questEdges || []) {
        if (!qe.crossLevel || !loadedSet.has(qe.targetLevelId)) {
          questEdges.push({ ...qe, levelId: blk.levelId });
        }
      }
      for (const u of blk.data.unusedCandidates || []) {
        if (!unusedMap.has(u.key)) unusedMap.set(u.key, u);
      }
      for (const ol of blk.data.otherLevels || []) {
        if (!loadedSet.has(ol.levelId) && !otherLevelMap.has(ol.levelId)) {
          otherLevelMap.set(ol.levelId, ol);
        }
      }
      for (const step of blk.data.steps || []) {
        const existing = stepByKey.get(step.key);
        // Prefer local spatial placement over cross_level when merging sibling zones
        if (
          !existing ||
          (existing.placementTier === "cross_level" && step.placementTier !== "cross_level")
        ) {
          stepByKey.set(step.key, { ...step, subMissionId: blk.subMissionId });
        }
      }
    }

    stopList.sort(
      (a, b) =>
        a.subMissionId.localeCompare(b.subMissionId, undefined, { numeric: true }) ||
        (a.stepStart || 0) - (b.stepStart || 0) ||
        (a.stopIndex || 0) - (b.stopIndex || 0),
    );
    stopList.forEach((st, idx) => {
      st.mergedIndex = idx + 1;
      st.portals = (st.portals || []).filter((p) => !loadedSet.has(p.targetLevelId));
    });

    const flowEdges = [];
    for (let i = 0; i < stopList.length - 1; i += 1) {
      const a = stopList[i];
      const b = stopList[i + 1];
      flowEdges.push({
        fromStopId: a.id,
        toStopId: b.id,
        fromLevelId: a.levelId,
        toLevelId: b.levelId,
        fromPosition: a.position,
        toPosition: b.position,
        evidence: a.levelId === b.levelId ? "presentation_order" : "cross_zone_step",
      });
    }

    const steps = [...stepByKey.values()].sort(
      (a, b) =>
        String(a.subMissionId || "").localeCompare(String(b.subMissionId || ""), undefined, { numeric: true }) ||
        (a.step || 0) - (b.step || 0),
    );
    const counts = {
      totalSteps: steps.length,
      placedSteps: steps.filter((s) => !["cross_level", "non_spatial"].includes(s.placementTier)).length,
      stopCount: stopList.length,
      exact: steps.filter((s) => s.placementTier === "exact").length,
      scriptEnvelope: steps.filter((s) => s.placementTier === "script_envelope").length,
      questAnchor: steps.filter((s) => s.placementTier === "quest_anchor").length,
      chainedAnchor: steps.filter((s) => s.placementTier === "chained_anchor").length,
      crossLevel: steps.filter((s) => s.placementTier === "cross_level").length,
      nonSpatial: steps.filter((s) => s.placementTier === "non_spatial").length,
      unusedCandidates: unusedMap.size,
    };

    return {
      available: true,
      empty: false,
      missionId: activeMission,
      name: blocks[0].data.name || "",
      datasets: store.index.datasets || [],
      frontierStatus: store.index.frontierStatus || "unavailable",
      boundary: store.index.boundary || "",
      stops: stopList,
      flowEdges,
      questEdges,
      steps,
      unusedCandidates: [...unusedMap.values()],
      otherLevels: [...otherLevelMap.values()],
      counts,
    };
  }

  /**
   * Convert `flow.stops` into first-class interactive `state.nodes` entries so
   * hover tooltips, Tab focus, Fit, counter-scaling, and Inspector dialog preview
   * work seamlessly with the rest of the 2D Map.
   */
  function buildFlowNodes(flow, { plotForLevel, showEnvelopes = true } = {}) {
    if (!flow?.available || flow.empty) return [];
    const tiersAllowed = (st) =>
      showEnvelopes || st.bestTier !== "script_envelope";
    return (flow.stops || [])
      .filter((st) => st.position && tiersAllowed(st))
      .map((st) => {
        const plot = plotForLevel(st.position, st.levelId);
        const relatedFiles = [];
        for (const s of st.stories || []) {
          relatedFiles.push({
            path: s.convPath,
            href: s.convHref,
            relation: s.placementTier === "exact" ? "story_exact_flow" : `story_flow_${s.placementTier}`,
            strength: "strong",
            note: `#${s.step} [${shortTierBadge(s.placementTier)}] ${s.preview || s.title}`,
          });
          if (s.sourcePath && !relatedFiles.some((r) => r.path === s.sourcePath)) {
            relatedFiles.push({
              path: s.sourcePath,
              href: `/${String(s.sourcePath).replace(/^\/+/, "")}`,
              relation: "level_script",
              strength: "weak",
              note: s.evidence || "",
            });
          }
        }
        const badgeText =
          st.storyCount > 1 ? `${st.stepStart}–${st.stepEnd}` : String(st.stepStart);
        const labelText = `${st.primaryKey}${st.storyCount > 1 ? ` (+${st.storyCount - 1})` : ""}`;
        return {
          type: "flow_stop",
          id: st.id,
          stopId: st.id,
          stopIndex: st.stopIndex,
          stepStart: st.stepStart,
          stepEnd: st.stepEnd,
          storyCount: st.storyCount,
          badgeText,
          bestTier: st.bestTier,
          evidenceGrade: st.evidenceGrade,
          kind: "story",
          subKind: `flow_${st.bestTier}`,
          levelId: st.levelId,
          missionId: st.missionId,
          missions: [st.missionId],
          position: st.position,
          triggerShape: st.shape || null,
          portals: st.portals || [],
          stories: st.stories || [],
          sceneKeys: (st.stories || []).map((s) => s.key),
          evidence: (st.stories?.[0]?.evidence) || tierLabel(st.bestTier),
          label: `${badgeText} · ${st.primaryPreview || st.primaryKey}`,
          labelText,
          relatedFiles,
          plot,
          px: { x: 0, y: 0 },
        };
      });
  }

  function defsSvg() {
    return `<defs>
      <marker id="mr-flow-arrow-source" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
        <path d="M1,1.5 L9,5 L1,8.5 Z" fill="#c8410f"/>
      </marker>
      <marker id="mr-flow-arrow-order" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M1,1.5 L9,5 L1,8.5 Z" fill="#b75d12"/>
      </marker>
      <marker id="mr-flow-arrow-bridge" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
        <path d="M1,1.5 L9,5 L1,8.5 Z" fill="#2b6cb0"/>
      </marker>
      <marker id="mr-quest-dag-arrow" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M1,1.8 L8.8,5 L1,8.2 Z" fill="#2f7d4f"/>
      </marker>
    </defs>`;
  }

  function renderZonesSvg(flowNodes, { plotForLevel, showEnvelopes = true } = {}) {
    if (!showEnvelopes) return "";
    return flowNodes
      .filter((node) => node.bestTier === "script_envelope" && node.triggerShape?.position)
      .map((node) => {
        const shape = node.triggerShape;
        const center = shape.position;
        const proj = (pos) => plotForLevel(pos, node.levelId);
        let geom = "";
        if (shape.type === "sphere" && Number(shape.radius) > 0) {
          const c = proj(center);
          const rxPt = proj({ ...center, x: Number(center.x) + Number(shape.radius) });
          const ryPt = proj({ ...center, z: Number(center.z) + Number(shape.radius) });
          geom = `<ellipse class="mr-flow-envelope-shape" cx="${c.x.toFixed(2)}" cy="${c.y.toFixed(2)}" rx="${Math.abs(rxPt.x - c.x).toFixed(2)}" ry="${Math.abs(ryPt.y - c.y).toFixed(2)}"/>`;
        } else if (shape.type === "box" && Number(shape.size?.x) > 0 && Number(shape.size?.z) > 0) {
          const sx = Number(shape.size.x);
          const sz = Number(shape.size.z);
          const yaw = (Number(shape.rotation?.y || 0) * Math.PI) / 180;
          const corners = [
            [-sx / 2, -sz / 2],
            [sx / 2, -sz / 2],
            [sx / 2, sz / 2],
            [-sx / 2, sz / 2],
          ];
          const pts = corners
            .map(([dx, dz]) =>
              proj({
                ...center,
                x: Number(center.x) + dx * Math.cos(yaw) + dz * Math.sin(yaw),
                z: Number(center.z) - dx * Math.sin(yaw) + dz * Math.cos(yaw),
              }),
            )
            .map((p) => `${p.x.toFixed(2)},${p.y.toFixed(2)}`)
            .join(" ");
          geom = `<polygon class="mr-flow-envelope-shape" points="${pts}"/>`;
        } else if (shape.type === "polyline" && (shape.polyLinePoints || []).length >= 3) {
          const pts = shape.polyLinePoints
            .map((pt) => proj({ x: Number(pt.x), y: center.y, z: Number(pt.y) }))
            .map((p) => `${p.x.toFixed(2)},${p.y.toFixed(2)}`)
            .join(" ");
          geom = `<polygon class="mr-flow-envelope-shape" points="${pts}"/>`;
        }
        return geom
          ? `<g class="mr-flow-envelope" data-flow-zone="${esc(node.id)}"><title>${esc(`${node.badgeText} · ${tierLabel("script_envelope")}`)}</title>${geom}</g>`
          : "";
      })
      .join("");
  }

  function renderEdgesSvg(flow, flowNodes, { plotForLevel, showOrderEdges = true } = {}) {
    if (!flow?.available || flow.empty) return "";
    const visibleIds = new Set(flowNodes.map((n) => n.id));
    const nodeById = new Map(flowNodes.map((n) => [n.id, n]));

    // Directed Quest DAG edges (with arrowheads, supporting forks/merges)
    const questSvg = (flow.questEdges || [])
      .filter((qe) => !qe.crossLevel && qe.fromPosition && qe.toPosition)
      .map((qe) => {
        const a = plotForLevel(qe.fromPosition, qe.levelId);
        const b = plotForLevel(qe.toPosition, qe.levelId);
        if (Math.hypot(b.x - a.x, b.y - a.y) < 1.5) return "";
        return `<line class="mr-quest-dag-edge" x1="${a.x.toFixed(2)}" y1="${a.y.toFixed(2)}" x2="${b.x.toFixed(2)}" y2="${b.y.toFixed(2)}" vector-effect="non-scaling-stroke" marker-end="url(#mr-quest-dag-arrow)"><title>${esc(`${qe.fromQuestId} → ${qe.toQuestId}`)}</title></line>`;
      })
      .join("");

    // Directed Story Flow edges between visible stops
    const visibleStops = flowNodes;
    const rawEdges = [];
    const edgeLookup = new Map(
      (flow.flowEdges || []).map((e) => [`${e.fromStopId}|${e.toStopId}`, e]),
    );
    for (let i = 0; i < visibleStops.length - 1; i += 1) {
      const stA = visibleStops[i];
      const stB = visibleStops[i + 1];
      const direct = edgeLookup.get(`${stA.id}|${stB.id}`);
      const evidence = direct?.evidence || "presentation_order";
      if (evidence === "presentation_order" && !showOrderEdges) continue;
      if (!visibleIds.has(stA.id) || !visibleIds.has(stB.id)) continue;
      rawEdges.push({
        from: nodeById.get(stA.id),
        to: nodeById.get(stB.id),
        evidence,
        viaLevelId: direct?.viaLevelId || "",
        viaLevelName: direct?.viaLevelName || "",
        viaStoryCount: direct?.viaStoryCount || 0,
      });
    }

    const flowSvg = rawEdges
      .map((edge, idx) => {
        const a = edge.from.plot;
        const b = edge.to.plot;
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const dist = Math.hypot(dx, dy);
        if (dist < 1.2) return "";
        // Gentle perpendicular curve so consecutive or return segments remain distinct
        const nx = -dy / dist;
        const ny = dx / dist;
        const bend = Math.min(18, dist * 0.12) * (idx % 2 === 0 ? 1 : -1);
        const cx = (a.x + b.x) / 2 + nx * bend;
        const cy = (a.y + b.y) / 2 + ny * bend;
        const markerId =
          edge.evidence === "cross_level_bridge"
            ? "mr-flow-arrow-bridge"
            : edge.evidence === "source"
              ? "mr-flow-arrow-source"
              : "mr-flow-arrow-order";
        const cls =
          edge.evidence === "cross_level_bridge"
            ? "is-bridge"
            : edge.evidence === "source"
              ? "is-source"
              : "is-order";
        const title =
          edge.evidence === "cross_level_bridge"
            ? `${edge.from.badgeText} → ${edge.viaLevelName || edge.viaLevelId} (${edge.viaStoryCount}) → ${edge.to.badgeText}`
            : `${edge.from.badgeText} → ${edge.to.badgeText} (${edge.evidence === "source" ? tr("source-backed edge", "源数据直接顺序") : tr("presentation order", "展示顺序")})`;
        return `<path class="mr-flow-edge ${cls}" d="M${a.x.toFixed(2)},${a.y.toFixed(2)} Q${cx.toFixed(2)},${cy.toFixed(2)} ${b.x.toFixed(2)},${b.y.toFixed(2)}" vector-effect="non-scaling-stroke" marker-end="url(#${markerId})"><title>${esc(title)}</title></path>`;
      })
      .join("");

    return `${questSvg}${flowSvg}`;
  }

  function renderStopNodeSvg(node, isSelected) {
    const color = TIER_COLORS[node.bestTier] || TIER_COLORS.exact;
    const text = String(node.badgeText || node.stopIndex || "");
    const w = Math.max(20, text.length * 6.4 + 10);
    const halfW = w / 2;
    const isConditional = node.bestTier !== "exact";
    const portalsHtml = (node.portals || [])
      .map((portal, idx) => {
        const pLabel = `↗ ${portal.targetLevelName || portal.targetLevelId} (${portal.storyCount})`;
        const pw = Math.max(54, pLabel.length * 6.8 + 12);
        const py = -22 - idx * 18;
        return `<g class="mr-flow-portal-chip" data-flow-portal-map="${esc(portal.targetLevelId)}" data-flow-portal-mission="${esc(node.missionId)}" transform="translate(0 ${py})">
          <rect x="${(-pw / 2).toFixed(1)}" y="-8" width="${pw.toFixed(1)}" height="16" rx="8"/>
          <text x="0" y="3.5" text-anchor="middle">${esc(pLabel)}</text>
          <title>${esc(tr(`Continue in ${portal.targetLevelId} (${portal.storyKeys.join(", ")})`, `跳转关联地图 ${portal.targetLevelName || portal.targetLevelId}（${portal.storyKeys.join(", ")}）`))}</title>
        </g>`;
      })
      .join("");

    return `<g class="mr-node mr-flow-stop tier-${esc(node.bestTier)}${isSelected ? " is-selected" : ""}" data-node="${esc(node.id)}" data-kind="story" role="button" tabindex="0" aria-pressed="${isSelected ? "true" : "false"}" aria-label="${esc(`${node.label} (${tierLabel(node.bestTier)})`)}">
      <circle class="mr-hit" r="16" fill="none" pointer-events="all"/>
      <rect class="mr-flow-pill${isConditional ? " is-conditional" : ""}" x="${(-halfW).toFixed(1)}" y="-9.5" width="${w.toFixed(1)}" height="19" rx="9.5" style="--flow-color:${esc(color)}"/>
      <text class="mr-flow-num" x="0" y="3.8" text-anchor="middle">${esc(text)}</text>
      ${portalsHtml}
      <text class="mr-label" x="${(halfW + 5).toFixed(1)}" y="-4">${esc(node.labelText)}</text>
    </g>`;
  }

  function panelHtml(flow, options = {}) {
    const {
      enabled = false,
      showEnvelopes = true,
      showOrderEdges = true,
      selectedNodeId = "",
      activeFileHref = "",
      hasMission = false,
    } = options;

    const headBtn = `<div class="mr-flow-bar">
      <button type="button" class="mr-flow-toggle${enabled ? " is-active" : ""}" data-map-story-flow-toggle aria-pressed="${enabled ? "true" : "false"}">
        <span class="mr-flow-dot"></span>
        <b>${esc(tr("Mission Story Flow", "任务剧情流程"))}</b>
        ${flow?.counts?.totalSteps ? `<small>${flow.counts.placedSteps}/${flow.counts.totalSteps}</small>` : ""}
      </button>
    </div>`;

    if (!enabled) {
      return `<section class="mr-flow-panel">${headBtn}<p class="mr-note mr-flow-hint">${esc(
        hasMission
          ? tr("Enable to pin mission Story stops, script envelopes, and directed player flow arrows on the 2D map.", "开启后在 2D 地图上钉住本任务的全部可定位剧情点、脚本范围锚点与玩家行进流向箭头。")
          : tr("Select a mission or click Mission Story Flow to plot its Story progression.", "选择一个任务或点击上方按钮，查看玩家行进剧情流向。"),
      )}</p></section>`;
    }

    if (!flow) {
      return `<section class="mr-flow-panel is-open">${headBtn}<p class="mr-note">${esc(tr("Select a mission below to view its Story flow.", "请在下方选择一个任务以显示剧情流向。"))}</p></section>`;
    }

    if (!flow.available) {
      return `<section class="mr-flow-panel is-open">${headBtn}<p class="mr-encounter-diagnostic" role="status">${esc(flow.error)}</p></section>`;
    }

    const failedDatasets = (flow.datasets || []).filter(
      (d) => d.status !== "current" && !String(d.diagnostic || "").includes("No such file or directory"),
    );
    const diagnosticsHtml = failedDatasets
      .map((d) => `<p class="mr-encounter-diagnostic">${esc(`${d.datasetId}: ${d.diagnostic || d.status}`)}</p>`)
      .join("");

    if (flow.empty) {
      return `<section class="mr-flow-panel is-open">${headBtn}${diagnosticsHtml}<p class="mr-note">${esc(tr("This mission has no Story entries published for this map.", "该任务在当前地图没有关联剧情条目。"))}</p></section>`;
    }

    const c = flow.counts || {};
    const subControls = `<div class="mr-flow-subcontrols">
      <label title="${esc(tr("Include conditional LevelScript startShapeList / activeShapeList zones when a Story uses a non-spatial event", "当剧情由非空间脚本事件触发时，显示所属关卡脚本的激活范围锚点（虚线框）"))}">
        <input type="checkbox" data-map-flow-envelopes ${showEnvelopes ? "checked" : ""}>
        <span>${esc(tr("Script zones", "脚本范围锚点"))} (${c.scriptEnvelope || 0})</span>
      </label>
      <label title="${esc(tr("Draw dashed arrows between consecutive stops ordered by quest/Story sequence", "在尚无直接脚本连线的相邻剧情点之间绘制虚线顺序箭头"))}">
        <input type="checkbox" data-map-flow-order-edges ${showOrderEdges ? "checked" : ""}>
        <span>${esc(tr("Order bridges", "顺序补全线"))}</span>
      </label>
    </div>`;

    const summaryBadges = `<div class="mr-flow-legend">
      <span class="mr-flow-badge tier-exact" title="${esc(tierLabel("exact"))}">${esc(shortTierBadge("exact"))} <b>${c.exact || 0}</b></span>
      <span class="mr-flow-badge tier-script_envelope" title="${esc(tierLabel("script_envelope"))}">${esc(shortTierBadge("script_envelope"))} <b>${c.scriptEnvelope || 0}</b></span>
      ${c.questAnchor || c.chainedAnchor ? `<span class="mr-flow-badge tier-quest_anchor">${esc(tr("Quest/Chain", "任务/串联"))} <b>${(c.questAnchor || 0) + (c.chainedAnchor || 0)}</b></span>` : ""}
      ${c.crossLevel ? `<span class="mr-flow-badge tier-cross_level">${esc(shortTierBadge("cross_level"))} <b>${c.crossLevel}</b></span>` : ""}
      ${c.nonSpatial ? `<span class="mr-flow-badge tier-non_spatial">${esc(shortTierBadge("non_spatial"))} <b>${c.nonSpatial}</b></span>` : ""}
    </div>`;

    const portalsBar = (flow.otherLevels || []).length
      ? `<div class="mr-flow-portals">${flow.otherLevels
          .map(
            (ol) =>
              `<button type="button" class="mr-map-transition" data-flow-portal-map="${esc(ol.levelId)}" data-flow-portal-mission="${esc(flow.missionId)}"><b>↗ ${esc(ol.name ? `${ol.name} (${ol.levelId})` : ol.levelId)}</b><span>${esc(tr("Switch to linked mission map", "切换至此任务的关联地图"))}</span></button>`,
          )
          .join("")}</div>`
      : "";

    const stepRows = (flow.steps || [])
      .map((s) => {
        const isSpatial = !!s.stopId;
        const isCross = s.placementTier === "cross_level";
        const active =
          (isSpatial && s.stopId === selectedNodeId) ||
          (!isSpatial && s.convHref && s.convHref === activeFileHref);
        const actionAttrs = isSpatial
          ? `data-flow-step-stop="${esc(s.stopId)}" data-flow-step-conv="${esc(s.convHref)}" data-flow-step-path="${esc(s.convPath)}"`
          : isCross
            ? `data-flow-portal-map="${esc(s.targetLevelId)}" data-flow-portal-mission="${esc(flow.missionId)}"`
            : `data-flow-nonspatial-conv="${esc(s.convHref)}" data-flow-nonspatial-path="${esc(s.convPath)}"`;
        const subtitle = isCross
          ? `↗ ${s.targetLevelName || s.targetLevelId}`
          : s.preview || s.title || s.key;
        return `<li class="mr-flow-step tier-${esc(s.placementTier)}${active ? " is-active" : ""}">
          <button type="button" class="mr-flow-step-btn" ${actionAttrs} title="${esc(`${s.key} · ${s.evidence || ""}`)}">
            <span class="mr-flow-step-num">#${s.step}</span>
            <span class="mr-flow-step-main">
              <b><code>${esc(s.key)}</code> <i>${esc(kindBadge(s.kind))}</i> <em class="mr-flow-tier-tag tier-${esc(s.placementTier)}">${esc(shortTierBadge(s.placementTier))}</em></b>
              <small>${esc(subtitle)}</small>
            </span>
          </button>
          <a class="mr-story-link" href="${esc(s.storyHref)}" title="${esc(tr("Open in Story", "在剧情页打开"))}">${esc(tr("story", "剧情"))}</a>
        </li>`;
      })
      .join("");

    const unusedHtml = (flow.unusedCandidates || []).length
      ? `<details class="mr-flow-unused"><summary>${esc(tr("Unreferenced / unused candidates", "未引用 / 候选废案定义"))} (${flow.unusedCandidates.length})</summary>
          <ul class="mr-flow-steps">${flow.unusedCandidates
            .map(
              (u) => `<li class="mr-flow-step tier-non_spatial">
                <button type="button" class="mr-flow-step-btn" data-flow-nonspatial-conv="${esc(u.convHref)}" data-flow-nonspatial-path="webui${esc(u.convHref)}">
                  <span class="mr-flow-step-num">—</span>
                  <span class="mr-flow-step-main"><b><code>${esc(u.key)}</code> <i>${esc(kindBadge(u.kind))}</i></b><small>${esc(u.preview || u.title)}</small></span>
                </button>
                <a class="mr-story-link" href="${esc(u.storyHref)}">${esc(tr("story", "剧情"))}</a>
              </li>`,
            )
            .join("")}</ul>
        </details>`
      : "";

    return `<section class="mr-flow-panel is-open">
      ${headBtn}
      ${diagnosticsHtml}
      ${subControls}
      ${summaryBadges}
      ${portalsBar}
      <ol class="mr-flow-steps">${stepRows}</ol>
      ${unusedHtml}
      <p class="mr-note mr-flow-boundary">${esc(tr("Solid arrows: source-backed quest/script edges. Dashed arrows: Story presentation order. Dashed pill: conditional LevelScript envelope.", "实线箭头：源数据任务/脚本直接连线；虚线箭头：剧情展示顺序补全；虚线胶囊：关卡脚本激活范围（条件定位，非精确触发点）。"))}</p>
    </section>`;
  }

  W.mapStoryFlow = {
    load: loadAndResolve,
    resolveMissionFlow,
    missionOtherLevels,
    missionsForLevels,
    buildFlowNodes,
    defsSvg,
    renderZonesSvg,
    renderEdgesSvg,
    renderStopNodeSvg,
    panelHtml,
    tierLabel,
  };
})();
