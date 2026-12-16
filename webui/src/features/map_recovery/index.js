// Map page behavior contract (webui/README.md links here; evidence grades are
// in memory/webui/map.md and memory/game_data/story_carriers.md).
//
// Plots authored Unity X/Z; a background is drawn only when the image and its
// world bounds share an explicit transform. Rectangles and markers use X/Z
// with image top at +Z, and needInverseXZ applies the evidenced quarter-turn.
// Stitched bounds are derived here from the loaded background rectangles.
//
// Payload handling
//   * An elevationUnderlay with status terrain_height_grid_diagnostic is the
//     Terrain _H byte preview: it gets its own control, separate from
//     mesh-derived grayscale elevation, and shows the byte-composite
//     boundary; its valueRange is the preview's composite, not world Y.
//   * Every point layer owns its height mask (pointCloudOverlay.heightMask);
//     there is no top-level mask fallback. Streaming-instance meshes feed
//     static render layers only and are never duplicated as clickable nodes.
//   * mapMark annotations are shown on existing registry nodes only; marks
//     are never plotted from group keys.
//
// Panel and layers
//   * A map opens as clean geography. The resizable left panel is a
//     three-column map/task/object-filter tree whose outer body scrolls all
//     three columns; map status sits in the task column, and the JSON/file
//     inspector is also resizable.
//   * The third column combines entity, quest, story and mission filters
//     with minimap, Terrain byte preview, elevation, surface, water, point
//     and point-height controls; there is no inner layer container and no
//     bottom filter dock.
//   * The Authored marks preset (offered when the map has exact
//     ID-and-position mapMark annotations) selects only those registry
//     nodes, clears mission and quest filters and keeps the authored floor
//     selection; another preset or a mission selection leaves it.
//   * Each raster layer is one row with a visibility checkbox and its own
//     opacity slider; opacity persists across maps and while hidden.
//   * Authored floor overlays are discovered by hovering their area and
//     cycled by clicking; there is no global floor slider.
//   * Entity size is independent of zoom. Opacity and the two-thumb point
//     world-Y filter change presentation only.
//   * The bottom-centre range switch defaults Map01/Map02 to the selected
//     zone; All zones loads and stitches every Wuling or Valley-IV member,
//     and switching back releases the cached sibling payloads.
//
// Navigation and markers
//   * Physical level variants of one authored place are one map entry whose
//     levels stay selectable in the task column; only the duplicate
//     navigation entry is collapsed. Unnamed single-mission maps use the
//     localized mission code/name; authored cross-map Story continuations are
//     explicit links.
//   * Map01, Map02 and config-proven shared blackbox scenes stitch by exact
//     regionKey; dungeons with a source-art dependency stay independent.
//   * Quest routes group by mission, ordered by authored questOrder;
//     shared-file or shared-script relation webs are not drawn.
//   * NPC proxies with explicit npcProxyDialogAttachments expose their owning
//     mission and quest ids as selectable phases; no order is derived from
//     proxy ids, registration order or coordinates.
//   * Selecting a named mission strictly isolates markers, quest routes, Story
//     stops, 3D pins/NPCs, Map Index entries, and file lists to that mission
//     (and its unnamed `<id>d<N>` runtime sub-stages); missionless persistent
//     world entities are explored separately under `__world__` (World Free-Roam).
//   * Missions with `MapConfig.sceneStateConditions` or `LevelScript` dynamic
//     actions expose a scene progression timeline and drive conditional 3D
//     `sceneStates` chunk overlays as Story walkthrough stops advance.
//   * Enemy, device, scenery and travel markers use distinct glyphs; grenade
//     towers keep their Factory/Combat/Model evidence. Enemy labels resolve
//     through EnemyTemplateDisplayInfo plus localized text; reading points use
//     the generated Story title instead of their text_* key.
//   * Unresolved evidence gets default-hidden layers: empty int_empty shells
//     in an unresolved-empty-slot layer, unresolved script-target references
//     in a candidate layer.
//
// Inspector
//   * Strong identity links stay separate from weak spatial or mission
//     context; proximity is never upgraded into ownership.
//   * Opening WorldEntityRegistry.json from a registry-backed point resolves
//     its exact world id or script-id/slot pair, jumps to the matched row and
//     paired brief-info index, and highlights the excerpt.
//   * A node with a generated Story conversation shows that conversation as
//     its reader-facing file; placement, registry and script files stay
//     behind Show debug info. Map-wide files and weak links are debug-only
//     unless they have an exact Story deep link, and turning debug off closes
//     a file viewer whose link is no longer visible.
(() => {
  // The SVG world projection below is authoritative: viewBox size, padding and
  // plot() must stay byte-identical to the published coordinate contract.
  // Zoom/pan is layered strictly on top of it as a group transform, so screen
  // navigation never rewrites world coordinates.
  const WIDTH = 1024;
  const HEIGHT = 1280;
  const PAD = 64;
  const MIN_SCALE = 0.3; // a whole region can span several zone maps of canvas
  const MAX_SCALE = 48;
  const ENTITY_SCALE_MIN = 0.5;
  const ENTITY_SCALE_MAX = 3;
  const ENTITY_SCALE_STEP = 1.25;
  const POINT_HEIGHT_SLICE_COUNT = 32;
  const MAP_ASSET_VERSION = "20261002-map-devices";
  const PAN_OVERHANG = 96; // px of surface a pan may run past the content edge
  const MAP_RAIL_OFFSET = 0; // .mr-map occupies its own center flex pane between rails
  const LABEL_ZOOM = 1.7; // minor entity labels stay hidden below this zoom
  const GEO_LABEL_ZOOM = 0.3; // keep one primary name per sibling at region view
  const GEO_LOCAL_ZOOM = 1.25; // reveal local place names after the map is readable
  const GEO_ALL_ZOOM = 2.2; // allow dense local names only when zoomed in
  const LABEL_CHAR = 7.3; // 12px monospace advance, used for overlap boxes
  const LABEL_LINE = 14;
  // Entity names are Chinese, and a CJK glyph fills a full-width monospace cell.
  // Counting it as one advance under-measures the box and lets labels overlap.
  const WIDE_GLYPH = /[⺀-⿟぀-ヿ㐀-䶿一-鿿가-힯]/;
  const PAN_STEP = 48; // px moved per arrow key press
  // Kept in sync with the --mr-* custom properties in style.css.
  const KIND_COLORS = {
    story: "#c8410f",
    travel: "#2b6cb0",
    device: "#a2660a",
    script_target: "#315f91",
    script_target_candidate: "#4d668f",
    empty_slot: "#6f7780",
    scenery: "#7a6a52",
    trigger: "#7759a8",
    enemy: "#b0342c",
    // npc used to share the quest green, which made the two layers
    // indistinguishable on the map. It now owns the yellow-green slot.
    npc: "#4d8a1f",
    spawn: "#367f84",
    narrative: "#a03c86",
    collectible: "#8a7b1f",
    waypoint: "#4a6b8a",
  };
  const QUEST_COLOR = "#2f7d4f";
  const MAX_PREVIEW_BYTES = 200000; // conv payloads carry large _debug blocks
  const MAX_DIALOG_LINES = 120;
  const MAX_RAW_CHARS = 12000;
  const MAX_TOKENS = 400;

  const FLY_SPEED_VALUES = ["0.5", "1", "2", "4", "0"];
  const readStoredFlySpeed = () => {
    try {
      const v = typeof localStorage !== "undefined" ? localStorage.getItem("webui.map.flySpeed") : null;
      return FLY_SPEED_VALUES.includes(v) ? v : "1";
    } catch {
      return "1";
    }
  };
  const tourIntervalMsForSpeed = (spd) => {
    const n = Number(spd);
    if (spd === "0" || n === 0) return 950;
    if (n <= 0.5) return 7600;
    if (n >= 4) return 1300;
    if (n >= 2) return 2400;
    return 4400;
  };

  const state = {
    index: null,
    map: null,
    selected: "",
    selectedVariant: "",
    regionScope: "single", // map01/map02: load one selected zone or the complete authored region
    kinds: new Set(),
    subKinds: new Set(),
    expandedKinds: new Set(["device", "travel"]),
    typeQuery: "",
    mapLayers: new Set(), // raw UILevelMapLoadConfig tier ids in the loaded region
    modelLayers: new Set(["terrain", "elevation", "surface", "water", "points"]),
    layerOpacities: { minimap: 1, terrain: 1, elevation: 1, surface: 1, water: 1, points: 0.82 },
    showMinimap: true,
    showQuests: false,
    lens: (typeof location !== "undefined" && /[?&]flow=1(?:&|#|$)/.test(String(location.href || ""))) ? "flow" : "atlas",
    mapPickerOpen: false,
    mapSearch: "",
    leftCollapsed: false,
    rightCollapsed: false,
    dirState: { tab: "stories", query: "", limit: 120, activeUid: "" },
    showStoryFlow: typeof location !== "undefined" && /[?&]flow=1(?:&|#|$)/.test(String(location.href || "")),
    showFlowEnvelopes: true,
    showFlowOrderEdges: false,
    flySpeed: readStoredFlySpeed(),
    showWorldItems: true,
    showBounds: typeof location !== "undefined" && /[?&]bounds=(?:1|true)(?:&|#|$)/.test(String(location.href || "")),
    propBoundaries: new Map(), // levelId -> { state, boundaries }
    storyOnly: false,
    mapMarkOnly: false,
    mission: "", // "" means every mission this level hosts
    missionPhase: "", // exact questId from an NPC dialog attachment; never inferred order
    bound: false,
    transform: { x: 0, y: 0, scale: 1 },
    entityScale: 1,
    nodes: [],
    locationLabels: [],
    encounter: null,
    selectedId: "",
    previewId: "",
    inspectorKey: "",
    pinChoices: null,
    filePath: "",
    filePathLabel: "",
    fileFocus: null,
    pendingFit: false,
    // A map switch should frame the selected map screen even when the clean
    // geographic view intentionally has no entity nodes enabled. Keep this
    // target separate from pendingFit so mission changes still fit nodes.
    pendingFitTarget: "nodes",
    dragging: null,
    pointers: new Map(),
    pinch: null,
    animation: 0,
    suppressClickUntil: 0,
    observer: null,
    fileCache: new Map(),
    fileFlight: new Map(),
    payloads: new Map(), // levelId -> payload; siblings of a region share the cache
    backgrounds: [], // every region zone's map screen, in stable draw order
    modelBackgrounds: [], // recovered geometry, retained even when a minimap is authoritative
    layerBackgrounds: [], // transparent tier overlays, kept separate from base screens
    floorHitAreas: [], // tier rectangles, including overlays not currently selected
    pointHeightRange: null, // exact world-Y bounds and the active two-thumb interval
    displayMenuOpen: false, // retained while layer changes rebuild the map DOM
    contentBox: null, // plotted content extent in viewBox units, for the pan clamp
    selectedMapBox: null, // selected level's fitted background rectangle
    projection: null, // current world X/Z <-> untransformed SVG canvas contract
    lastNodeScale: null, // skip per-node writes while a pan keeps the same scale
    lastLocationScale: null,
    loadRequest: 0,
    mapLoadRequest: 0,
    loadController: null,
    flowModel: null,
    flowNodes: [],
    walkStepIndex: -1,
    tourTimer: 0,
    _sync3dResetCamera: false,
  };

  // The page re-renders its whole DOM on every filter change, so floating panel
  // positions and collapsed states live outside the element tree.
  const panelUi = new Map();
  const pointPixelCache = new Map();
  const pointSampleCache = new Map();
  let pointFilterTimer = 0;
  let pointFilterToken = 0;

  const root = () => document.querySelector("#map-app");
  const mapEl = () => root()?.querySelector(".mr-map");
  const svgEl = () => root()?.querySelector(".mr-canvas");
  const esc = (v) => (window.WebUI?.escapeHtml
    ? window.WebUI.escapeHtml(v)
    : String(v ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;"));
  const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
  const isTerrainBytePreview = (underlay) => underlay?.status === "terrain_height_grid_diagnostic";
  const pointHeightMasks = () => state.modelBackgrounds
    .map((row) => row.pointCloudOverlay?.sampleSet || row.pointCloudOverlay?.heightMask)
    .filter((row) => row?.src && Number.isFinite(Number(row.elevationRange?.min)) && Number.isFinite(Number(row.elevationRange?.max)));
  const resetPointHeightRange = () => {
    const masks = pointHeightMasks();
    if (!masks.length) {
      state.pointHeightRange = null;
      return;
    }
    const min = Math.min(...masks.map((row) => Number(row.elevationRange.min)));
    const max = Math.max(...masks.map((row) => Number(row.elevationRange.max)));
    state.pointHeightRange = { min, max, low: min, high: max };
  };
  const formatHeight = (value) => `${Math.round(Number(value) * 10) / 10}m`;
  // Mission text carries inline rich-text tags such as <@qu.key>; strip them
  // the same way the mission-pipeline view does instead of rendering markup.
  const plainText = (value) => String(value ?? "").replace(/<@[^>]*>/g, "").replace(/<\/[^>]+>/g, "").replace(/<[^>]+>/g, "").replaceAll("\\n", " ").trim();
  // The builder marks registry-placed nodes with `registryBacked` instead of
  // repeating one identical 7 MB registry path on thousands of markers. The pin
  // is rebuilt here from the node's own level entry, so the inspector shows the
  // same evidence it always did without the payload carrying it per node. In a
  // region surface a marker may come from any sibling level, so the pin comes
  // from that level's payload, not from the selected one.
  const registryPin = (node) => {
    const source = state.payloads.get(node?.levelId) || state.map;
    return ((source?.relatedFiles) || []).find((row) => row?.relation === "entity_registry");
  };
  const registryFocus = (node) => {
    const identity = String(node?.identity || "");
    let match = /^world:(.+)$/.exec(identity);
    if (match) return { kind: "world", logicId: match[1] };
    match = /^script:([^:]+):([^:]+)$/.exec(identity);
    if (match) return { kind: "script", scriptIdGlobal: match[1], slotId: match[2] };
    match = /^npc:(.+)$/.exec(identity);
    return match ? { kind: "npc", logicId: match[1] } : null;
  };
  const relatedFiles = (node) => {
    const rows = (node?.relatedFiles || []).filter((row) => row && row.path);
    const source = state.payloads.get(node?.levelId) || state.map;
    if (node?.interactive) {
      for (const [key, row] of Object.entries(source?.interactiveCatalog?.sourceFiles || {})) {
        if (key !== "table" && node.interactive.nameEvidence !== "exact") continue;
        if (row?.path && !rows.some((pin) => pin.path === row.path)) rows.push(row);
      }
    }
    const registry = node?.registryBacked ? registryPin(node) : null;
    if (!registry || rows.some((row) => row.path === registry.path)) return rows;
    return [...rows, { ...registry, note: t("registryBacked"), focus: registryFocus(node) }];
  };
  const fileName = (path) => String(path || "").replace(/\\/g, "/").split("/").filter(Boolean).pop() || String(path || "");
  const FLOW_TIER_COLORS = {
    exact: "#c8410f",
    script_envelope: "#b75d12",
    quest_anchor: "#2f7d4f",
    chained_anchor: "#7759a8",
  };
  const kindColor = (node) => (node?.type === "flow_stop"
    ? (FLOW_TIER_COLORS[node.bestTier] || KIND_COLORS.story)
    : node?.type === "quest" ? QUEST_COLOR : KIND_COLORS[node?.kind] || "#8b9298");
  const KIND_LABELS = {
    en: { story: "Story", travel: "Travel", device: "Device", scenery: "Scenery", trigger: "Trigger zone", enemy: "Enemy", npc: "NPC", spawn: "Spawn", narrative: "Narrative", collectible: "Collectible", waypoint: "Waypoint", quest: "Quest", campfire_teleport: "TP Point", spaceship_visit_portal: "Spaceship visit portal", teleport_point: "Teleport point" },
    zh: { story: "剧情", travel: "移动设施", device: "交互装置", scenery: "场景物件", trigger: "触发区域", enemy: "敌人", npc: "NPC", spawn: "出生点", narrative: "叙事锚点", collectible: "收集物", waypoint: "任务坐标", quest: "任务点", campfire_teleport: "协议传送点", spaceship_visit_portal: "访问传送门", teleport_point: "传送点" },
  };
  const kindLabel = (kind) => (isZh() ? KIND_LABELS.zh : KIND_LABELS.en)[kind] || kind;
  const GENERIC_SUBTYPES = {
    zh: { interactive: "未细分交互物", facility: "未细分设施" },
    en: { interactive: "Other interactives", facility: "Other facilities" },
  };
  const subtypeLabel = (subKind, info = {}) => info.labels?.[isZh() ? "zh" : "en"]
    || GENERIC_SUBTYPES[isZh() ? "zh" : "en"][subKind]
    || (isZh() && info.label) || kindLabel(subKind).replaceAll("_", " ");
  // Small code-native glyphs are shared by the legend and the map itself.
  const DEVICE_GLYPHS = {
    power: "M1,-5 L-3,1 H0 L-1,5 L4,-1 H1 Z",
    hub: "M0,-5 L5,0 L0,5 L-5,0 Z M0,-2 V2 M-2,0 H2",
    box: "M-4,-3 H4 V4 H-4 Z M-4,-3 L0,-5 L4,-3 M0,-3 V4",
    travel: "M-5,-4 L5,-1 M-3,-3 V4 M3,-2 V4",
    combat: "M-4,4 V0 H1 L4,-4 M-2,4 H3 M0,-1 L2,1",
    plate: "M-5,2 L0,4 L5,2 L0,0 Z M0,-5 V-1 M-2,-3 L0,-1 L2,-3",
    lock: "M-4,-1 H4 V5 H-4 Z M-2,-1 V-3 A2,2 0 0 1 2,-3 V-1 M0,1 V3",
    switch: "M-4,4 H4 M0,4 V0 L3,-4 M1,-4 H4 V-1",
    laser: "M-5,0 H5 M-2,-4 L0,-1 L2,-4 M-2,4 L0,1 L2,4",
    repair: "M-4,4 L2,-2 M1,-5 V-2 H4 M4,-5 V-2 L2,0",
    purify: "M0,-5 L1,-1 L5,0 L1,1 L0,5 L-1,1 L-5,0 L-1,-1 Z",
    barrier: "M-4,-5 V5 M4,-5 V5 M-4,-3 L4,3 M-4,1 L1,5",
    door: "M-4,5 V-5 H4 V5 M1,0 H2 M-5,5 H5",
    water: "M0,-5 Q-6,1 -3,4 Q0,6 3,4 Q6,1 0,-5 Z",
    scan: "M-5,-2 V-5 H-2 M2,-5 H5 V-2 M5,2 V5 H2 M-2,5 H-5 V2 M-2,0 H2",
    camera: "M-5,-3 H-2 L-1,-5 H2 L3,-3 H5 V4 H-5 Z M2,0 A2,2 0 1 0 -2,0 A2,2 0 1 0 2,0",
    guide: "M0,5 V-2 M0,-2 Q-6,-7 -5,0 Q-4,4 0,1 Q4,4 5,0 Q6,-7 0,-2",
    flag: "M-3,5 V-5 H4 L2,-2 L4,1 H-3",
    terminal: "M-5,-4 H5 V2 H-5 Z M0,2 V5 M-3,5 H3 M-3,-2 H2",
    shop: "M-5,-1 L-3,-5 H3 L5,-1 Z M-4,0 V5 H4 V0 M-1,5 V2 H2 V5",
  };
  const deviceGlyph = (icon) => DEVICE_GLYPHS[icon]
    ? `<path class="mr-device-glyph" d="${DEVICE_GLYPHS[icon]}"/>` : "";
  const subtypeIcon = (icon) => icon && DEVICE_GLYPHS[icon]
    ? `<svg class="mr-type-icon" viewBox="-8 -8 16 16" aria-hidden="true">${deviceGlyph(icon)}</svg>` : "";
  // Re-plotting a full map is a few hundred milliseconds of SVG layout, and the
  // two-level layer tree invites several clicks in a row, so filter changes
  // coalesce into a single render. This deliberately uses a timer rather than
  // requestAnimationFrame: rAF does not fire while the tab is hidden, which
  // would leave a toggled filter silently unapplied until the tab is focused.
  let filterTimer = 0;
  function scheduleRender() {
    if (filterTimer) return;
    filterTimer = setTimeout(() => {
      filterTimer = 0;
      render();
    }, 0);
  }

  const allSubKinds = (map) => new Set(
    Object.values(map?.facets?.kinds || {}).flatMap((info) => Object.keys(info.subKinds || {}))
  );

  const mapFloorNumber = (layer) => {
    const key = String(layer?.nameKey || "");
    const match = key.match(/_layer_tips_([0-9]+)$/i);
    return match ? match[1] : "";
  };

  const mapLayerLabel = (layer) => {
    const number = mapFloorNumber(layer);
    const tier = layer?.tierId ?? layer?.id;
    if (number) return `${t("mapFloor")} ${number} / ${t("mapTier")} ${tier}`;
    return layer?.displayName ? `${layer.displayName} / ${t("mapTier")} ${tier}` : `${t("mapTier")} ${tier}`;
  };

  const mapLayerRange = (layer) => {
    const range = layer?.heightRange;
    if (!range || !Number.isFinite(Number(range.minY)) || !Number.isFinite(Number(range.maxY))) return "";
    return `Y ${Number(range.minY).toFixed(1)} - ${Number(range.maxY).toFixed(1)}`;
  };

  const orderedMapLayers = (rows) => [...rows].sort((a, b) => {
    const floorA = Number(mapFloorNumber(a));
    const floorB = Number(mapFloorNumber(b));
    if (floorA && floorB) return floorA - floorB;
    if (floorA) return -1;
    if (floorB) return 1;
    return Number(a.tierId) - Number(b.tierId) || String(a.id).localeCompare(String(b.id));
  });

  const modelLayerControlsHtml = () => {
    const hasMinimap = state.backgrounds.some((row) => row.sourceKind === "minimap");
    if (!state.modelBackgrounds.length && !hasMinimap) return "";
    const underlays = [...state.backgrounds, ...state.modelBackgrounds]
      .map((row) => row.elevationUnderlay)
      .filter((row) => row?.src);
    const hasTerrainPreview = underlays.some(isTerrainBytePreview);
    const rows = [
      ["terrain", "terrainBytePreview", hasTerrainPreview],
      ["elevation", "modelElevation", underlays.some((row) => !isTerrainBytePreview(row))],
      ["surface", "modelSurface", state.modelBackgrounds.some((row) => row.status !== "inferred_registry_point_cloud_preview")],
      ["water", "modelWater", state.modelBackgrounds.some((row) => row.waterOverlay?.src || row.authoredWaterSurfaces?.length)],
      ["points", "modelPoints", state.modelBackgrounds.some((row) => row.pointCloudOverlay?.src)],
    ];
    const available = [
      ...(hasMinimap ? [["minimap", "minimapLayer", state.showMinimap]] : []),
      ...rows.filter(([, , present]) => present).map(([id, label]) => [id, label, state.modelLayers.has(id)]),
    ];
    return `<fieldset class="mr-model-layers" aria-label="${esc(t("modelLayers"))}">${available.map(([id, label, checked]) => {
      const opacity = Math.round((state.layerOpacities[id] ?? 1) * 100);
      const text = t(label);
      return `<div class="mr-model-layer-row"><input type="checkbox" data-map-display-layer="${id}" aria-label="${esc(text)}" ${checked ? "checked" : ""}><span>${esc(text)}</span><input type="range" min="0" max="100" step="1" value="${opacity}" data-map-layer-opacity="${id}" aria-label="${esc(`${text} ${t("layerOpacity")}`)}" title="${opacity}%"></div>`;
    }).join("")}${hasTerrainPreview ? `<p class="mr-terrain-byte-note">${esc(t("terrainBytePreviewBoundary"))}</p>` : ""}</fieldset>`;
  };
  KIND_LABELS.en.empty_slot = "Unresolved empty slots";
  KIND_LABELS.zh.empty_slot = "\u672a\u89e3\u6790\u7a7a\u69fd";
  KIND_LABELS.en.script_target_candidate = "Script target candidates";
  KIND_LABELS.zh.script_target_candidate = "\u811a\u672c\u76ee\u6807\u5019\u9009";
  KIND_LABELS.en.script_target = "Script action targets";
  KIND_LABELS.zh.script_target = "\u811a\u672c\u52a8\u4f5c\u76ee\u6807";
  const DEFAULT_HIDDEN_KINDS = new Set(["empty_slot", "script_target_candidate"]);

  // Published levels include declared dungeon scenes with no recovered points.
  // Group options by the builder's level family and show point/Story coverage;
  // zero counts do not mean the scene has no map geometry.
  // A level id alone does not say which place the reader is looking at, so
  // every level carries the display name the builder recovered from the
  // level's own table rows (LevelDescTable + per-language I18nTextTable),
  // keeping the id as the stable handle next to it.
  const escapeRegExp = (value) => String(value || "").replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const activeLevelsFor = (data) => (Array.isArray(data?.activeLevelIds) && data.activeLevelIds.length
    ? data.activeLevelIds
    : [...new Set([data?.levelId, state.selectedVariant, state.selected].filter(Boolean))]);
  const mergedMissionFacets = (data) => {
    const base = data?.facets?.missions || {};
    const flowMissions = window.WebUI?.mapStoryFlow?.missionsForLevels?.(activeLevelsFor(data)) || {};
    const merged = { ...base };
    for (const [mid, info] of Object.entries(flowMissions)) {
      if (!merged[mid]) merged[mid] = { markers: 0, questPoints: 0, stories: info.placedSteps || 0 };
    }
    return merged;
  };
  const unnamedSubMissions = (data, missionId) => {
    const id = String(missionId || "").trim();
    if (!id) return [];
    const pattern = new RegExp(`^${escapeRegExp(id)}d\\d+$`, "i");
    const facets = mergedMissionFacets(data);
    const details = data?.missionDetails || {};
    return Object.keys(facets).filter((sub) => (
      sub.toLowerCase() !== id.toLowerCase()
      && pattern.test(sub)
      && !String(details[sub]?.name || "").trim()
    ));
  };
  const WORLD_MISSION_ID = "__world__";
  const isNamedMission = (missionId) => Boolean(missionId && missionId !== WORLD_MISSION_ID);
  const missionScopeIds = (data, missionId) => {
    const id = String(missionId || "").trim();
    if (!id || id === WORLD_MISSION_ID) return new Set();
    const facets = mergedMissionFacets(data);
    const exact = Object.keys(facets).find((key) => key.toLowerCase() === id.toLowerCase()) || id;
    return new Set([exact, ...unnamedSubMissions(data, exact)]);
  };
  const missionTitle = (id, detail = {}, data = null) => {
    if (detail.name) return `${id} · ${detail.name}`;
    const base = String(id || "").replace(/d\d+$/i, "");
    const parentName = base && base !== id ? (data?.missionDetails?.[base]?.name || "") : "";
    return parentName ? `${id} · ${parentName}` : id;
  };
  const mapTitle = (row) => {
    if (row.name) return `${row.name} (${row.id})`;
    const missions = row.missions || [];
    const missionNames = row.missionNames || {};
    const missionSet = new Set(missions);
    const rootMissions = missions.filter((mission) => {
      const base = String(mission || "").replace(/d\d+$/i, "");
      const ownName = missionNames[mission] || row.missionDetails?.[mission]?.name || "";
      return !(base !== mission && !ownName && missionSet.has(base));
    });
    if (rootMissions.length === 1) {
      const mission = rootMissions[0];
      const name = missionNames[mission] || row.missionDetails?.[mission]?.name || "";
      return `${missionTitle(mission, { name })} (${row.id})`;
    }
    return row.label;
  };

  let mapUpdateFacets;
  const updateFacets = () => mapUpdateFacets ||= window.WebUI.facets.create({
    countMode: "total",
    groups: [window.WebUI.updateBadges.filterGroup("map", (row) => window.WebUI.updateBadges.statuses("map", [row.id, ...(row.variants || []).map((variant) => variant.id)]))],
    onChange: () => refreshMapTree(),
  });
  const refreshMapTree = () => {
    const nav = root()?.querySelector(".mr-map-column");
    if (!nav) return;
    nav.querySelectorAll(".mr-map-group, .mr-map-empty").forEach((group) => group.remove());
    nav.insertAdjacentHTML("beforeend", mapTreeHtml());
    nav.querySelectorAll("[data-map-id]").forEach((button) => button.addEventListener("click", () => {
      state.mapPickerOpen = false;
      void switchMap(button.dataset.mapId);
    }));
  };
  const mapTreeHtml = () => {
    const sort = state.mapSort || "default";
    const query = String(state.mapSearch || "").trim().toLowerCase();
    const compare = (a, b) => {
      if (sort === "stories") return (b.storyKeyCount || 0) - (a.storyKeyCount || 0);
      return String(sort === "name" ? mapTitle(a) : a.id).localeCompare(String(sort === "name" ? mapTitle(b) : b.id), undefined, { numeric: true });
    };
    const groups = new Map();
    for (const row of updateFacets().filter(state.index?.maps || []).sort(window.WebUI.sorting.comparator("map-sort", (a, b) => sort === "default" ? (state.index.maps.indexOf(a) - state.index.maps.indexOf(b)) : compare(a, b)))) {
      if (query) {
        const hay = `${mapTitle(row)} ${row.id} ${row.family || ""} ${(row.missions || []).join(" ")}`.toLowerCase();
        if (!hay.includes(query)) continue;
      }
      const family = row.family || "Other";
      if (!groups.has(family)) groups.set(family, []);
      groups.get(family).push(row);
    }
    if (!groups.size) return `<p class="mr-map-empty">${esc(isZh() ? "没有符合筛选条件的地图。" : "No maps match these filters.")}</p>`;
    return [...groups.entries()].map(([family, rows]) => `<section class="mr-map-group"><h3>${esc(family)}</h3>${rows.map((row) => (
      `<button type="button" class="mr-map-item${row.id === state.selected ? " is-active" : ""}" data-map-id="${esc(row.id)}" title="${esc(mapTitle(row))}"><b>${esc(mapTitle(row))} ${window.WebUI.updateBadges.html("map", [row.id, ...(row.variants || []).map((variant) => variant.id)])}</b><span>${row.storyKeyCount || 0}${esc(t("countStories"))}</span></button>`
    )).join("")}</section>`).join("");
  };

  const mapOptions = () => {
    const groups = new Map();
    for (const row of state.index?.maps || []) {
      const family = row.family || "—";
      if (!groups.has(family)) groups.set(family, []);
      groups.get(family).push(row);
    }
    const familyPriority = (rows) => {
      const key = regionKey(rows[0]?.id || "");
      return key === "base01" ? 0 : key === "map01" ? 1 : key === "map02" ? 2 : 3;
    };
    return [...groups.entries()]
      .sort((a, b) => familyPriority(a[1]) - familyPriority(b[1]) || a[0].localeCompare(b[0]))
      .map(([family, rows]) => {
      const options = rows.map((row) => {
        const counts = [
          row.markerCount ? `${row.markerCount}${t("countMarkers")}` : "",
          row.storyKeyCount ? `${row.storyKeyCount}${t("countStories")}` : "",
        ].filter(Boolean).join(" · ");
        const label = counts ? `${mapTitle(row)} — ${counts}` : mapTitle(row);
        return `<option value="${esc(row.id)}" ${row.id === state.selected ? "selected" : ""}>${esc(label)}</option>`;
      }).join("");
      return `<optgroup label="${esc(family)}">${options}</optgroup>`;
    }).join("");
  };

  // The layer tree is two levels deep because "collectible" is not one thing:
  // chests, ore nodes and currency pickups are separate answers to separate
  // questions. A kind with a single subKind stays a plain row - nesting it would
  // be noise. Published facets supply totals; plotted rows supply shown counts.
  const layerTreeHtml = (data, markerRows) => {
    const kinds = data.facets?.kinds || {};
    const shownCounts = new Map();
    for (const row of markerRows) {
      for (const key of [row.kind, `${row.kind}:${row.subKind || row.kind}`]) {
        shownCounts.set(key, (shownCounts.get(key) || 0) + 1);
      }
    }
    const countHtml = (key, total) => `<span class="mr-layer-count" title="${isZh() ? "已显示 / 总计" : "Shown / total"}">${shownCounts.get(key) || 0}/${total}</span>`;
    return Object.entries(kinds).map(([kind, info]) => {
      // The chip carries its layer's own hue when checked (--mr-chip), so a
      // green swatch never sits on an orange "on" tint.
      const color = KIND_COLORS[kind] || "#8b9298";
      const swatch = `<span class="mr-swatch" style="background:${esc(color)}"></span>`;
      const subs = Object.entries(info.subKinds || {});
      const single = subs.length === 1 ? subs[0] : null;
      const selected = state.kinds.has(kind) ? subs.filter(([sub]) => state.subKinds.has(sub)).length : 0;
      const partial = selected > 0 && selected < subs.length;
      const search = single ? `${kindLabel(kind)} ${single[0]} ${single[1].label || ""} ${Object.values(single[1].labels || {}).join(" ")}` : "";
      const shown = single?.[1].labels ? subtypeLabel(...single) : kindLabel(kind);
      const head = `<label class="mr-layer" ${single ? `data-type-search="${esc(search.toLowerCase())}"` : ""} style="--mr-chip:${esc(color)}" title="${esc(`${kindLabel(kind)} · ${info.count}${t("countMarkers")}${info.storyCount ? ` · ${info.storyCount}${t("countStories")}` : ""}`)}">`
        + `<input type="checkbox" data-map-kind="${esc(kind)}" ${state.kinds.has(kind) && !partial ? "checked" : ""}>`
        + `${subtypeIcon(single?.[1].icon) || swatch}${esc(shown)}${countHtml(kind, info.count)}</label>`;
      if (subs.length < 2) return `<div class="mr-layer-group">${head}</div>`;
      const rows = subs
        .sort((a, b) => b[1].count - a[1].count)
        .map(([subKind, sub]) => {
          const shown = subtypeLabel(subKind, sub);
          const title = sub.label && sub.label !== subKind ? `${sub.label} / ${subKind}` : subKind;
          const search = `${kindLabel(kind)} ${subKind} ${sub.label || ""} ${Object.values(sub.labels || {}).join(" ")}`;
          return `<label class="mr-layer mr-sublayer" data-type-search="${esc(search.toLowerCase())}" style="--mr-chip:${esc(color)}" title="${esc(title)}"><input type="checkbox" data-map-parent="${esc(kind)}" data-map-subkind="${esc(subKind)}" ${state.kinds.has(kind) && state.subKinds.has(subKind) ? "checked" : ""}>`
            + `${subtypeIcon(sub.icon)}${esc(shown)}${countHtml(`${kind}:${subKind}`, sub.count)}</label>`;
        })
        .join("");
      const selectionLabel = selected ? `${isZh() ? "已选" : "Selected"} ${selected}/${subs.length}` : String(subs.length);
      return `<div class="mr-layer-group"><div class="mr-layer-heading">${head}</div><details class="mr-type-details" data-map-type-group="${esc(kind)}" ${state.expandedKinds.has(kind) ? "open" : ""}><summary>${isZh() ? "细分类别" : "Subtypes"} · <span class="mr-type-selection">${selectionLabel}</span></summary><div class="mr-sublayers">${rows}</div></details></div>`;
    }).join("");
  };

  const sortedMissionsForMap = (data) => {
    const details = data?.missionDetails || {};
    const activeLevels = activeLevelsFor(data);
    const flowMissions = window.WebUI?.mapStoryFlow?.missionsForLevels?.(activeLevels) || {};
    const facets = mergedMissionFacets(data);
    return Object.entries(facets)
      .map(([id, counts]) => [id, {
        ...counts,
        ...(details[id] || {}),
        stories: Math.max(Number(counts?.stories || 0), Number(flowMissions[id]?.placedSteps || 0)),
        totalSteps: Number(flowMissions[id]?.totalSteps || counts?.stories || 0),
        name: details[id]?.name || flowMissions[id]?.name || "",
      }])
      .sort((a, b) => {
        const mainA = /^e\d+/i.test(a[0]) ? 2 : /^c\d+/i.test(a[0]) ? 1 : 0;
        const mainB = /^e\d+/i.test(b[0]) ? 2 : /^c\d+/i.test(b[0]) ? 1 : 0;
        const scoreA = (a[1].stories || 0) * 3 + (a[1].questPoints || 0) * 2 + (a[1].markers || 0);
        const scoreB = (b[1].stories || 0) * 3 + (b[1].questPoints || 0) * 2 + (b[1].markers || 0);
        return scoreB - scoreA || mainB - mainA || a[0].localeCompare(b[0], undefined, { numeric: true });
      });
  };

  const pickPrimaryMission = (data) => {
    const def = resolveMissionSelection(data, data?.defaultMission);
    if (def) return def;
    const list = sortedMissionsForMap(data);
    if (list.length) return list[0][0];
    return (data?.markers || []).length ? WORLD_MISSION_ID : "";
  };

  const countMissionlessMarkers = (data) =>
    (data?.markers || []).filter(
      (r) => !((r.missions && r.missions.length) || (r.missionContexts && r.missionContexts.length)),
    ).length;

  const missionQuickBarHtml = (data) => {
    const missions = sortedMissionsForMap(data);
    const worldCount = countMissionlessMarkers(data);
    if (!missions.length && !worldCount) return "";
    const scopeIds = missionScopeIds(data, state.mission);
    const facets = mergedMissionFacets(data);
    const hasExactSelected = !!(isNamedMission(state.mission) && facets[state.mission]);
    const missionOpts = missions.map(([id, info]) => {
      const selected = id === state.mission || (!hasExactSelected && scopeIds.has(id));
      const countTxt = info.stories ? ` — ${info.stories}${t("countStories")}` : "";
      return `<option value="${esc(id)}" ${selected ? "selected" : ""}>${esc(`${missionTitle(id, info, data)}${countTxt}`)}</option>`;
    }).join("");
    const worldOpt = worldCount
      ? `<option value="${WORLD_MISSION_ID}" ${state.mission === WORLD_MISSION_ID ? "selected" : ""}>${esc(isZh() ? `🌍 世界常驻探索（无任务对象 · ${worldCount}）` : `🌍 World Free-Roam (Missionless · ${worldCount})`)}</option>`
      : "";
    const options = missions.length && worldOpt
      ? `<optgroup label="${esc(isZh() ? "单任务视图（每次仅显示一个任务）" : "Single Mission (1 mission at a time)")}">${missionOpts}</optgroup><optgroup label="${esc(isZh() ? "无任务世界探索" : "Missionless Exploration")}">${worldOpt}</optgroup>`
      : `${missionOpts}${worldOpt}`;
    return `<div class="mr-rail-mission-row">
      <span class="mr-rail-mission-label">${esc(isZh() ? "当前任务" : "Mission")}</span>
      <select class="mr-mission-quick-select" data-map-mission-select aria-label="${esc(isZh() ? "选择当前显示的任务（每次仅显示一个任务）" : "Select active mission (one mission shown at a time)")}">${options}</select>
    </div>`;
  };

  // Show strictly the active mission's files when a single mission is selected so
  // unrelated missions' file inventories never clutter the map.
  const missionSelectHtml = (data) => {
    const activeLevels = activeLevelsFor(data);
    const facets = mergedMissionFacets(data);
    const missions = sortedMissionsForMap(data);
    if (state.mission === WORLD_MISSION_ID) {
      return `<p class="mr-note">${esc(isZh() ? "当前为「世界常驻探索」模式，仅显示不属于任何任务的常驻世界物件与文献。" : "World Free-Roam mode: showing only missionless persistent world entities and documents.")}</p>`;
    }
    if (!missions.length) return `<p class="mr-note">${esc(t("missionNone"))}</p>`;
    const scopeIds = missionScopeIds(data, state.mission);
    const hasExactSelected = !!(isNamedMission(state.mission) && facets[state.mission]);
    const visibleMissions = isNamedMission(state.mission) && scopeIds.size
      ? missions.filter(([id]) => id === state.mission || scopeIds.has(id))
      : missions;
    const rows = visibleMissions
      .map(([id, counts]) => {
        const active = id === state.mission || (!hasExactSelected && scopeIds.has(id));
        const files = (counts.files || []).map((path) => `<li><a href="/${esc(path)}" target="_blank" rel="noreferrer" title="${esc(path)}">${esc(fileName(path))}</a>${storyLink(path)}</li>`).join("");
        const otherLevels = window.WebUI?.mapStoryFlow?.missionOtherLevels?.(id, activeLevels) || [];
        const targetLevels = otherLevels.length
          ? otherLevels
          : (id === "e0m0" && data.levelId === "indie_dg002" ? ["indie_dg004"] : []);
        const transitionButtons = targetLevels.map((lvl) => {
          const mapRow = (state.index?.maps || []).find((row) => row.id === lvl || (row.variants || []).some((v) => v.id === lvl));
          if (!mapRow) return "";
          const shortTarget = mapRow.name ? `${mapRow.name} (${lvl})` : lvl.replace(/^indie_/, "");
          const hint = id === "e0m0" && lvl === "indie_dg004" ? t("missionNextMap") : (isZh() ? "切换至此任务的关联地图" : "Switch to linked mission map");
          return `<button type="button" class="mr-map-transition" data-flow-portal-map="${esc(lvl)}" data-flow-portal-mission="${esc(id)}"><b>${esc(id)} → ${esc(shortTarget)}</b><span>${esc(hint)}</span></button>`;
        }).join("");
        return `<details class="mr-mission-item${active ? " is-active" : ""}" ${active ? "open" : ""}>
          <summary data-map-mission="${esc(id)}"><b>${esc(missionTitle(id, counts, data))}</b><span>${counts.stories || 0}${esc(t("countStories"))}</span></summary>
          <div class="mr-mission-files">${transitionButtons}<div class="mr-mission-file-list"><span>${esc(`${t("missionFiles")} (${counts.files?.length || 0})`)}</span>${files ? `<ul>${files}</ul>` : `<p>${esc(t("noFiles"))}</p>`}</div></div>
        </details>`;
      }).join("");
    return `<div class="mr-mission-list">${rows}</div>`;
  };

  // `?mission=<id>` from the Story page selects that mission once on the
  // linked map; later map switches use the map's own default mission.
  // When a parent mission owns zero direct points on a sub-stage map and one
  // unnamed `<id>d<N>` runtime stage owns the points, resolve directly to it.
  const urlQueryParam = (name) => {
    if (typeof location === "undefined" || !location?.href) return "";
    if (typeof URL === "function") {
      try { return new URL(location.href).searchParams.get(name) || ""; } catch { /* fallback */ }
    }
    const m = String(location.href).match(new RegExp(`[?&]${name}=([^&#]*)`));
    return m ? decodeURIComponent(m[1]) : "";
  };
  let linkedMissionPending = urlQueryParam("mission");
  const resolveMissionSelection = (map, rawId) => {
    const id = String(rawId || "").trim();
    if (!id) return "";
    const facets = mergedMissionFacets(map);
    const exactKey = Object.keys(facets).find((key) => key.toLowerCase() === id.toLowerCase());
    const subs = unnamedSubMissions(map, exactKey || id);
    const pointTotal = (key) => {
      const row = facets[key] || {};
      return Number(row.markers || 0) + Number(row.questPoints || 0) + Number(row.stories || 0);
    };
    if (exactKey) {
      const populatedSubs = subs.filter((sub) => pointTotal(sub) > 0);
      if (pointTotal(exactKey) === 0 && populatedSubs.length === 1) return populatedSubs[0];
      return exactKey;
    }
    if (subs.length === 1) return subs[0];
    return subs.length > 1 ? id : "";
  };
  const consumeLinkedMission = (map) => {
    const id = linkedMissionPending;
    linkedMissionPending = "";
    return resolveMissionSelection(map, id);
  };

  const revealSelectedMap = (host) => {
    const column = host.querySelector(".mr-map-column");
    const selected = column?.querySelector(".mr-map-item.is-active");
    if (!column || !selected) return;
    const columnRect = column.getBoundingClientRect();
    const selectedRect = selected.getBoundingClientRect();
    column.scrollTop += selectedRect.top + selectedRect.height / 2
      - columnRect.top - columnRect.height / 2;
  };

  const npcPhaseSelectHtml = (data) => {
    if (!state.mission) return "";
    const activeMissions = missionScopeIds(data, state.mission);
    const phases = new Set();
    for (const row of data.markers || []) {
      if (row.kind !== "npc") continue;
      for (const phase of row.missionPhases || []) {
        if (activeMissions.has(phase.missionId) && phase.questId) phases.add(phase.questId);
      }
    }
    const ordered = [...phases].sort((a, b) => a.localeCompare(b));
    if (ordered.length < 2) return "";
    return `<label class="mr-npc-phase"><span>${esc(t("npcMissionPhase"))}</span><select data-map-npc-phase><option value="">${esc(t("npcMissionPhaseAll"))}</option>${ordered.map((questId) => `<option value="${esc(questId)}" ${questId === state.missionPhase ? "selected" : ""}>${esc(questId)}</option>`).join("")}</select></label>`;
  };

  const mapVariantHtml = () => {
    const entry = (state.index?.maps || []).find((row) => row.id === state.selected);
    const variants = entry?.variants || [];
    if (variants.length < 2) return "";
    return `<div class="mr-map-variants" role="group" aria-label="${esc(t("mapVariants"))}">${variants.map((variant) => {
      const active = variant.id === state.selectedVariant;
      const counts = [
        variant.markerCount ? `${variant.markerCount}${t("countMarkers")}` : "",
        variant.storyKeyCount ? `${variant.storyKeyCount}${t("countStories")}` : "",
      ].filter(Boolean).join(" / ");
      return `<button type="button" class="mr-map-variant${active ? " is-active" : ""}" data-map-variant="${esc(variant.id)}" aria-pressed="${active ? "true" : "false"}"><b>${esc(mapTitle(variant))} ${window.WebUI.updateBadges.html("map", variant.id)}</b>${counts ? `<span>${esc(counts)}</span>` : ""}</button>`;
    }).join("")}</div>`;
  };

  const mapUpdateIds = () => {
    // The tree summarizes a group; this panel describes the selected file.
    return [state.selectedVariant || state.selected].filter(Boolean);
  };

  // A pinned dialog file is the same payload the Story view renders, so its
  // path carries everything the Story deep link needs. Deriving the data
  // language from the path keeps this view from having to track it separately.
  const CONV_PATH = /^webui\/data\/lang\/([^/]+)\/conv\/(.+)\.json$/;
  function storyRef(path) {
    const match = CONV_PATH.exec(String(path || "").replace(/\\/g, "/"));
    if (!match) return null;
    const params = new URLSearchParams();
    params.set("lang", match[1]);
    params.set("ui", isZh() ? "zh" : "en");
    params.set("story", match[2]);
    return { key: match[2], href: `?${params.toString()}#story` };
  }

  const storyLink = (path, label) => {
    const ref = storyRef(path);
    return ref ? `<a class="mr-story-link" href="${esc(ref.href)}" title="${esc(`${t("openInStory")}: ${ref.key}`)}">${esc(label || t("story"))}</a>` : "";
  };

  const debugEnabled = () => document.body.classList.contains("show-debug")
    || document.querySelector("#show-debug")?.getAttribute("aria-pressed") === "true";

  // A generated conversation is the reader-facing result. Once a node has an
  // exact Story payload, normal mode shows only that payload; placement files,
  // registries, scripts, and the rest of the evidence inventory are debug-only.
  // Nodes without a Story payload keep their strong ownership file as a useful
  // fallback, while map-wide and weak evidence remain debug-only as before.
  const visibleFilePins = (pins, { mapWide = false } = {}) => {
    const rows = (pins || []).filter((pin) => pin?.path);
    if (debugEnabled()) return rows;
    const stories = rows.filter((pin) => storyRef(pin.path));
    if (stories.length) return stories;
    return rows.filter((pin) => !mapWide && pin.strength !== "weak");
  };

  const isEnvironmentTalkNode = (node) => [node?.detailId, node?.storyKey, node?.label, ...(node?.sceneKeys || [])]
    .some((value) => String(value || "").startsWith("env_envTalk"));
  const nodeDisplayLabel = (node) => {
    if (node.type === "flow_stop") return String(node.labelText || node.label || node.id);
    if (node.type === "quest") return String(node.questId).replace("e0m0_", "");
    const atlasName = window.WebUI?.mapAtlas?.locText?.(node.atlas?.displayLabel);
    if (atlasName) {
      return node.kind === "npc" && node.phaseLabel ? `${plainText(atlasName)} · ${node.phaseLabel}` : plainText(atlasName);
    }
    if (isEnvironmentTalkNode(node)) return isZh() ? "\u73af\u5883\u5bf9\u8bdd" : "Environment dialogue";
    const interactive = node.interactive;
    if (interactive && ["device", "travel", "scenery"].includes(node.kind)) {
      const language = isZh() ? "zh" : "en";
      const name = interactive.names?.[language] || interactive.labels?.[language];
      if (name) return plainText(name);
    }
    const alias = node.detailAlias && (isZh() ? node.detailAlias.zh : node.detailAlias.en);
    const base = alias && alias !== node.label ? `${alias} / ${node.label}` : String(node.label || node.identity);
    return node.kind === "npc" && node.phaseLabel ? `${base} · ${node.phaseLabel}` : base;
  };

  function labelWidth(text) {
    let cells = 0;
    for (const ch of String(text)) cells += WIDE_GLYPH.test(ch) ? 2 : 1;
    return cells * LABEL_CHAR;
  }

  const TEXT = {
    en: {
      title: "Map",
      layers: "Layers",
      objectFilters: "Object display",
      mapLayers: "Map floors",
      mapLayersNone: "No tier overlays are declared by this level's UILevelMapLoadConfig.",
      mapFloor: "Floor",
      mapTier: "tier",
      mapFloorNone: "Base map",
      mapFloorNoneHint: "Show the stitched geographic base without a floor overlay.",
      mapFloorChoose: "Displayed floor",
      mapFloorHover: "More floors here",
      mapFloorClickCycle: "Click to cycle",
      mapFloorCurrent: "Current",
      layerOpacity: "opacity",
      pointCloudHeight: "Point height",
      pointCloudHeightRange: "Visible point height range",
      pointCloudHeightMin: "Minimum visible point height",
      pointCloudHeightMax: "Maximum visible point height",
      evidence: "Evidence",
      surfaceAccuracy: "Surface accuracy",
      surface_inferred_hlod_crop: "Inferred HLOD crop",
      surface_exact_mesh_color_unverified: "Name-matched mesh preview - color unverified",
      surface_exact_mesh_partial_base_color: "Name-matched mesh preview - partial base color",
      surface_name_candidate_mesh_color_unverified: "Name-matched mesh preview - color unverified",
      surface_name_candidate_mesh_partial_base_color: "Name-matched mesh preview - partial base color",
      surface_exact_hlod_key_mesh_color_unverified: "Exact HLOD mesh placement - color unverified",
      surface_exact_hlod_key_mesh_partial_base_color: "Exact HLOD mesh placement - partial base color",
      surfaceNote_inferred_hlod_crop: "Exact danger markers define the crop; the source-art HLOD grid is inferred.",
      surfaceNote_exact_mesh_color_unverified: "The instance matrix is exact; prefab-to-Mesh ownership remains unproved.",
      surfaceNote_exact_mesh_partial_base_color: "The instance matrix is exact; Mesh ownership remains unproved and base color is partial.",
      surfaceNote_name_candidate_mesh_color_unverified: "The instance matrix is exact; prefab-to-Mesh ownership remains unproved.",
      surfaceNote_name_candidate_mesh_partial_base_color: "The instance matrix is exact; Mesh ownership remains unproved and base color is partial.",
      surfaceNote_exact_hlod_key_mesh_color_unverified: "The instance matrix and level/HLOD mesh key agree; color remains unverified.",
      surfaceNote_exact_hlod_key_mesh_partial_base_color: "The instance matrix and level/HLOD mesh key agree; base color is partial.",
      controls: "Controls",
      collapse: "Collapse panel",
      expand: "Expand panel",
      regionSurface: "zone map screens stitched into one seamless surface",
      selectedSurface: "selected zone map screen loaded; choose another zone to load the stitched region",
      regionScope: "Region range",
      regionScopeSingle: "Current zone",
      regionScopeAll: "All zones",
      loading: "Loading map recovery data...",
      mapSurface: "World map, pan and zoom surface",
      zoomIn: "Zoom in",
      zoomOut: "Zoom out",
      entitySize: "Entity size",
      entityZoomIn: "Enlarge entities",
      entityZoomOut: "Shrink entities",
      entityReset: "Reset entity size",
      modelLayers: "Recovered model layers",
      minimapLayer: "In-game minimap",
      modelSurface: "Color textures",
      modelElevation: "Grayscale elevation",
      terrainBytePreview: "Terrain _H byte preview",
      terrainBytePreviewBoundary: "This grayscale preview combines each two-byte _H texel as a little-endian integer. The game's scalar height decode, value ordering, and world-Y scale are unresolved.",
      modelWater: "Water evidence",
      authoredWaterFootprint: "Authored water footprint: exact LevelData to Mesh identity",
      observedWaterMesh: "Live capture: GetMesh returned a surface and delivered a Mesh to UpdataMesh. Final height and renderer visibility unobserved.",
      waterRequestedPosition: "Requested position",
      waterNoTickSamples: "No selected Tick calls or Transform position samples were captured.",
      waterNearStopPosition: "Observed near-stop Transform position (not final height)",
      waterSetupReturnPosition: "Observed Transform position at Setup return (not final height)",
      waterSetterReturnPosition: "Last observed selected set_position return",
      waterSetterSamples: "Selected set_position return samples",
      waterPostSetupIdMatched: "The post-Setup waterVolumeId matches the selected source ID.",
      waterLegacyIdCheck: "The saved v1 post-Setup ID check compared a string pointer as a number; ID equality is unknown.",
      waterPostSetupIdMismatch: "The post-Setup waterVolumeId field did not match the selected source ID.",
      modelPoints: "Colored point cloud",
      fit: "Fit",
      fitLong: "Fit all plotted nodes",
      reset: "Reset",
      resetLong: "Reset to full declared world bounds",
      zoomLevel: "Zoom",
      help: "Wheel or +/- zooms, drag or arrows pan, Tab walks the nodes, Enter pins one, Esc clears, 0 resets, F fits. Hover multi-floor areas and click to cycle.",
      questPoint: "Quest point",
      missionStart: "Mission start",
      missionEnd: "Mission end",
      entityNode: "Entity node",
      environmentTalk: "Environment dialogue",
      noNodes: "No plotted nodes for current layers.",
      questPoints: "quest points",
      entityMarkers: "markers",
      authoredMapMarks: "Authored map marks",
      mapMarksOnLevel: "registry-linked marks shown in this level",
      registryLinkedMarks: "registry-linked in the source corpus",
      sceneLinkedMarks: "with a direct authored scene",
      unmatchedRegistryMarks: "authored marks without a registry ID/position join",
      unplacedMapMarks: "authored marks without a direct scene",
      pinnedFiles: "pinned files",
      exactNpcs: "exact NPCs",
      storyNodes: "nodes with dialog",
      shownNodes: "shown by filters",
      countMarkers: " nodes",
      countStories: " stories",
      registryBacked: "Placed by the WorldEntityRegistry row for this level.",
      mission: "Mission",
      mapVariants: "Map items",
      missionAll: "All missions",
      missionNone: "No mission plots content in this level.",
      npcMissionPhase: "NPC mission phase",
      npcMissionPhaseAll: "All explicit phases",
      missionFiles: "Mission files",
      missionNextMap: "e0m0 finishes in this linked map",
      layersAll: "All",
      layersNone: "None",
      layersStory: "With dialog",
      layersMapMarks: "Authored marks",
      layerSelectionHint: "The overview starts as a clean geographic map. Enable quests, dialog markers, or other layers when needed.",
      loadError: "Map recovery data could not be loaded",
      retry: "Retry",
      questRoute: "Quest route",
      gridFit: "Background grid fit",
      gridFitOf: "of",
      gridFitMarkers: "marker transforms",
      inspector: "Inspector",
      inspectorHint: "Hover or Tab to a node to read it here; click to pin it and open its first file.",
      questId: "Quest id",
      questOrder: "Order",
      objective: "Objective",
      coordinates: "Coordinates",
      documentTitle: "Document title",
      triggerGeometry: "Trigger geometry",
      missionContext: "Mission context",
      name: "Label",
      kind: "Kind",
      identity: "Identity",
      detailId: "detailId",
      mapMarkTemplate: "Authored map mark",
      mapMarkGroup: "Map mark group key",
      mapMarkDefaultVisible: "Authored default visible",
      mapMarkEvidence: "Authored map mark evidence",
      interaction: "Interaction",
      evidenceField: "Evidence",
      storyKey: "Story key",
      eventName: "Event",
      action: "Action",
      actionBinding: "Action binding",
      actionBinding_exact_bound: "Exact action binding",
      actionBinding_exact_plus_unresolved: "Exact binding + unresolved references",
      actionBinding_unresolved_decoder: "Unresolved action format",
      actionBinding_unresolved_registry_bridge: "Exact action field; registry bridge unresolved",
      actionBinding_unresolved_member_layout: "Action field known; serialized member layout unresolved",
      actionBinding_no_reference_observed: "No reference observed in decoded evidence",
      controlledByTriggers: "Controlled by triggers",
      scenes: "Scenes",
      relatedFiles: "Related files",
      weakerLinks: "Weaker links",
      noFiles: "No file is pinned to this node.",
      openRaw: "raw",
      loadingFile: "Loading file...",
      fileError: "Failed to load file",
      emptyDialog: "This scene publishes no dialog lines (camera or timeline only).",
      moreLines: "more lines in the source file",
      sceneNotes: "Scene metadata",
      binaryNote: "Binary level-script payload; the readable identifiers it contains are listed below.",
      hexHead: "First bytes (hex)",
      registryMatch: "Exact WorldEntityRegistry row",
      registryMissing: "The requested registry identity was not found.",
      mapFiles: "Map-wide files",
      story: "story",
      openInStory: "Open in Story",
      noStoryAtNode: "No story information is linked to this map item.",
      unplacedStories: "Mission stories not on the map",
      unplacedActionTargets: "Script action targets without positions",
      reason_mission_scope_only: "Scoped to the whole mission",
      reason_cross_level_binding: "Driven from another level",
      reason_graph_evidence_only: "Ordering evidence only",
      reason_no_placement_evidence: "No spatial evidence",
      unplacedTriggers: "Stories on unplaced triggers",
      unlinkedFiles: "Unpinned mission files",
      noFilesLinked: "Every referenced mission file is pinned to a node.",
      boundsOutline: "Declared world bounds outline",
      minimapFrom: "in-game map texture",
      minimapTiles: "tiles",
      minimapTier: "layer",
      scene3d: "Recovered 3D models",
      scene3dHint: "Open a representative OBJ in the existing Assets 3D viewer. Mesh placement is inferred and diagnostic only.",
      streamingSceneHint: "The instance transform is exact. Static OBJ candidates match by name; prefab-to-Mesh ownership remains unproved.",
      exactHlodSceneHint: "The instance transform and level/HLOD Mesh key agree. This identifies the placed HLOD Mesh; runtime visibility remains unobserved.",
      scene3dUnplacedHint: "These level-matched OBJ exports have no recovered scene transform. Open them in Assets for inspection; they are not placed on this map.",
      scene3dUnavailable: "No safe OBJ model is published for this level; the map stays marker-only.",
      documentTitle: "\u6587\u6863\u540d",
    },
    zh: {
      objectFilters: "\u5bf9\u8c61\u663e\u793a",
      mapFloor: "\u697c\u5c42",
      mapTier: "\u5c42\u7ea7",
      mapFloorNone: "\u4ec5\u663e\u793a\u5e95\u56fe",
      mapFloorNoneHint: "\u663e\u793a\u62fc\u63a5\u540e\u7684\u5730\u7406\u5e95\u56fe\uff0c\u4e0d\u53e0\u52a0\u697c\u5c42\u56fe\u3002",
      mapFloorChoose: "\u5f53\u524d\u663e\u793a\u697c\u5c42",
      mapFloorHover: "\u6b64\u5904\u8fd8\u6709\u66f4\u591a\u697c\u5c42",
      mapFloorClickCycle: "\u70b9\u51fb\u5faa\u73af\u5207\u6362",
      mapFloorCurrent: "\u5f53\u524d",
      layerOpacity: "\u900f\u660e\u5ea6",
      pointCloudHeight: "\u70b9\u4e91\u9ad8\u5ea6",
      pointCloudHeightRange: "\u53ef\u89c1\u70b9\u4e91\u9ad8\u5ea6\u533a\u95f4",
      pointCloudHeightMin: "\u6700\u4f4e\u53ef\u89c1\u70b9\u4e91\u9ad8\u5ea6",
      pointCloudHeightMax: "\u6700\u9ad8\u53ef\u89c1\u70b9\u4e91\u9ad8\u5ea6",
      mapLayers: "地图楼层",
      mapLayersNone: "该关卡的 UILevelMapLoadConfig 未声明楼层叠图。",
      layerSelectionHint: "\u9ed8\u8ba4\u4ee5\u5e72\u51c0\u7684\u5730\u7406\u5730\u56fe\u663e\u793a\u3002\u9700\u8981\u65f6\u518d\u5f00\u542f\u4efb\u52a1\u3001\u5267\u60c5\u6216\u5176\u5b83\u6807\u8bb0\u3002",
      loadError: "\u65e0\u6cd5\u52a0\u8f7d\u5730\u56fe\u6062\u590d\u6570\u636e",
      retry: "\u91cd\u8bd5",
      title: "地图",
      layers: "图层",
      evidence: "证据",
      surfaceAccuracy: "表面准确度",
      surface_inferred_hlod_crop: "推断的 HLOD 裁切",
      surface_exact_mesh_color_unverified: "按名称匹配的网格预览 - 颜色未验证",
      surface_exact_mesh_partial_base_color: "按名称匹配的网格预览 - 部分基础色",
      surface_name_candidate_mesh_color_unverified: "按名称匹配的网格预览 - 颜色未验证",
      surface_name_candidate_mesh_partial_base_color: "按名称匹配的网格预览 - 部分基础色",
      surface_exact_hlod_key_mesh_color_unverified: "精确 HLOD 网格放置 - 颜色未验证",
      surface_exact_hlod_key_mesh_partial_base_color: "精确 HLOD 网格放置 - 部分基础色",
      surfaceNote_inferred_hlod_crop: "裁切范围由精确的危险地图标记确定；源美术 HLOD 网格为推断放置。",
      surfaceNote_exact_mesh_color_unverified: "实例矩阵精确；预制体到网格的归属尚未证实。",
      surfaceNote_exact_mesh_partial_base_color: "实例矩阵精确；网格归属尚未证实，基础色仅部分恢复。",
      surfaceNote_name_candidate_mesh_color_unverified: "实例矩阵精确；预制体到网格的归属尚未证实。",
      surfaceNote_name_candidate_mesh_partial_base_color: "实例矩阵精确；网格归属尚未证实，基础色仅部分恢复。",
      surfaceNote_exact_hlod_key_mesh_color_unverified: "实例矩阵与关卡 HLOD 网格键一致；颜色尚未验证。",
      surfaceNote_exact_hlod_key_mesh_partial_base_color: "实例矩阵与关卡 HLOD 网格键一致；基础色仅部分恢复。",
      controls: "控制面板",
      collapse: "收起面板",
      expand: "展开面板",
      regionSurface: "张区域地图屏按世界坐标拼成无缝整面",
      selectedSurface: "\u5df2\u52a0\u8f7d\u5f53\u524d\u533a\u57df\u5730\u56fe\u5c4f\uff1b\u9009\u62e9\u5176\u4ed6\u533a\u57df\u540e\u52a0\u8f7d\u62fc\u63a5\u5730\u56fe",
      regionScope: "\u533a\u57df\u8303\u56f4",
      regionScopeSingle: "\u5f53\u524d\u533a\u57df",
      regionScopeAll: "\u5168\u90e8\u533a\u57df",
      loading: "正在加载地图数据...",
      mapSurface: "世界地图，可平移缩放",
      zoomIn: "放大",
      zoomOut: "缩小",
      entitySize: "实体大小",
      entityZoomIn: "放大实体",
      entityZoomOut: "缩小实体",
      entityReset: "重置实体大小",
      modelLayers: "重建模型图层",
      minimapLayer: "游戏小地图",
      modelSurface: "彩色贴图",
      modelElevation: "灰度高程",
      terrainBytePreview: "Terrain _H 字节预览",
      terrainBytePreviewBoundary: "此灰度预览将每个 _H 纹素的两个字节按小端整数合并。游戏的标量高度解码、数值顺序及世界 Y 比例尚未证实。",
      modelWater: "水体证据",
      authoredWaterFootprint: "关卡配置水体范围：LevelData 与 Mesh 精确对应",
      observedWaterMesh: "实时采集：GetMesh 返回水面对象，Mesh 已传入 UpdataMesh；最终水位和渲染可见性尚未观测。",
      waterRequestedPosition: "请求位置",
      waterNoTickSamples: "本次没有采集到所选水面的 Tick 调用或 Transform 位置样本。",
      waterNearStopPosition: "停止前观测到的 Transform 位置（非最终水位）",
      waterSetupReturnPosition: "Setup 返回时观测到的 Transform 位置（非最终水位）",
      waterSetterReturnPosition: "最后一次观测到的选定 set_position 返回位置",
      waterSetterSamples: "选定 set_position 返回样本数",
      waterPostSetupIdMatched: "Setup 后的 waterVolumeId 与选定的源 ID 相同。",
      waterLegacyIdCheck: "已保存的 v1 采集将字符串指针当作数字比较；Setup 后的 ID 是否相等尚不确定。",
      waterPostSetupIdMismatch: "Setup 后的 waterVolumeId 字段与选定的源 ID 不一致。",
      modelPoints: "彩色点云",
      fit: "适配",
      fitLong: "适配全部节点",
      reset: "复位",
      resetLong: "复位到完整声明世界边界",
      zoomLevel: "缩放",
      help: "滚轮或 +/- 缩放，拖拽或方向键平移，Tab 遍历节点，Enter 固定，Esc 取消，0 复位，F 适配。悬浮多层区域可查看提示，点击循环切换楼层。",
      questPoint: "任务点",
      missionStart: "任务开始",
      missionEnd: "任务结束",
      entityNode: "实体节点",
      noNodes: "当前图层没有可绘制节点。",
      questPoints: "任务点",
      entityMarkers: "实体标记",
      authoredMapMarks: "配置地图标记",
      mapMarksOnLevel: "本关卡已显示的实体关联标记",
      registryLinkedMarks: "源数据中与实体关联",
      sceneLinkedMarks: "另有直接场景关联",
      unmatchedRegistryMarks: "未与实体 ID 和位置同时关联的配置标记",
      unplacedMapMarks: "缺少直接场景关联的配置标记",
      pinnedFiles: "关联文件",
      exactNpcs: "精确 NPC",
      storyNodes: "含剧情节点",
      shownNodes: "当前筛选显示",
      countMarkers: " 节点",
      countStories: " 剧情",
      registryBacked: "由本关卡的 WorldEntityRegistry 行确定坐标。",
      mission: "任务",
      mapVariants: "地图项目",
      missionAll: "全部任务",
      missionNone: "本关卡没有任务内容。",
      npcMissionPhase: "NPC 任务阶段",
      npcMissionPhaseAll: "全部明确阶段",
      missionFiles: "任务文件",
      missionNextMap: "e0m0 在此关联地图结束",
      layersAll: "全选",
      layersNone: "全不选",
      layersStory: "含剧情",
      layersMapMarks: "配置标记",
      questRoute: "任务路线",
      gridFit: "底图网格拟合",
      gridFitOf: "／共",
      gridFitMarkers: "个实体坐标",
      inspector: "详情",
      inspectorHint: "悬停或用 Tab 选中节点即可在此查看；点击可固定并打开首个文件。",
      questId: "任务 ID",
      questOrder: "顺序",
      objective: "目标",
      coordinates: "坐标",
      triggerGeometry: "触发体几何",
      missionContext: "任务上下文",
      name: "名称",
      kind: "类型",
      identity: "标识",
      detailId: "detailId",
      mapMarkTemplate: "地图标记模板",
      mapMarkGroup: "地图标记分组键",
      mapMarkDefaultVisible: "配置默认可见",
      mapMarkEvidence: "配置地图标记证据",
      interaction: "交互状态",
      evidenceField: "证据",
      storyKey: "剧情键",
      eventName: "事件",
      action: "动作",
      actionBinding: "动作绑定",
      actionBinding_exact_bound: "精确动作绑定",
      actionBinding_exact_plus_unresolved: "精确绑定 + 未解析引用",
      actionBinding_unresolved_decoder: "动作格式待解析",
      actionBinding_unresolved_registry_bridge: "动作字段精确；注册桥待恢复",
      actionBinding_unresolved_member_layout: "动作字段已知；序列化成员布局待恢复",
      actionBinding_no_reference_observed: "已解码证据中未观察到引用",
      controlledByTriggers: "控制触发链",
      scenes: "关联场景",
      relatedFiles: "关联文件",
      weakerLinks: "弱关联",
      noFiles: "该节点没有关联文件。",
      openRaw: "原文件",
      loadingFile: "正在加载文件…",
      fileError: "文件读取失败",
      emptyDialog: "该场景没有对白文本（仅镜头或时间轴）。",
      moreLines: "行未显示，请打开原文件",
      sceneNotes: "场景元数据",
      binaryNote: "二进制关卡脚本负载；下方列出其中可读的标识符。",
      hexHead: "起始字节（十六进制）",
      registryMatch: "WorldEntityRegistry 精确行",
      registryMissing: "未在注册表中找到请求的实体身份。",
      mapFiles: "地图级文件",
      story: "剧情",
      openInStory: "在剧情页打开",
      noStoryAtNode: "此地图项目没有关联的剧情信息。",
      unplacedStories: "未出现在地图上的任务剧情",
      unplacedActionTargets: "缺少坐标的脚本动作目标",
      reason_mission_scope_only: "仅限定到整个任务范围",
      reason_cross_level_binding: "由其他关卡驱动",
      reason_graph_evidence_only: "仅有顺序证据",
      reason_no_placement_evidence: "没有空间证据",
      unplacedTriggers: "触发体未定位的剧情",
      unlinkedFiles: "未固定的任务文件",
      noFilesLinked: "所有被引用的任务文件都已固定到节点。",
      boundsOutline: "声明世界边界轮廓",
      minimapFrom: "游戏内地图贴图",
      minimapTiles: "块",
      minimapTier: "\u56fe\u5c42",
      scene3d: "Recovered 3D models",
      scene3dHint: "Open a representative OBJ in the existing Assets 3D viewer. Mesh placement is inferred and diagnostic only.",
      streamingSceneHint: "实例变换为精确恢复。静态 OBJ 候选按名称匹配；预制体到网格的归属尚未证实。",
      exactHlodSceneHint: "实例变换与关卡 HLOD 网格键一致，因而可确定放置的 HLOD 网格；运行时可见性尚未观测。",
      scene3dUnavailable: "No safe OBJ model is published for this level; the map stays marker-only.",
    },
  };
  const isZh = () => String(window.WEBUI_UI_LOCALE || document.documentElement.lang || "zh").toLowerCase().startsWith("zh");
  const t = (key) => (isZh() ? TEXT.zh[key] : TEXT.en[key]) ?? TEXT.en[key] ?? key;

  async function fetchJson(path, { cache = "no-store", signal, onProgress } = {}) {
    const response = await window.WebUI.fetchWithProgress(path, { cache, signal, onProgress });
    if (!response.ok) throw new Error(`${response.status} ${path}`);
    return response.json();
  }

  function finitePosition(value) {
    if (!value || !Number.isFinite(Number(value.x)) || !Number.isFinite(Number(value.z))) return null;
    return { x: Number(value.x), y: Number.isFinite(Number(value.y)) ? Number(value.y) : null, z: Number(value.z) };
  }

  // ---------------------------------------------------------------- payload

  // Inspector and accessible name share this single field list, so a screen
  // reader never gets less than the visible panel. Empty payload fields are
  // dropped rather than rendered as placeholders.
  function fields(node) {
    const p = node.position;
    const coords = `X ${p.x} / Y ${p.y ?? "?"} / Z ${p.z}`;
    const triggerGeometry = node.triggerShape
      ? node.triggerShape.type === "box"
        ? `Box ${node.triggerShape.size?.x ?? "?"} × ${node.triggerShape.size?.z ?? "?"} m · Y ${node.triggerShape.rotation?.y ?? 0}°`
        : node.triggerShape.type === "polyline"
          ? `PolyLine ${(node.triggerShape.polyLinePoints || []).length} points`
          : `Sphere R ${node.triggerShape.radius ?? "?"} m`
      : "";
    const rows = node.type === "flow_stop"
      ? [
        [t("mission"), node.missionId],
        [isZh() ? "流程步序" : "Flow steps", node.badgeText],
        [isZh() ? "定位依据" : "Placement tier", window.WebUI?.mapStoryFlow?.tierLabel?.(node.bestTier) || node.bestTier],
        [t("evidenceField"), node.evidence],
        [t("triggerGeometry"), triggerGeometry],
        [isZh() ? "跨图衔接" : "Cross-map portals", (node.portals || []).map((portal) => `${portal.targetLevelName || portal.targetLevelId} (${portal.storyCount})`).join(", ")],
        [t("coordinates"), coords],
      ]
      : node.type === "quest"
      ? [
        [t("mission"), node.endpointRole ? t(node.endpointRole === "start" ? "missionStart" : "missionEnd") : ""],
        [t("questId"), node.questId],
        [t("questOrder"), Number.isFinite(Number(node.questOrder)) ? String(node.questOrder) : ""],
        [t("objective"), plainText(node.objective)],
        [t("coordinates"), coords],
      ]
      : [
        [t("name"), nodeDisplayLabel(node)],
        [t("kind"), kindLabel(node.kind)],
        [isZh() ? "细分类别" : "Subtype", node.interactive?.labels?.[isZh() ? "zh" : "en"]],
        [isZh() ? "名称来源" : "Name source", node.interactive?.nameEvidence === "exact" ? (isZh() ? "游戏建筑表" : "Game building table") : ""],
        [isZh() ? "分类依据" : "Classification", node.interactive?.classificationEvidence === "structuralOnly" ? (isZh() ? "按配置标识归类；不代表当前可交互" : "Configuration identifier family; does not establish current interactability") : ""],
        [isZh() ? "交互模板" : "Interactive template", node.interactive?.templateId],
        [isZh() ? "设施编号" : "Building ID", node.interactive?.buildingId],
        [t("identity"), node.identity],
        [t("detailId"), node.detailId],
        [t("mapMarkTemplate"), node.mapMark?.templateId],
        [t("mapMarkGroup"), node.mapMark?.groupKey],
        [t("mapMarkDefaultVisible"), node.mapMark ? String(node.mapMark.defaultVisible) : ""],
        [t("mapMarkEvidence"), node.mapMark?.evidence],
        [t("interaction"), node.interactionStatus],
        [t("documentTitle"), node.documentTitle],
        [t("storyKey"), node.storyKey],
        [t("eventName"), node.eventName],
        [t("actionBinding"), node.actionBindingStatus ? t(`actionBinding_${node.actionBindingStatus}`) : ""],
        [t("action"), node.action],
        [t("action"), (node.actions || []).map((action) => {
          const name = String(action?.name || "");
          const field = String(action?.fieldName || "");
          return name && field ? `${name}.${field}` : name || field;
        }).filter(Boolean).join("; ")],
        [t("controlledByTriggers"), (node.controlledByTriggers || []).map((trigger) => {
          const header = trigger.headerName || trigger.eventType || "";
          return trigger.triggerSlotId !== null && trigger.triggerSlotId !== undefined
            ? `${header} #${trigger.triggerSlotId}`
            : header;
        }).filter(Boolean).join("; ")],
        [t("npcMissionPhase"), (node.missionPhases || []).map((phase) => `${phase.missionId}: ${phase.questId}`).join(", ")],
        [t("missionContext"), (node.missionContexts || []).join(", ")],
        [t("triggerGeometry"), triggerGeometry],
        [t("evidenceField"), node.evidence],
        [t("coordinates"), coords],
      ];
    rows.push([t("scenes"), (node.sceneKeys || []).join(", ")]);
    return rows.filter(([, value]) => value !== null && value !== undefined && String(value) !== "");
  }

  const nodeTitle = (node) => (node.type === "flow_stop"
    ? String(node.label || node.labelText || node.id)
    : node.type === "quest" ? String(node.questId) : nodeDisplayLabel(node));
  const nodeRole = (node) => (node.type === "flow_stop"
    ? (window.WebUI?.mapStoryFlow?.tierLabel?.(node.bestTier) || (isZh() ? "剧情流程节点" : "Story flow stop"))
    : node.type === "quest"
      ? (node.endpointRole ? t(node.endpointRole === "start" ? "missionStart" : "missionEnd") : t("questPoint"))
      : t("entityNode"));
  const accessibleName = (node) => `${nodeRole(node)}: ${fields(node).map(([label, value]) => `${label} ${value}`).join(", ")}`;

  function priority(node) {
    if (node.id === inspectorTargetId()) return 5;
    // A pinned node outranks story/quest so hovering elsewhere never culls the
    // label of the node whose details the reader deliberately kept open.
    if (node.id === state.selectedId) return 4;
    if (node.type === "flow_stop") return 3.5;
    if (node.kind === "story") return 3;
    if (node.type === "quest") return 2;
    return 1;
  }

  // ---------------------------------------------------------------- file load

  // LevelScriptData files carry a `.json` name but hold a binary payload whose
  // readable content is its embedded identifier strings (sequence names, event
  // names, entity keys). A hex dump hides exactly that, so the viewer lists the
  // printable runs and keeps the hex as a secondary, collapsed view.
  function asciiTokens(buffer) {
    const tokens = [];
    const seen = new Set();
    let current = "";
    const flush = () => {
      if (current.length >= 4 && !seen.has(current)) {
        seen.add(current);
        tokens.push(current);
      }
      current = "";
    };
    for (const byte of buffer) {
      if (byte >= 0x20 && byte <= 0x7e) current += String.fromCharCode(byte);
      else flush();
      if (tokens.length >= MAX_TOKENS) break;
    }
    flush();
    return tokens;
  }

  async function getFile(href) {
    const url = String(href || "");
    if (!url) return { kind: "error", error: t("fileError") };
    if (state.fileCache.has(url)) return state.fileCache.get(url);
    if (state.fileFlight.has(url)) return state.fileFlight.get(url);

    const worker = (async () => {
      try {
        const response = await fetch(url, { cache: "no-store" });
        if (!response.ok) return { kind: "error", error: `${response.status} ${response.statusText}` };
        const buffer = new Uint8Array(await response.arrayBuffer());
        const text = new TextDecoder("utf-8", { fatal: false }).decode(buffer);
        const hasNull = text.includes("\u0000");
        const controls = [...buffer].filter((byte) => byte < 9 || byte === 11 || byte === 12 || (byte > 13 && byte < 32)).length;
        if (hasNull || (buffer.length && controls / buffer.length > 0.04)) {
          const hex = [...buffer.slice(0, 256)].map((byte) => byte.toString(16).padStart(2, "0")).join(" ");
          return { kind: "binary", byteLength: buffer.length, data: hex, tokens: asciiTokens(buffer) };
        }
        if (/WorldEntityRegistry\.json(?:$|[?#])/i.test(url)) {
          try {
            return { kind: "registry", byteLength: buffer.length, registry: JSON.parse(text) };
          } catch { /* malformed registry falls through to text preview */ }
        }
        // A conv payload is rendered as dialog rather than as JSON, so it is
        // parsed here once and cached in its parsed form.
        if (text.length <= MAX_PREVIEW_BYTES) {
          try {
            const parsed = JSON.parse(text);
            if (parsed && Array.isArray(parsed.lines) && parsed.key) {
              return { kind: "conv", byteLength: buffer.length, conv: parsed };
            }
          } catch { /* not JSON, fall through to the text preview */ }
        }
        return {
          kind: "text",
          byteLength: buffer.length,
          text: text.slice(0, MAX_RAW_CHARS),
          truncated: text.length > MAX_RAW_CHARS,
        };
      } catch (error) {
        return { kind: "error", error: String(error || t("fileError")) };
      } finally {
        state.fileFlight.delete(url);
      }
    })();

    state.fileFlight.set(url, worker);
    const result = await worker;
    state.fileCache.set(url, result);
    return result;
  }

  // ---------------------------------------------------------------- geometry

  function metrics() {
    const svg = svgEl();
    const map = mapEl();
    if (!svg || !map) return null;
    const svgRect = svg.getBoundingClientRect();
    const mapRect = map.getBoundingClientRect();
    if (!svgRect.width || !svgRect.height) return null;
    // All container pixels are measured from the padding-box origin, because
    // the tooltip is placed with absolute left/top against the padding box.
    const originX = mapRect.left + map.clientLeft;
    const originY = mapRect.top + map.clientTop;
    // The viewBox is letterboxed by preserveAspectRatio="xMidYMid meet", so k
    // and the offsets convert viewBox units to container pixels exactly.
    const k = Math.min(svgRect.width / WIDTH, svgRect.height / HEIGHT) || 1;
    return {
      k,
      ox: (svgRect.left - originX) + (svgRect.width - WIDTH * k) / 2,
      oy: (svgRect.top - originY) + (svgRect.height - HEIGHT * k) / 2,
      width: map.clientWidth,
      height: map.clientHeight,
      originX,
      originY,
    };
  }

  const toPixel = (m, point) => ({
    x: m.ox + m.k * (state.transform.x + state.transform.scale * point.x),
    y: m.oy + m.k * (state.transform.y + state.transform.scale * point.y),
  });

  function clamped(transform) {
    const scale = clamp(transform.scale, MIN_SCALE, MAX_SCALE);
    // A region surface extends past the canvas, so the pan limit is the plotted
    // content plus a fixed screen overhang, not the canvas edges: the whole
    // region stays reachable at any zoom without an arbitrary dead stop.
    const box = state.contentBox || { minX: 0, minY: 0, maxX: WIDTH, maxY: HEIGHT };
    const xMin = WIDTH - box.maxX * scale - PAN_OVERHANG;
    const xMax = PAN_OVERHANG - box.minX * scale;
    const yMin = HEIGHT - box.maxY * scale - PAN_OVERHANG;
    const yMax = PAN_OVERHANG - box.minY * scale;
    return {
      scale,
      x: clamp(transform.x, Math.min(xMin, xMax), Math.max(xMin, xMax)),
      y: clamp(transform.y, Math.min(yMin, yMax), Math.max(yMin, yMax)),
    };
  }

  function zoomed(factor, originPx) {
    const m = metrics();
    const current = state.transform;
    if (!m) return clamped({ ...current, scale: current.scale * factor });
    const point = originPx || { x: m.width / 2, y: m.height / 2 };
    const viewX = (point.x - m.ox) / m.k;
    const viewY = (point.y - m.oy) / m.k;
    const scale = clamp(current.scale * factor, MIN_SCALE, MAX_SCALE);
    const worldX = (viewX - current.x) / current.scale;
    const worldY = (viewY - current.y) / current.scale;
    return clamped({ scale, x: viewX - worldX * scale, y: viewY - worldY * scale });
  }

  function fitTransform(targetMode = state.pendingFitTarget) {
    const target = targetMode === "map" ? state.selectedMapBox : null;
    if (!state.nodes.length && !target) return { x: 0, y: 0, scale: 1 };
    if (target) {
      const width = Math.max(1, Number(target.w) || 1);
      const height = Math.max(1, Number(target.h) || 1);
      const scale = clamp(Math.min((WIDTH - 2 * PAD) / width, (HEIGHT - 2 * PAD) / height), MIN_SCALE, MAX_SCALE);
      return clamped({
        scale,
        x: WIDTH / 2 - scale * (Number(target.x) + width / 2) + MAP_RAIL_OFFSET,
        y: HEIGHT / 2 - scale * (Number(target.y) + height / 2),
      });
    }
    const xs = state.nodes.map((node) => node.plot.x);
    const ys = state.nodes.map((node) => node.plot.y);
    // plot() normalises against the extremes, so on a sparse map the outermost
    // nodes land exactly on the plot box edge and their markers and labels get
    // clipped. The margin scales with the occupied span, with a floor that
    // clears a marker plus its label on any map.
    const spanX = Math.max(...xs) - Math.min(...xs);
    const spanY = Math.max(...ys) - Math.min(...ys);
    const pad = Math.max(48, spanX * 0.08, spanY * 0.08);
    const minX = Math.min(...xs) - pad;
    const maxX = Math.max(...xs) + pad;
    const minY = Math.min(...ys) - pad;
    const maxY = Math.max(...ys) + pad;
    const scale = clamp(Math.min(WIDTH / Math.max(1, maxX - minX), HEIGHT / Math.max(1, maxY - minY)), MIN_SCALE, MAX_SCALE);
    return clamped({ scale, x: WIDTH / 2 - scale * (minX + maxX) / 2 + MAP_RAIL_OFFSET, y: HEIGHT / 2 - scale * (minY + maxY) / 2 });
  }

  function stopAnimation() {
    if (state.animation) cancelAnimationFrame(state.animation);
    state.animation = 0;
  }

  function animateTo(target, requested = 190) {
    stopAnimation();
    const duration = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? 0 : requested;
    const from = { ...state.transform };
    const start = performance.now();
    const step = (now) => {
      const progress = duration <= 0 ? 1 : Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - progress, 3);
      state.transform = {
        x: from.x + (target.x - from.x) * eased,
        y: from.y + (target.y - from.y) * eased,
        scale: from.scale + (target.scale - from.scale) * eased,
      };
      applyTransform();
      state.animation = progress < 1 ? requestAnimationFrame(step) : 0;
    };
    state.animation = requestAnimationFrame(step);
  }

  // ---------------------------------------------------------------- view sync

  function encounterGeometry() {
    const geometry = window.WebUI?.mapEncounters?.geometry(state.encounter) || { points: [], route: false };
    const p = state.projection;
    if (!p) return { points: [], route: false };
    const inverted = !!state.payloads.get(state.encounter?.levelId)?.mapConfig?.needInverseXZ;
    return { ...geometry, points: geometry.points.map((point) => {
      let { x, z } = point;
      if (inverted) {
        const cx = p.minX + p.viewW / p.fitScale / 2;
        const cz = p.maxZ - p.viewH / p.fitScale / 2;
        [x, z] = [cx + (z - cz), cz - (x - cx)];
      }
      return { x: p.viewX + (x - p.minX) * p.fitScale, y: p.viewY + (p.maxZ - z) * p.fitScale };
    }) };
  }

  function drawEncounter() {
    const layer = root()?.querySelector(".mr-encounter-overlay");
    const m = metrics();
    if (!layer || !m) return;
    const { points, route } = encounterGeometry();
    const radius = 5 / (m.k * state.transform.scale);
    layer.innerHTML = `${route && points.length > 1 ? `<polyline points="${points.map((p) => `${p.x},${p.y}`).join(" ")}"/>` : ""}${points.map((p, index) => `<circle cx="${p.x}" cy="${p.y}" r="${radius}"><title>${esc(`${state.encounter?.title || ""} · ${index + 1}`)}</title></circle>`).join("")}`;
  }

  function selectEncounter(row, pan) {
    state.encounter = row;
    drawEncounter();
    const { points } = encounterGeometry();
    if (pan && points.length) {
      const xs = points.map((p) => p.x);
      const ys = points.map((p) => p.y);
      const scale = state.transform.scale;
      animateTo(clamped({ scale,
        x: WIDTH / 2 + MAP_RAIL_OFFSET - scale * (Math.min(...xs) + Math.max(...xs)) / 2,
        y: HEIGHT / 2 - scale * (Math.min(...ys) + Math.max(...ys)) / 2,
      }));
    }
  }

  function applyTransform() {
    const host = root();
    const m = metrics();
    if (!host || !m) return;
    // The declared world bounds are much larger than the area the mission
    // actually occupies, so an identity transform wastes most of the surface.
    // The first measurable paint frames the plotted nodes instead. The flag is
    // cleared before re-entering so this can only ever run once per load.
    if (state.pendingFit && (state.nodes.length || (state.pendingFitTarget === "map" && state.selectedMapBox))) {
      state.pendingFit = false;
      const fitTarget = state.pendingFitTarget;
      state.pendingFitTarget = "nodes";
      state.transform = fitTransform(fitTarget);
      applyTransform();
      return;
    }
    const { x, y, scale } = state.transform;
    host.querySelector(".mr-viewport")?.setAttribute("transform", `translate(${x.toFixed(3)} ${y.toFixed(3)}) scale(${scale.toFixed(5)})`);
    drawEncounter();
    // Counter-scaling every node by 1/(k*scale) makes its local units render as
    // container pixels, so glyphs and markers keep one constant on-screen size
    // at any zoom or container width. Panning keeps the scale, so the per-node
    // attribute only changes on zoom or resize - a region holds up to 11k nodes
    // and panning must not rewrite all of them on every pointer move.
    const nodeScale = clamp(state.entityScale / (m.k * scale), 0.025, 24);
    const locationScale = clamp(1 / (m.k * scale), 0.05, 8);
    const nodeScaleChanged = nodeScale !== state.lastNodeScale;
    const locationScaleChanged = locationScale !== state.lastLocationScale;
    if (nodeScaleChanged) state.lastNodeScale = nodeScale;
    if (locationScaleChanged) state.lastLocationScale = locationScale;
    state.nodes.forEach((node) => {
      node.px = toPixel(m, node.plot);
      if (nodeScaleChanged && node.el) {
        node.el.setAttribute("transform", `translate(${node.plot.x.toFixed(3)} ${node.plot.y.toFixed(3)}) scale(${nodeScale.toFixed(5)})`);
      }
    });
    state.locationLabels.forEach((label) => {
      label.px = toPixel(m, label.plot);
      if (locationScaleChanged && label.el) {
        // Geographic labels use the same counter-scale as pins. They remain
        // readable while zooming, and their collision boxes stay in screen px.
        label.el.setAttribute("transform", `translate(${label.plot.x.toFixed(3)} ${label.plot.y.toFixed(3)}) scale(${locationScale.toFixed(5)})`);
      }
    });
    const labelBoxes = layoutLocationLabels(m);
    layoutLabels(m, labelBoxes);
    const readout = host.querySelector(".mr-zoom-readout");
    if (readout) readout.textContent = `${t("zoomLevel")} ${Math.round(scale * 100)}%`;
    const entityReadout = host.querySelector(".mr-entity-readout");
    if (entityReadout) entityReadout.textContent = `${Math.round(state.entityScale * 100)}%`;
    syncTip(m);
  }

  function layoutLocationLabels(m) {
    const boxes = [];
    const scale = state.transform.scale;
    const hasMajor = state.locationLabels.some((label) => label.major);
    const ranked = state.locationLabels.slice().sort((a, b) => {
      // Major geographic labels claim space before local names. Stable
      // position ordering prevents labels from flickering during a pan.
      return Number(b.major) - Number(a.major) || b.labelPx - a.labelPx || a.id.localeCompare(b.id);
    });
    ranked.forEach((label) => {
      if (!label.el || !label.px) return;
      const onScreen = label.px.x > -100 && label.px.x < m.width + 100 && label.px.y > -80 && label.px.y < m.height + 80;
      // At region scale keep only major anchors. A map that has no explicit
      // region-tier labels still gets useful names, but only one collision-free
      // set of local names is admitted until the reader zooms in.
      // A family without explicit region-tier labels (for example map01's
      // local `sub01_location_tips`) still needs a readable anchor at the
      // initial fitted scale, so allow the collision pass from the minimum
      // zoom instead of making that otherwise valid map nameless.
      const threshold = label.major ? GEO_LABEL_ZOOM : (!hasMajor ? MIN_SCALE : GEO_LOCAL_ZOOM);
      let visible = onScreen && scale >= threshold;
      if (visible) {
        const box = {
          x: label.px.x - label.labelPx / 2,
          y: label.px.y - LABEL_LINE,
          w: label.labelPx,
          h: LABEL_LINE,
        };
        if (boxes.some((other) => box.x < other.x + other.w + 4 && other.x < box.x + box.w + 4 && box.y < other.y + other.h + 4 && other.y < box.y + box.h + 4)) visible = false;
        else boxes.push(box);
      }
      label.el.classList.toggle("is-hidden", !visible);
      label.el.classList.toggle("is-major", !!label.major);
    });
    // At close zoom, the labels are still deliberately collision-filtered, but
    // a denser set is permitted. This second pass only affects the visibility
    // threshold; the same boxes keep the rendering deterministic.
    if (scale >= GEO_ALL_ZOOM) {
      ranked.forEach((label) => {
        if (!label.el || !label.px || !label.el.classList.contains("is-hidden")) return;
        const box = { x: label.px.x - label.labelPx / 2, y: label.px.y - LABEL_LINE, w: label.labelPx, h: LABEL_LINE };
        if (label.px.x > -100 && label.px.x < m.width + 100 && label.px.y > -80 && label.px.y < m.height + 80
          && !boxes.some((other) => box.x < other.x + other.w + 4 && other.x < box.x + box.w + 4 && box.y < other.y + other.h + 4 && other.y < box.y + box.h + 4)) {
          boxes.push(box);
          label.el.classList.remove("is-hidden");
        }
      });
    }
    return boxes;
  }

  function layoutLabels(m, seedBoxes = []) {
    const boxes = seedBoxes;
    const targetId = inspectorTargetId();
    const ranked = state.nodes.slice().sort((a, b) => priority(b) - priority(a));
    ranked.forEach((node) => {
      if (!node.labelEl) return;
      const onScreen = node.px.x > -80 && node.px.x < m.width + 80 && node.px.y > -60 && node.px.y < m.height + 60;
      const nodePriority = priority(node);
      // The geographic layer is the map's primary language. Entity names are
      // interaction aids: reveal them on selection/hover, then progressively
      // at closer zooms instead of turning a regional surface into a text wall.
      const threshold = node.type === "quest" ? 1.25 : LABEL_ZOOM;
      let visible = onScreen && (nodePriority >= 4 || state.transform.scale >= threshold);
      // Labels sit to the right of their marker by default. Near the right edge
      // that clips them, so they flip to the other side instead. Node contents
      // are counter-scaled to container pixels, so the offset is in px.
      const flip = node.px.x + node.labelOffset.x + node.labelPx > m.width - 6;
      node.labelEl.setAttribute("x", String(flip ? -node.labelOffset.x : node.labelOffset.x));
      node.labelEl.setAttribute("text-anchor", flip ? "end" : "start");
      if (visible) {
        const left = flip ? node.px.x - node.labelOffset.x - node.labelPx : node.px.x + node.labelOffset.x;
        const box = {
          x: left,
          y: node.px.y + node.labelOffset.y - LABEL_LINE + 3,
          w: node.labelPx,
          h: LABEL_LINE,
        };
        // Explicitly selected/hovered nodes stay readable even over a place
        // name; ordinary labels yield to geographic labels and earlier pins.
        if (nodePriority < 4 && boxes.some((other) => box.x < other.x + other.w + 2 && other.x < box.x + box.w + 2 && box.y < other.y + other.h + 2 && other.y < box.y + box.h + 2)) visible = false;
        else boxes.push(box);
      }
      node.labelEl.classList.toggle("is-hidden", !visible);
      node.el?.classList.toggle("is-target", node.id === targetId);
    });
  }

  const inspectorTargetId = () => state.previewId || state.selectedId;
  const targetNode = () => state.nodes.find((row) => row.id === inspectorTargetId()) || null;

  // The tooltip follows the hovered node only. The pinned node keeps the
  // inspector, so a tooltip for it would just repeat the panel over the map.
  function syncTip(known) {
    const host = root();
    const tip = host?.querySelector(".mr-tip");
    if (!tip) return;
    const node = state.nodes.find((row) => row.id === state.previewId);
    const m = known || metrics();
    if (!node || !m) {
      tip.hidden = true;
      return;
    }
    if (tip.dataset.node !== node.id) {
      tip.dataset.node = node.id;
      const files = relatedFiles(node).length;
      const detailId = String(node.detailId || "").trim();
      tip.innerHTML = `<strong>${esc(nodeTitle(node))}</strong>`
        + (detailId ? `<span>${esc(t("detailId"))}: ${esc(detailId)}</span>` : "")
        + `<span>${esc(node.type === "quest" ? t("questPoint") : node.kind || t("entityNode"))} · X ${esc(node.position.x)} / Z ${esc(node.position.z)}</span>`
        + (files ? `<span>${esc(`${files} ${t("relatedFiles")}`)}</span>` : "");
      if (isEnvironmentTalkNode(node)) {
        void loadEnvironmentTalkTip(node, tip);
      }
    }
    tip.hidden = false;
    const width = tip.offsetWidth || 200;
    const height = tip.offsetHeight || 60;
    const right = node.px.x + 16 + width <= m.width - 6;
    tip.style.left = `${clamp(right ? node.px.x + 16 : node.px.x - 16 - width, 6, Math.max(6, m.width - width - 6))}px`;
    tip.style.top = `${clamp(node.px.y - height - 12, 6, Math.max(6, m.height - height - 6))}px`;
  }

  async function ambientExcerpt(href) {
    const result = await getFile(href);
    if (result.kind !== "conv") return "";
    return (result.conv.lines || []).map((line) => plainText(line.text)).find(Boolean) || "";
  }

  async function loadEnvironmentTalkTip(node, tip) {
    const keys = [...new Set([node.detailId, node.storyKey, node.label, ...(node.sceneKeys || [])]
      .map((key) => String(key || ""))
      .filter((key) => key.startsWith("env_envTalk")))].slice(0, 3);
    if (!keys.length) return;
    const results = await Promise.all(keys.map((key) => getFile(`/data/lang/CN/conv/${encodeURIComponent(key)}.json`)));
    if (tip.dataset.node !== node.id) return;
    const lines = results.flatMap((result) => result.kind === "conv" ? (result.conv?.lines || []) : [])
      .map((line) => plainText(line?.text))
      .filter(Boolean)
      .slice(0, 4);
    if (!lines.length) return;
    const block = document.createElement("span");
    block.className = "mr-tip-dialog";
    block.textContent = lines.join(" / ");
    tip.appendChild(block);
    syncTip();
  }

  function mapFloorChoice(event) {
    const m = metrics();
    if (!m || !state.floorHitAreas.length) return null;
    const canvas = {
      x: (((event.clientX - m.originX) - m.ox) / m.k - state.transform.x) / state.transform.scale,
      y: (((event.clientY - m.originY) - m.oy) / m.k - state.transform.y) / state.transform.scale,
    };
    const hits = state.floorHitAreas.filter((row) => (
      canvas.x >= row.x && canvas.x <= row.x + row.w
      && canvas.y >= row.y && canvas.y <= row.y + row.h
    ));
    if (!hits.length) return null;
    const levelId = hits.some((row) => row.levelId === state.selected)
      ? state.selected
      : [...new Set(hits.map((row) => row.levelId))].sort()[0];
    const hitIds = new Set(hits.filter((row) => row.levelId === levelId).map((row) => row.id));
    const layers = orderedMapLayers((state.map?.mapLayers || []).filter((row) => hitIds.has(String(row.id))));
    if (!layers.length) return null;
    const choices = [{ id: "", label: t("mapFloorNone") }, ...layers.map((layer) => ({
      id: String(layer.id),
      label: `${mapLayerLabel(layer)}${mapLayerRange(layer) ? ` · ${mapLayerRange(layer)}` : ""}`,
    }))];
    const selectedId = [...state.mapLayers].find((id) => hitIds.has(String(id))) || "";
    const index = Math.max(0, choices.findIndex((row) => row.id === selectedId));
    return { choices, index, m };
  }

  function hideMapFloorTip() {
    const tip = root()?.querySelector(".mr-floor-tip");
    if (tip) tip.hidden = true;
    mapEl()?.classList.remove("has-floor-choice");
  }

  function previewMapFloors(event) {
    if (state.dragging?.moved || event.target.closest(".mr-node, .mr-float, .mr-tools, .mr-entity-tools")) {
      hideMapFloorTip();
      return;
    }
    const choice = mapFloorChoice(event);
    const tip = root()?.querySelector(".mr-floor-tip");
    if (!choice || !tip) {
      hideMapFloorTip();
      return;
    }
    const current = choice.choices[choice.index];
    tip.innerHTML = `<strong>${esc(`${t("mapFloorHover")} · ${choice.choices.length}`)}</strong>`
      + `<span>${esc(`${t("mapFloorCurrent")}: ${current.label}`)}</span>`
      + `<span>${esc(t("mapFloorClickCycle"))}</span>`;
    tip.hidden = false;
    mapEl()?.classList.add("has-floor-choice");
    const width = tip.offsetWidth || 210;
    const height = tip.offsetHeight || 62;
    const x = event.clientX - choice.m.originX;
    const y = event.clientY - choice.m.originY;
    tip.style.left = `${clamp(x + 14, 6, Math.max(6, choice.m.width - width - 6))}px`;
    tip.style.top = `${clamp(y - height - 12, 6, Math.max(6, choice.m.height - height - 6))}px`;
  }

  function cycleMapFloor(event) {
    if (performance.now() < state.suppressClickUntil) return;
    if (event.target.closest(".mr-node, .mr-float, .mr-tools, button, input, select, a")) return;
    const choice = mapFloorChoice(event);
    if (!choice) return;
    const next = choice.choices[(choice.index + 1) % choice.choices.length];
    state.mapLayers = next.id ? new Set([next.id]) : new Set();
    event.preventDefault();
    render();
  }

  // ---------------------------------------------------------------- inspector

  const fileFocusKey = (focus) => JSON.stringify(focus || null);
  const fileSelected = (href, focus) => href === state.filePath && fileFocusKey(focus) === fileFocusKey(state.fileFocus);

  function fileRow(pin, active) {
    const focus = pin.focus ? encodeURIComponent(JSON.stringify(pin.focus)) : "";
    return `<div class="mr-file${pin.strength === "weak" ? " is-weak" : ""}${active ? " is-active" : ""}">
      <button type="button" class="mr-file-pick" data-map-file="${esc(pin.href)}" data-map-file-path="${esc(pin.path)}" data-map-file-focus="${esc(focus)}" aria-pressed="${active ? "true" : "false"}">
        <b>${esc(fileName(pin.path))}</b><small>${esc(pin.note || pin.relation)}</small>
      </button>
      <span class="mr-file-actions">${storyLink(pin.path)}<a class="mr-file-open" href="${esc(pin.href)}" target="_blank" rel="noreferrer">${esc(t("openRaw"))}</a></span>
    </div>`;
  }

  function fileListHtml(pins, options = {}) {
    pins = visibleFilePins(pins, options);
    if (!pins.length) return `<p class="mr-placeholder">${esc(t("noFiles"))}</p>`;
    const strong = pins.filter((pin) => pin.strength !== "weak");
    const weak = pins.filter((pin) => pin.strength === "weak");
    const render = (rows) => rows.map((pin) => fileRow(pin, fileSelected(pin.href, pin.focus))).join("");
    const activeWeak = weak.some((pin) => fileSelected(pin.href, pin.focus));
    return `${strong.length ? `<div class="mr-files">${render(strong)}</div>` : ""}`
      + (weak.length
        ? `<details class="mr-weak-files"${activeWeak ? " open" : ""}><summary>${esc(`${t("weakerLinks")} (${weak.length})`)}</summary><div class="mr-files">${render(weak)}</div></details>`
        : "");
  }

  let activeVoiceAudio = null;
  let activeVoiceBtn = null;
  function playInlineVoice(src, btn) {
    if (!src) return;
    if (activeVoiceAudio && activeVoiceAudio.dataset?.src === src && !activeVoiceAudio.paused) {
      activeVoiceAudio.pause();
      if (activeVoiceBtn) activeVoiceBtn.classList.remove("is-playing");
      return;
    }
    if (activeVoiceAudio) {
      activeVoiceAudio.pause();
      if (activeVoiceBtn) activeVoiceBtn.classList.remove("is-playing");
    }
    const audio = new Audio(src);
    audio.dataset.src = src;
    activeVoiceAudio = audio;
    activeVoiceBtn = btn || null;
    btn?.classList.add("is-playing");
    audio.addEventListener("ended", () => {
      if (activeVoiceBtn === btn) btn?.classList.remove("is-playing");
    });
    audio.addEventListener("error", () => {
      if (activeVoiceBtn === btn) btn?.classList.remove("is-playing");
    });
    audio.play().catch(() => {
      btn?.classList.remove("is-playing");
    });
  }

  function defaultLevelStepIndex(steps) {
    if (!steps || !steps.length) return -1;
    const spatialIdx = steps.findIndex(
      (s) => s && s.position && Number.isFinite(Number(s.position.x)) && Number.isFinite(Number(s.position.z)),
    );
    return spatialIdx >= 0 ? spatialIdx : 0;
  }

  function currentActiveStep() {
    const steps = state.flowModel?.steps || [];
    if (!steps.length) return null;
    const idx = Number.isInteger(state.walkStepIndex) && state.walkStepIndex >= 0 && state.walkStepIndex < steps.length
      ? state.walkStepIndex
      : steps.findIndex(
          (s) =>
            (s.stopId && s.stopId === state.selectedId) ||
            (!s.stopId && s.convHref && s.convHref === state.filePath),
        );
    const resolved = idx >= 0 ? idx : defaultLevelStepIndex(steps);
    return resolved >= 0 ? steps[resolved] : null;
  }

  function renderPinChoices(body, items) {
    if (!items?.length) return;
    const list = document.createElement("div");
    list.className = "mr-insp-pin-list";
    for (const item of items) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "mr-insp-pin-item";
      button.classList.toggle("is-selected", item.id === state.selectedId);
      button.innerHTML = `<span class="mr-insp-pin-item-badge">${esc(item.badge || "•")}</span>
        <span class="mr-insp-pin-item-text">${esc(plainText(item.preview || item.title || item.id))}</span>`;
      button.onclick = () => {
        selectNodeFrom3d(item.id, { ...item, mergedItems: items });
        window.WebUI?.mapScene3d?.focusPreviewSpeaker?.(item.id);
      };
      list.append(button);
    }
    body.prepend(list);
  }

  function renderInspector() {
    const host = root();
    const head = host?.querySelector(".mr-inspector-head");
    const body = host?.querySelector(".mr-inspector-body");
    if (!head || !body) return;
    const node = targetNode();
    const activeStep = currentActiveStep();
    if (!node || node.id !== state.pinChoices?.id || node.id !== state.selectedId) state.pinChoices = null;
    const stateTagKey = (activeStep?.activeSceneStates || []).map((s) => s.name).join(",");
    const key = `${node?.id || ""}|${state.mission || ""}|${stateTagKey}|${state.filePath || ""}|${isZh() ? "zh" : "en"}`;
    if (key === state.inspectorKey) {
      syncFileSelection();
      return;
    }
    state.inspectorKey = key;
    const clearBtn = host?.querySelector("[data-inspector-clear]");
    if (clearBtn) clearBtn.hidden = !state.selectedId && !state.filePath;

    if (!node) {
      const activeLevels = activeLevelsFor(state.map);
      const namedMission = isNamedMission(state.mission);
      const collectables = (!namedMission || state.showWorldItems)
        ? (window.WebUI?.mapAtlas?.getSceneCollectables?.(activeLevels) || [])
        : [];
      const radioCard = window.WebUI?.mapStoryFlow?.radioTriggerCardHtml?.(null, activeStep) || "";
      const collectablesHtml = collectables.length
        ? `<section class="mr-rich-card mr-rich-items"><div class="mr-rich-head"><span class="mr-rich-kicker">${esc(isZh() ? "本图可收集要素" : "Scene Collectibles")}</span></div><div class="mr-item-chips">${collectables.map((it) => `<span class="mr-item-chip">${it.iconHref ? `<img src="${esc(it.iconHref)}" alt="" loading="lazy">` : ""}<span><b>${esc(window.WebUI.mapAtlas.locText(it.label))}</b></span></span>`).join("")}</div></section>`
        : "";
      head.innerHTML = `<p class="mr-role">${esc(namedMission ? (isZh() ? "任务文件与剧情阅读" : "Mission Files & Reader") : (isZh() ? "地图总览与阅读器" : "Map Overview & Reader"))}</p><h2>${esc(mapTitle(state.map || {}))} ${window.WebUI.updateBadges.html("map", state.selectedVariant || state.selected)}</h2>`;
      body.innerHTML = `${radioCard}<div class="mr-viewer-slot"></div>
        ${collectablesHtml}
        ${window.WebUI.updateBadges.panel("map", mapUpdateIds())}
        <p class="mr-placeholder">${esc(t("inspectorHint"))}</p>
        ${mapFilesHtml()}`;
      window.WebUI.updateBadges.mountFiles(body);
      bindFilePicks(body);
      renderViewer();
      return;
    }

    const iconHref = node.atlas?.iconHref || "";
    const subTxt = window.WebUI?.mapAtlas?.locText?.(node.atlas?.subtitle) || "";
    const p = node.position;
    const coordsBadge = p ? `X ${Number(p.x).toFixed(1)}${p.y != null ? ` · Y ${Number(p.y).toFixed(1)}` : ""} · Z ${Number(p.z).toFixed(1)}` : "";
    const meta3d = window.WebUI?.mapScene3d?.getNodeMeta?.(node.id) || null;
    const rawTitle = nodeTitle(node);
    const refinedTitle = (meta3d?.name && (rawTitle === "场景物件" || rawTitle === "可交互物" || rawTitle === "宝箱"))
      ? (isZh() ? (meta3d.name.zh || rawTitle) : (meta3d.name.en || meta3d.name.zh || rawTitle))
      : rawTitle;
    const promptTxt = meta3d?.interactPrompt
      ? (isZh() ? (meta3d.interactPrompt.zh || "") : (meta3d.interactPrompt.en || meta3d.interactPrompt.zh || ""))
      : "";
    head.innerHTML = `<div class="mr-insp-node-top">
        ${iconHref ? `<img class="mr-insp-node-icon" src="${esc(iconHref)}" alt="">` : `<span class="mr-insp-node-swatch" style="background:${esc(kindColor(node))}"></span>`}
        <div class="mr-insp-node-titles">
          <p class="mr-role" style="color:${esc(kindColor(node))}">${esc(nodeRole(node))}${node.kind ? ` · ${esc(kindLabel(node.kind))}` : ""}${state.selectedId === node.id ? ` · <b>${esc(isZh() ? "已固定" : "Pinned")}</b>` : ""}</p>
          <h2>${esc(refinedTitle)}</h2>
          ${promptTxt ? `<div class="mr-insp-pin-prompt"><span class="mr-insp-pin-key">F</span><span>${esc(promptTxt)}</span></div>` : ""}
          ${subTxt || coordsBadge ? `<p class="mr-insp-sub">${esc([subTxt, coordsBadge].filter(Boolean).join(" · "))}</p>` : ""}
        </div>
      </div>`;

    const richCards = window.WebUI?.mapAtlas?.inspectorCardsHtml?.(node, state.filePath) || "";
    const radioCard = window.WebUI?.mapStoryFlow?.radioTriggerCardHtml?.(node, activeStep) || "";
    const nodeFiles = visibleFilePins(relatedFiles(node));
    body.innerHTML = `${radioCard}${richCards}
      <div class="mr-viewer-slot"></div>
      <details class="mr-tech-details"${!richCards ? " open" : ""}>
        <summary>${esc(isZh() ? `实体属性与源文件 (${nodeFiles.length})` : `Attributes & Source Files (${nodeFiles.length})`)}</summary>
        <dl class="mr-fields">${fields(node).map(([label, value]) => `<dt>${esc(label)}</dt><dd>${esc(value)}</dd>`).join("")}</dl>
        <h3 class="mr-section-title">${esc(`${t("relatedFiles")} (${nodeFiles.length})`)}</h3>
        ${fileListHtml(nodeFiles)}
      </details>`;
    renderPinChoices(body, state.pinChoices?.items);
    window.WebUI.updateBadges.mountFiles(body);
    bindFilePicks(body);
    renderViewer();
  }

  function missionScopedPins() {
    const data = state.map;
    if (!data) return [];
    if (isNamedMission(state.mission)) {
      const scopeIds = missionScopeIds(data, state.mission);
      const pins = [];
      const seen = new Set();
      for (const s of state.flowModel?.steps || []) {
        if (s.convPath && !seen.has(s.convPath)) {
          seen.add(s.convPath);
          pins.push({
            path: s.convPath,
            href: s.convHref,
            relation: `story_${s.placementTier}`,
            strength: "strong",
            note: `#${s.step} · ${s.preview || s.title || s.key}`,
          });
        }
      }
      for (const mid of scopeIds) {
        for (const path of data.missionDetails?.[mid]?.files || []) {
          if (!path || seen.has(path)) continue;
          seen.add(path);
          const isStory = Boolean(storyRef(path));
          pins.push({
            path,
            href: `/${String(path).replace(/^webui\//, "").replace(/^\/+/, "")}`,
            relation: isStory ? "story_mission" : "mission_source",
            strength: isStory ? "strong" : "weak",
            note: mid,
          });
        }
      }
      return visibleFilePins(pins);
    }
    if (state.mission === WORLD_MISSION_ID) {
      // Only missionless marker files, never mission-scoped files
      const pins = [];
      const seen = new Set();
      for (const mk of data.markers || []) {
        if ((mk.missions || []).length || (mk.missionContexts || []).length) continue;
        for (const rf of mk.relatedFiles || []) {
          if (rf?.path && !seen.has(rf.path)) {
            seen.add(rf.path);
            pins.push(rf);
          }
        }
      }
      return visibleFilePins(pins);
    }
    return visibleFilePins(data.relatedFiles || [], { mapWide: true });
  }

  function mapFilesHtml() {
    const pins = missionScopedPins();
    if (!pins.length) return "";
    const heading = isNamedMission(state.mission)
      ? `${t("missionFiles")} · ${state.mission} (${pins.length})`
      : `${t("mapFiles")} (${pins.length})`;
    return `<h3 class="mr-section-title">${esc(heading)}</h3>${fileListHtml(pins, { mapWide: !isNamedMission(state.mission) })}`;
  }

  function bindFilePicks(scope) {
    scope.querySelectorAll("[data-map-file]").forEach((button) => {
      button.addEventListener("click", () => {
        let focus = null;
        try { focus = button.dataset.mapFileFocus ? JSON.parse(decodeURIComponent(button.dataset.mapFileFocus)) : null; } catch { /* invalid focus fails closed */ }
        const steps = state.flowModel?.steps || [];
        const idx = steps.findIndex((s) => s.speakerPreview && s.stopId && s.convHref === button.dataset.mapFile);
        if (idx >= 0 && !focus && !fileSelected(button.dataset.mapFile, focus)) {
          stopStoryTour();
          state.walkStepIndex = idx;
          activateFlowStep(steps[idx]);
          return;
        }
        openFile(button.dataset.mapFile, button.dataset.mapFilePath, focus);
      });
    });
  }

  function syncFlowStepSelection(scrollToActive = false) {
    const panel = root()?.querySelector(".mr-flow-panel");
    if (!panel) return;
    let firstActive = null;
    panel.querySelectorAll(".mr-flow-step").forEach((item) => {
      const btn = item.querySelector(".mr-flow-step-btn");
      if (!btn) return;
      const stopId = btn.dataset.flowStepStop || "";
      const stepConv = btn.dataset.flowStepConv || btn.dataset.flowNonspatialConv || "";
      const active = state.filePath
        ? stepConv === state.filePath || `/${stepConv.replace(/^\/+/, "")}` === state.filePath
        : !!(stopId && stopId === state.selectedId);
      item.classList.toggle("is-active", active);
      if (active && !firstActive) firstActive = item;
    });
    if (scrollToActive && firstActive) firstActive.scrollIntoView({ block: "nearest" });
  }

  function syncFileSelection() {
    root()?.querySelectorAll("[data-map-file]").forEach((button) => {
      const active = button.dataset.mapFile === state.filePath
        && (button.dataset.mapFileFocus || "") === (state.fileFocus ? encodeURIComponent(fileFocusKey(state.fileFocus)) : "");
      button.setAttribute("aria-pressed", active ? "true" : "false");
      button.closest(".mr-file, .mr-story-card, .mr-doc-card, .mr-trig-act")?.classList.toggle("is-active", active);
    });
    syncFlowStepSelection();
  }

  function openFile(href, path, focus = null, toggle = true) {
    state.filePath = toggle && fileSelected(href, focus) ? "" : href;
    state.filePathLabel = path || "";
    state.fileFocus = state.filePath ? focus : null;
    if (state.filePath && state.rightCollapsed) {
      state.rightCollapsed = false;
      root()?.querySelector(".mr-shell")?.classList.remove("is-right-collapsed");
    }
    syncFileSelection();
    renderViewer();
  }

  function renderViewer() {
    const host = root();
    const slot = host?.querySelector(".mr-viewer-slot");
    if (!slot) return;
    if (!state.filePath) {
      slot.innerHTML = "";
      return;
    }
    const href = state.filePath;
    const focus = state.fileFocus;
    const label = state.filePathLabel || href;
    slot.innerHTML = `<section class="mr-viewer"><div class="mr-viewer-head"><b>${esc(fileName(label))}</b>${storyLink(label, t("openInStory"))}<span></span></div>
      <div class="mr-viewer-body"><p class="mr-viewer-state">${esc(t("loadingFile"))}</p></div></section>`;
    if (focus?.npcTalks?.length) {
      const nav = document.createElement("nav");
      nav.className = "mr-npc-talks";
      nav.setAttribute("aria-label", isZh() ? "NPC 对话" : "NPC dialogue");
      let count = 0;
      for (const row of focus.npcTalks) {
        const button = document.createElement("button");
        button.type = "button";
        const ambient = row.convHref.includes("/env_");
        const kind = row.lazyDestroy ? (isZh() ? "离场" : "Departure")
          : row.clusterId ? (isZh() ? "小组对话" : "Group talk")
          : (isZh() ? "环境对话" : "Ambient talk");
        button.textContent = ambient ? `${kind} ${++count}` : (isZh() ? "剧情对话" : "Dialogue");
        button.title = [row.clusterId, row.missionId, row.id].filter(Boolean).join(" · ");
        button.setAttribute("aria-pressed", String(row.convHref === href));
        button.addEventListener("click", () => openFile(row.convHref, "webui" + row.convHref, focus, false));
        nav.append(button);
      }
      slot.querySelector(".mr-viewer-head").after(nav);
    }
    slot.scrollIntoView({ block: "nearest" });
    getFile(href).then(async (result) => {
      if (!fileSelected(href, focus)) return;
      const current = host.querySelector(".mr-viewer-slot .mr-viewer");
      if (!current) return;
      const meta = current.querySelector(".mr-viewer-head span");
      const target = current.querySelector(".mr-viewer-body");
      if (result.kind === "error") {
        target.innerHTML = `<p class="mr-viewer-state is-error">${esc(t("fileError"))}: ${esc(result.error || "")}</p>`;
        return;
      }
      if (meta) meta.textContent = `${result.byteLength ?? 0} B`;
      if (result.kind === "binary") {
        const tokens = result.tokens || [];
        target.innerHTML = `<p class="mr-viewer-state">${esc(t("binaryNote"))}</p>`
          + (tokens.length ? `<ul class="mr-tokens">${tokens.map((token) => `<li>${esc(token)}</li>`).join("")}</ul>` : "")
          + `<details class="mr-hex"><summary>${esc(t("hexHead"))}</summary><pre class="mr-raw is-hex">${esc(result.data || "")}</pre></details>`;
        return;
      }
      if (result.kind === "conv") {
        const audioInfo = await window.WebUI?.mapAtlas?.loadConvAudioMap?.(result.conv.key, "CN");
        if (!fileSelected(href, focus)) return;
        target.innerHTML = convHtml(result.conv, audioInfo);
        target.querySelectorAll("[data-map-voice-src]").forEach((btn) => {
          btn.addEventListener("click", () => playInlineVoice(btn.dataset.mapVoiceSrc, btn));
        });
        return;
      }
      if (result.kind === "registry") {
        target.innerHTML = registryExcerptHtml(result.registry, focus);
        target.querySelector(".mr-registry-hit")?.scrollIntoView({ block: "center" });
        return;
      }
      target.innerHTML = `<pre class="mr-raw">${esc(result.text || "")}</pre>`
        + (result.truncated ? `<p class="mr-viewer-state">${esc(`+ ${t("moreLines")}`)}</p>` : "");
    });
  }

  function hideMapCoordinateTip() {
    const tip = root()?.querySelector(".mr-coordinate-tip");
    if (tip) tip.hidden = true;
  }

  function previewMapCoordinates(event) {
    const projection = state.projection;
    const m = metrics();
    const tip = root()?.querySelector(".mr-coordinate-tip");
    if (!projection || !m || !tip || event.pointerType === "touch"
        || state.dragging?.moved || event.target.closest(".mr-node, .mr-float, .mr-tools")) {
      hideMapCoordinateTip();
      return;
    }
    const canvasX = (((event.clientX - m.originX) - m.ox) / m.k - state.transform.x) / state.transform.scale;
    const canvasY = (((event.clientY - m.originY) - m.oy) / m.k - state.transform.y) / state.transform.scale;
    if (canvasX < projection.viewX || canvasX > projection.viewX + projection.viewW
        || canvasY < projection.viewY || canvasY > projection.viewY + projection.viewH) {
      hideMapCoordinateTip();
      return;
    }
    const worldX = projection.minX + (canvasX - projection.viewX) / projection.fitScale;
    const worldZ = projection.maxZ - (canvasY - projection.viewY) / projection.fitScale;
    tip.textContent = `X ${worldX.toFixed(2)} · Z ${worldZ.toFixed(2)}`;
    tip.hidden = false;
    const width = tip.offsetWidth || 150;
    const height = tip.offsetHeight || 28;
    const x = event.clientX - m.originX;
    const y = event.clientY - m.originY;
    tip.style.left = `${clamp(x + 14, 6, Math.max(6, m.width - width - 6))}px`;
    tip.style.top = `${clamp(y + 18, 6, Math.max(6, m.height - height - 6))}px`;
  }

  function registryExcerptHtml(registry, focus) {
    if (!focus) {
      const counts = [
        [isZh() ? "世界实体" : "World entities", Object.keys(registry?.worldEntityBriefInfos || {}).length],
        [isZh() ? "脚本实体" : "Script entities", registry?.m_scriptEntityIdList?.length || 0],
        [isZh() ? "NPC 代理" : "NPC proxies", Object.keys(registry?.npcProxyBriefInfos || {}).length],
      ];
      return `<p class="mr-viewer-state">${isZh() ? "选择地图上的实体，可查看其对应的注册表原始记录。" : "Select a placed entity on the map to inspect its exact registry row."}</p><dl class="mr-fields">${counts.map(([label, count]) => `<dt>${esc(label)}</dt><dd>${count}</dd>`).join("")}</dl>`;
    }
    let excerpt = null;
    let source = "";
    if (focus?.kind === "world") {
      const row = registry?.worldEntityBriefInfos?.[String(focus.logicId)];
      if (row) {
        source = `worldEntityBriefInfos.${focus.logicId}`;
        excerpt = { [focus.logicId]: row };
      }
    } else if (focus?.kind === "script") {
      const ids = Array.isArray(registry?.m_scriptEntityIdList) ? registry.m_scriptEntityIdList : [];
      const index = ids.findIndex((row) => String(row?.scriptIdGlobal) === String(focus.scriptIdGlobal) && String(row?.slotId) === String(focus.slotId));
      if (index >= 0) {
        source = `m_scriptEntityIdList[${index}] + m_scriptEntityBriefInfo[${index}]`;
        excerpt = {
          [`m_scriptEntityIdList[${index}]`]: ids[index],
          [`m_scriptEntityBriefInfo[${index}]`]: registry?.m_scriptEntityBriefInfo?.[index] ?? null,
        };
      }
    } else if (focus?.kind === "npc") {
      const row = registry?.npcProxyBriefInfos?.[String(focus.logicId)];
      if (row) {
        source = `npcProxyBriefInfos.${focus.logicId}`;
        excerpt = { [focus.logicId]: row };
      }
    }
    if (!excerpt) return `<p class="mr-viewer-state is-error">${esc(t("registryMissing"))}</p>`;
    const lines = JSON.stringify(excerpt, null, 2).split("\n");
    return `<p class="mr-viewer-state"><b>${esc(t("registryMatch"))}</b><br>${esc(source)}</p><pre class="mr-registry-code">${lines.map((line, index) => `<span class="mr-registry-line mr-registry-hit"><i>${index + 1}</i><mark>${esc(line)}</mark></span>`).join("")}</pre>`;
  }

  function convHtml(conv, audioInfo = null) {
    const lines = Array.isArray(conv.lines) ? conv.lines : [];
    const shown = lines.slice(0, MAX_DIALOG_LINES);
    const notes = (Array.isArray(conv.summary) ? conv.summary : [])
      .map((row) => plainText(row && row.text))
      .filter(Boolean);
    const title = plainText(conv.title);
    const sceneTracks = (audioInfo?.sceneAudio || [])
      .map((a) => `<button type="button" class="mr-voice-btn mr-voice-scene" data-map-voice-src="${esc(a.src)}">▶ ${esc(a.id)}</button>`)
      .join("");
    const head = (title ? `<p class="mr-dialog-summary">${esc(title)}</p>` : "")
      + (sceneTracks ? `<div class="mr-dialog-tracks">${sceneTracks}</div>` : "")
      + (notes.length
        ? `<details class="mr-dialog-notes"><summary>${esc(`${t("sceneNotes")} (${notes.length})`)}</summary>${notes.map((note) => `<p>${esc(note)}</p>`).join("")}</details>`
        : "");
    if (!shown.length) return `<div class="mr-dialog">${head}<p class="mr-viewer-state">${esc(t("emptyDialog"))}</p></div>`;
    const rows = shown.map((line, index) => {
      const text = plainText(line.text);
      const hint = plainText(line.hint);
      if (!text && !hint) return "";
      const lineId = String(line.id || "");
      const voiceSrc = audioInfo?.byIndexAndId?.get(`${index}:${lineId}`) || (conv.key?.startsWith("env_") ? "" : audioInfo?.byLineId?.get(lineId));
      const voiceBtn = voiceSrc
        ? `<button type="button" class="mr-voice-btn" data-map-voice-src="${esc(voiceSrc)}" title="${esc(isZh() ? "播放语音" : "Play voice")}">▶</button>`
        : "";
      const slotLabel = conv.key?.startsWith("env_") && line.slot != null
        ? (isZh() ? `对话位 ${line.slot}` : `Slot ${line.slot}`) : "-";
      return `<div class="mr-dialog-line"><div class="mr-dialog-speaker"><b>${esc(plainText(line.actor) || slotLabel)}</b>${voiceBtn}</div>`
        + `<p>${esc(text)}${hint ? `<i>${esc(hint)}</i>` : ""}</p></div>`;
    }).join("");
    const more = lines.length > shown.length ? `<p class="mr-dialog-more">+${lines.length - shown.length} ${esc(t("moreLines"))}</p>` : "";
    if (!rows) return `<div class="mr-dialog">${head}<p class="mr-viewer-state">${esc(t("emptyDialog"))}</p></div>`;
    return `<div class="mr-dialog">${head}${rows}${more}</div>`;
  }

  // ---------------------------------------------------------------- selection

  function setPreview(id) {
    if (state.previewId === id) return;
    state.previewId = id;
    layoutLabelsSafely();
    syncTip();
    renderInspector();
  }

  function selectNode(id) {
    const next = state.selectedId === id ? "" : id;
    state.selectedId = next;
    state.filePath = "";
    state.filePathLabel = "";
    state.fileFocus = null;
    if (next && state.rightCollapsed) {
      state.rightCollapsed = false;
      const shell = root()?.querySelector(".mr-shell");
      shell?.classList.remove("is-right-collapsed");
      root()?.querySelector(".mr-rail-expand--right")?.remove();
      applyTransform();
    }
    syncSelection();
    layoutLabelsSafely();
    renderInspector();
    // Pinning a node opens its strongest file straight away, so the common case
    // (click a marker, read the dialog it triggers) takes one interaction.
    if (!next) {
      renderViewer();
      return;
    }
    const chosenNode = state.nodes.find((row) => row.id === next);
    if (chosenNode?.plot) {
      const keepScale = state.transform.scale;
      animateTo(clamped({
        scale: keepScale,
        x: WIDTH / 2 + MAP_RAIL_OFFSET - keepScale * chosenNode.plot.x,
        y: HEIGHT / 2 - keepScale * chosenNode.plot.y,
      }));
    }
    const roomStep = chosenNode?.type === "flow_stop" && state.flowModel?.steps?.find(
      (step) => step.stopId === chosenNode.id && step.speakerPreview,
    );
    if (roomStep) {
      state.walkStepIndex = state.flowModel.steps.indexOf(roomStep);
      focus3dForStop(chosenNode, roomStep);
    } else if (chosenNode?.position) {
      window.WebUI?.mapScene3d?.centerOnTarget?.({
        id: chosenNode.id,
        position: chosenNode.position,
        closeUp: chosenNode.type !== "quest",
      });
    }
    // A story file is what the reader is usually after, so it wins the auto-open
    // even when a stronger placement file is listed above it.
    const pins = visibleFilePins(relatedFiles(chosenNode));
    const storyPin = pins.find((pin) => pin.relation.startsWith("story"));
    if (storyPin) {
      openFile(storyPin.href, storyPin.path, storyPin.focus || null, false);
      return;
    }
    const atlasStory = chosenNode?.atlas?.stories?.[0];
    const atlasConvKey = atlasStory?.key || atlasStory?.convKey || "";
    if (atlasConvKey) {
      const href = `/data/lang/CN/conv/${encodeURIComponent(atlasConvKey)}.json`;
      openFile(href, `webui/data/lang/CN/conv/${atlasConvKey}.json`, null, false);
      return;
    }
    const fallbackPin = pins.find((pin) => pin.strength !== "weak") || pins[0];
    if (fallbackPin) openFile(fallbackPin.href, fallbackPin.path, fallbackPin.focus || null, false);
    else renderViewer();
  }

  // Selection lives in state, so the pressed state and the pinned styling have
  // to be pushed onto the existing elements; render() only seeds them once.
  function syncSelection() {
    state.nodes.forEach((node) => {
      const selected = node.id === state.selectedId;
      node.el?.classList.toggle("is-selected", selected);
      node.el?.setAttribute("aria-pressed", selected ? "true" : "false");
    });
    syncFlowStepSelection(true);
  }

  function clearSelection() {
    state.selectedId = "";
    state.previewId = "";
    state.filePath = "";
    state.fileFocus = null;
    syncSelection();
    layoutLabelsSafely();
    syncTip();
    renderInspector();
    renderViewer();
  }

  function layoutLabelsSafely() {
    const m = metrics();
    if (m) layoutLabels(m, layoutLocationLabels(m));
  }

  async function pointPixels(src) {
    if (!pointPixelCache.has(src)) pointPixelCache.set(src, (async () => {
      const response = await fetch(src);
      if (!response.ok) throw new Error(`point filter asset ${response.status}: ${src}`);
      const bitmap = await createImageBitmap(await response.blob());
      const canvas = document.createElement("canvas");
      canvas.width = bitmap.width;
      canvas.height = bitmap.height;
      const context = canvas.getContext("2d", { willReadFrequently: true });
      context.drawImage(bitmap, 0, 0);
      bitmap.close?.();
      return context.getImageData(0, 0, canvas.width, canvas.height);
    })());
    return pointPixelCache.get(src);
  }

  async function pointSamples(src) {
    if (!pointSampleCache.has(src)) pointSampleCache.set(src, (async () => {
      const response = await fetch(src);
      if (!response.ok) throw new Error(`point sample asset ${response.status}: ${src}`);
      const buffer = await response.arrayBuffer();
      const view = new DataView(buffer);
      if (buffer.byteLength < 16
          || view.getUint8(0) !== 77 || view.getUint8(1) !== 82
          || view.getUint8(2) !== 80 || view.getUint8(3) !== 83
          || view.getUint16(4, true) !== 1 || view.getUint16(6, true) !== 12
          || (buffer.byteLength - 16) % 12 !== 0) {
        throw new Error(`invalid point sample asset: ${src}`);
      }
      return {
        view,
        width: view.getUint32(8, true),
        height: view.getUint32(12, true),
        recordCount: (buffer.byteLength - 16) / 12,
      };
    })());
    return pointSampleCache.get(src);
  }

  function revokePointFilter(image) {
    const url = image?.dataset?.pointFilterUrl;
    if (url) URL.revokeObjectURL(url);
    if (image?.dataset) delete image.dataset.pointFilterUrl;
  }

  async function filterPointImage(image, token) {
    const sourceUrl = image.dataset.pointSrc;
    const maskUrl = image.dataset.pointHeightMask;
    const sampleUrl = image.dataset.pointSamples;
    const range = state.pointHeightRange;
    if (!sourceUrl || (!maskUrl && !sampleUrl) || !range) return;
    const fullRange = range.low <= range.min && range.high >= range.max;
    // A height mask only knows the already-rasterized top hit, so it can use
    // the compact source PNG when no height cut is active.  Layered sample
    // sets must still be rebuilt: their source PNG deliberately stores only
    // the highest sample and cannot alpha-compose lower geometry beneath a
    // transparent or hidden upper sample.
    if (fullRange && !sampleUrl) {
      revokePointFilter(image);
      image.setAttribute("href", sourceUrl);
      return;
    }
    try {
      if (sampleUrl) {
        const samples = await pointSamples(sampleUrl);
        if (token !== pointFilterToken || !image.isConnected) return;
        const pixels = new Uint8ClampedArray(samples.width * samples.height * 4);
        const sliceSpan = Math.max(range.max - range.min, 1e-9) / POINT_HEIGHT_SLICE_COUNT;
        const slices = Array.from({ length: POINT_HEIGHT_SLICE_COUNT }, () => new Map());
        for (let cursor = 16; cursor < samples.view.byteLength; cursor += 12) {
          const height = samples.view.getFloat32(cursor + 4, true);
          if (height < range.low || height > range.high) continue;
          const pixelIndex = samples.view.getUint32(cursor, true);
          if (pixelIndex * 4 + 3 >= pixels.length) continue;
          const sliceIndex = clamp(Math.floor((height - range.min) / sliceSpan), 0, POINT_HEIGHT_SLICE_COUNT - 1);
          const previous = slices[sliceIndex].get(pixelIndex);
          // One slice represents one shallow height slab. Keep its top sample;
          // separate slabs are composited below so disabling upper slabs never
          // destroys a co-projected lower point.
          if (!previous || height >= previous.height) {
            slices[sliceIndex].set(pixelIndex, {
              height,
              red: samples.view.getUint8(cursor + 8),
              green: samples.view.getUint8(cursor + 9),
              blue: samples.view.getUint8(cursor + 10),
              alpha: samples.view.getUint8(cursor + 11),
            });
          }
        }
        for (const slice of slices) {
          for (const [pixelIndex, sample] of slice) {
            const offset = pixelIndex * 4;
            const sourceAlpha = sample.alpha / 255;
            if (sourceAlpha <= 0) continue;
            const destinationAlpha = pixels[offset + 3] / 255;
            const outputAlpha = sourceAlpha + destinationAlpha * (1 - sourceAlpha);
            if (outputAlpha <= 0) continue;
            pixels[offset] = Math.round((sample.red * sourceAlpha + pixels[offset] * destinationAlpha * (1 - sourceAlpha)) / outputAlpha);
            pixels[offset + 1] = Math.round((sample.green * sourceAlpha + pixels[offset + 1] * destinationAlpha * (1 - sourceAlpha)) / outputAlpha);
            pixels[offset + 2] = Math.round((sample.blue * sourceAlpha + pixels[offset + 2] * destinationAlpha * (1 - sourceAlpha)) / outputAlpha);
            pixels[offset + 3] = Math.round(outputAlpha * 255);
          }
        }
        const canvas = document.createElement("canvas");
        canvas.width = samples.width;
        canvas.height = samples.height;
        canvas.getContext("2d").putImageData(new ImageData(pixels, samples.width, samples.height), 0, 0);
        const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
        if (!blob || token !== pointFilterToken || !image.isConnected) return;
        const url = URL.createObjectURL(blob);
        revokePointFilter(image);
        image.dataset.pointFilterUrl = url;
        image.setAttribute("href", url);
        return;
      }
      const [source, mask] = await Promise.all([pointPixels(sourceUrl), pointPixels(maskUrl)]);
      if (token !== pointFilterToken || !image.isConnected || source.width !== mask.width || source.height !== mask.height) return;
      const maskMin = Number(image.dataset.pointHeightMin);
      const maskMax = Number(image.dataset.pointHeightMax);
      const maskSpan = Math.max(maskMax - maskMin, 1e-9);
      const pixels = new Uint8ClampedArray(source.data);
      for (let offset = 0; offset < pixels.length; offset += 4) {
        if (!mask.data[offset + 3]) {
          pixels[offset + 3] = 0;
          continue;
        }
        const encoded = mask.data[offset] * 256 + mask.data[offset + 1];
        const height = maskMin + encoded / 65535 * maskSpan;
        if (height < range.low || height > range.high) pixels[offset + 3] = 0;
      }
      const canvas = document.createElement("canvas");
      canvas.width = source.width;
      canvas.height = source.height;
      canvas.getContext("2d").putImageData(new ImageData(pixels, source.width, source.height), 0, 0);
      const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
      if (!blob || token !== pointFilterToken || !image.isConnected) return;
      const url = URL.createObjectURL(blob);
      revokePointFilter(image);
      image.dataset.pointFilterUrl = url;
      image.setAttribute("href", url);
    } catch (error) {
      console.warn("Map point-height filter failed", error);
    }
  }

  function applyPointHeightFilter() {
    const token = ++pointFilterToken;
    root()?.querySelectorAll(".mr-bg-point-cloud[data-point-height-mask], .mr-bg-point-cloud[data-point-samples]").forEach((image) => {
      filterPointImage(image, token);
    });
  }

  function queuePointHeightFilter() {
    if (pointFilterTimer) clearTimeout(pointFilterTimer);
    pointFilterTimer = setTimeout(() => {
      pointFilterTimer = 0;
      applyPointHeightFilter();
    }, 40);
  }

  // ---------------------------------------------------------------- rendering

  function selectMapRows(data) {
    // A level pools every mission that plays in it, so isolating one mission is
    // the difference between a readable route and a wall of markers. A node with
    // no mission of its own remains independently selectable level art; it
    // is never attributed to the selected mission.
    const activeMissions = missionScopeIds(data, state.mission);
    const rowMissionIds = (row) => {
      const ids = [];
      for (const id of row.missions || []) if (id) ids.push(id);
      for (const id of row.missionContexts || []) if (id) ids.push(id);
      for (const s of row.stories || []) if (s?.missionId) ids.push(s.missionId);
      for (const s of row.atlas?.stories || []) if (s?.missionId) ids.push(s.missionId);
      return ids;
    };
    const matchesMission = (row) => activeMissions.size > 0 && rowMissionIds(row).some((id) => activeMissions.has(id));
    const hasMissionScope = (row) => rowMissionIds(row).length > 0;
    const isWorldFreeRoam = state.mission === WORLD_MISSION_ID;
    const missionSelected = isNamedMission(state.mission);
    // Strict single-mission Story/File isolation: unrelated missions NEVER appear.
    // When `state.showWorldItems` is enabled (default), missionless persistent world
    // objects/items/chests/ores/devices/enemies are displayed alongside the active mission,
    // while unrelated story/trigger/waypoint/narrative dialogues stay isolated!
    const isPersistentWorldProp = (row) => !hasMissionScope(row)
      && !["story", "trigger", "waypoint", "narrative"].includes(row.kind)
      && Number(row.storyCount || 0) === 0
      && !(row.atlas?.stories?.length);
    const inMission = (row) => !state.mission
      ? !hasMissionScope(row)
      : isWorldFreeRoam
        ? !hasMissionScope(row)
        : (matchesMission(row) || (state.showWorldItems && isPersistentWorldProp(row)));
    const questInMission = (row) => !state.mission
      ? false
      : isWorldFreeRoam
        ? false
        : matchesMission(row);
    const npcPhases = (row) => (row.missionPhases || []).filter((phase) => activeMissions.has(phase.missionId));
    const inNpcPhase = (row) => row.kind !== "npc" || !state.missionPhase
      || npcPhases(row).some((phase) => phase.questId === state.missionPhase);
    const inMapLayer = (row) => {
      const ids = row.mapLayerIds || [];
      return ids.length ? ids.some((id) => state.mapLayers.has(id)) : true;
    };
    const eligibleQuests = (state.showQuests ? (data.questPoints || []) : [])
      .filter(questInMission)
      .map((row) => ({ ...row, type: "quest", position: finitePosition(row.position) }))
      .filter((row) => row.position);
    const eligibleMarkers = (data.markers || [])
      .filter((row) => inMission(row))
      .filter((row) => inNpcPhase(row))
      .filter((row) => state.kinds.has(row.kind) && state.subKinds.has(row.subKind || row.kind))
      .filter((row) => !state.storyOnly || Number(row.storyCount || 0) > 0)
      .filter((row) => !state.mapMarkOnly || !!row.mapMark)
      .map((row) => ({
        ...row,
        type: "marker",
        phaseLabel: row.kind === "npc" && state.mission
          ? npcPhases(row).map((phase) => phase.questId).join(", ")
          : "",
        position: finitePosition(row.position),
      }))
      .filter((row) => row.position);
    const questRows = eligibleQuests.filter((row) => missionSelected || inMapLayer(row));
    const markerRows = eligibleMarkers.filter((row) => matchesMission(row) || inMapLayer(row));
    const hiddenRows = [
      ...eligibleQuests.filter((row) => !missionSelected && !inMapLayer(row)),
      ...eligibleMarkers.filter((row) => !matchesMission(row) && !inMapLayer(row)),
    ];
    return {
      questRows, markerRows, floorHidden: hiddenRows.length,
      hiddenFloorIds: [...new Set(hiddenRows.flatMap((row) => row.mapLayerIds || []))],
    };
  }

  function render() {
    const host = root();
    const data = state.map;
    if (!host || !data) return;
    host.querySelectorAll(".mr-float").forEach((panel) => {
      const key = panel.dataset.panel;
      const flags = panelUi.get(key) || {};
      flags.width = panel.style.width;
      flags.height = panel.style.height;
      const body = panel.querySelector(".mr-float-body");
      if (body && !flags.collapsed) flags.scrollTop = body.scrollTop;
      panelUi.set(key, flags);
    });
    host.querySelectorAll(".mr-bg-point-cloud[data-point-filter-url]").forEach(revokePointFilter);
    const { questRows, markerRows, floorHidden, hiddenFloorIds } = selectMapRows(data);

    // Start/end pins are derived strictly from each mission's authored
    // questOrder.  They describe the endpoints of the published tracking
    // route, not an inferred spawn, trigger, or runtime completion position.
    const endpointRoles = new Map();
    const endpointGroups = new Map();
    for (const row of questRows) {
      const key = `${row.levelId}:${row.missionId || ""}`;
      if (!endpointGroups.has(key)) endpointGroups.set(key, []);
      endpointGroups.get(key).push(row);
    }
    for (const rows of endpointGroups.values()) {
      const ordered = [...rows].sort((a, b) => {
        const left = Number.isFinite(Number(a.questOrder)) ? Number(a.questOrder) : Number.MAX_SAFE_INTEGER;
        const right = Number.isFinite(Number(b.questOrder)) ? Number(b.questOrder) : Number.MAX_SAFE_INTEGER;
        return left - right || String(a.questId).localeCompare(String(b.questId));
      });
      if (!ordered.length) continue;
      const keyOf = (row) => `${row.levelId}:${row.missionId || ""}:${row.questId}`;
      endpointRoles.set(keyOf(ordered[0]), "start");
      endpointRoles.set(keyOf(ordered.at(-1)), ordered.length === 1 ? "start" : "end");
    }

    // The background is the game's own map-screen composite when the level
    // publishes one, else the HLOD preview. Whichever source is chosen also
    // supplies the declared world bounds, so the markers and the picture are
    // always projected by the same rectangle.
    const minimapBg = data.minimap || {};
    const hlodBg = data.renderBackground || {};
    const backgroundSource = minimapBg.src && minimapBg.worldBounds
      ? minimapBg
      : (hlodBg.src && hlodBg.worldBounds ? hlodBg : null);
    // The loaded background rectangles are the current projection contract.
    // Their union keeps stitched siblings in one coordinate space without a
    // second copy of region bounds in the index or map payload.
    const backgroundBounds = [...state.backgrounds, ...state.modelBackgrounds]
      .map((row) => row.worldBounds)
      .filter((bounds) => ["minX", "maxX", "minZ", "maxZ"].every((key) => Number.isFinite(Number(bounds?.[key]))));
    const declaredBounds = backgroundBounds.length
      ? {
        minX: Math.min(...backgroundBounds.map((bounds) => Number(bounds.minX))),
        maxX: Math.max(...backgroundBounds.map((bounds) => Number(bounds.maxX))),
        minZ: Math.min(...backgroundBounds.map((bounds) => Number(bounds.minZ))),
        maxZ: Math.max(...backgroundBounds.map((bounds) => Number(bounds.maxZ))),
      }
      : backgroundSource?.worldBounds;
    const hasDeclaredBounds = ["minX", "maxX", "minZ", "maxZ"].every((key) => Number.isFinite(Number(declaredBounds?.[key])));
    const activeLevels = activeLevelsFor(data);
    const storyLayerOn = state.kinds.has("story");
    const flowModel = isNamedMission(state.mission) && window.WebUI?.mapStoryFlow
      ? window.WebUI.mapStoryFlow.resolveMissionFlow(state.mission, missionScopeIds(data, state.mission), activeLevels)
      : null;
    const flowStopPositions = storyLayerOn && state.showStoryFlow && flowModel?.available && !flowModel.empty
      ? (flowModel.stops || []).map((st) => finitePosition(st.position)).filter(Boolean)
      : [];
    const positions = [...questRows, ...markerRows].map((row) => row.position).concat(flowStopPositions);
    const minX = hasDeclaredBounds ? Number(declaredBounds.minX) : (positions.length ? Math.min(...positions.map((p) => p.x)) : 0);
    const maxX = hasDeclaredBounds ? Number(declaredBounds.maxX) : (positions.length ? Math.max(...positions.map((p) => p.x)) : 1);
    const minZ = hasDeclaredBounds ? Number(declaredBounds.minZ) : (positions.length ? Math.min(...positions.map((p) => p.z)) : 0);
    const maxZ = hasDeclaredBounds ? Number(declaredBounds.maxZ) : (positions.length ? Math.max(...positions.map((p) => p.z)) : 1);
    const rangeX = maxX - minX || 1;
    const rangeZ = maxZ - minZ || 1;
    // The picture and the world share one square scale: the declared rectangle
    // is fitted into the canvas at its true aspect (letterboxed) instead of
    // being stretched onto the landscape canvas, so a portrait zone is not
    // squashed and a wide one is not pulled. Markers, routes, the bounds
    // outline and the background all use the same fitted rectangle, so they
    // stay aligned with the terrain at any zoom.
    const fitScale = Math.min((WIDTH - 2 * PAD) / rangeX, (HEIGHT - 2 * PAD) / rangeZ);
    const viewW = rangeX * fitScale;
    const viewH = rangeZ * fitScale;
    const viewX = (WIDTH - viewW) / 2;
    const viewY = (HEIGHT - viewH) / 2;
    state.projection = { minX, maxZ, fitScale, viewX, viewY, viewW, viewH };
    // `needInverseXZ` is a quarter-turn axis conversion, not an image flip.
    // The in-game Dijiang reference has its prow/bridge on the left and the
    // base area on the right. Raw bridge (X~0,Z~-71) and base-area
    // (X~-1,Z~120) therefore prove X'=Z and Z'=-X around the map centre.
    const oriented = (p, row) => {
      if (!row?.mapInverted) return p;
      const centreX = (minX + maxX) / 2;
      const centreZ = (minZ + maxZ) / 2;
      return { ...p, x: centreX + (p.z - centreZ), z: centreZ - (p.x - centreX) };
    };
    const plot = (p) => ({ x: viewX + (p.x - minX) * fitScale, y: viewY + viewH - (p.z - minZ) * fitScale });
    const plotForLevel = (pos, levelId) => {
      const targetId = levelId || data.levelId;
      const mapInverted = !!(state.payloads.get(targetId)?.mapConfig?.needInverseXZ ?? (targetId === data.levelId && data.mapConfig?.needInverseXZ));
      return plot(oriented(pos, { mapInverted }));
    };

    const flowNodes = (storyLayerOn && state.showStoryFlow && flowModel?.available && !flowModel.empty
      ? window.WebUI.mapStoryFlow.buildFlowNodes(flowModel, {
        plotForLevel,
        showEnvelopes: state.showFlowEnvelopes && state.kinds.has("trigger"),
      })
      : []).map((node) => {
      const pillW = Math.max(20, String(node.badgeText || "").length * 6.4 + 10);
      return {
        ...node,
        labelPx: labelWidth(node.labelText),
        labelOffset: { x: Math.round(pillW / 2 + 6), y: -4 },
      };
    });
    state.flowModel = flowModel || null;
    state.flowNodes = flowNodes;

    const flowCoveredStoryKeys = new Set();
    for (const fn of flowNodes) {
      for (const st of fn.stories || []) {
        if (st?.key) {
          flowCoveredStoryKeys.add(st.key);
          flowCoveredStoryKeys.add(String(st.key).replace(/^misc_/, ""));
        }
      }
      for (const sk of fn.sceneKeys || []) {
        if (sk) {
          flowCoveredStoryKeys.add(sk);
          flowCoveredStoryKeys.add(String(sk).replace(/^misc_/, ""));
        }
      }
    }
    const visibleMarkerRows = flowNodes.length
      ? markerRows.filter((row) => {
        if (row.kind !== "trigger" || row.subKind === "mission_area") return true;
        const sks = row.sceneKeys || [];
        return !sks.length || sks.some((k) => !flowCoveredStoryKeys.has(k) && !flowCoveredStoryKeys.has(String(k).replace(/^misc_/, "")));
      })
      : markerRows;

    const baseNodes = [
      // A map now carries the quests of every mission that plays in the level,
      // and a region surface merges several levels, so both the mission and the
      // level are part of the node id: quest ids are only unique inside their
      // own mission and marker identities stay scoped to their level.
      ...questRows.map((row) => ({
        ...row,
        id: `q:${row.levelId}:${row.missionId || ""}:${row.questId}`,
        endpointRole: endpointRoles.get(`${row.levelId}:${row.missionId || ""}:${row.questId}`) || "",
        plot: plot(oriented(row.position, row)),
        px: { x: 0, y: 0 },
      })),
      ...visibleMarkerRows.map((row) => ({ ...row, id: `m:${row.levelId}:${row.identity}`, plot: plot(oriented(row.position, row)), px: { x: 0, y: 0 } })),
    ].map((node) => {
      const labelText = nodeDisplayLabel(node);
      return {
        ...node,
        labelText,
        labelPx: labelWidth(labelText),
        labelOffset: node.type === "quest" ? { x: 10, y: 18 } : { x: 11, y: -10 },
      };
    });
    state.nodes = [...baseNodes, ...flowNodes];

    if (!state.nodes.some((node) => node.id === state.selectedId)) state.selectedId = "";
    if (!state.nodes.some((node) => node.id === state.previewId)) state.previewId = "";

    // One route per mission, in the mission's own quest order. A single
    // polyline over every quest point drew a false leg from the last quest of
    // one mission to the first of the next, and `questId` sorts lexicographic
    // so `q#10` landed between `q#1` and `q#2`; `questOrder` is the authored
    // sequence and every published quest point carries one.
    const routeGroups = new Map();
    for (const row of questRows) {
      const key = row.missionId || "";
      if (!routeGroups.has(key)) routeGroups.set(key, []);
      routeGroups.get(key).push(row);
    }
    const routeSvg = [...routeGroups.entries()].map(([mission, rows]) => {
      if (rows.length < 2) return "";
      const ordered = [...rows].sort((a, b) => {
        const left = Number.isFinite(a.questOrder) ? a.questOrder : Number.MAX_SAFE_INTEGER;
        const right = Number.isFinite(b.questOrder) ? b.questOrder : Number.MAX_SAFE_INTEGER;
        return left - right || String(a.questId).localeCompare(String(b.questId));
      });
      const points = ordered.map((row) => plot(oriented(row.position, row))).map((p) => `${p.x.toFixed(2)},${p.y.toFixed(2)}`).join(" ");
      return `<polyline class="mr-route" points="${points}" vector-effect="non-scaling-stroke"><title>${esc(`${t("questRoute")}: ${mission}`)}</title></polyline>`;
    }).join("");
    // The selected zone's bounds define the fitted rectangle; every sibling
    // zone of the region projects through the same world -> canvas mapping, so
    // each zone's map screen lands exactly where the terrain it depicts is
    // plotted. Zone screens overlap by design (each one shows its neighbours),
    // which is what makes the surfaces tile into one seamless region: the
    // neighbours are drawn first, the selected zone on top, and no outline is
    // drawn between them.
    const visibleBackgrounds = state.showMinimap
      ? state.backgrounds
      : state.backgrounds.filter((bg) => bg.sourceKind !== "minimap");
    const visibleFloorBackgrounds = state.showMinimap
      ? state.layerBackgrounds.filter((bg) => state.mapLayers.has(bg.id))
      : [];
    const bgRects = [...visibleBackgrounds, ...visibleFloorBackgrounds]
      .filter((bg) => ["minX", "maxX", "minZ", "maxZ"].every((key) => Number.isFinite(Number(bg.worldBounds?.[key]))))
      .map((bg) => {
        const x = viewX + (Number(bg.worldBounds.minX) - minX) * fitScale;
        // `plot()` maps +Z toward the top: screenY = maxZ - worldZ.
        // A background rectangle must use that exact projection for its top
        // edge. Using `bg.maxZ - minZ` mirrored every sibling screen north /
        // south while markers still used `maxZ - z`, which made both seams
        // and task coordinates visibly disagree.
        const y = viewY + (maxZ - Number(bg.worldBounds.maxZ)) * fitScale;
        return {
          bg,
          x,
          y,
          w: (Number(bg.worldBounds.maxX) - Number(bg.worldBounds.minX)) * fitScale,
          h: (Number(bg.worldBounds.maxZ) - Number(bg.worldBounds.minZ)) * fitScale,
        };
      });
    const modelRects = state.modelBackgrounds
      .filter((bg) => ["minX", "maxX", "minZ", "maxZ"].every((key) => Number.isFinite(Number(bg.worldBounds?.[key]))))
      .map((bg) => ({
        bg,
        x: viewX + (Number(bg.worldBounds.minX) - minX) * fitScale,
        y: viewY + (maxZ - Number(bg.worldBounds.maxZ)) * fitScale,
        w: (Number(bg.worldBounds.maxX) - Number(bg.worldBounds.minX)) * fitScale,
        h: (Number(bg.worldBounds.maxZ) - Number(bg.worldBounds.minZ)) * fitScale,
      }));
    const layerInfo = new Map((data.mapLayers || []).map((row) => [String(row.id), row]));
    state.floorHitAreas = (state.showMinimap ? state.layerBackgrounds : [])
      .filter((bg) => ["minX", "maxX", "minZ", "maxZ"].every((key) => Number.isFinite(Number(bg.worldBounds?.[key]))))
      .map((bg) => ({
        id: String(bg.id),
        levelId: bg.levelId,
        layer: layerInfo.get(String(bg.id)) || bg,
        x: viewX + (Number(bg.worldBounds.minX) - minX) * fitScale,
        y: viewY + (maxZ - Number(bg.worldBounds.maxZ)) * fitScale,
        w: (Number(bg.worldBounds.maxX) - Number(bg.worldBounds.minX)) * fitScale,
        h: (Number(bg.worldBounds.maxZ) - Number(bg.worldBounds.minZ)) * fitScale,
      }));
    const selectedBackground = bgRects.find(({ bg }) => bg.levelId === state.selected)
      || modelRects.find(({ bg }) => bg.levelId === state.selected);
    state.selectedMapBox = selectedBackground
      ? { x: selectedBackground.x, y: selectedBackground.y, w: selectedBackground.w, h: selectedBackground.h }
      : null;
    // Minimap PNGs already carry the game's alpha mask.  Applying an extra
    // .9 opacity here made every opaque pixel blend with the dark canvas and
    // made overlapping sibling screens visibly darker than their neighbours.
    // Keep the source alpha intact so the region surface has one consistent
    // tone; transparency still exposes the map background below.
    const layerOpacity = (id) => clamp(Number(state.layerOpacities[id] ?? 1), 0, 1).toFixed(2);
    const modelImages = ({ bg, x, y, w, h }, overMinimap = false, part = "all") => {
        const orientation = bg.mapInverted
          ? ` transform="rotate(90 ${(x + w / 2).toFixed(2)} ${(y + h / 2).toFixed(2)})"`
          : "";
        const geometry = `x="${x.toFixed(2)}" y="${y.toFixed(2)}" width="${w.toFixed(2)}" height="${h.toFixed(2)}"${orientation}`;
        const underlayKind = isTerrainBytePreview(bg.elevationUnderlay) ? "terrain" : "elevation";
        const underlay = state.modelLayers.has(underlayKind) && bg.elevationUnderlay?.src
          ? `<image class="mr-bg-image mr-bg-${underlayKind}" filter="url(#mr-elevation-opaque-alpha)" href="data/map_recovery/${esc(bg.elevationUnderlay.src)}?v=${MAP_ASSET_VERSION}" ${geometry}><title>${esc(`${bg.levelId} ${t(underlayKind === "terrain" ? "terrainBytePreview" : "modelElevation")}`)}</title></image>`
          : "";
        const pointSrc = bg.pointCloudOverlay?.src || "";
        const mainIsPointCloud = bg.status === "inferred_registry_point_cloud_preview";
        const surface = state.modelLayers.has("surface") && !mainIsPointCloud
          ? `<image class="mr-bg-image mr-bg-model-surface${overMinimap ? " is-overlay" : ""}" href="data/map_recovery/${esc(bg.src)}?v=${MAP_ASSET_VERSION}" ${geometry} style="opacity:${layerOpacity("surface")}"><title>${esc(bg.levelId)}</title></image>`
          : "";
        const water = state.modelLayers.has("water") && bg.waterOverlay?.src
          ? `<image class="mr-bg-image mr-bg-water" href="data/map_recovery/${esc(bg.waterOverlay.src)}?v=${MAP_ASSET_VERSION}" ${geometry}><title>${esc(`${bg.levelId} authored minimap water-color mask`)}</title></image>`
          : "";
        const visiblePointSrc = pointSrc;
        const pointUrl = visiblePointSrc ? `data/map_recovery/${visiblePointSrc}?v=${MAP_ASSET_VERSION}` : "";
        const heightMask = bg.pointCloudOverlay?.heightMask;
        const sampleSet = bg.pointCloudOverlay?.sampleSet;
        const heightMaskUrl = heightMask?.src ? `data/map_recovery/${heightMask.src}?v=${MAP_ASSET_VERSION}` : "";
        const sampleUrl = sampleSet?.src ? `data/map_recovery/${sampleSet.src}?v=${MAP_ASSET_VERSION}` : "";
        const pointRange = sampleSet?.elevationRange || heightMask?.elevationRange;
        const heightAttrs = (heightMaskUrl || sampleUrl) && pointRange
          ? ` data-point-src="${esc(pointUrl)}"${heightMaskUrl ? ` data-point-height-mask="${esc(heightMaskUrl)}"` : ""}${sampleUrl ? ` data-point-samples="${esc(sampleUrl)}"` : ""} data-point-height-min="${Number(pointRange.min)}" data-point-height-max="${Number(pointRange.max)}"`
          : "";
        const points = state.modelLayers.has("points") && visiblePointSrc
          ? `<image class="mr-bg-image mr-bg-point-cloud" href="${esc(pointUrl)}"${heightAttrs} ${geometry} style="opacity:${layerOpacity("points")}"><title>${esc(`${bg.levelId} point cloud`)}</title></image>`
          : "";
        if (part === "terrain" || part === "elevation") return part === underlayKind ? underlay : "";
        if (part === "base") return surface;
        if (part === "water") return water;
        if (part === "points") return points;
        return `${underlay}${surface}${water}${points}`;
      };
    const modelBaseLevels = new Set(state.backgrounds.filter((bg) => bg.sourceKind === "model").map((bg) => bg.levelId));
    const modelOverlayRects = [
      ...bgRects.filter(({ bg }) => bg.sourceKind === "model").map((rect) => ({ ...rect, overMinimap: false })),
      ...modelRects.filter(({ bg }) => !modelBaseLevels.has(bg.levelId)).map((rect) => ({ ...rect, overMinimap: true })),
    ];
    const minimapImages = bgRects
      .filter(({ bg }) => bg.sourceKind !== "model")
      .map(({ bg, x, y, w, h }) => {
        const geometry = `x="${x.toFixed(2)}" y="${y.toFixed(2)}" width="${w.toFixed(2)}" height="${h.toFixed(2)}"`;
        return `<image class="mr-bg-image" href="data/map_recovery/${esc(bg.src)}?v=${MAP_ASSET_VERSION}" ${geometry}><title>${esc(bg.levelId)}</title></image>`;
      })
      .join("");
    const minimapLayer = minimapImages
      ? `<g class="mr-bg-minimap-layer" style="opacity:${layerOpacity("minimap")}">${minimapImages}</g>`
      : "";
    const elevationRectKey = ({ bg }) => `${bg.levelId}|${bg.elevationUnderlay?.src || ""}`;
    const elevationRects = [...new Map([
      ...modelOverlayRects,
      ...bgRects.filter(({ bg }) => bg.elevationUnderlay?.src),
    ].map((rect) => [elevationRectKey(rect), rect])).values()];
    const terrainImages = elevationRects.map((rect) => modelImages(rect, rect.overMinimap, "terrain")).join("");
    const elevationImages = elevationRects.map((rect) => modelImages(rect, rect.overMinimap, "elevation")).join("");
    // Diagnostic Terrain and geometry elevation PNGs can both have translucent
    // edges. Compose each set separately so toggling one does not relabel or
    // change the other; normalize overlaps before applying user opacity.
    const underlayFilter = terrainImages || elevationImages
      ? `<defs><filter id="mr-elevation-opaque-alpha" x="0" y="0" width="100%" height="100%" color-interpolation-filters="sRGB"><feComponentTransfer><feFuncA type="discrete" tableValues="0 1"/></feComponentTransfer></filter></defs>`
      : "";
    const terrainLayer = terrainImages
      ? `<g class="mr-bg-terrain-layer" style="opacity:${layerOpacity("terrain")}">${terrainImages}</g>`
      : "";
    const elevationLayer = elevationImages
      ? `<g class="mr-bg-elevation-layer" style="opacity:${layerOpacity("elevation")}">${elevationImages}</g>`
      : "";
    const modelBaseImages = modelOverlayRects.map((rect) => modelImages(rect, rect.overMinimap, "base")).join("");
    const waterImages = modelOverlayRects.map((rect) => modelImages(rect, rect.overMinimap, "water")).join("");
    // Regional minimaps overlap by design. Rendering each semi-transparent
    // water PNG independently made overlap counts visible as darker blocks.
    // SVG filters a group offscreen before compositing it, so normalize every
    // covered output pixel to the one authored overlay alpha and draw the
    // union exactly once regardless of how many sibling screens cover it.
    const waterUnion = waterImages
      ? `<defs><filter id="mr-water-union-alpha" x="0" y="0" width="100%" height="100%" color-interpolation-filters="sRGB"><feComponentTransfer><feFuncA type="discrete" tableValues="0 0.6588235"/></feComponentTransfer></filter></defs><g class="mr-bg-water-union" filter="url(#mr-water-union-alpha)" style="opacity:${layerOpacity("water")}">${waterImages}</g>`
      : "";
    const waterFootprints = state.modelLayers.has("water")
      ? [...new Map(modelOverlayRects.flatMap(({ bg }) => (bg.authoredWaterSurfaces || []).map((surface) => ({ bg, surface })))
        .map((row) => [`${row.surface.sceneId}:${row.surface.waterVolumeId}`, row])).values()]
        .filter(({ bg, surface }) => surface.evidence === "exact_authored_leveldata_mesh_join"
          && surface.sceneId === bg.levelId && Array.isArray(surface.worldPoints)
          && surface.worldPoints.length >= 3
          && surface.worldPoints.every((point) => Array.isArray(point) && point.length === 3
            && point.every((value) => Number.isFinite(Number(value)))))
        .map(({ bg, surface }) => {
          const points = surface.worldPoints.map((point) => {
            const p = plot(oriented({ x: Number(point[0]), z: Number(point[2]) }, bg));
            return `${p.x.toFixed(3)},${p.y.toFixed(3)}`;
          }).join(" ");
          const live = surface.runtimeObservation?.status === "observed_mesh_delivered_to_updata_mesh"
            && surface.runtimeObservation.meshAssetDeliveredToUpdataMesh === true;
          const requested = surface.runtimeObservation?.requestedPosition;
          const nearStopPosition = surface.runtimeObservation?.nearStopObservedPosition;
          const setupReturnPosition = surface.runtimeObservation?.setupReturnObservedPosition;
          const setterReturnPosition = surface.runtimeObservation?.lastSetterReturnPosition;
          const setterSamples = surface.runtimeObservation?.selectedSetPositionCalls;
          const runtimeTitle = live
            ? ` ${t("observedWaterMesh")}${Array.isArray(requested) && requested.length === 3
              ? ` ${t("waterRequestedPosition")}: ${requested.map((value) => Number(value).toFixed(3)).join(", ")}.` : ""}${surface.runtimeObservation.transformObservationStatus === "no_tick_samples"
              ? ` ${t("waterNoTickSamples")}` : ""}${Array.isArray(nearStopPosition) && nearStopPosition.length === 3
              ? ` ${t("waterNearStopPosition")}: ${nearStopPosition.map((value) => Number(value).toFixed(3)).join(", ")}.` : ""}${Array.isArray(setupReturnPosition) && setupReturnPosition.length === 3
              ? ` ${t("waterSetupReturnPosition")}: ${setupReturnPosition.map((value) => Number(value).toFixed(3)).join(", ")}.` : ""}${Number.isInteger(setterSamples)
              ? ` ${t("waterSetterSamples")}: ${setterSamples}.` : ""}${Array.isArray(setterReturnPosition) && setterReturnPosition.length === 3
              ? ` ${t("waterSetterReturnPosition")}: ${setterReturnPosition.map((value) => Number(value).toFixed(3)).join(", ")}.` : ""}${surface.runtimeObservation.postSetupIdComparison === "legacy_pointer_compared_as_integer"
              ? ` ${t("waterLegacyIdCheck")}`
              : surface.runtimeObservation.postSetupWaterVolumeIdMatched === true
                ? ` ${t("waterPostSetupIdMatched")}`
              : surface.runtimeObservation.postSetupWaterVolumeIdMatched === false
                ? ` ${t("waterPostSetupIdMismatch")}` : ""}`
            : "";
          return `<polygon class="mr-authored-water-footprint${live ? " has-live-mesh" : ""}" points="${points}" fill="#1c9dbb" fill-opacity="0.38" stroke="${live ? "#b6ffbd" : "#8ceaf3"}" stroke-width="1.5" vector-effect="non-scaling-stroke" style="opacity:${layerOpacity("water")}"><title>${esc(`${surface.sceneId} ${surface.waterVolumeId}: ${t("authoredWaterFootprint")}${runtimeTitle}`)}</title></polygon>`;
        }).join("")
      : "";
    const pointImages = modelOverlayRects.map((rect) => modelImages(rect, rect.overMinimap, "points")).join("");
    const backgroundImages = `${minimapLayer}${underlayFilter}${terrainLayer}${elevationLayer}${modelBaseImages}${waterUnion}${waterFootprints}${pointImages}`;
    // Level display names describe gameplay scenes, not geographic ownership
    // of the whole (overlapping) map-screen rectangle. Location labels come
    // from the map UI's own staticElements text anchors instead. Keep them as
    // a separate, low-density layer: geographic names are always preferable
    // to entity ids when the reader is looking at a regional surface.
    // Each sibling config's `_tips_1` is its primary place anchor. Treating
    // every `regiontoast` row as major made the region overview a wall of 70+
    // equally loud labels.
    const locationMajor = (row) => /_tips_1$/i.test(String(row.textId || ""));
    state.locationLabels = (data.locationLabels || []).map((row, index) => {
      const position = finitePosition(row.position);
      if (!position || !row.text) return null;
      const p = plot(oriented(position, row));
      const labelText = String(row.text).trim();
      return {
        ...row,
        id: String(row.id || `${row.textId || "location"}:${index}`),
        position,
        plot: p,
        labelText,
        labelPx: labelWidth(labelText),
        major: locationMajor(row),
        px: { x: 0, y: 0 },
        el: null,
      };
    }).filter(Boolean);
    const locationLabelSvg = state.locationLabels.map((row, index) => `<text class="mr-location-label${row.major ? " is-major" : ""}" data-location-label="${index}" x="0" y="4" aria-label="${esc(row.labelText)}"><title>${esc(row.labelText)}</title>${esc(row.labelText)}</text>`).join("");
    state.contentBox = state.nodes.length || bgRects.length || modelRects.length
      ? (() => {
        let minXc = Infinity;
        let minYc = Infinity;
        let maxXc = -Infinity;
        let maxYc = -Infinity;
        state.nodes.forEach((node) => {
          minXc = Math.min(minXc, node.plot.x);
          minYc = Math.min(minYc, node.plot.y);
          maxXc = Math.max(maxXc, node.plot.x);
          maxYc = Math.max(maxYc, node.plot.y);
        });
        bgRects.forEach(({ x, y, w, h }) => {
          minXc = Math.min(minXc, x);
          minYc = Math.min(minYc, y);
          maxXc = Math.max(maxXc, x + w);
          maxYc = Math.max(maxYc, y + h);
        });
        modelRects.forEach(({ x, y, w, h }) => {
          minXc = Math.min(minXc, x);
          minYc = Math.min(minYc, y);
          maxXc = Math.max(maxXc, x + w);
          maxYc = Math.max(maxYc, y + h);
        });
        return { minX: minXc, minY: minYc, maxX: maxXc, maxY: maxYc };
      })()
      : null;
    state.lastNodeScale = null;
    state.lastLocationScale = null;

    const triggerZoneSvg = baseNodes.map((node) => {
      const shape = node.triggerShape;
      if (!shape || !shape.position) return "";
      if (flowNodes.length && node.id !== state.selectedId && node.id !== state.previewId) {
        const span = shape.type === "sphere"
          ? Number(shape.radius || 0) * 2
          : shape.type === "box"
            ? Math.max(Number(shape.size?.x || 0), Number(shape.size?.z || 0))
            : 0;
        if (span > 24) return "";
      }
      const center = finitePosition(shape.position);
      if (!center) return "";
      const projected = (position) => plot(oriented(position, node));
      const title = esc(`${node.labelText} · ${node.detailId || ""}`);
      let geometry = "";
      if (shape.type === "sphere" && Number(shape.radius) > 0) {
        const c = projected(center);
        const x = projected({ ...center, x: center.x + Number(shape.radius) });
        const z = projected({ ...center, z: center.z + Number(shape.radius) });
        const rx = Math.hypot(x.x - c.x, x.y - c.y);
        const ry = Math.hypot(z.x - c.x, z.y - c.y);
        geometry = `<ellipse class="mr-trigger-zone-shape" cx="${c.x.toFixed(3)}" cy="${c.y.toFixed(3)}" rx="${rx.toFixed(3)}" ry="${ry.toFixed(3)}"/>`;
      } else if (shape.type === "box") {
        const sx = Number(shape.size?.x);
        const sz = Number(shape.size?.z);
        if (!(sx > 0 && sz > 0)) return "";
        const yaw = Number(shape.rotation?.y || 0) * Math.PI / 180;
        const corners = [[-sx / 2, -sz / 2], [sx / 2, -sz / 2], [sx / 2, sz / 2], [-sx / 2, sz / 2]];
        const points = corners.map(([dx, dz]) => projected({
          ...center,
          x: center.x + dx * Math.cos(yaw) + dz * Math.sin(yaw),
          z: center.z - dx * Math.sin(yaw) + dz * Math.cos(yaw),
        })).map((point) => `${point.x.toFixed(3)},${point.y.toFixed(3)}`).join(" ");
        geometry = `<polygon class="mr-trigger-zone-shape" points="${points}"/>`;
      } else if (shape.type === "polyline") {
        // Native overlap consumes these authored Vector2 values directly as
        // world X/Z. Shape position/rotation only gates the vertical slab.
        const worldPoints = (shape.polyLinePoints || [])
          .map((point) => ({ x: Number(point?.x), y: center.y, z: Number(point?.y) }))
          .filter((point) => Number.isFinite(point.x) && Number.isFinite(point.z));
        if (worldPoints.length < 3) return "";
        const points = worldPoints.map(projected)
          .map((point) => `${point.x.toFixed(3)},${point.y.toFixed(3)}`).join(" ");
        geometry = `<polygon class="mr-trigger-zone-shape" points="${points}"/>`;
      }
      return geometry ? `<g class="mr-node mr-trigger-zone" data-node="${esc(node.id)}" data-kind="trigger" role="button" tabindex="0" aria-label="${title}"><title>${title}</title>${geometry}</g>` : "";
    }).join("");

    const ropeSvg = (state.kinds.has("travel") && window.WebUI?.mapAtlas
      ? window.WebUI.mapAtlas.getPolylines(activeLevels)
      : []
    ).map((pl) => {
      if (!pl.from || !pl.to) return "";
      const a = plotForLevel(pl.from, pl.levelId);
      const b = plotForLevel(pl.to, pl.levelId);
      return `<line class="mr-rope-link" x1="${a.x.toFixed(2)}" y1="${a.y.toFixed(2)}" x2="${b.x.toFixed(2)}" y2="${b.y.toFixed(2)}" vector-effect="non-scaling-stroke"><title>${esc(`Rope / Zipline (${pl.distanceMeters || "?"}m)`)}</title></line>`;
    }).join("");

    let boundsSvg = "";
    if (state.showBounds) {
      const boundParts = [];
      for (const lid of activeLevels) {
        let rec = state.propBoundaries.get(lid);
        if (!rec) {
          rec = { state: "pending", boundaries: null };
          state.propBoundaries.set(lid, rec);
          fetch(`data/map_recovery/prop3d/${encodeURIComponent(lid)}.json?v=20261206-label1`)
            .then((r) => (r.ok ? r.json() : null))
            .then((doc) => {
              rec.boundaries = (doc && doc.boundaries) || null;
              rec.state = "ready";
              if (state.showBounds) scheduleRender();
            })
            .catch(() => { rec.state = "empty"; });
        }
        const lvlPayload = state.payloads.get(lid) || (lid === currentLevelId() ? data : null);
        const wb = rec.boundaries?.worldBounds
          || lvlPayload?.mapConfig?.worldBounds
          || lvlPayload?.minimap?.worldBounds
          || lvlPayload?.renderBackground?.worldBounds
          || lvlPayload?.worldBounds;
        if (wb && Number.isFinite(wb.minX) && Number.isFinite(wb.maxX) && Number.isFinite(wb.minZ) && Number.isFinite(wb.maxZ)) {
          const p00 = plotForLevel({ x: wb.minX, z: wb.maxZ }, lid);
          const p10 = plotForLevel({ x: wb.maxX, z: wb.maxZ }, lid);
          const p11 = plotForLevel({ x: wb.maxX, z: wb.minZ }, lid);
          const p01 = plotForLevel({ x: wb.minX, z: wb.minZ }, lid);
          const innerRing = `M${p00.x.toFixed(2)},${p00.y.toFixed(2)} L${p10.x.toFixed(2)},${p10.y.toFixed(2)} L${p11.x.toFixed(2)},${p11.y.toFixed(2)} L${p01.x.toFixed(2)},${p01.y.toFixed(2)} Z`;
          if (activeLevels.length === 1) {
            boundParts.push(`<path class="mr-bounds-illegal-mask" fill-rule="evenodd" d="M-6000,-6000 H8000 V8000 H-6000 Z ${innerRing}"/>`);
          }
          boundParts.push(`<path class="mr-bounds-perimeter" d="${innerRing}" vector-effect="non-scaling-stroke"><title>${esc(isZh() ? `${lid} 地图外圈边界（外侧为非法区域） [${wb.minX}..${wb.maxX}, ${wb.minZ}..${wb.maxZ}]` : `${lid} World Bounds (exterior out-of-bounds)`)}</title></path>`);
        }
        for (const aw of rec.boundaries?.airWalls || []) {
          const pts = aw.pts || [];
          if (pts.length < 2) continue;
          const dPts = pts.map((pt, idx) => {
            const p = plotForLevel({ x: pt[0], z: pt[1] }, lid);
            return `${idx === 0 ? "M" : "L"}${p.x.toFixed(2)},${p.y.toFixed(2)}`;
          }).join(" ");
          const cls = aw.defaultOn !== false ? "mr-airwall-line is-permanent" : "mr-airwall-line is-conditional";
          const tip = isZh()
            ? `空气墙 / 非法区边界 (${aw.defaultOn !== false ? "常驻开启" : "条件/剧情控制"}) · Group ${aw.id}${aw.radio ? ` · 遣返语音 ${aw.radio}` : ""}${aw.missions ? ` · 任务 ${aw.missions.join(", ")}` : ""}`
            : `AirWall Boundary (${aw.defaultOn !== false ? "Default ON" : "Conditional"}) · Group ${aw.id}${aw.radio ? ` · Radio ${aw.radio}` : ""}`;
          boundParts.push(`<path class="${cls}" d="${dPts}" vector-effect="non-scaling-stroke"><title>${esc(tip)}</title></path>`);
        }
      }
      boundsSvg = boundParts.join("");
    }

    const nodeSvg = baseNodes.map((node) => {
      const quest = node.type === "quest";
      const hasStory = quest ? false : (node.storyCount || 0) > 0;
      const hasDoc = quest ? false : (node.atlas?.documents?.length || 0) > 0;
      const endpoint = quest && node.endpointRole;
      const endpointLabel = endpoint ? t(endpoint === "start" ? "missionStart" : "missionEnd") : "";
      const spriteIcon = !quest && node.atlas?.iconHref ? node.atlas.iconHref : "";
      const icon = ["device", "travel"].includes(node.kind) && node.interactive?.icon;
      const markerGlyph = spriteIcon
        ? `<circle class="mr-shape mr-icon-backing" r="10.5" fill="${esc(kindColor(node))}"/><image class="mr-pin-icon" href="${esc(spriteIcon)}" x="-8" y="-8" width="16" height="16"/>`
        : icon
        ? `<rect class="mr-shape" x="-9" y="-9" width="18" height="18" rx="4" fill="${esc(kindColor(node))}"/>${deviceGlyph(icon)}`
        : hasDoc
          ? `<rect class="mr-shape" x="-8" y="-9.5" width="16" height="19" rx="3" fill="${esc(kindColor(node))}"/><path class="mr-device-glyph" d="M-4,-4 H4 M-4,0 H4 M-4,4 H1"/>`
          : node.kind === "enemy"
          ? `<path class="mr-shape" d="M0,-8 L8,0 L0,8 L-8,0 Z" fill="${esc(kindColor(node))}"/>`
          : node.kind === "device"
            ? `<rect class="mr-shape" x="-6.5" y="-6.5" width="13" height="13" rx="2" fill="${esc(kindColor(node))}"/>`
            : node.kind === "script_target_candidate" || node.kind === "script_target"
              ? `<circle class="mr-shape" r="7" fill="none" stroke="${esc(kindColor(node))}" stroke-width="2.5"/><path class="mr-shape" d="M-10,0 H10 M0,-10 V10" stroke="${esc(kindColor(node))}" stroke-width="2"/>`
            : node.kind === "scenery"
              ? `<path class="mr-shape" d="M-6,-3.5 L0,-7 L6,-3.5 L6,3.5 L0,7 L-6,3.5 Z" fill="${esc(kindColor(node))}"/>`
              : node.kind === "travel"
                ? `<path class="mr-shape" d="M0,-8 L7,6 L-7,6 Z" fill="${esc(kindColor(node))}"/>`
                : `<circle class="mr-shape" r="${hasStory || node.kind === "story" ? 9 : 6.5}" fill="${esc(kindColor(node))}"/>`;
      const shape = endpoint === "start"
        ? `<circle class="mr-endpoint-halo" r="11"/><circle class="mr-shape" r="7"/><path class="mr-endpoint-glyph" d="M-2.5,-4 L4,0 L-2.5,4 Z"/>`
        : endpoint === "end"
          ? `<circle class="mr-endpoint-halo" r="11"/><rect class="mr-shape" x="-6" y="-6" width="12" height="12" transform="rotate(45)"/><path class="mr-endpoint-glyph" d="M-3,-3 H3 V3 H-3 Z"/>`
          : quest
            ? `<rect class="mr-shape" x="-5.5" y="-5.5" width="11" height="11"/>`
        : markerGlyph;
      return `<g class="mr-node${quest ? " mr-quest" : " mr-marker"}${endpoint ? ` is-mission-${endpoint}` : ""}${hasStory || node.kind === "story" ? " is-story" : ""}${hasDoc ? " is-doc" : ""}" data-node="${esc(node.id)}" data-kind="${esc(node.kind || "quest")}" role="button" tabindex="0" aria-pressed="${node.id === state.selectedId ? "true" : "false"}" aria-label="${esc(accessibleName(node))}">`
        + `<circle class="mr-hit" r="15" fill="none" pointer-events="all"/>${shape}`
        + (endpoint ? `<text class="mr-endpoint-label" x="0" y="-17">${esc(endpointLabel)}</text>` : "")
        + `<text class="mr-label" x="${node.labelOffset.x}" y="${node.labelOffset.y}">${esc(node.labelText)}</text></g>`;
    }).join("");

    const flowActive = !!(storyLayerOn && state.showStoryFlow && window.WebUI?.mapStoryFlow && flowModel?.available && !flowModel.empty);
    const flowDefsSvg = flowActive ? window.WebUI.mapStoryFlow.defsSvg() : "";
    const flowZoneSvg = flowActive
      ? window.WebUI.mapStoryFlow.renderZonesSvg(flowNodes, { plotForLevel, showEnvelopes: state.showFlowEnvelopes })
      : "";
    const flowEdgeSvg = flowActive
      ? window.WebUI.mapStoryFlow.renderEdgesSvg(flowModel, flowNodes, { plotForLevel, showOrderEdges: state.showFlowOrderEdges })
      : "";
    const flowSteps = flowModel?.steps || [];
    const curWalkIdx = Number.isInteger(state.walkStepIndex) && state.walkStepIndex >= 0 && state.walkStepIndex < flowSteps.length
      ? state.walkStepIndex
      : flowSteps.findIndex((s) => (s.stopId && s.stopId === state.selectedId) || (!s.stopId && s.convHref && s.convHref === state.filePath));
    const curWalkStepNum = curWalkIdx >= 0 ? flowSteps[curWalkIdx].step : -1;
    const flowNodeSvg = flowActive
      ? flowNodes.map((node) => window.WebUI.mapStoryFlow.renderStopNodeSvg(node, node.id === state.selectedId, curWalkStepNum)).join("")
      : "";
    const effectiveRouteSvg = flowActive && (flowModel?.questEdges || []).length ? "" : routeSvg;
    const flowPanelHtml = window.WebUI?.mapStoryFlow?.panelHtml(flowModel, {
      enabled: storyLayerOn && state.showStoryFlow && isNamedMission(state.mission),
      showEnvelopes: state.showFlowEnvelopes,
      showOrderEdges: state.showFlowOrderEdges,
      selectedNodeId: state.selectedId,
      activeFileHref: state.filePath,
      walkStepIndex: state.walkStepIndex,
      hasMission: isNamedMission(state.mission),
      tourPlaying: !!state.tourTimer,
      flySpeed: state.flySpeed,
    }) || "";

    const layerControls = layerTreeHtml(data, markerRows);
    const modelLayerControls = modelLayerControlsHtml();
    const height = state.pointHeightRange;
    const heightSpan = height ? Math.max(height.max - height.min, 1e-9) : 1;
    const heightLowPercent = height ? (height.low - height.min) / heightSpan * 100 : 0;
    const heightHighPercent = height ? (height.high - height.min) / heightSpan * 100 : 100;
    const heightControl = height
      ? `<div class="mr-height-dock"><span>${esc(t("pointCloudHeight"))}</span><div class="mr-height-range" style="--height-low:${heightLowPercent.toFixed(2)}%;--height-high:${heightHighPercent.toFixed(2)}%"><input type="range" min="${height.min}" max="${height.max}" step="any" value="${height.low}" aria-label="${esc(t("pointCloudHeightMin"))}" data-map-point-height="low"><input type="range" min="${height.min}" max="${height.max}" step="any" value="${height.high}" aria-label="${esc(t("pointCloudHeightMax"))}" data-map-point-height="high"></div><output aria-label="${esc(t("pointCloudHeightRange"))}">${esc(`${formatHeight(height.low)} – ${formatHeight(height.high)}`)}</output></div>`
      : "";
    const missionControls = `${missionSelectHtml(data)}${npcPhaseSelectHtml(data)}`;
    const variantControls = mapVariantHtml();
    const mapMetrics = `<p class="mr-coords">${esc(data.coordinateSystem)}</p>
      <section class="mr-metrics">
        ${state.nodes.length === (data.questPoints || []).length + (data.markers || []).length
          ? ""
          : `<span class="mr-metric-active"><b>${state.nodes.length}</b>${esc(t("shownNodes"))}</span>`}
        <span><b>${questRows.length}</b>${esc(t("questPoints"))}</span>
        <span><b>${markerRows.length}</b>${esc(t("entityMarkers"))}</span>
        <span><b>${markerRows.filter((row) => (row.storyCount || 0) > 0).length}</b>${esc(t("storyNodes"))}</span>
        <span><b>${isNamedMission(state.mission) ? missionScopedPins().length : (data.pinnedFileCount ?? 0)}</b>${esc(t("pinnedFiles"))}</span>
        <span><b>${data.npcCoverage?.exactProxyCount ?? 0}</b>${esc(t("exactNpcs"))}</span>
      </section>`;
    const activeMissionScope = missionScopeIds(data, state.mission);
    state.activeMissionScope = activeMissionScope;
    const groupPills = window.WebUI?.mapAtlas?.groupPillsHtml?.(data, state) || "";
    const directoryEntries = window.WebUI?.mapAtlas?.buildDirectoryEntries?.(data, activeLevels, activeMissionScope, state.mission) || [];
    const missionCountTotal = Object.keys(mergedMissionFacets(data)).length;
    const missionQuickBar = missionQuickBarHtml(data);
    const activeMissionBadge = isNamedMission(state.mission)
      ? `· <b>${esc(state.mission)}</b>`
      : state.mission === WORLD_MISSION_ID
        ? `· <b>${esc(isZh() ? "世界常驻" : "World")}</b>`
        : `(${missionCountTotal})`;
    const ov3d = window.WebUI?.mapScene3d?.getOverlayState?.() || { showPins: true, showBounds: state.showBounds, npcMode: "mission", propMode: "all" };
    const storyFlowOn = Boolean(storyLayerOn && state.showStoryFlow && isNamedMission(state.mission));
    const overlayHubHtml = `<section class="mr-overlay-hub" aria-label="${esc(isZh() ? "叠加与标签开关" : "Overlays & Labels")}">
      <div class="mr-overlay-hub-head">
        <span>${esc(isZh() ? "叠加与标签" : "Overlays & Labels")}</span>
        <span class="mr-overlay-count">${state.nodes.length}${floorHidden ? `/${state.nodes.length + floorHidden}` : ""}</span>
      </div>
      <div class="mr-overlay-grid">
        <button type="button" class="mr-overlay-chip${ov3d.showPins ? " is-on" : ""}" data-overlay-pins aria-pressed="${ov3d.showPins ? "true" : "false"}"><span class="mr-ov-dot"></span>${esc(isZh() ? "标签叠加" : "Labels")}</button>
        <button type="button" class="mr-overlay-chip${storyFlowOn ? " is-on" : ""}" data-map-story-flow-toggle aria-pressed="${storyFlowOn ? "true" : "false"}"><span class="mr-ov-dot"></span>${esc(isZh() ? "剧情流程" : "Story Flow")}</button>
        <button type="button" class="mr-overlay-chip${state.showQuests ? " is-on" : ""}" data-overlay-quests aria-pressed="${state.showQuests ? "true" : "false"}"><span class="mr-ov-dot"></span>${esc(isZh() ? "任务目标" : "Quests")}</button>
        <button type="button" class="mr-overlay-chip${state.showWorldItems ? " is-on" : ""}" data-overlay-world-items aria-pressed="${state.showWorldItems ? "true" : "false"}"><span class="mr-ov-dot"></span>${esc(isZh() ? "常驻物件" : "World Items")}</button>
        <button type="button" class="mr-overlay-chip${state.showBounds ? " is-on" : ""}" data-map-bounds aria-pressed="${state.showBounds ? "true" : "false"}"><span class="mr-ov-dot"></span>${esc(isZh() ? "地图边界" : "Map Bounds")}</button>
      </div>
      <div class="mr-overlay-modes">
        <label class="mr-overlay-mode-field">
          <span>${esc(isZh() ? "3D NPC" : "3D NPCs")}</span>
          <select data-overlay-npc-mode>
            <option value="mission"${ov3d.npcMode === "mission" ? " selected" : ""}>${esc(isZh() ? "当前布局" : "Current layout")}</option>
            <option value="off"${ov3d.npcMode === "off" ? " selected" : ""}>${esc(isZh() ? "关闭" : "Off")}</option>
          </select>
        </label>
        <label class="mr-overlay-mode-field">
          <span>${esc(isZh() ? "3D 物件" : "3D Props")}</span>
          <select data-overlay-prop-mode>
            <option value="all"${ov3d.propMode === "all" ? " selected" : ""}>${esc(isZh() ? "全部物件" : "All Props")}</option>
            <option value="key"${ov3d.propMode === "key" ? " selected" : ""}>${esc(isZh() ? "仅核心" : "Key Only")}</option>
            <option value="off"${ov3d.propMode === "off" ? " selected" : ""}>${esc(isZh() ? "关闭" : "Off")}</option>
          </select>
        </label>
      </div>
    </section>`;
    const objectFilters = `<section class="mr-object-filters" aria-label="${esc(t("objectFilters"))}">
      ${overlayHubHtml}
      ${groupPills}
      <div class="mr-layer-actions">
        <button type="button" data-map-layers="curated">${isZh() ? "精选" : "Curated"}</button>
        <button type="button" data-map-layers="all">${esc(t("layersAll"))}</button>
        <button type="button" data-map-layers="none">${esc(t("layersNone"))}</button>
        <button type="button" data-map-layers="story" aria-pressed="${state.storyOnly}">${esc(t("layersStory"))}</button>
        ${(data.markers || []).some((row) => row.mapMark) ? `<button type="button" data-map-layers="marks" aria-pressed="${state.mapMarkOnly}">${esc(t("layersMapMarks"))}</button>` : ""}
      </div>
      ${floorHidden ? `<div class="mr-filter-summary" role="status"><button type="button" data-map-matched-floors>${isZh() ? `${floorHidden} 个点位被楼层隐藏 · 显示所在楼层` : `${floorHidden} hidden by floor · Show their floors`}</button></div>` : ""}
      <details class="mr-fine-layers" ${state.typeQuery ? "open" : ""}>
        <summary>${isZh() ? "按原始类型细分筛选" : "Fine-grained layer tree"}</summary>
        <input class="mr-type-search" type="search" data-map-type-search value="${esc(state.typeQuery)}" placeholder="${isZh() ? "查找类型，如：供电、开关、宝箱…" : "Find a type: power, switch, chest…"}" aria-label="${isZh() ? "查找设施与对象类型" : "Find facility and object types"}">
        <p class="mr-note mr-type-empty" hidden>${isZh() ? "没有匹配的类型" : "No matching types"}</p>
        <div class="mr-layers">${(data.questPoints || []).length ? `<label class="mr-layer" style="--mr-chip:${QUEST_COLOR}"><input type="checkbox" data-map-quests ${state.showQuests ? "checked" : ""}><span class="mr-swatch" style="background:${QUEST_COLOR}"></span>${esc(kindLabel("quest"))}<span class="mr-layer-count">${questRows.length}/${data.questPoints.length}</span></label>` : ""}${layerControls}</div>
      </details>
    </section>`;
    const allowedMissionFiles = isNamedMission(state.mission)
      ? new Set([...activeMissionScope].flatMap((mid) => data.missionDetails?.[mid]?.files || []))
      : null;
    const unlinked = (data.unlinkedMissionFiles || [])
      .filter((path) => String(path || "").trim() && (!allowedMissionFiles || allowedMissionFiles.has(path)))
      .sort((a, b) => a.localeCompare(b));
    const storyInActiveScope = (row) => {
      if (!isNamedMission(state.mission)) return true;
      if (row.missionId && activeMissionScope.has(row.missionId)) return true;
      if ((row.missions || []).some((m) => activeMissionScope.has(m))) return true;
      return [...activeMissionScope].some((m) => String(row.key || "").includes(`_${m}_`) || String(row.path || "").includes(`_${m}_`));
    };
    const rawUnresolved = data.unresolvedTriggerSlots || { count: 0 };
    const filteredUnresolvedStories = (rawUnresolved.stories || []).filter(storyInActiveScope);
    const unresolvedSlots = isNamedMission(state.mission)
      ? { ...rawUnresolved, count: filteredUnresolvedStories.length, stories: filteredUnresolvedStories }
      : rawUnresolved;
    const rawUnplaced = data.unplacedStories || { count: 0 };
    const filteredUnplacedStories = (rawUnplaced.stories || []).filter(storyInActiveScope);
    const filteredReasonCounts = {};
    for (const s of filteredUnplacedStories) filteredReasonCounts[s.reason] = (filteredReasonCounts[s.reason] || 0) + 1;
    const unplaced = isNamedMission(state.mission)
      ? { ...rawUnplaced, count: filteredUnplacedStories.length, reasonCounts: filteredReasonCounts, stories: filteredUnplacedStories }
      : rawUnplaced;
    const unplacedActions = isNamedMission(state.mission) ? { count: 0, targets: [] } : (data.unplacedActionTargets || { count: 0 });
    const mapMarkCoverage = data.mapMarkCoverage || {};
    const mapMarkEvidence = ["validated", "partial"].includes(mapMarkCoverage.status)
      ? `<details><summary>${esc(t("authoredMapMarks"))} (${Number(mapMarkCoverage.publishedMarksInLevel || 0)})</summary>
          <p class="mr-note"><b>${Number(mapMarkCoverage.publishedMarksInLevel || 0)}</b> / <b>${Number(mapMarkCoverage.registryLinkedNodesInLevel || 0)}</b> ${esc(t("mapMarksOnLevel"))};
          <b>${Number(mapMarkCoverage.registryLinkedMarks || 0)}</b> / <b>${Number(mapMarkCoverage.authoredMarks || 0)}</b> ${esc(t("registryLinkedMarks"))};
          <b>${Number(mapMarkCoverage.directSceneMarks || 0)}</b> ${esc(t("sceneLinkedMarks"))};
          <b>${Number(mapMarkCoverage.withoutRegistryLinkMarks || 0)}</b> ${esc(t("unmatchedRegistryMarks"))};
          <b>${Number(mapMarkCoverage.withoutDirectSceneMarks || 0)}</b> ${esc(t("unplacedMapMarks"))}.</p>
          <p class="mr-note">${esc(mapMarkCoverage.boundary || "")}</p></details>`
      : "";
    const bg = data.renderBackground || {};
    const renderBoundary = bg.boundary || "";
    const surfaceEvidence = bg.surfaceEvidence;
    const surfaceAccuracy = surfaceEvidence?.accuracy
      ? `<div class="mr-surface-evidence" data-accuracy="${esc(surfaceEvidence.accuracy)}"><span>${esc(t("surfaceAccuracy"))}</span><b>${esc(t(`surface_${surfaceEvidence.accuracy}`))}</b><small>${esc(t(`surfaceNote_${surfaceEvidence.accuracy}`))}</small></div>`
      : "";
    const regionLevelCount = state.index?.maps?.filter((row) => regionKey(row.id) === regionKey(state.selected)).length
      || state.backgrounds.length;
    const surfaceLabel = state.backgrounds.length < regionLevelCount ? t("selectedSurface") : t("regionSurface");
    // A minimap may be authoritative for the surface while the render
    // background carries only an asset-only OBJ fallback (base01 is the
    // common case). Prefer a spatial HLOD scene when present, then retain the
    // unplaced Assets links instead of hiding them behind the minimap choice.
    const scene = bg.modelScene && typeof bg.modelScene === "object"
      ? bg.modelScene
      : (minimapBg.modelScene && typeof minimapBg.modelScene === "object" ? minimapBg.modelScene : {});
    const sceneMeshes = Array.isArray(scene.meshes) ? scene.meshes.filter((row) => row && row.assetRel) : [];
    const sceneFiles = sceneMeshes.slice(0, 6).map((row) => {
      const rel = String(row.assetRel || "");
      const href = `?asset=${encodeURIComponent(rel)}#assets`;
      return `<li><a href="${esc(href)}">${esc(row.name || rel)}</a></li>`;
    }).join("");
    const sceneHint = scene.positionStatus === "unplaced"
      ? t("scene3dUnplacedHint")
      : (scene.positionStatus === "exact_streaming_matrix"
        ? t(scene.meshBindingStatus === "exact_level_hlod_key" ? "exactHlodSceneHint" : "streamingSceneHint")
        : t("scene3dHint"));
    const sceneBlock = sceneMeshes.length
      ? `<details><summary>${esc(`${t("scene3d")} (${scene.meshCount || sceneMeshes.length})`)}</summary><p class="mr-note">${esc(sceneHint)}</p><ul class="mr-file-list">${sceneFiles}</ul></details>`
      : `<p class="mr-note"><code>${esc(scene.status || "obj_cluster_files_unavailable")}</code> ${esc(t("scene3dUnavailable"))}</p>`;
    const supportsRegionScope = ["map01", "map02"].includes(regionKey(state.selected));
    const regionScopeTools = supportsRegionScope ? `
      <div class="mr-tool-group mr-region-tools" role="group" aria-label="${esc(t("regionScope"))}">
        <span>${esc(t("regionScope"))}</span>
        <button type="button" data-map-region-scope="single" aria-pressed="${state.regionScope === "single"}">${esc(t("regionScopeSingle"))}</button>
        <button type="button" data-map-region-scope="all" aria-pressed="${state.regionScope === "all"}">${esc(t("regionScopeAll"))}</button>
      </div>
      <span class="mr-tool-sep" aria-hidden="true"></span>` : "";

    const lensBodyHtml = state.lens === "flow"
      ? `<div class="mr-lens-pane mr-lens-flow">${variantControls}${flowPanelHtml}</div>`
      : state.lens === "directory"
        ? `<div class="mr-lens-pane mr-lens-directory">${window.WebUI?.mapAtlas?.directoryHtml?.(directoryEntries, state.dirState) || ""}</div>`
        : `<div class="mr-lens-pane mr-lens-atlas">${variantControls}${objectFilters}</div>`;

    host.querySelectorAll(".mr-float").forEach((panel) => {
      const key = panel.dataset.panel;
      const body = panel.querySelector(".mr-float-body");
      if (key && body) {
        const flags = panelUi.get(key) || {};
        flags.scrollTop = body.scrollTop;
        panelUi.set(key, flags);
      }
    });

    host.innerHTML = `<div class="mr-shell${state.leftCollapsed ? " is-left-collapsed" : ""}${state.rightCollapsed ? " is-right-collapsed" : ""}">
      <aside class="mr-rail mr-float" data-panel="controls" aria-label="${esc(t("controls"))}">
        <header class="mr-rail-head">
          <div class="mr-rail-map-row">
            <select id="map-select" class="mr-map-quick-select" aria-label="${esc(t("title"))}">${mapOptions()}</select>
            <button type="button" class="mr-map-tree-btn${state.mapPickerOpen ? " is-open" : ""}" data-map-picker-toggle aria-expanded="${state.mapPickerOpen ? "true" : "false"}" title="${esc(isZh() ? "展开分类地图树与版本变化筛选" : "Toggle categorized map tree & update filters")}">${esc(isZh() ? "列表" : "Tree")}</button>
            <button type="button" class="mr-rail-collapse-btn" data-rail-collapse="left" title="${esc(t("collapse"))}">◀</button>
          </div>
          ${missionQuickBar}
          <div class="mr-map-picker-drawer"${state.mapPickerOpen ? "" : " hidden"}>
            <div class="mr-map-picker-controls">
              <input type="search" class="mr-map-tree-search" data-map-tree-search value="${esc(state.mapSearch)}" placeholder="${esc(isZh() ? "搜索地图名称 / ID / 任务…" : "Search map name / ID / mission…")}">
              <select id="map-sort"><option value="default">${esc(isZh() ? "默认排序" : "Default order")}</option><option value="name">${esc(isZh() ? "名称" : "Name")}</option><option value="id">ID</option><option value="stories">${esc(isZh() ? "剧情数量" : "Story count")}</option></select>
            </div>
            ${window.WebUI.updateBadges.filterSection("map")}
            <nav class="mr-map-column" aria-label="${esc(t("title"))}">${mapTreeHtml()}</nav>
          </div>
          <nav class="mr-lens-tabs" role="tablist" aria-label="${esc(isZh() ? "探索模式" : "Exploration lenses")}">
            <button type="button" class="mr-lens-tab${state.lens === "atlas" ? " is-active" : ""}" data-map-lens="atlas" role="tab" aria-selected="${state.lens === "atlas"}">
              <span>${esc(isZh() ? "全图探索" : "World Atlas")}</span>
            </button>
            <button type="button" class="mr-lens-tab${state.lens === "flow" ? " is-active" : ""}" data-map-lens="flow" role="tab" aria-selected="${state.lens === "flow"}">
              <span>${esc(isZh() ? "剧情流程" : "Story Flow")}</span>
              ${missionCountTotal ? `<small>${missionCountTotal}</small>` : ""}
            </button>
            <button type="button" class="mr-lens-tab${state.lens === "directory" ? " is-active" : ""}" data-map-lens="directory" role="tab" aria-selected="${state.lens === "directory"}">
              <span>${esc(isZh() ? "本图检索" : "Map Index")}</span>
              ${directoryEntries.length ? `<small>${directoryEntries.length}</small>` : ""}
            </button>
          </nav>
        </header>
        <div class="mr-rail-body mr-float-body">
          ${lensBodyHtml}
        </div>
      </aside>

      <div class="mr-map" tabindex="0" role="group" aria-label="${esc(`${mapTitle(data)} - ${t("mapSurface")}`)}">
        ${state.leftCollapsed ? `<button type="button" class="mr-rail-expand mr-rail-expand--left" data-rail-expand="left">▶ ${esc(isZh() ? "导航与图层" : "Navigator")}</button>` : ""}
        ${state.rightCollapsed ? `<button type="button" class="mr-rail-expand mr-rail-expand--right" data-rail-expand="right">${esc(isZh() ? "详情与阅读器" : "Inspector")} ◀</button>` : ""}
        <svg class="mr-canvas" viewBox="0 0 ${WIDTH} ${HEIGHT}" role="group" aria-label="${esc(mapTitle(data))}">${flowDefsSvg}<rect width="100%" height="100%" class="mr-map-bg"/><g class="mr-viewport">${backgroundImages}<g class="mr-map-boundaries">${boundsSvg}</g><g class="mr-location-labels">${locationLabelSvg}</g><g class="mr-ropes">${ropeSvg}</g><g class="mr-routes">${effectiveRouteSvg}</g><g class="mr-story-flow-zones">${flowZoneSvg}</g><g class="mr-trigger-zones">${triggerZoneSvg}</g><g class="mr-story-flow-edges">${flowEdgeSvg}</g><g class="mr-nodes">${nodeSvg}</g><g class="mr-story-flow-nodes">${flowNodeSvg}</g><g class="mr-encounter-overlay"></g></g></svg>
        <div class="mr-tip" hidden></div>
        <div class="mr-floor-tip" hidden></div>
        <div class="mr-coordinate-tip" hidden aria-hidden="true"></div>
        <div class="mr-tools" role="toolbar" aria-label="${esc(t("mapSurface"))}">
          ${regionScopeTools}
          ${(modelLayerControls || heightControl) ? `<details class="mr-display-menu" ${state.displayMenuOpen ? "open" : ""}>
            <summary>${esc(t("modelLayers"))}</summary>
            <div class="mr-display-menu-popover">${modelLayerControls}${heightControl}</div>
          </details><span class="mr-tool-sep" aria-hidden="true"></span>` : ""}
          <div class="mr-tool-group" role="group" aria-label="${esc(t("zoomLevel"))}">
            <button type="button" data-map-zoom="out" aria-label="${esc(t("zoomOut"))}" title="${esc(t("zoomOut"))}">-</button>
            <button type="button" data-map-zoom="in" aria-label="${esc(t("zoomIn"))}" title="${esc(t("zoomIn"))}">+</button>
            <button type="button" data-map-fit aria-label="${esc(t("fitLong"))}" title="${esc(t("fitLong"))}">${esc(t("fit"))}</button>
            <button type="button" data-map-reset aria-label="${esc(t("resetLong"))}" title="${esc(t("resetLong"))}">${esc(t("reset"))}</button>
            <span class="mr-zoom-readout" role="status" aria-live="polite"></span>
          </div>
          <span class="mr-tool-sep" aria-hidden="true"></span>
          <div class="mr-tool-group mr-entity-tools" role="group" aria-label="${esc(t("entitySize"))}">
            <span>${esc(t("entitySize"))}</span>
            <button type="button" data-map-entity-size="out" aria-label="${esc(t("entityZoomOut"))}" title="${esc(t("entityZoomOut"))}">−</button>
            <button type="button" data-map-entity-size="in" aria-label="${esc(t("entityZoomIn"))}" title="${esc(t("entityZoomIn"))}">+</button>
            <button type="button" data-map-entity-size="reset" aria-label="${esc(t("entityReset"))}" title="${esc(t("entityReset"))}">${esc(t("reset"))}</button>
            <span class="mr-entity-readout" role="status" aria-live="polite"></span>
          </div>
          <span class="mr-tool-sep" aria-hidden="true"></span>
          <span class="mr-axis">+Z -> X -></span>
        </div>
        ${state.nodes.length || bgRects.length || modelRects.length || state.locationLabels.length ? "" : `<p class="mr-empty">${esc(t("noNodes"))}</p>`}
      </div>

      <aside class="mr-drawer mr-float" data-panel="inspector" aria-label="${esc(t("inspector"))}">
        <header class="mr-drawer-head">
          <div class="mr-inspector-head"></div>
          <div class="mr-drawer-actions">
            <button type="button" class="mr-clear-pin-btn" data-inspector-clear hidden title="${esc(isZh() ? "取消固定选择" : "Clear pinned selection")}">✕</button>
            <button class="locate-current-button" type="button" data-map-locate title="${esc(window.WebUI.locateCurrent?.label() || "Locate current file")}">${esc(isZh() ? "定位地图" : "Locate")}</button>
            <button type="button" class="mr-rail-collapse-btn" data-rail-collapse="right" title="${esc(t("collapse"))}">▶</button>
          </div>
        </header>
        <div class="mr-drawer-body mr-float-body">
          <div class="mr-inspector-body"></div>
          <div class="mr-drawer-sections">
            ${window.WebUI?.mapEncounters?.markup() || ""}
            <details class="mr-technical-evidence">
              <summary>${esc(isZh() ? "地图信息与技术数据" : "Map Info & Technical Evidence")}</summary>
              <div class="mr-task-map-status">${mapMetrics}${surfaceAccuracy}</div>
              <p class="mr-note"><b>${state.backgrounds.length}</b> ${esc(surfaceLabel)}</p>
              <p class="mr-note"><code>${esc(minimapBg.status || "unknown")}</code>${minimapBg.src
                ? ` · ${t("minimapFrom")}: <b>${minimapBg.tileCount}</b> ${t("minimapTiles")} / ${t("minimapTier")} <b>${minimapBg.layer}</b>`
                : ""}${esc(minimapBg.boundary || "")}</p>
              <p class="mr-note"><code>${esc(bg.status || "unknown")}</code>${esc(renderBoundary)}</p>
              ${sceneBlock}
              ${bg.gridFit ? `<p class="mr-note">${esc(t("gridFit"))}: <b>${Math.round((bg.gridFit.coverage || 0) * 100)}%</b> ${esc(t("gridFitOf"))} ${bg.gridFit.samplePoints} ${esc(t("gridFitMarkers"))} — <code>origin ${bg.gridFit.originX}, ${bg.gridFit.originZ}</code> / <code>${bg.gridFit.baseCellSize}m</code></p>` : ""}
              <p class="mr-note">${esc(data.npcCoverage?.boundary || "")}</p>
              ${mapMarkEvidence}
              ${unplaced.count
                ? `<details><summary>${esc(`${t("unplacedStories")} (${unplaced.count})`)}</summary>
                    <p class="mr-note">${esc(unplaced.boundary || "")}</p>
                    ${Object.entries(unplaced.reasonCounts || {}).map(([reason, count]) => `
                      <p class="mr-reason-head">${esc(t(`reason_${reason}`))} <b>${count}</b></p>
                      <ul class="mr-file-list">${(unplaced.stories || []).filter((row) => row.reason === reason).map((row) => `<li><code>${esc(row.key)}</code> ${storyLink(row.path)}</li>`).join("")}</ul>`).join("")}
                  </details>`
                : ""}
              ${unresolvedSlots.count
                ? `<details><summary>${esc(`${t("unplacedTriggers")} (${unresolvedSlots.count})`)}</summary>
                    <p class="mr-note">${esc(unresolvedSlots.boundary || "")}</p>
                    <ul class="mr-file-list">${(unresolvedSlots.stories || []).map((row) => `<li><code>${esc(row.key)}</code> ${esc((row.triggerSlotIds || []).join(", "))}</li>`).join("")}</ul>
                  </details>`
                : ""}
              ${unplacedActions.count
                ? `<details><summary>${esc(`${t("unplacedActionTargets")} (${unplacedActions.count})`)}</summary>
                    <p class="mr-note">${esc(unplacedActions.boundary || "")}</p>
                    <ul class="mr-file-list">${(unplacedActions.targets || []).map((row) => {
                      const source = String(row.sourceFile || "");
                      const sourceLink = source
                        ? `<a href="/${esc(source)}" target="_blank" rel="noreferrer">${esc(row.actionName || source)}</a>`
                        : esc(row.actionName || "");
                      return `<li><code>${esc(String(row.entityLogicId || ""))}</code> ${sourceLink} <small>${esc(row.fieldName || "")}</small></li>`;
                    }).join("")}</ul>
                  </details>`
                : ""}
              <details><summary>${esc(`${t("unlinkedFiles")} (${unlinked.length})`)}</summary>
                ${unlinked.length
                  ? `<ul class="mr-file-list">${unlinked.map((path) => `<li><a href="/${esc(path)}" target="_blank" rel="noreferrer">${esc(path)}</a></li>`).join("")}</ul>`
                  : `<p class="mr-note">${esc(t("noFilesLinked"))}</p>`}
              </details>
            </details>
          </div>
        </div>
      </aside>
    </div>`;
    bindMap(host, hiddenFloorIds);
    revealSelectedMap(host);
    host.querySelector("[data-map-locate]")?.addEventListener("click", () => {
      state.leftCollapsed = false;
      state.mapPickerOpen = true;
      render();
      const item = root()?.querySelector(".mr-map-item.is-active");
      item?.closest("details")?.setAttribute("open", "");
      revealSelectedMap(root());
      item?.focus({ preventScroll: true });
    });
    window.WebUI?.mapEncounters?.mount(host, selectEncounter);
    state.inspectorKey = "";
    renderInspector();
    applyTransform();
    const reset3dCam = !!state._sync3dResetCamera;
    state._sync3dResetCamera = false;
    window.WebUI?.mapScene3d?.syncFromMap?.({
      levelId: currentLevelId(),
      missionId: state.mission || "",
      resetCamera: reset3dCam,
    });
  }

  function stopStoryTour() {
    if (state.tourTimer) {
      clearInterval(state.tourTimer);
      state.tourTimer = 0;
    }
  }

  function nodesByIdMap() {
    const map = new Map();
    for (const n of state.nodes || []) map.set(n.id, n);
    return map;
  }

  function localTourStepIndices(steps) {
    const curLevel = currentLevelId();
    const nodesById = nodesByIdMap();
    const out = [];
    for (let i = 0; i < (steps || []).length; i += 1) {
      const s = steps[i];
      if (!s) continue;
      if (s.placementTier === "cross_level") continue;
      if (s.targetLevelId && curLevel && s.targetLevelId !== curLevel) continue;
      const stopNode = s.stopId ? nodesById.get(s.stopId) : null;
      if ((stopNode && stopNode.position) || s.directorCam) {
        out.push(i);
      }
    }
    return out;
  }

  function focus3dForStop(stopNode, step = null) {
    if (step?.directorCam && (step.decorTransition || step.kind === "cutscene")) {
      window.WebUI?.mapScene3d?.focusDirectorCam?.(step.directorCam);
      return;
    }
    if (!stopNode?.position) {
      if (step?.directorCam) window.WebUI?.mapScene3d?.focusDirectorCam?.(step.directorCam);
      return;
    }
    const curPos = stopNode.position;
    const dist2d = (a, b) => Math.hypot(Number(a.x) - Number(b.x), Number(a.z) - Number(b.z));
    let prevPos = null;
    let nextPos = null;
    const steps = state.flowModel?.steps || [];
    const nodesById = nodesByIdMap();
    const curLevel = currentLevelId();
    if (steps.length) {
      let sIdx = step ? steps.indexOf(step) : -1;
      if (sIdx < 0 && Number.isInteger(state.walkStepIndex) && steps[state.walkStepIndex]?.stopId === stopNode.id) {
        sIdx = state.walkStepIndex;
      }
      if (sIdx < 0) sIdx = steps.findIndex((s) => s.stopId === stopNode.id);
      if (sIdx >= 0) {
        for (let i = sIdx - 1; i >= 0; i -= 1) {
          const s = steps[i];
          if (s.placementTier === "cross_level") continue;
          if (s.targetLevelId && curLevel && s.targetLevelId !== curLevel) continue;
          const n = s.stopId ? nodesById.get(s.stopId) : null;
          if (n?.position && dist2d(n.position, curPos) > 1.5) { prevPos = n.position; break; }
        }
        for (let i = sIdx + 1; i < steps.length; i += 1) {
          const s = steps[i];
          if (s.placementTier === "cross_level") continue;
          if (s.targetLevelId && curLevel && s.targetLevelId !== curLevel) continue;
          const n = s.stopId ? nodesById.get(s.stopId) : null;
          if (n?.position && dist2d(n.position, curPos) > 1.5) { nextPos = n.position; break; }
        }
      }
    }
    if (!prevPos && !nextPos) {
      const fNodes = [...(state.flowNodes || [])]
        .filter((n) => (!n.levelId || !curLevel || n.levelId === curLevel) && n.position)
        .sort((a, b) => (a.stepStart ?? 0) - (b.stepStart ?? 0));
      const idx = fNodes.findIndex((n) => n.id === stopNode.id);
      for (let i = idx - 1; i >= 0; i -= 1) {
        if (dist2d(fNodes[i].position, curPos) > 1.5) { prevPos = fNodes[i].position; break; }
      }
      for (let i = idx + 1; i < fNodes.length; i += 1) {
        if (dist2d(fNodes[i].position, curPos) > 1.5) { nextPos = fNodes[i].position; break; }
      }
    }
    window.WebUI?.mapScene3d?.focusStoryStep?.({
      id: stopNode.id,
      position: curPos,
      speakerPreview: step?.speakerPreview,
      prevPosition: prevPos,
      nextPosition: nextPos,
      triggerShape: stopNode.triggerShape || null,
    });
  }

  function activateFlowStep(step) {
    if (!step) return false;
    if (state.rightCollapsed) {
      state.rightCollapsed = false;
      render();
    }
    if (step.stopId) {
      state.selectedId = step.stopId;
      state.filePath = "";
      state.filePathLabel = "";
      state.fileFocus = null;
      syncSelection();
      layoutLabelsSafely();
      renderInspector();
      if (step.convHref) openFile(step.convHref, step.convPath || "", null, false);
      const stopNode = (state.nodes || []).find((row) => row.id === step.stopId);
      if (stopNode) {
        const nextScale = Math.max(state.transform.scale, 1.35);
        animateTo(clamped({
          scale: nextScale,
          x: WIDTH / 2 + MAP_RAIL_OFFSET - nextScale * stopNode.plot.x,
          y: HEIGHT / 2 - nextScale * stopNode.plot.y,
        }));
        focus3dForStop(stopNode, step);
      } else if (step.directorCam) {
        window.WebUI?.mapScene3d?.focusDirectorCam?.(step.directorCam);
      }
      window.WebUI?.mapScene3d?.syncFromMap?.({ levelId: currentLevelId(), missionId: state.mission || "", resetCamera: false });
      return true;
    }
    if (step.placementTier === "cross_level" && step.targetLevelId) {
      linkedMissionPending = state.mission || "";
      void switchMap(step.targetLevelId);
      return true;
    }
    if (step.convHref) {
      state.selectedId = "";
      syncSelection();
      layoutLabelsSafely();
      renderInspector();
      openFile(step.convHref, step.convPath || "", null, false);
      if (step.directorCam) window.WebUI?.mapScene3d?.focusDirectorCam?.(step.directorCam);
      window.WebUI?.mapScene3d?.syncFromMap?.({ levelId: currentLevelId(), missionId: state.mission || "", resetCamera: false });
      return true;
    }
    return false;
  }

  function syncProgressClasses(host, stepIdx) {
    const steps = state.flowModel?.steps || [];
    const stepObj = stepIdx >= 0 ? steps[stepIdx] : null;
    const stepNum = stepObj ? stepObj.step : -1;
    host?.querySelectorAll(".mr-flow-steps > .mr-flow-step").forEach((li, i) => {
      li.classList.toggle("is-active", i === stepIdx);
      li.classList.toggle("is-past", stepIdx >= 0 && i < stepIdx);
      li.classList.toggle("is-upcoming", stepIdx >= 0 && i > stepIdx);
    });
    const timeline = state.flowModel?.sceneTimeline || [];
    host?.querySelectorAll(".mr-scene-stage").forEach((btn, idx) => {
      const stg = timeline[idx];
      if (!stg) return;
      const active = stepNum > 0 ? stepNum >= stg.stepStart && stepNum <= stg.stepEnd : idx === 0 && stg.isLocal;
      btn.classList.toggle("is-active", active);
    });
    for (const fNode of state.flowNodes || []) {
      if (!fNode.el) continue;
      fNode.el.classList.toggle("is-past", stepNum > 0 && fNode.stepEnd < stepNum);
      fNode.el.classList.toggle("is-current", stepNum > 0 && fNode.stepStart <= stepNum && stepNum <= fNode.stepEnd);
      fNode.el.classList.toggle("is-upcoming", stepNum > 0 && fNode.stepStart > stepNum);
    }
  }

  function stepMissionStory(delta = 1, opts = {}) {
    const steps = state.flowModel?.steps || [];
    if (!steps.length) return false;
    let curIdx = Number.isInteger(state.walkStepIndex) && state.walkStepIndex >= 0 && state.walkStepIndex < steps.length
      ? state.walkStepIndex
      : steps.findIndex(
          (s) =>
            (s.stopId && s.stopId === state.selectedId) ||
            (!s.stopId && s.convHref && s.convHref === state.filePath),
        );
    if (curIdx < 0) curIdx = defaultLevelStepIndex(steps);
    let nextIdx;
    const tourOnly = Boolean(opts.tourOnly);
    const localIndices = tourOnly ? localTourStepIndices(steps) : null;
    if (tourOnly && localIndices && localIndices.length) {
      const posInLocal = localIndices.indexOf(curIdx);
      if (delta === 0) {
        nextIdx = (posInLocal >= 0 && posInLocal < localIndices.length - 1) ? localIndices[posInLocal] : localIndices[0];
      } else if (posInLocal >= 0) {
        const targetPos = Math.max(0, Math.min(localIndices.length - 1, posInLocal + delta));
        nextIdx = localIndices[targetPos];
      } else {
        const after = localIndices.find((idx) => (delta > 0 ? idx > curIdx : idx < curIdx));
        nextIdx = after !== undefined ? after : (delta >= 0 ? localIndices[0] : localIndices[localIndices.length - 1]);
      }
    } else {
      nextIdx = curIdx < 0
        ? (delta >= 0 ? 0 : steps.length - 1)
        : Math.max(0, Math.min(steps.length - 1, curIdx + delta));
    }
    state.walkStepIndex = nextIdx;
    const ok = activateFlowStep(steps[nextIdx]);
    const host = root();
    const statusEl = host?.querySelector(".mr-flow-walk-status");
    if (statusEl && steps[nextIdx]) statusEl.textContent = `#${steps[nextIdx].step} / ${steps.length}`;
    syncProgressClasses(host, nextIdx);
    const activeRow = host?.querySelector(".mr-flow-step.is-active");
    activeRow?.scrollIntoView?.({ block: "nearest" });
    window.WebUI?.mapScene3d?.syncFromMap?.({ levelId: currentLevelId(), missionId: state.mission || "", resetCamera: false });
    const atTourEnd = localIndices && localIndices.length
      ? nextIdx === localIndices[localIndices.length - 1]
      : nextIdx >= steps.length - 1;
    if (state.tourTimer && atTourEnd && delta > 0) {
      stopStoryTour();
      render();
    }
    return ok;
  }

  function setFlySpeed(rawVal) {
    const v = String(rawVal ?? "1");
    if (!FLY_SPEED_VALUES.includes(v)) return state.flySpeed;
    state.flySpeed = v;
    try {
      if (typeof localStorage !== "undefined") localStorage.setItem("webui.map.flySpeed", v);
    } catch { /* ignore */ }
    const sel = root()?.querySelector("[data-flow-fly-speed]");
    if (sel && sel.value !== v) sel.value = v;
    if (state.tourTimer) {
      clearInterval(state.tourTimer);
      state.tourTimer = setInterval(() => {
        if (!state.flowModel?.steps?.length) {
          stopStoryTour();
          return;
        }
        stepMissionStory(1, { tourOnly: true });
      }, tourIntervalMsForSpeed(state.flySpeed));
    }
    window.WebUI?.mapScene3d?.syncFlySpeed?.(v);
    return state.flySpeed;
  }

  function getFlySpeed() {
    return state.flySpeed || "1";
  }

  function toggleStoryTour() {
    if (state.tourTimer) {
      stopStoryTour();
      render();
      return false;
    }
    const steps = state.flowModel?.steps || [];
    if (!steps.length) return false;
    stepMissionStory(0, { tourOnly: true });
    state.tourTimer = setInterval(() => {
      if (!state.flowModel?.steps?.length) {
        stopStoryTour();
        return;
      }
      stepMissionStory(1, { tourOnly: true });
    }, tourIntervalMsForSpeed(state.flySpeed));
    render();
    return true;
  }

  // ---------------------------------------------------------------- events

  function bindMap(host, hiddenFloorIds = []) {
    // Keep the active single-mission selection intact when toggling world object layers!
    const clearExclusiveFilters = () => {
      state.storyOnly = false;
      state.mapMarkOnly = false;
    };
    const filterTypes = () => {
      const query = state.typeQuery.trim().toLocaleLowerCase();
      let matches = 0;
      host.querySelectorAll(".mr-layer-group").forEach((group) => {
        const rows = [...group.querySelectorAll("[data-type-search]")];
        for (const row of rows) row.hidden = !!query && !row.dataset.typeSearch.includes(query);
        const visible = rows.length ? rows.some((row) => !row.hidden)
          : group.textContent.toLocaleLowerCase().includes(query);
        group.hidden = !visible;
        if (visible) matches += 1;
        const details = group.querySelector("[data-map-type-group]");
        if (details) details.open = query ? visible : state.expandedKinds.has(details.dataset.mapTypeGroup);
      });
      const empty = host.querySelector(".mr-type-empty");
      if (empty) empty.hidden = matches > 0;
    };
    host.querySelector("[data-map-picker-toggle]")?.addEventListener("click", (event) => {
      state.mapPickerOpen = !state.mapPickerOpen;
      const btn = event.currentTarget;
      btn.classList.toggle("is-open", state.mapPickerOpen);
      btn.setAttribute("aria-expanded", state.mapPickerOpen ? "true" : "false");
      const drawer = host.querySelector(".mr-map-picker-drawer");
      if (drawer) drawer.hidden = !state.mapPickerOpen;
      if (state.mapPickerOpen) revealSelectedMap(host);
    });
    host.querySelector("[data-map-tree-search]")?.addEventListener("input", (event) => {
      state.mapSearch = event.currentTarget.value;
      refreshMapTree();
    });
    host.querySelectorAll("[data-rail-collapse]").forEach((btn) => btn.addEventListener("click", () => {
      if (btn.dataset.railCollapse === "left") state.leftCollapsed = true;
      else if (btn.dataset.railCollapse === "right") state.rightCollapsed = true;
      render();
    }));
    host.querySelectorAll("[data-rail-expand]").forEach((btn) => btn.addEventListener("click", () => {
      if (btn.dataset.railExpand === "left") state.leftCollapsed = false;
      else if (btn.dataset.railExpand === "right") state.rightCollapsed = false;
      render();
    }));
    host.querySelector("[data-inspector-clear]")?.addEventListener("click", () => {
      clearSelection();
    });
    host.querySelector("[data-map-mission-select]")?.addEventListener("change", (event) => {
      const nextMission = event.currentTarget.value || "";
      if (!nextMission || nextMission === state.mission) return;
      stopStoryTour();
      state.walkStepIndex = -1;
      state.selectedId = "";
      state.filePath = "";
      state.mission = nextMission;
      state.missionPhase = "";
      state.mapMarkOnly = false;
      state.showStoryFlow = isNamedMission(nextMission);
      if (isNamedMission(nextMission)) state.showQuests = true;
      state.pendingFit = true;
      state.pendingFitTarget = isNamedMission(nextMission) ? "nodes" : "map";
      state._sync3dResetCamera = true;
      render();
    });
    host.querySelectorAll("[data-map-lens]").forEach((btn) => btn.addEventListener("click", () => {
      const nextLens = btn.dataset.mapLens || "atlas";
      if (nextLens === state.lens) return;
      state.lens = nextLens;
      if (!state.mission) {
        state.mission = pickPrimaryMission(state.map);
      }
      if (nextLens === "flow") {
        if (!isNamedMission(state.mission)) {
          const fallbackMission = pickPrimaryMission(state.map);
          if (fallbackMission) state.mission = fallbackMission;
        }
        state.kinds.add("story");
        state.showStoryFlow = true;
        state.pendingFit = true;
        state.pendingFitTarget = "nodes";
      }
      render();
      window.WebUI?.mapScene3d?.syncFromMap?.({ levelId: currentLevelId(), missionId: state.mission || "", resetCamera: false });
    }));
    host.querySelectorAll("[data-atlas-group]").forEach((btn) => btn.addEventListener("click", () => {
      clearExclusiveFilters();
      window.WebUI?.mapAtlas?.toggleGroup?.(state.map, state, btn.dataset.atlasGroup);
      scheduleRender();
    }));
    const bindDirectoryPane = (dirHost) => {
      if (!dirHost || !window.WebUI?.mapAtlas?.buildDirectoryEntries) return;
      const getEntries = () => {
        const activeLevels = activeLevelsFor(state.map);
        return window.WebUI.mapAtlas.buildDirectoryEntries(state.map, activeLevels, missionScopeIds(state.map, state.mission), state.mission);
      };
      const refreshDirectoryResultsOnly = () => {
        const entries = getEntries();
        const tmp = document.createElement("div");
        tmp.innerHTML = window.WebUI.mapAtlas.directoryHtml(entries, state.dirState);
        for (const sel of [".mr-dir-tabs", ".mr-dir-meta", ".mr-dir-list"]) {
          const cur = dirHost.querySelector(sel);
          const next = tmp.querySelector(sel);
          if (cur && next) cur.replaceWith(next);
        }
        bindDirectoryActions();
      };
      const bindDirectoryActions = () => {
        dirHost.querySelectorAll("[data-map-dir-tab]").forEach((btn) => btn.addEventListener("click", () => {
          state.dirState.tab = btn.dataset.mapDirTab || "all";
          state.dirState.limit = 120;
          refreshDirectoryResultsOnly();
        }));
        dirHost.querySelector("[data-map-dir-more]")?.addEventListener("click", () => {
          state.dirState.limit = (state.dirState.limit || 120) + 150;
          refreshDirectoryResultsOnly();
        });
        dirHost.querySelectorAll("[data-dir-uid]").forEach((btn) => btn.addEventListener("click", () => {
          const uid = btn.dataset.dirUid || "";
          const nodeId = btn.dataset.dirNode || "";
          const convHref = btn.dataset.dirConv || "";
          state.dirState.activeUid = uid;
          dirHost.querySelectorAll("[data-dir-uid]").forEach((el) => el.classList.toggle("is-active", el.dataset.dirUid === uid));
          let needsRender = false;
          if (state.rightCollapsed) {
            state.rightCollapsed = false;
            needsRender = true;
          }
          if (uid.startsWith("flowstep:") && nodeId) {
            const parts = uid.split(":");
            const missionId = parts[1] || "";
            if (!state.showStoryFlow) { state.showStoryFlow = true; needsRender = true; }
            if (missionId && state.mission !== missionId) { state.mission = missionId; needsRender = true; }
          } else if (nodeId.startsWith("m:")) {
            const existing = state.nodes.find((n) => n.id === nodeId);
            if (!existing) {
              const marker = (state.map?.markers || []).find((m) => (`m:${m.levelId || state.selected}:${m.identity}` === nodeId) || (`m:${m.identity}` === nodeId));
              if (marker) {
                state.kinds.add(marker.kind);
                if (marker.subKind) state.subKinds.add(marker.subKind);
                if (state.storyOnly && !(marker.storyCount > 0)) state.storyOnly = false;
                if (state.mapMarkOnly && !marker.mapMark) state.mapMarkOnly = false;
                if (state.mission && !(marker.missions || []).includes(state.mission)) state.mission = "";
                if (state.mapLayers.size && Array.isArray(marker.mapLayerIds) && marker.mapLayerIds.length
                    && !marker.mapLayerIds.some((lid) => state.mapLayers.has(String(lid)))) {
                  state.mapLayers.add(String(marker.mapLayerIds[0]));
                }
                needsRender = true;
              }
            }
          }
          if (needsRender) render();
          if (nodeId) {
            state.selectedId = nodeId;
            state.filePath = "";
            state.filePathLabel = "";
            state.fileFocus = null;
            syncSelection();
            layoutLabelsSafely();
            renderInspector();
            const target = state.nodes.find((n) => n.id === nodeId);
            if (target?.plot) {
              const keepScale = state.transform.scale;
              animateTo(clamped({
                scale: keepScale,
                x: WIDTH / 2 - keepScale * target.plot.x,
                y: HEIGHT / 2 - keepScale * target.plot.y,
              }));
            }
            if (target?.position) {
              window.WebUI?.mapScene3d?.centerOnTarget?.({
                id: target.id,
                position: target.position,
                closeUp: target.type !== "quest",
              });
            }
            if (convHref) {
              openFile(convHref, convHref.replace(/^\//, "webui/"), null, false);
            } else if (target) {
              const pins = visibleFilePins(relatedFiles(target));
              const storyPin = pins.find((p) => p.relation.startsWith("story"));
              const atlasStory = target.atlas?.stories?.[0];
              const atlasKey = atlasStory?.key || atlasStory?.convKey || "";
              if (storyPin) openFile(storyPin.href, storyPin.path, storyPin.focus || null, false);
              else if (atlasKey) openFile(`/data/lang/CN/conv/${encodeURIComponent(atlasKey)}.json`, `webui/data/lang/CN/conv/${atlasKey}.json`, null, false);
              else {
                const fb = pins.find((p) => p.strength !== "weak") || pins[0];
                if (fb) openFile(fb.href, fb.path, fb.focus || null, false);
                else renderViewer();
              }
            }
          } else if (convHref) {
            state.selectedId = "";
            syncSelection();
            layoutLabelsSafely();
            renderInspector();
            openFile(convHref, convHref.replace(/^\//, "webui/"), null, false);
          }
        }));
      };
      dirHost.querySelector("[data-map-dir-search]")?.addEventListener("input", (event) => {
        state.dirState.query = event.currentTarget.value;
        state.dirState.limit = 120;
        refreshDirectoryResultsOnly();
      });
      bindDirectoryActions();
    };
    bindDirectoryPane(host.querySelector(".mr-lens-directory"));

    host.querySelector("[data-map-type-search]")?.addEventListener("input", (event) => {
      state.typeQuery = event.currentTarget.value;
      filterTypes();
    });
    host.querySelector("[data-map-matched-floors]")?.addEventListener("click", () => {
      for (const id of hiddenFloorIds) state.mapLayers.add(id);
      render();
    });
    filterTypes();
    host.querySelectorAll("[data-map-type-group]").forEach((details) => details.addEventListener("toggle", () => {
      if (state.typeQuery.trim()) return;
      if (details.open) state.expandedKinds.add(details.dataset.mapTypeGroup);
      else state.expandedKinds.delete(details.dataset.mapTypeGroup);
    }));
    if (window.WebUI.updateBadges.syncFilter("map", "map", updateFacets())) refreshMapTree();
    window.WebUI.updateBadges.bindFilter("map");
    updateFacets().render(state.index?.maps || []);
    const sort = host.querySelector("#map-sort");
    if (sort) {
      sort.value = state.mapSort || "default";
      sort.addEventListener("change", () => {
        state.mapSort = sort.value;
        refreshMapTree();
      });
    }
    host.querySelector(".mr-display-menu")?.addEventListener("toggle", (event) => {
      state.displayMenuOpen = event.currentTarget.open;
    });
    host.querySelector("#map-select")?.addEventListener("change", (event) => {
      void switchMap(event.target.value);
    });
    host.querySelectorAll("[data-map-id]").forEach((button) => button.addEventListener("click", () => {
      void switchMap(button.dataset.mapId);
    }));
    host.querySelectorAll("[data-map-variant]").forEach((button) => button.addEventListener("click", () => {
      void switchMap(state.selected, button.dataset.mapVariant);
    }));
    host.querySelectorAll("[data-map-region-scope]").forEach((button) => button.addEventListener("click", () => {
      const scope = button.dataset.mapRegionScope;
      if (scope === state.regionScope || !["single", "all"].includes(scope)) return;
      state.regionScope = scope;
      if (state.mission) linkedMissionPending = state.mission;
      void switchMap(state.selected, state.selectedVariant);
    }));
    host.querySelectorAll("[data-map-mission]").forEach((button) => button.addEventListener("click", () => {
      const picked = button.dataset.mapMission || pickPrimaryMission(state.map);
      state.mission = picked;
      state.missionPhase = "";
      state.mapMarkOnly = false;
      state.showStoryFlow = isNamedMission(picked);
      if (isNamedMission(picked)) state.showQuests = true;
      state.pendingFit = true;
      state.pendingFitTarget = "nodes";
      render();
    }));
    host.querySelectorAll("[data-map-story-flow-toggle]").forEach((button) => button.addEventListener("click", () => {
      const wasActive = Boolean(state.kinds.has("story") && state.showStoryFlow && isNamedMission(state.mission));
      state.showStoryFlow = !wasActive;
      if (state.showStoryFlow) {
        state.kinds.add("story");
        if (!isNamedMission(state.mission)) {
          const defaultMission = pickPrimaryMission(state.map) || state.map?.defaultMission || Object.keys(mergedMissionFacets(state.map))[0] || "";
          if (defaultMission) state.mission = defaultMission;
        }
      }
      state.pendingFit = true;
      state.pendingFitTarget = state.showStoryFlow ? "nodes" : "map";
      render();
      window.WebUI?.mapScene3d?.syncFromMap?.({ levelId: currentLevelId(), missionId: state.mission || "", resetCamera: false });
    }));
    host.querySelector("[data-map-flow-envelopes]")?.addEventListener("change", (event) => {
      state.showFlowEnvelopes = event.currentTarget.checked;
      render();
    });
    host.querySelector("[data-map-flow-order-edges]")?.addEventListener("change", (event) => {
      state.showFlowOrderEdges = event.currentTarget.checked;
      render();
    });
    host.querySelector("[data-flow-fly-speed]")?.addEventListener("change", (event) => {
      setFlySpeed(event.currentTarget.value);
    });
    host.querySelector("[data-map-world-items]")?.addEventListener("change", (event) => {
      state.showWorldItems = event.currentTarget.checked;
      render();
      window.WebUI?.mapScene3d?.syncFromMap?.({ levelId: currentLevelId(), missionId: state.mission || "", resetCamera: false });
    });
    host.querySelectorAll("[data-overlay-world-items]").forEach((btn) => btn.addEventListener("click", () => {
      state.showWorldItems = !state.showWorldItems;
      render();
      window.WebUI?.mapScene3d?.syncFromMap?.({ levelId: currentLevelId(), missionId: state.mission || "", resetCamera: false });
    }));
    host.querySelectorAll("[data-overlay-quests]").forEach((btn) => btn.addEventListener("click", () => {
      state.showQuests = !state.showQuests;
      render();
      window.WebUI?.mapScene3d?.syncFromMap?.({ levelId: currentLevelId(), missionId: state.mission || "", resetCamera: false });
    }));
    host.querySelectorAll("[data-overlay-pins]").forEach((btn) => btn.addEventListener("click", () => {
      const cur = window.WebUI?.mapScene3d?.getOverlayState?.()?.showPins ?? true;
      window.WebUI?.mapScene3d?.setOverlayState?.({ showPins: !cur });
      syncOverlayUi();
    }));
    host.querySelector("[data-overlay-npc-mode]")?.addEventListener("change", (event) => {
      window.WebUI?.mapScene3d?.setOverlayState?.({ npcMode: event.currentTarget.value });
    });
    host.querySelector("[data-overlay-prop-mode]")?.addEventListener("change", (event) => {
      window.WebUI?.mapScene3d?.setOverlayState?.({ propMode: event.currentTarget.value });
    });
    host.querySelectorAll("[data-map-bounds]").forEach((btn) => btn.addEventListener("click", () => {
      setShowBounds(!state.showBounds, true);
    }));
    host.querySelectorAll("[data-flow-portal-map]").forEach((portalEl) => {
      portalEl.addEventListener("pointerdown", (event) => event.stopPropagation());
      portalEl.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        const targetMap = portalEl.dataset.flowPortalMap;
        const targetMission = portalEl.dataset.flowPortalMission || state.mission || "";
        if (!targetMap) return;
        if (targetMission) linkedMissionPending = targetMission;
        void switchMap(targetMap);
      });
    });
    host.querySelectorAll("[data-flow-stage-step]").forEach((btn) => btn.addEventListener("click", () => {
      stopStoryTour();
      const idx = Number(btn.dataset.flowStageStep);
      const steps = state.flowModel?.steps || [];
      if (!Number.isInteger(idx) || idx < 0 || idx >= steps.length) return;
      state.walkStepIndex = idx;
      activateFlowStep(steps[idx]);
      const statusEl = host.querySelector(".mr-flow-walk-status");
      if (statusEl) statusEl.textContent = `#${steps[idx].step} / ${steps.length}`;
      syncProgressClasses(host, idx);
      host.querySelector(".mr-flow-step.is-active")?.scrollIntoView?.({ block: "nearest" });
      window.WebUI?.mapScene3d?.syncFromMap?.({ levelId: currentLevelId(), missionId: state.mission || "", resetCamera: false });
    }));
    host.querySelectorAll("[data-flow-walk]").forEach((btn) => btn.addEventListener("click", () => {
      const action = btn.dataset.flowWalk;
      if (action === "prev") { stopStoryTour(); stepMissionStory(-1); }
      else if (action === "next") { stopStoryTour(); stepMissionStory(1); }
      else if (action === "tour") toggleStoryTour();
    }));
    host.querySelectorAll("[data-flow-step-stop]").forEach((btn) => btn.addEventListener("click", () => {
      stopStoryTour();
      const idxAttr = Number(btn.dataset.flowStepIdx);
      if (Number.isInteger(idxAttr) && idxAttr >= 0) state.walkStepIndex = idxAttr;
      const stopId = btn.dataset.flowStepStop || "";
      const convHref = btn.dataset.flowStepConv || "";
      const convPath = btn.dataset.flowStepPath || "";
      if (!stopId) return;
      if (state.rightCollapsed) {
        state.rightCollapsed = false;
        render();
      }
      state.selectedId = stopId;
      state.filePath = "";
      state.filePathLabel = "";
      state.fileFocus = null;
      syncSelection();
      layoutLabelsSafely();
      renderInspector();
      if (convHref) openFile(convHref, convPath, null, false);
      const stopNode = state.nodes.find((row) => row.id === stopId);
      const steps = state.flowModel?.steps || [];
      const curStepObj = Number.isInteger(idxAttr) && idxAttr >= 0 && idxAttr < steps.length ? steps[idxAttr] : null;
      if (stopNode) {
        const nextScale = Math.max(state.transform.scale, 1.35);
        animateTo(clamped({
          scale: nextScale,
          x: WIDTH / 2 + MAP_RAIL_OFFSET - nextScale * stopNode.plot.x,
          y: HEIGHT / 2 - nextScale * stopNode.plot.y,
        }));
        focus3dForStop(stopNode, curStepObj);
      }
      if (curStepObj) {
        const statusEl = host.querySelector(".mr-flow-walk-status");
        if (statusEl) statusEl.textContent = `#${curStepObj.step} / ${steps.length}`;
        syncProgressClasses(host, idxAttr);
      }
      window.WebUI?.mapScene3d?.syncFromMap?.({ levelId: currentLevelId(), missionId: state.mission || "", resetCamera: false });
    }));
    host.querySelectorAll("[data-flow-nonspatial-conv]").forEach((btn) => btn.addEventListener("click", () => {
      stopStoryTour();
      const idxAttr = Number(btn.dataset.flowStepIdx);
      if (Number.isInteger(idxAttr) && idxAttr >= 0) state.walkStepIndex = idxAttr;
      const convHref = btn.dataset.flowNonspatialConv || "";
      const convPath = btn.dataset.flowNonspatialPath || "";
      if (!convHref) return;
      state.selectedId = "";
      syncSelection();
      layoutLabelsSafely();
      renderInspector();
      openFile(convHref, convPath, null, false);
      const steps = state.flowModel?.steps || [];
      if (Number.isInteger(idxAttr) && idxAttr >= 0 && idxAttr < steps.length) {
        const statusEl = host.querySelector(".mr-flow-walk-status");
        if (statusEl) statusEl.textContent = `#${steps[idxAttr].step} / ${steps.length}`;
        syncProgressClasses(host, idxAttr);
      }
      window.WebUI?.mapScene3d?.syncFromMap?.({ levelId: currentLevelId(), missionId: state.mission || "", resetCamera: false });
    }));
    host.querySelectorAll("[data-map-kind]").forEach((input) => {
      const kind = input.dataset.mapKind;
      const subs = Object.keys(state.map?.facets?.kinds?.[kind]?.subKinds || {});
      const selected = state.kinds.has(kind) ? subs.filter((sub) => state.subKinds.has(sub)).length : 0;
      input.indeterminate = selected > 0 && selected < subs.length;
      input.addEventListener("change", () => {
        clearExclusiveFilters();
        if (input.checked) {
          state.kinds.add(kind);
          for (const sub of subs) state.subKinds.add(sub);
        } else state.kinds.delete(kind);
        scheduleRender();
        window.WebUI?.mapScene3d?.syncFromMap?.({ levelId: currentLevelId(), missionId: state.mission || "", resetCamera: false });
      });
    });
    host.querySelectorAll("[data-map-subkind]").forEach((input) => input.addEventListener("change", () => {
      clearExclusiveFilters();
      const kind = input.dataset.mapParent;
      const subs = Object.keys(state.map?.facets?.kinds?.[kind]?.subKinds || {});
      if (input.checked) {
        // A hidden parent must not silently mask a newly selected subtype,
        // nor should selecting one subtype reveal all of its siblings.
        if (!state.kinds.has(kind)) for (const sub of subs) state.subKinds.delete(sub);
        state.kinds.add(kind);
        state.subKinds.add(input.dataset.mapSubkind);
      } else {
        state.subKinds.delete(input.dataset.mapSubkind);
        if (!subs.some((sub) => state.subKinds.has(sub))) state.kinds.delete(kind);
      }
      scheduleRender();
      window.WebUI?.mapScene3d?.syncFromMap?.({ levelId: currentLevelId(), missionId: state.mission || "", resetCamera: false });
    }));
    host.querySelectorAll("[data-map-layer-opacity]").forEach((input) => input.addEventListener("input", (event) => {
      const id = event.currentTarget.dataset.mapLayerOpacity;
      const opacity = clamp(Number(event.currentTarget.value) / 100, 0, 1);
      state.layerOpacities[id] = opacity;
      event.currentTarget.title = `${Math.round(opacity * 100)}%`;
      const selector = {
        minimap: ".mr-bg-minimap-layer",
        terrain: ".mr-bg-terrain-layer",
        elevation: ".mr-bg-elevation-layer",
        surface: ".mr-bg-model-surface",
        water: ".mr-bg-water-union",
        points: ".mr-bg-point-cloud",
      }[id];
      if (selector) host.querySelectorAll(selector).forEach((layer) => {
        layer.style.opacity = opacity.toFixed(2);
      });
    }));
    host.querySelectorAll("[data-map-point-height]").forEach((input) => input.addEventListener("input", (event) => {
      const range = state.pointHeightRange;
      if (!range) return;
      const value = clamp(Number(event.currentTarget.value), range.min, range.max);
      if (event.currentTarget.dataset.mapPointHeight === "low") range.low = Math.min(value, range.high);
      else range.high = Math.max(value, range.low);
      const dock = event.currentTarget.closest(".mr-height-dock");
      const lowInput = dock?.querySelector('[data-map-point-height="low"]');
      const highInput = dock?.querySelector('[data-map-point-height="high"]');
      if (lowInput) lowInput.value = String(range.low);
      if (highInput) highInput.value = String(range.high);
      const span = Math.max(range.max - range.min, 1e-9);
      const track = dock?.querySelector(".mr-height-range");
      track?.style.setProperty("--height-low", `${(range.low - range.min) / span * 100}%`);
      track?.style.setProperty("--height-high", `${(range.high - range.min) / span * 100}%`);
      const output = dock?.querySelector("output");
      if (output) output.textContent = `${formatHeight(range.low)} – ${formatHeight(range.high)}`;
      queuePointHeightFilter();
    }));
    host.querySelectorAll("[data-map-display-layer]").forEach((input) => input.addEventListener("change", (event) => {
      const id = event.currentTarget.dataset.mapDisplayLayer;
      if (id === "minimap") state.showMinimap = event.currentTarget.checked;
      else {
        state.modelLayers = new Set(state.modelLayers);
        if (event.currentTarget.checked) state.modelLayers.add(id);
        else state.modelLayers.delete(id);
      }
      render();
    }));
    host.querySelector("[data-map-npc-phase]")?.addEventListener("change", (event) => {
      state.missionPhase = event.currentTarget.value || "";
      state.pendingFit = true;
      state.pendingFitTarget = "nodes";
      render();
    });
    host.querySelectorAll("[data-map-layers]").forEach((button) => button.addEventListener("click", () => {
      const mode = button.dataset.mapLayers;
      if (mode === "curated" && window.WebUI?.mapAtlas?.curatedDefaultSelection) {
        clearExclusiveFilters();
        const curated = window.WebUI.mapAtlas.curatedDefaultSelection(state.map);
        state.kinds = curated.kinds;
        state.subKinds = curated.subKinds;
        state.showQuests = curated.showQuests;
        render();
        return;
      }
      const kinds = state.map?.facets?.kinds || {};
      const markKinds = new Set((state.map?.markers || []).filter((row) => row.mapMark).map((row) => row.kind));
      const keep = ([kind, info]) => (mode === "all" ? true : mode === "facilities" ? ["device", "travel"].includes(kind) : mode === "story" ? info.storyCount > 0 : mode === "marks" ? markKinds.has(kind) : false);
      clearExclusiveFilters();
      state.storyOnly = mode === "story";
      state.mapMarkOnly = mode === "marks";
      state.showQuests = mode === "all";
      if (state.mapMarkOnly) {
        state.mission = "";
        state.missionPhase = "";
      }
      state.kinds = new Set(Object.entries(kinds).filter(keep).map(([kind]) => kind));
      state.subKinds = allSubKinds(state.map);
      render();
    }));
    host.querySelector("[data-map-quests]")?.addEventListener("change", (event) => {
      state.showQuests = event.currentTarget.checked;
      render();
      window.WebUI?.mapScene3d?.syncFromMap?.({ levelId: currentLevelId(), missionId: state.mission || "", resetCamera: false });
    });

    const map = host.querySelector(".mr-map");
    if (!map) return;
    host.querySelectorAll("[data-map-zoom]").forEach((button) => button.addEventListener("click", () => {
      animateTo(zoomed(button.dataset.mapZoom === "in" ? 1.35 : 1 / 1.35, null));
    }));
    host.querySelectorAll("[data-map-entity-size]").forEach((button) => button.addEventListener("click", () => {
      const mode = button.dataset.mapEntitySize;
      state.entityScale = mode === "reset"
        ? 1
        : clamp(state.entityScale * (mode === "in" ? ENTITY_SCALE_STEP : 1 / ENTITY_SCALE_STEP), ENTITY_SCALE_MIN, ENTITY_SCALE_MAX);
      state.lastNodeScale = null;
      applyTransform();
    }));
    host.querySelector("[data-map-fit]")?.addEventListener("click", () => animateTo(fitTransform(state.nodes.length ? "nodes" : "map")));
    host.querySelector("[data-map-reset]")?.addEventListener("click", () => animateTo({ x: 0, y: 0, scale: 1 }));

    map.querySelectorAll(".mr-node").forEach((node) => {
      const id = node.dataset.node;
      const entry = state.nodes.find((row) => row.id === id);
      if (entry) {
        entry.el = node;
        entry.labelEl = node.querySelector(".mr-label");
      }
      node.addEventListener("pointerenter", () => { if (!state.dragging?.moved) setPreview(id); });
      node.addEventListener("pointerleave", () => { if (state.previewId === id && document.activeElement !== node) setPreview(""); });
      node.addEventListener("focus", () => setPreview(id));
      node.addEventListener("blur", () => { if (state.previewId === id) setPreview(""); });
      node.addEventListener("click", () => {
        if (performance.now() < state.suppressClickUntil) return;
        selectNode(id);
      });
      node.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" && event.key !== " " && event.key !== "Spacebar") return;
        event.preventDefault();
        event.stopPropagation();
        selectNode(id);
      });
    });
    host.querySelectorAll("[data-location-label]").forEach((label) => {
      const index = Number(label.dataset.locationLabel);
      if (Number.isInteger(index) && state.locationLabels[index]) state.locationLabels[index].el = label;
    });

    map.addEventListener("pointerdown", beginPan);
    map.addEventListener("selectstart", (event) => event.preventDefault());
    map.addEventListener("pointermove", movePan);
    map.addEventListener("pointermove", previewMapCoordinates);
    map.addEventListener("pointermove", previewMapFloors);
    map.addEventListener("pointerup", endPan);
    map.addEventListener("pointercancel", endPan);
    map.addEventListener("pointerleave", () => {
      hideMapFloorTip();
      hideMapCoordinateTip();
    });
    map.addEventListener("click", cycleMapFloor);
    // Non-passive so the page never scrolls behind a wheel zoom over the map.
    map.addEventListener("wheel", mapWheel, { passive: false });
    map.addEventListener("keydown", mapKeydown);
    // render() replaces the map element, so the observer is re-pointed at the
    // fresh one. It also recovers the layout when the view goes from hidden
    // (zero-sized, unmeasurable) to visible.
    if (state.observer) {
      state.observer.disconnect();
      state.observer.observe(map);
    }
    bindFloatPanels(host);
    applyPointHeightFilter();
  }

  // The page is one full-bleed map surface; every piece of chrome is a
  // floating panel. Panels drag by their header and collapse onto it, and both
  // states survive render() through panelUi.
  function bindFloatPanels(host) {
    host.querySelectorAll(".mr-float").forEach((panel) => {
      const key = panel.dataset.panel;
      const saved = panelUi.get(key) || {};
      const toggle = panel.querySelector("[data-panel-toggle]");
      const paintToggle = (collapsed) => {
        panel.classList.toggle("is-collapsed", collapsed);
        if (!toggle) return;
        toggle.textContent = collapsed ? "+" : "–";
        toggle.setAttribute("aria-expanded", collapsed ? "false" : "true");
        toggle.setAttribute("aria-label", t(collapsed ? "expand" : "collapse"));
        toggle.setAttribute("title", t(collapsed ? "expand" : "collapse"));
      };
      paintToggle(!!saved.collapsed);
      if (saved.width) panel.style.width = saved.width;
      if (saved.height) panel.style.height = saved.height;
      const body = panel.querySelector(".mr-float-body");
      if (body && Number.isFinite(saved.scrollTop)) body.scrollTop = saved.scrollTop;
      if (key !== "inspector" && Number.isFinite(saved.x) && Number.isFinite(saved.y)) {
        panel.style.left = `${saved.x}px`;
        panel.style.top = `${saved.y}px`;
        panel.style.right = "auto";
        panel.classList.add("is-placed");
      }
      toggle?.addEventListener("click", () => {
        const flags = panelUi.get(key) || {};
        if (!flags.collapsed && body) flags.scrollTop = body.scrollTop;
        flags.collapsed = !flags.collapsed;
        panelUi.set(key, flags);
        paintToggle(flags.collapsed);
        if (!flags.collapsed && body && Number.isFinite(flags.scrollTop)) body.scrollTop = flags.scrollTop;
      });
      const head = key === "inspector" ? null : panel.querySelector("[data-panel-drag]");
      if (!head) return;
      let drag = null;
      head.addEventListener("pointerdown", (event) => {
        if (event.pointerType === "mouse" && event.button !== 0) return;
        if (event.target.closest("button, input, select, a")) return;
        const rect = panel.getBoundingClientRect();
        const hostRect = host.getBoundingClientRect();
        drag = { id: event.pointerId, dx: event.clientX - rect.left - hostRect.left, dy: event.clientY - rect.top - hostRect.top };
        // Capture only keeps events flowing once the pointer leaves the panel;
        // it throws if the pointer is already gone, and the drag must survive.
        try { head.setPointerCapture(event.pointerId); } catch { /* drag without capture */ }
        event.preventDefault();
      });
      head.addEventListener("pointermove", (event) => {
        if (!drag || event.pointerId !== drag.id) return;
        const hostRect = host.getBoundingClientRect();
        const x = clamp(event.clientX - hostRect.left - drag.dx, 0, Math.max(0, hostRect.width - 60));
        const y = clamp(event.clientY - hostRect.top - drag.dy, 0, Math.max(0, hostRect.height - 40));
        panel.style.left = `${x}px`;
        panel.style.top = `${y}px`;
        panel.style.right = "auto";
        panel.classList.add("is-placed");
        const flags = panelUi.get(key) || {};
        flags.x = x;
        flags.y = y;
        panelUi.set(key, flags);
      });
      const endDrag = (event) => { if (drag && event.pointerId === drag.id) drag = null; };
      head.addEventListener("pointerup", endDrag);
      head.addEventListener("pointercancel", endDrag);
    });
  }

  const localPoint = (event, m) => ({ x: event.clientX - m.originX, y: event.clientY - m.originY });

  function mapWheel(event) {
    const m = metrics();
    if (!m) return;
    event.preventDefault();
    stopAnimation();
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? m.height : 1;
    const delta = clamp(event.deltaY * unit, -240, 240);
    state.transform = zoomed(Math.exp(-delta * 0.00125), localPoint(event, m));
    applyTransform();
  }

  function beginPan(event) {
    if (event.pointerType === "mouse" && event.button !== 0) return;
    if (event.target.closest("input, select, label, button, summary, details")) return;
    window.getSelection?.()?.removeAllRanges();
    stopAnimation();
    state.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (state.pointers.size === 2) {
      const [a, b] = [...state.pointers.values()];
      state.pinch = { distance: Math.hypot(a.x - b.x, a.y - b.y) || 1 };
      state.dragging = null;
      return;
    }
    if (state.pointers.size > 2) return;
    state.dragging = { id: event.pointerId, x: event.clientX, y: event.clientY, originX: state.transform.x, originY: state.transform.y, moved: false };
  }

  function movePan(event) {
    if (!state.pointers.has(event.pointerId)) return;
    const m = metrics();
    if (!m) return;
    state.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (state.pinch && state.pointers.size >= 2) {
      event.preventDefault();
      const [a, b] = [...state.pointers.values()];
      const distance = Math.hypot(a.x - b.x, a.y - b.y) || 1;
      const origin = { x: (a.x + b.x) / 2 - m.originX, y: (a.y + b.y) / 2 - m.originY };
      state.transform = zoomed(distance / state.pinch.distance, origin);
      state.pinch.distance = distance;
      state.suppressClickUntil = performance.now() + 350;
      applyTransform();
      return;
    }
    if (!state.dragging || state.dragging.id !== event.pointerId) return;
    const dx = event.clientX - state.dragging.x;
    const dy = event.clientY - state.dragging.y;
    if (!state.dragging.moved && Math.hypot(dx, dy) < 5) return;
    if (!state.dragging.moved) {
      state.dragging.moved = true;
      // Capture only keeps events flowing once the pointer leaves the map; it
      // throws if the pointer is already gone, and panning must survive that.
      try { mapEl()?.setPointerCapture?.(event.pointerId); } catch { /* pan without capture */ }
      mapEl()?.classList.add("is-panning");
    }
    event.preventDefault();
    state.transform = clamped({ scale: state.transform.scale, x: state.dragging.originX + dx / m.k, y: state.dragging.originY + dy / m.k });
    applyTransform();
  }

  function endPan(event) {
    state.pointers.delete(event.pointerId);
    if (state.pointers.size < 2) state.pinch = null;
    if (!state.dragging || state.dragging.id !== event.pointerId) return;
    const moved = state.dragging.moved;
    state.dragging = null;
    mapEl()?.classList.remove("is-panning");
    if (moved) state.suppressClickUntil = performance.now() + 350;
  }

  function mapKeydown(event) {
    if (event.target.closest("input, select, button")) return;
    const m = metrics();
    const step = m ? PAN_STEP / m.k : PAN_STEP;
    const pan = { ArrowLeft: [step, 0], ArrowRight: [-step, 0], ArrowUp: [0, step], ArrowDown: [0, -step] }[event.key];
    if (pan) {
      event.preventDefault();
      stopAnimation();
      state.transform = clamped({ scale: state.transform.scale, x: state.transform.x + pan[0], y: state.transform.y + pan[1] });
      applyTransform();
      return;
    }
    if (event.key === "+" || event.key === "=") { event.preventDefault(); animateTo(zoomed(1.35, null)); return; }
    if (event.key === "-" || event.key === "_") { event.preventDefault(); animateTo(zoomed(1 / 1.35, null)); return; }
    if (event.key === "0") { event.preventDefault(); animateTo({ x: 0, y: 0, scale: 1 }); return; }
    if (event.key === "f" || event.key === "F") { event.preventDefault(); animateTo(fitTransform()); return; }
    if (event.key === "Escape") {
      event.preventDefault();
      clearSelection();
    }
  }

  // ---------------------------------------------------------------- region

  // Every level of one region (map01, map02, base01, ...) is authored in the
  // same world coordinate space, and each zone's map screen also depicts its
  // neighbours. The main regional surfaces (map01 / map02) are loaded as a
  // complete set on first open, so opening 武陵城 or 四号谷地 cannot show an
  // isolated island. The two authored blackbox art scenes follow the same
  // contract; unrelated standalone levels remain on-demand.
  const regionKey = (id) => {
    const value = String(id || "");
    const published = (state.index?.maps || []).find((row) => row.id === value)?.regionKey;
    return published || value;
  };
  const stitchOnInitialOpen = (id) => ["map01", "map02", "blackbox01_dg001", "blackbox02_dg001"].includes(regionKey(id));

  async function ensurePayload(row, onProgress) {
    if (!state.payloads.has(row.id)) {
      state.payloads.set(row.id, await fetchJson(`data/map_recovery/${row.src}`, { cache: "no-store", onProgress }));
    }
    return state.payloads.get(row.id);
  }

  function zoneBackground(payload) {
    const minimap = payload.minimap || {};
    const hlod = payload.renderBackground || {};
    return (minimap.src && minimap.worldBounds) ? { ...minimap, sourceKind: "minimap" }
      : (hlod.src && hlod.worldBounds ? { ...hlod, sourceKind: "model" } : null);
  }

  // Merges a whole region's payloads into the shape render() always consumed,
  // with every row tagged by its level so node ids, registry pins and mission
  // filters stay unambiguous across levels.
  function mergeRegion(members, selectedId) {
    const selected = members.find((member) => member.id === selectedId)?.payload;
    if (!selected) return null;
    const kinds = {};
    const missions = {};
    const missionDetails = {};
    const questPoints = [];
    const markers = [];
    const unlinked = new Set();
    const unplaced = [];
    const unplacedReasons = {};
    const unresolved = [];
    const unplacedActions = [];
    const backgrounds = [];
    const modelBackgrounds = [];
    const mapLayers = [];
    const layerBackgrounds = [];
    const locationLabels = new Map();
    let pinnedFileCount = 0;
    let exactProxyCount = 0;
    for (const member of members) {
      const payload = member.payload;
      if (!payload) continue;
      const mapInverted = !!payload.mapConfig?.needInverseXZ;
      for (const row of payload.questPoints || []) questPoints.push({ ...row, levelId: member.id, mapInverted, mapLayerIds: (row.mapLayerIds || []).map((id) => `${member.id}:${id}`) });
      for (const row of payload.markers || []) markers.push({ ...row, levelId: member.id, mapInverted, mapLayerIds: (row.mapLayerIds || []).map((id) => `${member.id}:${id}`) });
      for (const layer of payload.mapConfig?.layers || []) {
        const id = `${member.id}:${layer.id}`;
        const displayName = (payload.mapConfig?.staticElements || [])
          .find((row) => row.textId && row.textId === layer.nameKey)?.text || "";
        mapLayers.push({
          ...layer,
          id,
          levelId: member.id,
          levelName: member.payload.name || member.payload.label || member.id,
          displayName,
        });
        const rendered = (payload.minimap?.layers || []).find((row) => row.id === layer.id);
        if (rendered?.src && rendered.worldBounds) layerBackgrounds.push({ ...rendered, id, levelId: member.id });
      }
      for (const row of payload.mapConfig?.staticElements || []) {
        if (!row?.text || !row.position) continue;
        // The same named place can be present in several overlapping level
        // screens. Keep one stable authored anchor instead of drawing stacked
        // duplicates that look like conflicting region assignments.
        const key = `${row.text}:${Math.round(Number(row.position.x))}:${Math.round(Number(row.position.z))}`;
        if (!locationLabels.has(key)) locationLabels.set(key, { ...row, levelId: member.id, mapInverted });
      }
      (payload.unlinkedMissionFiles || []).forEach((path) => { if (path) unlinked.add(path); });
      pinnedFileCount += payload.pinnedFileCount || 0;
      exactProxyCount += payload.npcCoverage?.exactProxyCount || 0;
      for (const [kind, info] of Object.entries(payload.facets?.kinds || {})) {
        const merged = (kinds[kind] ||= { count: 0, storyCount: 0, subKinds: {} });
        merged.count += info.count || 0;
        merged.storyCount += info.storyCount || 0;
        for (const [subKind, sub] of Object.entries(info.subKinds || {})) {
          const entry = (merged.subKinds[subKind] ||= { ...sub, count: 0, storyCount: 0, label: sub.label || subKind });
          entry.count += sub.count || 0;
          entry.storyCount += sub.storyCount || 0;
          if (sub.label) entry.label = sub.label;
        }
      }
      for (const [missionId, counts] of Object.entries(payload.facets?.missions || {})) {
        const entry = (missions[missionId] ||= { markers: 0, questPoints: 0, stories: 0 });
        entry.markers += counts.markers || 0;
        entry.questPoints += counts.questPoints || 0;
        entry.stories += counts.stories || 0;
      }
      for (const [missionId, detail] of Object.entries(payload.missionDetails || {})) {
        const entry = (missionDetails[missionId] ||= { files: new Set(), name: "" });
        if (detail.name && !entry.name) entry.name = detail.name;
        for (const path of detail.files || []) if (path) entry.files.add(path);
      }
      const unplacedStories = payload.unplacedStories;
      if (unplacedStories?.count) {
        unplaced.push(...(unplacedStories.stories || []));
        for (const [reason, count] of Object.entries(unplacedStories.reasonCounts || {})) {
          unplacedReasons[reason] = (unplacedReasons[reason] || 0) + count;
        }
      }
      const unresolvedSlots = payload.unresolvedTriggerSlots;
      if (unresolvedSlots?.count) unresolved.push(...(unresolvedSlots.stories || []));
      const unplacedActionTargets = payload.unplacedActionTargets;
      if (unplacedActionTargets?.count) {
        unplacedActions.push(...(unplacedActionTargets.targets || []));
      }
      const background = zoneBackground(payload);
      if (background) backgrounds.push({
        levelId: member.id,
        src: background.src,
        worldBounds: background.worldBounds,
        elevationUnderlay: background.elevationUnderlay || null,
        pointCloudOverlay: background.pointCloudOverlay || null,
        waterOverlay: background.waterOverlay || null,
        authoredWaterSurfaces: background.authoredWaterSurfaces || [],
        sourceKind: background.sourceKind,
        status: background.status || "",
        mapInverted,
      });
      const model = payload.renderBackground || {};
      if (model.src && model.worldBounds) modelBackgrounds.push({
        levelId: member.id,
        src: model.src,
        worldBounds: model.worldBounds,
        elevationUnderlay: model.elevationUnderlay || null,
        pointCloudOverlay: model.pointCloudOverlay || null,
        waterOverlay: model.waterOverlay || null,
        authoredWaterSurfaces: model.authoredWaterSurfaces || [],
        status: model.status || "",
        mapInverted,
      });
    }
    // These are overlapping map screens, not disjoint rectangles owned by
    // the selected gameplay level. A stable order prevents selection changes
    // from making whole geographic areas appear to exchange positions.
    backgrounds.sort((a, b) => a.levelId.localeCompare(b.levelId));
    // Variant maps can publish the same cropped shared-scene image and bounds.
    // Drawing that alpha image repeatedly would darken it without adding any
    // geometry, so identical slices are represented once in the stitched set.
    state.backgrounds = [...new Map(backgrounds.map((row) => [
      `${row.src}|${["minX", "maxX", "minZ", "maxZ"].map((key) => Number(row.worldBounds?.[key])).join(",")}`,
      row,
    ])).values()];
    state.modelBackgrounds = [...new Map(modelBackgrounds.map((row) => [
      `${row.src}|${["minX", "maxX", "minZ", "maxZ"].map((key) => Number(row.worldBounds?.[key])).join(",")}`,
      row,
    ])).values()];
    state.layerBackgrounds = layerBackgrounds;
    const hydratedMarkers = window.WebUI?.mapAtlas?.hydrateMarkers
      ? window.WebUI.mapAtlas.hydrateMarkers(markers, selectedId)
      : markers;
    return {
      ...selected,
      activeLevelIds: members.map((member) => member.id),
      mapLayers,
      locationLabels: [...locationLabels.values()],
      questPoints,
      markers: hydratedMarkers,
      facets: { kinds, missions },
      missionDetails: Object.fromEntries(Object.entries(missionDetails).map(([missionId, detail]) => [missionId, {
        ...(missions[missionId] || { markers: 0, questPoints: 0, stories: 0 }),
        name: detail.name || "",
        files: [...detail.files].sort(),
      }])),
      pinnedFileCount,
      npcCoverage: { exactProxyCount, boundary: selected.npcCoverage?.boundary || "" },
      unplacedStories: {
        count: unplaced.length,
        boundary: selected.unplacedStories?.boundary || "",
        reasonCounts: unplacedReasons,
        stories: unplaced,
      },
      unresolvedTriggerSlots: {
        count: unresolved.length,
        boundary: selected.unresolvedTriggerSlots?.boundary || "",
        stories: unresolved,
      },
      unplacedActionTargets: {
        count: unplacedActions.length,
        boundary: selected.unplacedActionTargets?.boundary || "",
        targets: unplacedActions,
      },
      unlinkedMissionFiles: [...unlinked],
    };
  }

  // ---------------------------------------------------------------- lifecycle

  async function loadMap(id, { includeRegion = state.regionScope === "all" && stitchOnInitialOpen(id), variantId = "" } = {}) {
    const request = ++state.mapLoadRequest;
    const rows = state.index?.maps || [];
    const row = rows.find((item) => item.id === id)
      || rows.find((item) => (item.variants || []).some((variant) => variant.id === id))
      || rows[0];
    if (!row) return false;
    const variants = row.variants?.length ? row.variants : [row];
    const requestedVariant = variantId || (id !== row.id ? id : row.id);
    const selectedRow = variants.find((variant) => variant.id === requestedVariant)
      || variants.find((variant) => variant.id === row.id)
      || variants[0];
    const key = regionKey(row.id);
    // Only explicitly published region keys are stitched. Similar prefixes can
    // denote separate states or decks with identical bounds.
    const memberRows = includeRegion
      ? rows.filter((item) => regionKey(item.id) === key).map((item) => (
        item.id === row.id
          ? selectedRow
          : ((item.variants || []).find((variant) => variant.id === item.id) || item.variants?.[0] || item)
      ))
      : [selectedRow];
    const members = memberRows
      .sort((a, b) => a.id.localeCompare(b.id))
      .map((item) => ({ id: item.id, row: item }));
    const phases = members.map((member) => state.payloads.has(member.id) ? "preparing" : "downloading");
    const updatePayloadPhase = () => {
      if (request !== state.mapLoadRequest) return;
      const phase = phases.includes("downloading") ? "downloading" : phases.includes("parsing") ? "parsing" : "preparing";
      window.WebUI.updateLoaderPhase("map", phase);
    };
    updatePayloadPhase();
    await Promise.all(members.map(async (member, index) => {
      member.payload = await ensurePayload(member.row, (_ratio, _loaded, _total, phase) => {
        phases[index] = phase;
        updatePayloadPhase();
        if (phase === "parsing" && request === state.mapLoadRequest) return window.WebUI.nextPaint();
      });
      phases[index] = "preparing";
      updatePayloadPhase();
    }));
    if (request !== state.mapLoadRequest) return false;
    window.WebUI.updateLoaderPhase("map", "preparing");
    await window.WebUI.nextPaint();
    if (request !== state.mapLoadRequest) return false;
    const memberIds = members.map((member) => member.id);
    await Promise.all([
      window.WebUI?.mapEncounters?.load(memberIds),
      window.WebUI?.mapStoryFlow?.load(memberIds),
      window.WebUI?.mapAtlas?.load?.(memberIds),
    ]);
    if (request !== state.mapLoadRequest) return false;
    // A few regions at most should stay resident; the rest are re-fetchable.
    if (state.payloads.size > 40) {
      for (const cached of [...state.payloads.keys()]) {
        if (regionKey(cached) !== key) state.payloads.delete(cached);
      }
    }
    state.selected = row.id;
    state.selectedVariant = selectedRow.id;
    state.map = mergeRegion(members, selectedRow.id);
    if (!state.map) return false;
    state.encounter = null;
    if (!includeRegion) {
      for (const cached of [...state.payloads.keys()]) {
        if (cached !== selectedRow.id && regionKey(cached) === key) state.payloads.delete(cached);
      }
    }
    if (window.WebUI?.mapAtlas?.curatedDefaultSelection) {
      const curated = window.WebUI.mapAtlas.curatedDefaultSelection(state.map);
      state.kinds = curated.kinds;
      state.subKinds = curated.subKinds;
      state.showQuests = curated.showQuests;
    } else {
      const markerCount = Object.values(state.map.facets?.kinds || {})
        .reduce((sum, row) => sum + Number(row.count || 0), 0);
      state.kinds = markerCount <= 250
        ? new Set(Object.keys(state.map.facets?.kinds || {}).filter((kind) => !DEFAULT_HIDDEN_KINDS.has(kind)))
        : new Set();
      state.subKinds = allSubKinds(state.map);
      state.showQuests = false;
    }
    state.dirState.activeUid = "";
    state.dirState.limit = 120;
    // Multi-floor maps must not begin as a stack of every transparent tier.
    // Start on one authored floor and let the reader opt into comparisons.
    // Prefer the selected sub-map's first authored tier even though region
    // members are merged in stable id order for rendering and caching.
    const renderedLayerIds = new Set(state.layerBackgrounds.map((row) => String(row.id)));
    const initialMapLayer = state.map.mapLayers?.find((row) => row.levelId === state.selectedVariant && renderedLayerIds.has(String(row.id)))
      || state.map.mapLayers?.find((row) => renderedLayerIds.has(String(row.id)));
    state.mapLayers = initialMapLayer
      ? new Set([String(initialMapLayer.id)])
      : new Set();
    // Preserve the in-game map as the readable base when it exists, and show
    // the colored point scan as the least-obscuring recovered model overlay.
    // Geometry-only scenes begin with all three aligned model layers visible.
    const hasMinimapBase = state.backgrounds.some((background) => background.sourceKind === "minimap");
    state.showMinimap = true;
    state.modelLayers = state.modelBackgrounds.length
      ? new Set(hasMinimapBase ? ["points"] : ["terrain", "elevation", "surface", "water", "points"])
      : new Set();
    resetPointHeightRange();
    state.storyOnly = false;
    state.mapMarkOnly = false;
    const linkedMission = consumeLinkedMission(state.map);
    stopStoryTour();
    const initialStepParam = !state._consumedUrlStep ? Number(urlQueryParam("step")) : 0;
    state._consumedUrlStep = true;
    state.walkStepIndex = Number.isInteger(initialStepParam) && initialStepParam >= 1 ? initialStepParam - 1 : -1;
    state.mission = linkedMission || pickPrimaryMission(state.map);
    state.showStoryFlow = isNamedMission(state.mission);
    if (isNamedMission(state.mission)) state.showQuests = true;
    state.missionPhase = "";
    state.transform = { x: 0, y: 0, scale: 1 };
    state.pendingFit = true;
    state.pendingFitTarget = linkedMission ? "nodes" : "map";
    state._sync3dResetCamera = true;
    state.selectedId = "";
    state.previewId = "";
    state.filePath = "";
    state.inspectorKey = "";
    window.WebUI.updateLoaderPhase("map", "rendering");
    await window.WebUI.nextPaint();
    if (request !== state.mapLoadRequest) return false;
    render();
    await window.WebUI.nextPaint();
    return request === state.mapLoadRequest;
  }

  async function switchMap(id, variantId = "") {
    window.WebUI.setViewBusy("map", true);
    window.WebUI.showLoader("map", t("loading"));
    const pending = loadMap(id, { variantId });
    const request = state.mapLoadRequest;
    try {
      return await pending;
    } catch (error) {
      if (request === state.mapLoadRequest) renderLoadError(error);
      return false;
    } finally {
      if (request === state.mapLoadRequest) {
        window.WebUI.setViewBusy("map", false);
        window.WebUI.hideLoader("map");
      }
    }
  }

  function renderLoadError(error) {
    const host = root();
    if (!host) return;
    const detail = error?.message ? `: ${error.message}` : "";
    host.innerHTML = `<div class="mr-load-state mr-load-state--error" role="alert"><strong>${esc(t("loadError"))}</strong><span>${esc(detail)}</span><button type="button" data-map-retry>${esc(t("retry"))}</button></div>`;
    host.querySelector("[data-map-retry]")?.addEventListener("click", () => {
      // Keep retry inline with the other data views. The promise is handled
      // here because the next-view tracker only owns the first activation.
      load({ force: true }).catch(() => {});
    });
  }

  async function load({ force = false } = {}) {
    const host = root();
    if (!host) return false;
    const request = ++state.loadRequest;
    ++state.mapLoadRequest;
    state.loadController?.abort();
    state.loadController = new AbortController();
    host.innerHTML = `<div class="mr-load-state" role="status" aria-live="polite"><span>${esc(t("loading"))}</span></div>`;
    window.WebUI.clearShellStatus("map");
    window.WebUI.setViewBusy("map", true);
    window.WebUI.showLoader("map", t("loading"));
    try {
      state.index = force || !state.index
        ? await fetchJson("data/map_recovery/index.json", {
          cache: force ? "reload" : "no-store",
          signal: state.loadController.signal,
          onProgress: window.WebUI.loaderProgress("map", () => request === state.loadRequest),
        })
        : state.index;
      await Promise.all([window.WebUI.updateBadges.load("map"), window.WebUI.updateBadges.loadFiles()]);
      if (request !== state.loadRequest) return null;
      window.WebUI.updateLoaderPhase("map", "preparing");
      await window.WebUI.nextPaint();
      if (request !== state.loadRequest) return null;
      // Payloads are fetched in parallel by loadMap. Keep the shared loader
      // indeterminate while those files are being decoded and merged.
      // `?map=<id>` (a map or variant id) opens that map once, for links from
      // other pages; later navigation keeps the user's own selection.
      if (!state.selected) {
        linkedMissionPending ||= urlQueryParam("mission");
      }
      const linked = state.selected ? "" : (urlQueryParam("map") || urlQueryParam("scene3d"));
      const initialId = state.selected || linked || state.index.defaultMap;
      const loaded = await loadMap(initialId, { includeRegion: state.regionScope === "all" && stitchOnInitialOpen(initialId) });
      if (request !== state.loadRequest) return null;
      return loaded;
    } catch (error) {
      if (request !== state.loadRequest || error?.name === "AbortError") return null;
      renderLoadError(error);
      throw error;
    } finally {
      if (request === state.loadRequest) {
        state.loadController = null;
        window.WebUI.setViewBusy("map", false);
        window.WebUI.hideLoader("map");
      }
    }
  }

  function init() {
    if (state.bound) return;
    state.bound = true;
    // A UI-locale switch only re-renders chrome; the map selection, layer
    // filters and current view transform are all kept in state.
    window.addEventListener("webui:ui-locale-changed", () => {
      state.inspectorKey = "";
      render();
    });
    window.addEventListener("webui:language-changed", () => {
      if (state.index) {
        updateFacets().invalidate();
        state.inspectorKey = "";
        render();
      }
    });
    window.addEventListener("webui:debug-changed", () => {
      const node = targetNode();
      const visible = node
        ? visibleFilePins(relatedFiles(node))
        : visibleFilePins(state.map?.relatedFiles || [], { mapWide: true });
      if (state.filePath && !visible.some((pin) => pin.href === state.filePath)) {
        state.filePath = "";
        state.filePathLabel = "";
      }
      state.inspectorKey = "";
      renderInspector();
    });
    const resync = () => { if (state.map && metrics()) applyTransform(); };
    window.addEventListener("resize", resync);
    if (typeof ResizeObserver === "function") state.observer = new ResizeObserver(resync);
  }

  const currentLevelId = () => state.selectedVariant || state.selected || "";
  const isKindVisible = (kind) => state.kinds.has(kind);
  const currentMissionId = () => state.mission || "";
  const currentMissionScope = () => missionScopeIds(state.map, state.mission);
  const currentActiveSceneStates = () => currentActiveStep()?.activeSceneStates || [];
  const active3dPins = (sceneOrLevelId) => {
    if (!state.map) return [];
    const curLevel = currentLevelId();
    if (sceneOrLevelId && curLevel && sceneOrLevelId !== curLevel) return [];
    const mapMissions = Array.isArray(state.map.missions) ? state.map.missions : [];
    const missionMismatch = Boolean(
      state.mission && state.mission !== WORLD_MISSION_ID && mapMissions.length && !mapMissions.includes(state.mission),
    );
    const storyOn = state.kinds.has("story");
    const activeMissions = missionScopeIds(state.map, state.mission);
    const namedMission = isNamedMission(state.mission);
    const out = [];
    for (const node of state.nodes || []) {
      const nodeLvl = node.levelId || state.map.levelId;
      if (curLevel && nodeLvl && nodeLvl !== curLevel) continue;
      if (missionMismatch && (node.type === "flow_stop" || node.type === "quest")) continue;
      if (node.type === "flow_stop" && (!storyOn || !state.showStoryFlow)) continue;
      if (node.type === "quest" && !state.showQuests) continue;
      if (node.type === "marker" && node.kind && !state.kinds.has(node.kind)) continue;
      const p = node.position;
      if (!p || !Number.isFinite(Number(p.x)) || !Number.isFinite(Number(p.z))) continue;
      const nodeStories = [...(node.stories || []), ...(node.atlas?.stories || [])];
      const scopedStories = namedMission
        ? nodeStories.filter((s) => !s?.missionId || activeMissions.has(s.missionId))
        : nodeStories.filter((s) => !s?.missionId);
      const hasScopedStory = scopedStories.length > 0 || (
        (node.storyCount || 0) > 0 && nodeStories.length === 0 && (
          !namedMission || (node.missions || []).some((m) => activeMissions.has(m))
        )
      );
      if (node.type === "flow_stop" || node.type === "quest" || (storyOn && hasScopedStory) || (state.kinds.has("narrative") && node.atlas?.documents?.length)) {
        const firstStory = scopedStories[0] || null;
        out.push({
          id: node.id,
          npc: node.kind === "npc",
          type: node.type,
          badge: node.type === "flow_stop" ? `#${node.badgeText}` : node.type === "quest" ? "Q" : (node.atlas?.documents?.length ? "DOC" : "★"),
          title: nodeTitle(node),
          preview: firstStory?.preview || node.objective || "",
          storyHref: firstStory?.storyHref || "",
          convHref: firstStory?.convHref || "",
          convPath: firstStory?.convPath || "",
          storyKeys: scopedStories.map((s) => s?.key).filter(Boolean),
          stepStart: Number(node.stepStart || 0),
          x: Number(p.x),
          y: Number.isFinite(Number(p.y)) ? Number(p.y) : null,
          z: Number(p.z),
          missionId: state.mission || "",
          selected: node.id === state.selectedId,
        });
      }
    }
    // Merge co-located pins (within 2.0m XZ and 3.0m Y) so stacked story stops, triggers,
    // and quests at the exact same spot never occlude each other in 3D view.
    const groups = [];
    for (const pin of out) {
      let hit = null;
      for (const g of groups) {
        const dx = pin.x - g.x;
        const dz = pin.z - g.z;
        const dy = (pin.y !== null && g.y !== null) ? Math.abs(pin.y - g.y) : 0;
        if (dx * dx + dz * dz <= 4.0 && dy <= 3.0) {
          hit = g;
          break;
        }
      }
      if (hit) hit.items.push(pin);
      else groups.push({ x: pin.x, y: pin.y, z: pin.z, items: [pin] });
    }
    const typePrio = { flow_stop: 0, quest: 1, marker: 2 };
    const merged = [];
    for (const g of groups) {
      if (g.items.length === 1) {
        merged.push(g.items[0]);
        continue;
      }
      g.items.sort((a, b) =>
        (typePrio[a.type] ?? 3) - (typePrio[b.type] ?? 3)
        || (a.stepStart || 999999) - (b.stepStart || 999999)
        || a.id.localeCompare(b.id),
      );
      // Drop redundant marker pins whose stories are already covered by a co-located flow_stop
      const flowKeys = new Set();
      let hasFlow = false;
      for (const it of g.items) {
        if (it.type === "flow_stop") {
          hasFlow = true;
          for (const k of it.storyKeys || []) flowKeys.add(k);
        }
      }
      const kept = g.items.filter((it) => {
        if (it.type !== "marker" || !hasFlow) return true;
        if (!it.storyKeys?.length) return false;
        return it.storyKeys.some((k) => !flowKeys.has(k));
      });
      const members = kept.length ? kept : [g.items[0]];
      const primary = members[0];
      if (members.length === 1) {
        merged.push({
          ...primary,
          selected: g.items.some((m) => m.selected),
        });
        continue;
      }
      // Combine step badges cleanly (e.g. "#29–35" + "#37–39" -> "#29–35, 37–39")
      const flowBadges = [];
      const otherBadges = [];
      for (const m of members) {
        const b = String(m.badge || "").trim();
        if (!b) continue;
        if (b.startsWith("#")) {
          const raw = b.slice(1);
          if (!flowBadges.includes(raw)) flowBadges.push(raw);
        } else if (!otherBadges.includes(b)) {
          otherBadges.push(b);
        }
      }
      const combinedBadge = flowBadges.length
        ? `#${flowBadges.join(", ")}`
        : otherBadges.join("·") || primary.badge;
      const baseTitle = primary.title || "";
      const combinedTitle = `${baseTitle} (${members.length})`;
      const selMember = members.find((m) => m.selected) || primary;
      merged.push({
        ...selMember,
        id: `merged:${members.map((m) => m.id).join("|")}`,
        nodeId: selMember.id,
        type: primary.type,
        badge: combinedBadge,
        title: combinedTitle,
        selected: g.items.some((m) => m.selected),
        mergedItems: members.map((m) => ({
          id: m.id,
          npc: m.npc,
          type: m.type,
          badge: m.badge,
          title: m.title,
          preview: m.preview,
          storyHref: m.storyHref,
          convHref: m.convHref,
          convPath: m.convPath,
          selected: m.selected,
        })),
      });
    }
    return merged;
  };

  const active3dStoryOverlay = () => {
    if (!state.map) return null;
    if (!state.showStoryFlow || !state.kinds.has("story") || !isNamedMission(state.mission)) {
      return null;
    }
    const curLevel = currentLevelId();
    const mapMissions = Array.isArray(state.map.missions) ? state.map.missions : [];
    if (state.mission && state.mission !== WORLD_MISSION_ID && mapMissions.length && !mapMissions.includes(state.mission)) {
      return null;
    }
    const triggerVisible = state.kinds.has("trigger");
    const wb = state.map.mapConfig?.worldBounds || state.map.minimap?.worldBounds || null;
    const steps = state.flowModel?.steps || [];
    const curStepIdx = Number.isInteger(state.walkStepIndex) && state.walkStepIndex >= 0 && state.walkStepIndex < steps.length
      ? state.walkStepIndex
      : steps.findIndex(
          (s) =>
            (s.stopId && s.stopId === state.selectedId) ||
            (!s.stopId && s.convHref && s.convHref === state.filePath),
        );
    const resolvedIdx = curStepIdx >= 0 ? curStepIdx : defaultLevelStepIndex(steps);
    const activeStep = resolvedIdx >= 0 ? steps[resolvedIdx] : null;
    const activeStepNum = activeStep?.step || -1;
    const fNodes = (state.flowNodes || []).filter((n) => !n.levelId || n.levelId === curLevel);
    const stops = fNodes
      .filter((n) => n.position && Number.isFinite(Number(n.position.x)) && Number.isFinite(Number(n.position.z)))
      .map((n) => ({
        id: n.id,
        badge: `#${n.badgeText}`,
        title: n.label || n.labelText || "",
        x: Number(n.position.x),
        y: Number.isFinite(Number(n.position.y)) ? Number(n.position.y) : null,
        z: Number(n.position.z),
        bestTier: n.bestTier || "exact",
        triggerShape: triggerVisible ? (n.triggerShape || null) : null,
        stepStart: Number(n.stepStart || 0),
        stepEnd: Number(n.stepEnd || 0),
        progState:
          activeStepNum > 0
            ? (n.stepEnd || 0) < activeStepNum
              ? "past"
              : (n.stepStart || 0) <= activeStepNum && activeStepNum <= (n.stepEnd || 0)
                ? "current"
                : "upcoming"
            : "upcoming",
        selected: n.id === state.selectedId,
      }));
    const questEdges = state.showQuests
      ? (state.flowModel?.questEdges || [])
          .filter((qe) => !qe.crossLevel && qe.fromPosition && qe.toPosition)
          .map((qe) => ({
            fromQuestId: qe.fromQuestId,
            toQuestId: qe.toQuestId,
            ax: Number(qe.fromPosition.x),
            ay: Number.isFinite(Number(qe.fromPosition.y)) ? Number(qe.fromPosition.y) : null,
            az: Number(qe.fromPosition.z),
            bx: Number(qe.toPosition.x),
            by: Number.isFinite(Number(qe.toPosition.y)) ? Number(qe.toPosition.y) : null,
            bz: Number(qe.toPosition.z),
          }))
      : [];
    const flowEdgeMap = {};
    for (const fe of state.flowModel?.flowEdges || []) {
      flowEdgeMap[`${fe.fromStopId}|${fe.toStopId}`] = fe.evidence || "presentation_order";
    }
    const rawStateNames = (activeStep?.activeSceneStates || []).map((s) => s.name);
    const shownStateNames = window.WebUI?.mapStoryFlow?.primaryVisibleStateNames?.(rawStateNames) || rawStateNames;
    const stateLabel = shownStateNames
      .map((n) => window.WebUI?.mapStoryFlow?.formatStateBadge?.(n) || n)
      .join("·");
    const dt = activeStep?.decorTransition;
    const decorTag = dt
      ? (dt.tags?.length ? `🏛️ ${dt.tags[0]}` : `🏛️ ${dt.shown?.length ? `+${dt.shown.length}` : ""}${dt.hidden?.length ? `−${dt.hidden.length}` : ""}`)
      : "";
    const previewTag = activeStep?.speakerPreview ? (isZh() ? "参考站位" : "Preview position") : "";
    const badgeParts = [stateLabel, decorTag, previewTag].filter(Boolean).join(" · ");
    return {
      levelId: currentLevelId(),
      missionId: state.mission || "",
      worldBounds: wb,
      stops,
      questEdges,
      flowEdgeMap,
      totalSteps: steps.length,
      stepIndex: resolvedIdx,
      stepNum: activeStepNum,
      tourPlaying: !!state.tourTimer,
      flySpeed: state.flySpeed,
      activeQuestId: activeStep?.activeQuestId || state.missionPhase || "",
      completedQuestIds: activeStep?.completedQuestIds || [],
      activeDecor: activeStep?.activeDecor || null,
      postActiveDecor: activeStep?.postActiveDecor || null,
      stepPosition: activeStep?.position,
      stepStopId: activeStep?.stopId,
      speakerPreview: activeStep?.speakerPreview,
      stepKey: activeStep?.key || "",
      decorTransition: dt || null,
      directorCam: activeStep?.directorCam || null,
      activeSceneStates: activeStep?.activeSceneStates || [],
      availableSceneStates: state.flowModel?.availableSceneStates || [],
      stepSummary: activeStep
        ? `#${activeStep.step}/${steps.length}${badgeParts ? ` [${badgeParts}]` : ""} · ${activeStep.preview || activeStep.title || activeStep.key}`
        : "",
    };
  };

  const selectNodeFrom3d = (nodeId, extra = {}) => {
    stopStoryTour();
    const focus = extra.npcTalks?.length ? { npcTalks: extra.npcTalks } : null;
    if (state.rightCollapsed) {
      state.rightCollapsed = false;
      render();
    }
    const found = (state.nodes || []).find((n) => n.id === nodeId);
    if (found) {
      if (found.type === "flow_stop") {
        state.walkStepIndex = (state.flowModel?.steps || []).findIndex((s) =>
          s.stopId === found.id && (!extra.convHref || s.convHref === extra.convHref));
      }
      state.inspectorKey = "";
      state.pinChoices = extra.mergedItems?.length > 1 ? { id: nodeId, items: extra.mergedItems } : null;
      state.selectedId = found.id;
      state.filePath = "";
      state.filePathLabel = "";
      state.fileFocus = null;
      syncSelection();
      layoutLabelsSafely();
      renderInspector();
      const firstStory = found.stories?.[0] || found.atlas?.stories?.[0] || null;
      const convHref = extra.convHref || firstStory?.convHref
        || (firstStory?.key ? `/data/lang/CN/conv/${encodeURIComponent(firstStory.key)}.json` : "");
      const convPath = extra.convPath || firstStory?.convPath || (convHref ? convHref.replace(/^\//, "webui/") : "");
      if (convHref) openFile(convHref, convPath, focus, false);
      else {
        const pins = visibleFilePins(relatedFiles(found));
        const storyPin = pins.find((p) => p.relation.startsWith("story")) || pins.find((p) => p.strength !== "weak") || pins[0];
        if (storyPin) openFile(storyPin.href, storyPin.path, storyPin.focus || null, false);
      }
      if (found.plot) {
        const keepScale = state.transform.scale;
        animateTo(clamped({
          scale: keepScale,
          x: WIDTH / 2 + MAP_RAIL_OFFSET - keepScale * found.plot.x,
          y: HEIGHT / 2 - keepScale * found.plot.y,
        }));
      }
      return true;
    }
    if (extra.convHref) {
      state.selectedId = "";
      syncSelection();
      renderInspector();
      openFile(extra.convHref, extra.convPath || extra.convHref.replace(/^\//, "webui/"), focus, false);
      return true;
    }
    return false;
  };

  const setShowBounds = (flag, notify3d = false) => {
    const next = Boolean(flag);
    if (state.showBounds === next) return;
    state.showBounds = next;
    if (notify3d) window.WebUI?.mapScene3d?.setShowBounds?.(next, false);
    render();
  };

  window.WebUI = window.WebUI || {};
  function syncOverlayUi() {
    const host = root();
    if (!host) return;
    const ov = window.WebUI?.mapScene3d?.getOverlayState?.();
    if (!ov) return;
    host.querySelectorAll("[data-overlay-pins]").forEach((btn) => {
      btn.classList.toggle("is-on", Boolean(ov.showPins));
      btn.setAttribute("aria-pressed", String(Boolean(ov.showPins)));
    });
    host.querySelectorAll("[data-map-bounds]").forEach((btn) => {
      btn.classList.toggle("is-on", Boolean(state.showBounds));
      btn.setAttribute("aria-pressed", String(Boolean(state.showBounds)));
    });
    const npcSel = host.querySelector("[data-overlay-npc-mode]");
    if (npcSel && ov.npcMode) npcSel.value = ov.npcMode;
    const propSel = host.querySelector("[data-overlay-prop-mode]");
    if (propSel && ov.propMode) propSel.value = ov.propMode;
  }

  window.WebUI.mapRecovery = { init, load };
  Object.assign(window.WebUI.mapRecovery, {
    currentLevelId,
    currentLevelIdNum: () => Number(state.map?.idNum || 0),
    levelMinimap: (id) => state.payloads.get(id)?.minimap,
    currentMissionId,
    currentMissionScope,
    currentNpcPhase: () => state.missionPhase,
    isKindVisible,
    currentActiveSceneStates,
    active3dPins,
    active3dStoryOverlay,
    selectNodeFrom3d,
    ambientExcerpt,
    stepMissionStory,
    toggleStoryTour,
    setFlySpeed,
    getFlySpeed,
    setShowBounds,
    syncOverlayUi,
  });
})();
