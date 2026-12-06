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
    if (!activeMission || activeMission === "__world__") return null;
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
        ambientSteps: only.data.ambientSteps || [],
        sceneTimeline: only.data.sceneTimeline || [],
        availableSceneStates: only.data.availableSceneStates || [],
        unusedCandidates: only.data.unusedCandidates || [],
        otherLevels: only.data.otherLevels || [],
        counts: only.data.counts || {},
      };
    }

    // Multi-level / sub-mission stitched merge (e.g. All zones on map01/map02)
    const loadedSet = new Set(levels);
    const stepByKey = new Map();
    const ambientMap = new Map();
    const stopList = [];
    const questEdges = [];
    const unusedMap = new Map();
    const otherLevelMap = new Map();
    const availStatesMap = new Map();

    for (const blk of blocks) {
      for (const st of blk.data.stops || []) {
        stopList.push({ ...st, levelId: blk.levelId, subMissionId: blk.subMissionId });
      }
      for (const qe of blk.data.questEdges || []) {
        if (!qe.crossLevel || !loadedSet.has(qe.targetLevelId)) {
          questEdges.push({ ...qe, levelId: blk.levelId });
        }
      }
      for (const am of blk.data.ambientSteps || []) {
        if (!ambientMap.has(am.key)) ambientMap.set(am.key, { ...am, levelId: blk.levelId });
      }
      for (const u of blk.data.unusedCandidates || []) {
        if (!unusedMap.has(u.key)) unusedMap.set(u.key, u);
      }
      for (const ol of blk.data.otherLevels || []) {
        if (!loadedSet.has(ol.levelId) && !otherLevelMap.has(ol.levelId)) {
          otherLevelMap.set(ol.levelId, ol);
        }
      }
      for (const ast of blk.data.availableSceneStates || []) {
        if (!availStatesMap.has(ast.name)) availStatesMap.set(ast.name, ast);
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
      ambientSteps: [...ambientMap.values()],
      sceneTimeline: blocks[0].data.sceneTimeline || [],
      availableSceneStates: [...availStatesMap.values()],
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
    // Attach chronological non_spatial HUD/Radio/SNS steps to their nearest spatial stop
    // (steps before Stop #1 attach to Stop #1 so opening cutscenes/SNS are never orphaned)
    const attachedByStop = new Map();
    const visibleStops = (flow.stops || []).filter((st) => st.position && tiersAllowed(st));
    const firstStopId = visibleStops[0]?.id || "";
    let lastStopId = "";
    for (const step of flow.steps || []) {
      if (step.stopId && visibleStops.some((vs) => vs.id === step.stopId)) {
        lastStopId = step.stopId;
      } else if (step.placementTier === "non_spatial") {
        const hostId = lastStopId || firstStopId;
        if (hostId) {
          if (!attachedByStop.has(hostId)) attachedByStop.set(hostId, []);
          attachedByStop.get(hostId).push(step);
        }
      }
    }
    return visibleStops
      .map((st) => {
        const plot = plotForLevel(st.position, st.levelId);
        const relatedFiles = [];
        const attachedNonSpatial = attachedByStop.get(st.id) || [];
        for (const s of [...(st.stories || []), ...attachedNonSpatial]) {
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
          stories: [...(st.stories || []), ...attachedNonSpatial],
          attachedNonSpatial,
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
          const rx = Math.hypot(rxPt.x - c.x, rxPt.y - c.y);
          const ry = Math.hypot(ryPt.x - c.x, ryPt.y - c.y);
          geom = `<ellipse class="mr-flow-envelope-shape" cx="${c.x.toFixed(2)}" cy="${c.y.toFixed(2)}" rx="${rx.toFixed(2)}" ry="${ry.toFixed(2)}"/>`;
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
        const edgeLevel = qe.levelId || flow.levelId;
        const a = plotForLevel(qe.fromPosition, edgeLevel);
        const b = plotForLevel(qe.toPosition, edgeLevel);
        if (Math.hypot(b.x - a.x, b.y - a.y) < 1.5) return "";
        return `<line class="mr-quest-dag-edge" x1="${a.x.toFixed(2)}" y1="${a.y.toFixed(2)}" x2="${b.x.toFixed(2)}" y2="${b.y.toFixed(2)}" vector-effect="non-scaling-stroke" marker-end="url(#mr-quest-dag-arrow)"><title>${esc(`${qe.fromQuestId} → ${qe.toQuestId}`)}</title></line>`;
      })
      .join("");

    // Directed Story Flow edges between visible stops
    const effectiveShowOrder = showOrderEdges || !(flow.questEdges || []).some((qe) => !qe.crossLevel && qe.fromPosition && qe.toPosition);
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
      if (evidence === "presentation_order" && !effectiveShowOrder) continue;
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

  function formatStateBadge(rawName) {
    const s = String(rawName || "");
    if (!s) return "";
    // Hide auxiliary cross-dungeon hide flags when primary scene states exist
    const mapZh = {
      under_construction: "建造中",
      default: "常规态",
      Default: "默认",
      "001_damaged": "基地受损",
      "001_normal": "基地修复",
      "001_overcast_rainy": "阴雨",
      "001_sunny": "放晴",
      Map02_lv002_State_001_damaged: "受损态",
      Map02_lv002_overcast_rainy: "阴雨",
      Map02_lv002_sunny: "放晴",
      Map02_lv002_State_red: "警戒红",
      Map02_lv002_State_green: "常态绿",
      Map02_lv005_fields_unrise: "田垄未升",
      Map02_lv005_fields_rise: "田垄升起",
      Map02_lv005_flower_close: "花苞闭合",
      Map02_lv005_flower_open: "花朵盛开",
      Map02_lv009_day: "白昼",
      Map02_lv009_night: "夜晚",
      Map02_lv011_BossExist: "首领在场",
      Map02_lv011_BossDead: "首领击败",
      Map02_lv011_SecretBase: "秘密据点",
      Morning: "清晨",
      Afternoon: "午后",
      Evening: "傍晚",
      Rain: "降雨",
      Dusk: "黄昏",
      dung02_rdg010_war: "战时交火",
      dung02_rdg010_after: "战后余波",
      Nefarp_human_green: "人形绿境",
      Nefarp_dragon_red: "龙化赤境",
      tower001_default: "常态",
      tower001_battle: "战斗态",
      Babel: "巴别塔态",
    };
    if (zh() && mapZh[s]) return mapZh[s];
    return s.replace(/^(?:Map0\d_lv\d+_|001_|dung0\d_rdg\d+_)/, "");
  }

  function primaryVisibleStateNames(names) {
    const list = (names || []).filter(Boolean);
    const primary = list.filter((n) => !/_hide(?:Billboard)?$/i.test(n));
    return primary.length ? primary : list;
  }

  function formatRadioTriggerTag(rt) {
    if (!rt || !rt.badge) return "";
    const badgeTxt = zh() ? rt.badge.zh || rt.badge.en : rt.badge.en || rt.badge.zh;
    if (!badgeTxt) return "";
    const pb = rt.playback || {};
    const extras = [];
    if (pb.is3D) extras.push("3D");
    if (Number.isFinite(pb.priority) && pb.priority !== 3) extras.push(`P${pb.priority}`);
    if (pb.continueAfterDialog) extras.push(tr("Resume/Dlg", "对话后续播"));
    else if (pb.continueAfterRadio) extras.push(tr("Queued", "排队续播"));
    if (pb.onlyOnce) extras.push(tr("Once", "仅一次"));
    const detailTxt = zh() ? rt.detail?.zh || rt.detail?.en || "" : rt.detail?.en || rt.detail?.zh || "";
    const extraStr = extras.length ? ` · ${extras.join(" · ")}` : "";
    return `<span class="mr-step-mut is-radio" title="${esc(detailTxt)}">📻 ${esc(badgeTxt + extraStr)}</span>`;
  }

  function radioTriggerCardHtml(node, activeStep) {
    const radios = [];
    if (node?.type === "flow_stop" && Array.isArray(node.stories)) {
      for (const st of node.stories) {
        if (st?.radioTrigger) radios.push(st);
      }
    }
    if (!radios.length && activeStep?.radioTrigger) {
      radios.push(activeStep);
    }
    if (!radios.length) return "";
    const itemsHtml = radios
      .map((r) => {
        const rt = r.radioTrigger || {};
        const badgeTxt = zh() ? rt.badge?.zh || rt.badge?.en : rt.badge?.en || rt.badge?.zh;
        const detailTxt = zh() ? rt.detail?.zh || rt.detail?.en : rt.detail?.en || rt.detail?.zh;
        const pb = rt.playback || {};
        const chips = [];
        chips.push(
          `<span class="mr-trig-pill">${esc(tr("Priority", "打断优先级"))} ${pb.priority ?? 3}</span>`,
        );
        chips.push(
          `<span class="mr-trig-pill">${esc(pb.is3D ? tr("3D World Emitter", "3D 空间音源") : tr("2D Wireless HUD", "2D 无线电界面"))}</span>`,
        );
        if (pb.continueAfterDialog) {
          chips.push(`<span class="mr-trig-pill">${esc(tr("Resumes after Dialog (≤90%)", "对话打断后续播 (≤90%)"))}</span>`);
        }
        if (pb.continueAfterRadio) {
          chips.push(`<span class="mr-trig-pill">${esc(tr("Queues on preemption", "同/高优抢占后排队"))}</span>`);
        }
        if (pb.onlyOnce) {
          chips.push(`<span class="mr-trig-pill">${esc(tr("Trigger Once", "仅触发一次"))}</span>`);
        }
        const condHtml = (rt.conditions || []).length
          ? `<div class="mr-radio-conds">${rt.conditions.map((c) => `<code>${esc(c)}</code>`).join(" ")}</div>`
          : "";
        return `<div class="mr-radio-trig-item">
          <div class="mr-radio-trig-head"><code>${esc(r.key)}</code> <b>📻 ${esc(badgeTxt || rt.mechanism || "")}</b></div>
          ${detailTxt ? `<p class="mr-radio-trig-detail">${esc(detailTxt)}</p>` : ""}
          ${condHtml}
          <div class="mr-radio-trig-chips">${chips.join(" ")}</div>
        </div>`;
      })
      .join("");
    return `<section class="mr-rich-card mr-rich-radio">
      <div class="mr-rich-head">
        <span class="mr-rich-kicker">${esc(tr("Radio Trigger & Playback Rules", "通讯触发机制与播控规则"))}</span>
      </div>
      ${itemsHtml}
    </section>`;
  }

  function renderStopNodeSvg(node, isSelected, currentStepNum = -1) {
    const color = TIER_COLORS[node.bestTier] || TIER_COLORS.exact;
    const text = String(node.badgeText || node.stopIndex || "");
    const w = Math.max(20, text.length * 6.4 + 10);
    const halfW = w / 2;
    const isConditional = node.bestTier !== "exact";
    const progClass =
      currentStepNum > 0
        ? node.stepEnd < currentStepNum
          ? " is-past"
          : node.stepStart <= currentStepNum && currentStepNum <= node.stepEnd
            ? " is-current"
            : " is-upcoming"
        : "";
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

    const hudCount = (node.attachedNonSpatial || []).length;
    const hudChipHtml = hudCount
      ? `<g class="mr-flow-hud-chip" transform="translate(0 18.5)">
          <rect x="-22" y="-6.5" width="44" height="13" rx="6.5"/>
          <text x="0" y="2.8" text-anchor="middle">${esc(`+${hudCount} ${tr("HUD", "通讯")}`)}</text>
          <title>${esc(tr(`Followed by ${hudCount} HUD/Radio/SNS scene(s): ${node.attachedNonSpatial.map((s) => s.key).join(", ")}`, `随后触发 ${hudCount} 段界面/通讯剧情：${node.attachedNonSpatial.map((s) => s.key).join(", ")}`))}</title>
        </g>`
      : "";

    return `<g class="mr-node mr-flow-stop tier-${esc(node.bestTier)}${isSelected ? " is-selected" : ""}${progClass}" data-node="${esc(node.id)}" data-kind="story" role="button" tabindex="0" aria-pressed="${isSelected ? "true" : "false"}" aria-label="${esc(`${node.label} (${tierLabel(node.bestTier)})`)}">
      <circle class="mr-hit" r="16" fill="none" pointer-events="all"/>
      <rect class="mr-flow-pill${isConditional ? " is-conditional" : ""}" x="${(-halfW).toFixed(1)}" y="-9.5" width="${w.toFixed(1)}" height="19" rx="9.5" style="--flow-color:${esc(color)}"/>
      <text class="mr-flow-num" x="0" y="3.8" text-anchor="middle">${esc(text)}</text>
      ${portalsHtml}
      ${hudChipHtml}
      <text class="mr-label" x="${(halfW + 5).toFixed(1)}" y="-4">${esc(node.labelText)}</text>
    </g>`;
  }

  function panelHtml(flow, options = {}) {
    const {
      enabled = false,
      showEnvelopes = true,
      showOrderEdges = false,
      selectedNodeId = "",
      activeFileHref = "",
      walkStepIndex = -1,
      hasMission = false,
      tourPlaying = false,
      flySpeed = "1",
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

    const steps = flow.steps || [];
    const activeStepIdx =
      Number.isInteger(walkStepIndex) && walkStepIndex >= 0 && walkStepIndex < steps.length
        ? walkStepIndex
        : steps.findIndex(
            (s) =>
              (s.stopId && s.stopId === selectedNodeId) ||
              (!s.stopId && s.convHref && s.convHref === activeFileHref),
          );
    const activeStepNum = activeStepIdx >= 0 ? steps[activeStepIdx].step : -1;
    const walkStatusText =
      activeStepIdx >= 0
        ? `#${steps[activeStepIdx].step} / ${steps.length}`
        : `1–${steps.length}`;
    const flySpeedOpts = [
      ["0.5", tr("0.5× Slow", "0.5× 慢速")],
      ["1", tr("1× Normal", "1× 标准")],
      ["2", tr("2× Fast", "2× 快速")],
      ["4", tr("4× Turbo", "4× 极速")],
      ["0", tr("⚡ Instant", "⚡ 瞬移")],
    ]
      .map(([v, lbl]) => `<option value="${v}" ${String(flySpeed) === v ? "selected" : ""}>${esc(lbl)}</option>`)
      .join("");

    const walkthroughBar = steps.length
      ? `<div class="mr-flow-walkthrough" role="group" aria-label="${esc(tr("Story gameplay walkthrough", "剧情流程回放巡礼"))}">
          <button type="button" class="mr-flow-walk-btn" data-flow-walk="prev" title="${esc(tr("Previous story step ([)", "上一步剧情 ([)"))}">◀</button>
          <span class="mr-flow-walk-status">${esc(walkStatusText)}</span>
          <button type="button" class="mr-flow-walk-btn" data-flow-walk="next" title="${esc(tr("Next story step (])", "下一步剧情 (])"))}">▶</button>
          <button type="button" class="mr-flow-walk-btn${tourPlaying ? " is-playing" : ""}" data-flow-walk="tour" aria-pressed="${tourPlaying ? "true" : "false"}" title="${esc(tr("Auto-step through the mission's 3D/2D gameplay callback", "按游戏原始剧情顺序自动推进镜头与对话"))}">${esc(tourPlaying ? tr("⏸ Pause", "⏸ 暂停") : tr("▶ Replay", "▶ 巡礼"))}</button>
          <select class="mr-flow-speed-select" data-flow-fly-speed aria-label="${esc(tr("Fly-over speed", "镜头飞行与巡礼速度"))}" title="${esc(tr("Adjust camera fly-over & auto-replay speed", "调节镜头飞行过渡与自动巡礼速度"))}">${flySpeedOpts}</select>
        </div>`
      : "";

    const lineKeyBar = `<div class="mr-line-key-bar" role="note" aria-label="${esc(tr("Scene line color legend", "场景线条颜色图例"))}">
      <span class="mr-lk-item"><i class="mr-lk-swatch is-quest"></i>${esc(tr("Teal: Authored Quest Route", "青绿线：任务目标路线"))}</span>
      <span class="mr-lk-item"><i class="mr-lk-swatch is-story"></i>${esc(tr("Orange: Story Trigger / Box", "橙线/框：剧情推进与触发区"))}</span>
      <span class="mr-lk-item"><i class="mr-lk-swatch is-active"></i>${esc(tr("Yellow: Direction & Active Stop", "黄箭头/光柱：方向与当前步"))}</span>
    </div>`;

    const timeline = flow.sceneTimeline || [];
    const showTimeline =
      timeline.length > 1 ||
      (timeline.length === 1 && primaryVisibleStateNames(timeline[0].sceneStates).length > 0);
    const sceneTimelineHtml = showTimeline
      ? `<div class="mr-scene-timeline" aria-label="${esc(tr("Mission scene & state progression", "任务场景与动态状态推进轴"))}">
          <div class="mr-scene-timeline-head">
            <span>⚡ ${esc(tr("Scene Progression", "场景状态演进"))}</span>
            <small>${esc(tr(`${timeline.length} stage(s)`, `共 ${timeline.length} 个阶段`))}</small>
          </div>
          <div class="mr-scene-timeline-track">
            ${timeline
              .map((stg, idx) => {
                const stNames = primaryVisibleStateNames(stg.sceneStates);
                const stateTxt = stNames.map(formatStateBadge).join(" · ");
                const mapShort = stg.levelName ? `${stg.levelName}` : stg.levelId;
                const stepSpan = stg.stepStart === stg.stepEnd ? `#${stg.stepStart}` : `#${stg.stepStart}–${stg.stepEnd}`;
                const isStageActive =
                  activeStepNum > 0
                    ? activeStepNum >= stg.stepStart && activeStepNum <= stg.stepEnd
                    : idx === 0 && stg.isLocal;
                const stageAttrs = stg.isLocal
                  ? `data-flow-stage-step="${stg.firstStepIndex}"`
                  : `data-flow-portal-map="${esc(stg.levelId)}" data-flow-portal-mission="${esc(flow.missionId)}"`;
                return `${idx > 0 ? `<span class="mr-scene-timeline-arrow" aria-hidden="true">→</span>` : ""}<button type="button" class="mr-scene-stage${isStageActive ? " is-active" : ""}${stg.isLocal ? "" : " is-remote"}${stg.transition ? " has-shift" : ""}" ${stageAttrs} title="${esc(`${stg.levelId}${stNames.length ? ` [${stNames.join(", ")}]` : ""} (${stepSpan})`)}">
                  <span class="mr-scene-stage-top"><b>${esc(mapShort)}</b><small>${esc(stepSpan)}</small></span>
                  ${stateTxt ? `<span class="mr-scene-stage-state">${stg.transition ? "⚡ " : ""}${esc(stateTxt)}</span>` : (!stg.isLocal ? `<span class="mr-scene-stage-state">↗ ${esc(tr("Switch scene", "跨场景跳转"))}</span>` : "")}
                </button>`;
              })
              .join("")}
          </div>
        </div>`
      : "";

    const formatMutationTag = (mut) => {
      if (!mut) return "";
      if (mut.kind === "override_scene_state") {
        return `<span class="mr-step-mut is-state" title="${esc(`${mut.stateName}: ${mut.enable ? "ON" : "OFF"}`)}">⚡ ${esc(formatStateBadge(mut.stateName))} ${mut.enable ? "ON" : "OFF"}</span>`;
      }
      if (mut.kind === "scene_decoration") {
        const parts = [];
        if (mut.showCount) parts.push(`+${mut.showCount}`);
        if (mut.hideCount) parts.push(`−${mut.hideCount}`);
        return `<span class="mr-step-mut is-decor" title="${esc(tr("Dynamic scene decorations toggled by LevelScript", "关卡脚本动态显隐场景装饰物件"))}">🎭 ${esc(tr("Props", "场景物件"))} ${esc(parts.join("/"))}</span>`;
      }
      if (mut.kind === "environment_volume") {
        return `<span class="mr-step-mut is-env" title="${esc(tr("Environment lighting/weather volume switched", "切换场景环境光照/天气体积"))}">🌦 ${esc(tr("Atmosphere", "环境氛围"))}</span>`;
      }
      if (mut.kind === "npc_reposition") {
        return `<span class="mr-step-mut is-npc" title="${esc((mut.npcs || []).join(", "))}">🧭 ${esc(tr("NPC Move", "NPC 移位"))} ×${mut.count || 1}</span>`;
      }
      if (mut.kind === "scene_objects") {
        return `<span class="mr-step-mut is-decor">🎬 ${esc(tr("Scene Ctrl", "物件演出"))}</span>`;
      }
      return "";
    };

    let prevCrossLvl = "";
    const stepRows = steps
      .map((s, stepIdx) => {
        const isSpatial = !!s.stopId;
        const isCross = s.placementTier === "cross_level";
        const active =
          activeStepIdx >= 0
            ? stepIdx === activeStepIdx
            : (isSpatial && s.stopId === selectedNodeId) ||
              (!isSpatial && s.convHref && s.convHref === activeFileHref);
        const progCls =
          activeStepIdx >= 0
            ? stepIdx < activeStepIdx
              ? " is-past"
              : stepIdx > activeStepIdx
                ? " is-upcoming"
                : ""
            : "";
        const actionAttrs = isSpatial
          ? `data-flow-step-idx="${stepIdx}" data-flow-step-stop="${esc(s.stopId)}" data-flow-step-conv="${esc(s.convHref)}" data-flow-step-path="${esc(s.convPath)}"`
          : isCross
            ? `data-flow-step-idx="${stepIdx}" data-flow-portal-map="${esc(s.targetLevelId)}" data-flow-portal-mission="${esc(flow.missionId)}"`
            : `data-flow-step-idx="${stepIdx}" data-flow-nonspatial-conv="${esc(s.convHref)}" data-flow-nonspatial-path="${esc(s.convPath)}"`;
        const subtitle = isCross
          ? `↗ ${s.targetLevelName || s.targetLevelId}`
          : s.preview || s.title || s.key;

        let dividerHtml = "";
        if (s.sceneTransition) {
          const addedTxt = (s.sceneTransition.added || []).map(formatStateBadge).join(" / ");
          const remTxt = (s.sceneTransition.removed || []).map(formatStateBadge).join(" / ");
          const shiftDesc = remTxt && addedTxt ? `${remTxt} → ${addedTxt}` : addedTxt || `−${remTxt}`;
          dividerHtml += `<li class="mr-flow-scene-shift" role="note"><span>⚡ ${esc(tr("Scene State Shift", "场景状态切换"))}: <b>${esc(shiftDesc)}</b>${s.sceneTransition.questId ? ` <code>${esc(s.sceneTransition.questId)}</code>` : ""}</span></li>`;
        }
        if (s.decorTransition) {
          const shownCnt = (s.decorTransition.shown || []).length;
          const hidCnt = (s.decorTransition.hidden || []).length;
          const cntParts = [];
          if (shownCnt) cntParts.push(`+${shownCnt}`);
          if (hidCnt) cntParts.push(`−${hidCnt}`);
          const tagTitle = (s.decorTransition.tags || []).join(" · ");
          const uidHint = [...(s.decorTransition.shown || []), ...(s.decorTransition.hidden || [])].slice(0, 3).join(", ");
          dividerHtml += `<li class="mr-flow-scene-shift is-decor-shift" role="note" title="${esc(`DynamicStreaming UID: ${uidHint}`)}"><span>🏛️ ${esc(tr("Mid-Journey Scene Change", "途中场景变化"))}: <b>${esc(tagTitle || cntParts.join("/"))}</b>${tagTitle && cntParts.length ? ` <small>(${esc(cntParts.join("/"))})</small>` : ""}</span></li>`;
        }
        if (isCross && s.targetLevelId !== prevCrossLvl) {
          dividerHtml += `<li class="mr-flow-scene-shift is-cross" role="note"><span>🗺 ${esc(tr("Scene Transition", "切换场景关卡"))} → <b>${esc(s.targetLevelName || s.targetLevelId)}</b></span></li>`;
        }
        prevCrossLvl = isCross ? s.targetLevelId : "";

        const radioTag = formatRadioTriggerTag(s.radioTrigger);
        const camTag = s.directorCam
          ? `<span class="mr-step-mut is-cam" title="${esc(`${s.directorCam.seqId} (${s.directorCam.pos.join(", ")})`)}">🎥 ${esc(s.directorCam.label || tr("Director Cam", "演出机位"))}</span>`
          : "";
        const mutTags = [camTag, radioTag, ...(s.sceneChanges || []).map(formatMutationTag)].filter(Boolean).join("");
        return `${dividerHtml}<li class="mr-flow-step tier-${esc(s.placementTier)}${active ? " is-active" : ""}${progCls}">
          <button type="button" class="mr-flow-step-btn" ${actionAttrs} title="${esc(`${s.key} · ${s.evidence || ""}`)}">
            <span class="mr-flow-step-num">#${s.step}</span>
            <span class="mr-flow-step-main">
              <b><code>${esc(s.key)}</code> <i>${esc(kindBadge(s.kind))}</i> <em class="mr-flow-tier-tag tier-${esc(s.placementTier)}">${esc(shortTierBadge(s.placementTier))}</em></b>
              <small>${esc(subtitle)}</small>
              ${mutTags ? `<span class="mr-step-muts">${mutTags}</span>` : ""}
            </span>
          </button>
          <a class="mr-story-link" href="${esc(s.storyHref)}" title="${esc(tr("Open in Story", "在剧情页打开"))}">${esc(tr("story", "剧情"))}</a>
        </li>`;
      })
      .join("");

    const ambientList = flow.ambientSteps || [];
    const ambientHtml = ambientList.length
      ? `<details class="mr-flow-unused mr-flow-ambient"><summary>${esc(tr("Ambient NPC chatter & world documents", "环境闲聊与场内文献（不计入主线路径）"))} (${ambientList.length})</summary>
          <ul class="mr-flow-steps">${ambientList
            .map(
              (a) => `<li class="mr-flow-step tier-${esc(a.placementTier || "non_spatial")}">
                <button type="button" class="mr-flow-step-btn" data-flow-nonspatial-conv="${esc(a.convHref)}" data-flow-nonspatial-path="${esc(a.convPath || `webui${a.convHref}`)}">
                  <span class="mr-flow-step-num">💬</span>
                  <span class="mr-flow-step-main"><b><code>${esc(a.key)}</code> <i>${esc(kindBadge(a.kind))}</i></b><small>${esc(a.preview || a.title)}</small></span>
                </button>
                <a class="mr-story-link" href="${esc(a.storyHref)}">${esc(tr("story", "剧情"))}</a>
              </li>`,
            )
            .join("")}</ul>
        </details>`
      : "";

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
      ${walkthroughBar}
      ${lineKeyBar}
      ${sceneTimelineHtml}
      ${subControls}
      ${summaryBadges}
      ${portalsBar}
      <ol class="mr-flow-steps">${stepRows}</ol>
      ${ambientHtml}
      ${unusedHtml}
      <p class="mr-note mr-flow-boundary">${esc(tr("Teal path: authored Quest objective chain. Orange/yellow: Story triggers & travel direction. Scene state shifts follow stored MapConfig conditions (conditional).", "青绿实线：游戏任务目标链；橙线与黄箭头：剧情触发点与推进方向；场景状态演进依据 MapConfig 条件与脚本动作恢复（条件证据）。"))}</p>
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
    formatStateBadge,
    primaryVisibleStateNames,
    radioTriggerCardHtml,
  };
})();
