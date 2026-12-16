// 3D scene viewer for the Map page.
//
// Assembles a level from `data/map_recovery/scene3d/<level>/` (schema
// endfield.map-scene3d.v2), which `scripts/webui/map/build_map_scene3d.py`
// publishes from InitChunkData draw references. Meshes and textures are read
// straight from the export's decoded Unity OBJ/PNG files. Cells stream by
// distance; the level's global chunk is always resident.
//
// How a scene is assembled and shaded follows the 0BSD endfield-noclip project
// (https://github.com/mary-ext/endfield-noclip), reimplemented in WebGL2:
//
// * LOD: every draw carries its renderer's squared screen-size band. A draw is
//   visible while `minSq < s² <= maxSq`, with `s = size / (distance ·
//   tan(fov/2))` from the entity AABB (Unity's LODGroup metric), or the
//   squared camera distance for distance-LOD entities
//   (packages/viewer/src/streaming/mesh-selection.ts).
// * Materials: the builder sorts each material into noclip's shader families
//   (packages/extractor/src/game/materials/material-classify.ts) and a "look":
//   `lit`, `mist` (FogSimple/CloudCard cards, after
//   packages/viewer/src/render/meshes/effect.wgsl fs_mist_card), `unlit`
//   (MattePainting), `vfx` (HGRP/Effect VFXBaseV2/VFXAdvance/VFXDitherAlpha
//   7-slot stack), `beam` (Hidden/VLB_* unit cones deformed in the vertex
//   shader) or `hidden` (deferred decal volumes on Cube.fbx boxes).
// * Lit shading reads the HGRP Lit texture layouts (docs/game-data/materials.md):
//   layout 0 = DXT5nm normal + MRO map, layouts 1/2 = RG normal with roughness
//   in B and occlusion in A, metallic from base alpha (1) or `_Metallic` (2).
// * Lighting follows the level's active HGEnvironmentPhase, selected
//   spatially from HGEnvironmentVolume records (scene3d_environment.py):
//   sun, physical atmosphere + celestial sky, auto-exposure histogram, light
//   shafts, bloom over an RGBA16F target, colour grading, two-layer height
//   fog with closed-form volumetric fog, rain wetness, cloud shadows. With no
//   phase it falls back to noclip's default profile (default-profile.ts: 60000
//   lux sun, EV100 13, ACES "modified" tonemap). Ambient is the baked
//   irradiance volume (coarse grid + camera-centred clipmaps of the finer
//   levels) blended with `_IVDefaultSH`; specular is a sky-SH term with Karis
//   env BRDF and Lagarde specular occlusion. Opaque geometry writes a normal/
//   roughness G-buffer for half-res XeGTAO, contact shadows and cone-mip SSR.
//   `<level>/lights.json` local lights shade up to 20 per pixel (no local
//   shadow maps). Sun shadows use two layers (80 m sharp, 800 m far) with
//   per-layer caster selection after noclip mesh-selection.ts.
// * Terrain: 128 m heightfield tier plus 64 m leaf tiles within 384 m, with
//   the `_S`/`_T` detail layers, splat ordinals, BC7 layer arrays and the
//   `_C` cliff index (conditional; see scene3d_terrain.py). Water draws the
//   Global chunk surfaces with flow-map foam/caustics and a stand-in wave
//   normal (the config's normalMapArray is not exported).
// * Performance: far shadow layer cached and refreshed at most once a second;
//   chunk/32 m-group sphere culling; one reused instance buffer per
//   selection; OBJ parsing in a two-worker pool; GPU uploads drained ≤4 ms
//   per frame; level index parsed in a worker. Debug: `status().stalls`,
//   `status().slowRenders`, `WebUI.mapScene3d.bench(n)`, resolution scale
//   (`ms3d.resScale`).
//
// Evidence: matrix and hash framing are exact, the draw-ref column roles are
// structuralOnly; each mesh/material carries its own resolution tier. Shader
// names, families, LOD bands and HLOD tiers are conditional (see the level
// index `evidence`). HLOD clusters swap by the level's decoded HLOD links
// with the viewer's cell streaming standing in for the game's; local
// reflection probes are absent.
//
// Presentation-only layer: comments tagged `PRESENTATION ONLY` (NPC idle
// arm-drop/breathing/sway, robot eye blink, drone bob, conveyor beam reshape,
// pod ring placement, per-material VFX clamps/offsets/fallbacks) are hand-tuned
// visual approximations for data the recovery has not proven. They are not
// evidence and must not be cited as recovered game behaviour or parameters.
(function () {
  "use strict";

  const DATA_ROOT = "data/map_recovery/scene3d";
  const SCENE_DATA_VER = "20261212-ship18";
  // Presentation bookmarks for comparing a regular walk with the rebuilt
  // ship. Rounded Unity positions, viewer yaw/pitch. No mission or save state.
  const SHIP_LEVEL = "base01_lv001";
  const SHIP_STOPS = [
    ["atrium", "中央大厅", "Atrium", -21.105, 2.424, -13.361, -2.0527, 0.00392],
    ["ring", "环形步道", "Ring walkway", 3.108, 2.883, -22.893, -2.66433, -0.14917],
    ["bridge", "舰桥台阶", "Bridge stairs", 1.318, 2.233, -25.658, 0.01314, 0.07141],
    ["lounge", "休息区", "Lounge", -5.743, 2.414, -25.306, 2.47611, 0.00769],
    ["lift", "中央升降机", "Central lift", -15.789, 1.645, -13.558, -2.17762, 0.31491],
    ["hall", "舱室走廊", "Cabin corridor", -1.148, 2.331, 40.566, -2.81254, -0.01058],
    ["factory", "制造舱", "Manufacturing", 4.83, 2.584, 85.704, -1.42091, -0.05997],
    ["grow", "培养舱", "Grow cabin", -6.993, 2.528, 94.024, 1.54372, -0.02406],
    ["beacon", "传送点", "Teleport point", 2.1, 2.9, 48.4, 2.906, 0.113],
    ["raid", "蚀像寻遗", "Etchspace Salvage", -31.8, 2.75, 40.62, -Math.PI / 2, 0.04],
    ["satellite", "舷外卫星", "Exterior satellite", -167.19, 59.4, -230, 0.04, -0.04],
    ["aurora", "舰桥 · 极光近景", "Helm · Aurora close-up", -4, 8.6, -110, 0.249, 0.58, 27],
    ["planet", "行星极光", "Planet aurora", 0, 46, -150, 0.28, 0.58],
    ["clues", "会客室 · 线索板", "Meeting room · Clue board", -87, 3.5, -20.4, Math.PI / 2, 0.06],
    ["portal", "会客室 · 访问传送门", "Meeting room · Visit portal", -67.29, 3.25, -6.1, Math.PI, -0.04],
    ["shop", "会客室 · 信用交易所", "Meeting room · Credit shop", -76, 3.15, -7.56, Math.PI / 2, -0.02],
    ["crew", "中央大厅 · NPC", "Atrium · NPCs", -25.4, 2.38, -0.40, 0, -0.117],
    ["bench", "中央大厅 · 座椅", "Atrium · Seating", -14.49, 2.29, 4.17, -1.03, -0.21],
    ["conversation", "中央大厅 · 交谈", "Atrium · Conversation", -13.25, 2.23, 5.08, 2.17, -0.16],
    ["counter", "中央大厅 · 柜台", "Atrium · Counter", -15.23, 2.28, -20.34, 1.87, -0.09],
    ["pilot", "环形步道 · 飞行员", "Ring walkway · Pilot", -6.55, 2.29, -15.19, -1.50, -0.19],
    ["screens", "上层 · 悬浮屏", "Upper deck · Holograms", 3.65, 7.89, -61.8, 2.68, -0.02],
    ["helm", "舰桥 · 悬浮屏", "Helm · Holograms", -2.85, 8.69, -109.8, -0.39, 0.114],
    ["upper", "上层 · 座椅", "Upper deck · Seating", 0.52, 7.03, -54.53, -0.765, -0.10],
  ];
  // One inspection camera per artwork in SpaceshipClueDataIndex2IdTable
  // order. Repeated cards stay in the scene at their authored placements.
  const CLUE_VIEWS = [
    [-92.85, 5.08, -21.58], [-92.85, 4.73, -20.52], [-92.85, 4.77, -19.58],
    [-92.85, 3.57, -19.62], [-92.85, 2.78, -20.52], [-92.85, 3.0, -17.9],
    [-92.85, 3.42, -22.36],
  ];
  const LOAD_RADIUS_CHUNKS = 2; // 5x5 cells of 128 m
  const UNLOAD_RADIUS_CHUNKS = 3;
  const MAX_FETCHES = 32;
  const FOV = Math.PI / 3;
  const TIER_COLORS = {
    exact: [0.25, 0.75, 0.4],
    conditional: [0.95, 0.68, 0.2],
    unresolved: [0.85, 0.25, 0.25],
    none: [0.55, 0.55, 0.6],
  };
  const LOD_COLORS = [[0.3, 0.8, 0.4], [0.95, 0.8, 0.2], [0.95, 0.45, 0.2], [0.85, 0.25, 0.6], [0.4, 0.5, 0.95]];
  const HLOD_COLOR = [0.3, 0.85, 0.95];

  // noclip DEFAULT_PROFILE (packages/viewer/src/environment/default-profile.ts).
  const PRE_EXPOSURE = 1 / (1.2 * 2 ** 13); // manual EV100 13
  const SUN_LUX = 60000;
  const SUN_COLOR = [1, 0.97, 0.92];
  const SUN_PITCH_YAW = [38, 35];
  // skyAmbientSH u0 and u1 per channel. The profile stores Unity's shader
  // form (derive.ts shaderSh packs SHAr = [u3, u1, u2, u0]), so ShadeSH9 is
  // u0 + u1·n.y here; the other coefficients of the default profile are zero.
  const SKY_SH = [[0.36, 0.14], [0.44, 0.2], [0.5, 0.26]];
  // noclip default-profile.ts skyAmbientSH (27 raw Unity SphericalHarmonicsL2 coefficients).
  const DEFAULT_SKY_SH = [0.36, 0.14, 0, 0, 0, 0, 0, 0, 0, 0.44, 0.2, 0, 0, 0, 0, 0, 0, 0, 0.5, 0.26, 0, 0, 0, 0, 0, 0, 0];
  // noclip derive.ts shaderSh: the seven ShadeSH9 vectors, scaled by `factor`.
  function packShaderSh(sh, factor) {
    const out = new Float32Array(28);
    for (let c = 0; c < 3; c++) {
      const q = (i) => (sh[c * 9 + i] || 0) * factor;
      out.set([q(3), q(1), q(2), q(0) - q(6)], c * 4);
      out.set([q(4), q(5), 3 * q(6), q(7)], (3 + c) * 4);
      out[24 + c] = q(8);
    }
    return out;
  }
  const FOG = { density: 0.02 * 0.1, falloff: 0.2 * 0.1, inscatter: [0.6, 0.75, 1] };

  const CAM_SPEED_PRESETS = [10, 25, 40, 80, 160, 320];
  function readStoredCamSpeed() {
    try {
      const v = Number(typeof localStorage !== "undefined" ? localStorage.getItem("webui.map3d.camSpeed") : 40);
      return Number.isFinite(v) && v >= 2 && v <= 2000 ? v : 40;
    } catch {
      return 40;
    }
  }
  function writeStoredCamSpeed(spd) {
    try {
      if (typeof localStorage !== "undefined") localStorage.setItem("webui.map3d.camSpeed", String(Math.round(spd)));
    } catch { /* ignore */ }
  }

  const S = {
    host: null,
    gl: null,
    canvas: null,
    levels: [],
    level: null,
    levelId: "",
    chunks: new Map(), // key -> {row, state, instances}
    foliage: null, // {levelId, chains, chainTypes, chunks, cells: Map}
    meshes: new Map(), // meshIdx -> {state, ...}
    textures: new Map(), // rel|srgb -> {tex, state}
    terrain: [], // heightfield tiles {state, vao, buffers, count, material}
    dirty: true,
    selection: null,
    fetches: 0,
    queue: [],
    camera: { pos: [0, 50, 0], yaw: 0, pitch: -0.3, speed: readStoredCamSpeed() },
    keys: new Set(),
    mode: "shaded",
    running: false,
    generation: 0,
    fogBase: 0,
    heightFog: null, // default phase height fog from the level index, else noclip's default
    atmosphereFog: null, // default phase atmosphere (distance) fog, else off
    irradiance: null, // {a, b, min, dims, spacing} 3D textures of the baked IV
    ivDummyA: null,
    ivDummyB: null,
    rain: null, // default phase rain wetness (noclip wetness.ts)
    lighting: null, // default phase sky SH + indirect factors, else noclip default profile
    volumetricFog: null, // default phase volumetric medium (first metres of each ray), else off
    autoExposure: null, // HGAutoExposureConfig look (exposure.ts)
    lightShaft: null, // HGLightShaftConfig look (derive.ts)
    exposure: 1, // current adapted post-exposure multiplier
    targetExposure: 1,
    exposureMetered: null,
    envBlendSig: "",
    stats: { drawn: 0, triangles: 0, hlod: 0, npcs: 0, props: 0 },
    // frame cost readout (debug toggle): CPU ms of the last redraw, GL draw calls,
    // GPU ms from EXT_disjoint_timer_query_webgl2 when the browser exposes it
    perf: { cpuMs: 0, calls: 0, gpuMs: null, query: null, selectMs: 0, shadowMs: 0 },
    // drawing-buffer scale relative to CSS pixels x devicePixelRatio (HUD select)
    resScale: readResScale(),
    lodBias: 1,
    showPins: true,
    showBounds: false,
    pinEls: new Map(),
    levelMap: {}, // gameplay levelId -> {scene, worldBounds, label}
    mapLevelId: "", // active gameplay map id (e.g. map01_lv001)
    missionId: "",
    stateMode: "auto", // "auto" | "base" | "state:<index>"
    routeMode: "focus", // "focus" | "all" | "quest" | "off"
    shipBookmark: null,
    shipClue: 0,
    // Layout observed on the ring and in the lounge. This is a preview, not a save-state query.
    crewGroup: `${SHIP_LEVEL}_normal_003`,
    npcGroupOverrides: new Map(),
    shipMap: true,
    shipFixtures: new Map(),
    shipDisabled: new Set(),
    planetBrightness: "auto",
    envManual: false,
    activeStateNames: [],
    stateTransition: null,
    changedControls: new Set(),
    changedOnly: false,
    flight: null, // {t0, dur, fromPos, toPos, fromYaw, toYaw, fromPitch, toPitch}
    npcMode: "mission", // "mission" | "off"
    npcCatalog: null, // data/map_recovery/npc3d/index.json
    npcCatalogPromise: null,
    npcLevels: new Map(), // gameplay levelId -> {state, npcs}
    npcVisible: [], // projected overhead nametag pins from last drawNpcs
    npcPawn: null,
    propMode: "all", // "all" | "loot" | "device" | "enemy" | "off"
    propCatalog: null, // data/map_recovery/prop3d/index.json
    propCatalogPromise: null,
    propLevels: new Map(), // gameplay levelId -> {state, props, ropes, ziplines, boundaries}
    propVisible: [], // projected floating icon badges for nearby world objects & items
    propRopes: [], // active level 3D climbing ropes
    propZiplines: [], // active level 3D zipline pylon cables
    propBoundaries: null, // active level authored airWalls + worldBounds
    propShapes: null, // procedural fallback VAOs keyed by shape
    lineGeo: null, // {vao, vbo, count, sig}
    dynMode: "auto", // "auto" | "init" | "all"
    dynOverrides: new Map(), // ctrl.id -> 0 | 1
    dynDrawerOpen: false,
    dynFocus: null,
    dynSearch: "",
    dynControlsActive: null, // Uint8Array(controls.length)
    lastDynSig: "",
    stepDecorPhase: "pre", // "pre" | "post" on steps with postActiveDecor
    lastDecorStepKey: "",
    directorShotIdx: 0,
  };

  // ---------------------------------------------------------------- math
  function activeFovRad(cam = S.camera) {
    const deg = cam && Number(cam.fovDeg);
    return Number.isFinite(deg) && deg >= 8 && deg <= 135 ? (deg * Math.PI) / 180 : FOV;
  }
  function perspective(fovy, aspect, near, far) {
    const f = 1 / Math.tan(fovy / 2);
    const nf = 1 / (near - far);
    return [f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0];
  }
  function cameraBasis(cam) {
    if (cam && Array.isArray(cam.quat) && cam.quat.length === 4) {
      let [qx, qy, qz, qw] = cam.quat.map(Number);
      const qn = Math.hypot(qx, qy, qz, qw);
      if (qn > 1e-6) {
        qx /= qn; qy /= qn; qz /= qn; qw /= qn;
        const fxU = 2 * (qx * qz + qw * qy);
        const fyU = 2 * (qy * qz - qw * qx);
        const fzU = 1 - 2 * (qx * qx + qy * qy);
        const uxU = 2 * (qx * qy - qw * qz);
        const uyU = 1 - 2 * (qx * qx + qz * qz);
        const uzU = 2 * (qy * qz + qw * qx);
        const rxU = 1 - 2 * (qy * qy + qz * qz);
        const ryU = 2 * (qx * qy + qw * qz);
        const rzU = 2 * (qx * qz - qw * qy);
        return {
          fwd: [-fxU, fyU, fzU],
          up: [-uxU, uyU, uzU],
          right: [-rxU, ryU, rzU],
        };
      }
    }
    const cp = Math.cos(cam.pitch);
    const fwd = [Math.sin(cam.yaw) * cp, Math.sin(cam.pitch), -Math.cos(cam.yaw) * cp];
    const right = [Math.cos(cam.yaw), 0, Math.sin(cam.yaw)];
    const up = [
      right[1] * fwd[2] - right[2] * fwd[1],
      right[2] * fwd[0] - right[0] * fwd[2],
      right[0] * fwd[1] - right[1] * fwd[0],
    ];
    return { fwd, right, up };
  }
  function viewMatrix(cam) {
    const { fwd, right, up } = cameraBasis(cam);
    const p = cam.pos;
    const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    return [
      right[0], up[0], -fwd[0], 0,
      right[1], up[1], -fwd[1], 0,
      right[2], up[2], -fwd[2], 0,
      -dot(right, p), -dot(up, p), dot(fwd, p), 1,
    ];
  }
  function multiply(a, b) {
    const out = new Array(16).fill(0);
    for (let c = 0; c < 4; c += 1) {
      for (let r = 0; r < 4; r += 1) {
        let sum = 0;
        for (let k = 0; k < 4; k += 1) sum += a[k * 4 + r] * b[c * 4 + k];
        out[c * 4 + r] = sum;
      }
    }
    return out;
  }
  function invert(m) {
    const inv = new Array(16);
    inv[0] = m[5] * m[10] * m[15] - m[5] * m[11] * m[14] - m[9] * m[6] * m[15] + m[9] * m[7] * m[14] + m[13] * m[6] * m[11] - m[13] * m[7] * m[10];
    inv[4] = -m[4] * m[10] * m[15] + m[4] * m[11] * m[14] + m[8] * m[6] * m[15] - m[8] * m[7] * m[14] - m[12] * m[6] * m[11] + m[12] * m[7] * m[10];
    inv[8] = m[4] * m[9] * m[15] - m[4] * m[11] * m[13] - m[8] * m[5] * m[15] + m[8] * m[7] * m[13] + m[12] * m[5] * m[11] - m[12] * m[7] * m[9];
    inv[12] = -m[4] * m[9] * m[14] + m[4] * m[10] * m[13] + m[8] * m[5] * m[14] - m[8] * m[6] * m[13] - m[12] * m[5] * m[10] + m[12] * m[6] * m[9];
    inv[1] = -m[1] * m[10] * m[15] + m[1] * m[11] * m[14] + m[9] * m[2] * m[15] - m[9] * m[3] * m[14] - m[13] * m[2] * m[11] + m[13] * m[3] * m[10];
    inv[5] = m[0] * m[10] * m[15] - m[0] * m[11] * m[14] - m[8] * m[2] * m[15] + m[8] * m[3] * m[14] + m[12] * m[2] * m[11] - m[12] * m[3] * m[10];
    inv[9] = -m[0] * m[9] * m[15] + m[0] * m[11] * m[13] + m[8] * m[1] * m[15] - m[8] * m[3] * m[13] - m[12] * m[1] * m[11] + m[12] * m[3] * m[9];
    inv[13] = m[0] * m[9] * m[14] - m[0] * m[10] * m[13] - m[8] * m[1] * m[14] + m[8] * m[2] * m[13] + m[12] * m[1] * m[10] - m[12] * m[2] * m[9];
    inv[2] = m[1] * m[6] * m[15] - m[1] * m[7] * m[14] - m[5] * m[2] * m[15] + m[5] * m[3] * m[14] + m[13] * m[2] * m[7] - m[13] * m[3] * m[6];
    inv[6] = -m[0] * m[6] * m[15] + m[0] * m[7] * m[14] + m[4] * m[2] * m[15] - m[4] * m[3] * m[14] - m[12] * m[2] * m[7] + m[12] * m[3] * m[6];
    inv[10] = m[0] * m[5] * m[15] - m[0] * m[7] * m[13] - m[4] * m[1] * m[15] + m[4] * m[3] * m[13] + m[12] * m[1] * m[7] - m[12] * m[3] * m[5];
    inv[14] = -m[0] * m[5] * m[14] + m[0] * m[6] * m[13] + m[4] * m[1] * m[14] - m[4] * m[2] * m[13] - m[12] * m[1] * m[6] + m[12] * m[2] * m[5];
    inv[3] = -m[1] * m[6] * m[11] + m[1] * m[7] * m[10] + m[5] * m[2] * m[11] - m[5] * m[3] * m[10] - m[9] * m[2] * m[7] + m[9] * m[3] * m[6];
    inv[7] = m[0] * m[6] * m[11] - m[0] * m[7] * m[10] - m[4] * m[2] * m[11] + m[4] * m[3] * m[10] + m[8] * m[2] * m[7] - m[8] * m[3] * m[6];
    inv[11] = -m[0] * m[5] * m[11] + m[0] * m[7] * m[9] + m[4] * m[1] * m[11] - m[4] * m[3] * m[9] - m[8] * m[1] * m[7] + m[8] * m[3] * m[5];
    inv[15] = m[0] * m[5] * m[10] - m[0] * m[6] * m[9] - m[4] * m[1] * m[10] + m[4] * m[2] * m[9] + m[8] * m[1] * m[6] - m[8] * m[2] * m[5];
    const det = m[0] * inv[0] + m[1] * inv[4] + m[2] * inv[8] + m[3] * inv[12];
    return inv.map((v) => v / (det || 1));
  }
  // Frustum planes (Gribb/Hartmann) of a column-major view-projection matrix.
  function frustumPlanes(m) {
    const row = (i) => [m[i], m[4 + i], m[8 + i], m[12 + i]];
    const r0 = row(0), r1 = row(1), r2 = row(2), r3 = row(3);
    const planes = [];
    for (const [a, s] of [[r0, 1], [r0, -1], [r1, 1], [r1, -1], [r2, 1]]) {
      const p = [r3[0] + s * a[0], r3[1] + s * a[1], r3[2] + s * a[2], r3[3] + s * a[3]];
      const len = Math.hypot(p[0], p[1], p[2]) || 1;
      planes.push(p.map((v) => v / len));
    }
    return planes;
  }
  function det3(m) {
    return m[0] * (m[5] * m[10] - m[6] * m[9]) - m[4] * (m[1] * m[10] - m[2] * m[9]) + m[8] * (m[1] * m[6] - m[2] * m[5]);
  }
  function srgbToLinear(v) {
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  }
  function sunDirection() {
    // Unity light euler (pitch, yaw): the direction toward the sun, X mirrored.
    const p = (SUN_PITCH_YAW[0] * Math.PI) / 180;
    const y = (SUN_PITCH_YAW[1] * Math.PI) / 180;
    return [Math.sin(y) * Math.cos(p), Math.sin(p), -Math.cos(y) * Math.cos(p)];
  }

  // ---------------------------------------------------------------- GL
  const COMMON = `
  uniform vec3 uEye;
  uniform int uHdrPass;
  uniform float uPostExposure;
  uniform vec4 uFogColor; // inscatter.rgb, 1.0 - maxOpacity
  uniform vec3 uFogLayer0; // density, falloff (base 2), start height
  uniform vec3 uFogLayer1;
  uniform vec4 uFogRange; // startDistance, startTransition, cutoffDistance, cutoffTransition
  uniform vec4 uFogDirCol; // directional.rgb, directionalExponent
  uniform vec4 uFogDirVec; // directionalDirection.xyz, directionalStartDistance
  uniform vec3 uSun;
  uniform vec3 uAtmoSun;
  uniform vec4 uGradeExpSat; // exposure, hueShift, saturation, contrast
  uniform vec3 uGradeBalance;
  uniform vec3 uGradeFilter;
  uniform vec3 uGradeShadows;
  uniform vec3 uGradeMidtones;
  uniform vec3 uGradeHighlights;
  uniform vec4 uGradeLimits;
  uniform vec3 uGradeLift;
  uniform vec3 uGradeGamma;
  uniform vec3 uGradeGain;
  uniform vec4 uSkyPlanet; // bottomR, topR, mieG, multiScat (km; topR <= bottomR => fallback)
  uniform vec4 uSkyRayleigh; // rgb, scaleHeight (km)
  uniform vec4 uSkyMieScat; // rgb, scaleHeight (km)
  uniform vec3 uSkyMieExt;
  uniform vec4 uSkyOzone; // rgb, tipAlt (km)
  uniform vec2 uSkyOzoneTent; // tipValue, width (km)
  uniform vec3 uSkyIllum;
  uniform vec3 uSkySunUnity;

  vec3 hsv2rgb(vec3 c) {
    vec4 K = vec4(1.0, 2.0 / 3.0, 1.0 / 3.0, 3.0);
    vec3 p = abs(fract(c.xxx + K.xyz) * 6.0 - K.www);
    return c.z * mix(K.xxx, clamp(p - K.xxx, 0.0, 1.0), c.y);
  }
  vec3 rgb2hsv(vec3 c) {
    vec4 K = vec4(0.0, -1.0 / 3.0, 2.0 / 3.0, -1.0);
    vec4 p = mix(vec4(c.bg, K.wz), vec4(c.gb, K.xy), step(c.b, c.g));
    vec4 q = mix(vec4(p.xyw, c.r), vec4(c.r, p.yzx), step(p.x, c.r));
    float d = q.x - min(q.w, q.y);
    float e = 1e-4;
    return vec3(abs(q.z + (q.w - q.y) / (6.0 * d + e)), d / (q.x + e), q.x);
  }
  vec3 acesModified(vec3 raw) {
    // endfield-kitchensink render/post/tonemap-shader.ts grade() + acesModified().
    const mat3 LIN_TO_LMS = mat3(
      0.390405, 0.0708416, 0.0231082,
      0.549941, 0.963172, 0.128021,
      0.00892632, 0.00135775, 0.936245
    );
    const mat3 LMS_TO_LIN = mat3(
      2.85847, -0.210182, -0.041812,
      -1.62879, 1.1582, -0.118169,
      -0.024891, 0.000324281, 1.06867
    );
    const mat3 SRGB_TO_AP0 = mat3(0.439701, 0.0897923, 0.017544, 0.382978, 0.813423, 0.111544, 0.177335, 0.0967616, 0.870704);
    const mat3 AP0_TO_AP1 = mat3(1.4514393, -0.07655377, 0.00831615, -0.23651075, 1.1762297, -0.00603245, -0.21492857, -0.09967592, 0.9977163);
    const mat3 AP1_TO_SRGB = mat3(1.7050515, -0.13025714, -0.02400327, -0.6217907, 1.1408029, -0.12896878, -0.08325868, -0.01054819, 1.1529716);
    const vec3 AP1_LUM = vec3(0.272229, 0.674082, 0.0536895);

    vec3 c = max(raw, vec3(0.0)) * uGradeExpSat.x;
    c = LMS_TO_LIN * (uGradeBalance * (LIN_TO_LMS * c));
    vec3 x = AP0_TO_AP1 * (SRGB_TO_AP0 * max(c, vec3(0.0)));
    if (abs(uGradeExpSat.w - 1.0) > 1e-4) {
      x *= pow(max(dot(x, AP1_LUM), 1e-6) / 0.18, uGradeExpSat.w - 1.0);
    }
    x = max(vec3(0.0), x * uGradeFilter);
    float luma = dot(x, AP1_LUM);
    float s = smoothstep(uGradeLimits.x, uGradeLimits.y, luma);
    float h = smoothstep(uGradeLimits.z, uGradeLimits.w, luma);
    x = x * uGradeShadows * (1.0 - s) + x * uGradeMidtones * (s - h) + x * uGradeHighlights * h;
    x = x * uGradeGain + uGradeLift;
    x = sign(x) * pow(max(abs(x), vec3(1e-6)), uGradeGamma);
    if (abs(uGradeExpSat.y) > 1e-4) {
      vec3 hsv = rgb2hsv(max(x, vec3(0.0)));
      hsv.x = fract(hsv.x + uGradeExpSat.y);
      x = hsv2rgb(hsv);
    }
    float luma2 = dot(x, AP1_LUM);
    x = max(vec3(luma2) + uGradeExpSat.z * (x - vec3(luma2)), vec3(0.0));

    vec3 num = x * (x * 2.785085 + 0.107772);
    vec3 den = x * (x * 2.936045 + 0.887122) + 0.806889;
    vec3 fit = num * clamp(1.0 / den, vec3(1e-4), vec3(1e4));
    vec3 y = clamp(fit, 0.0, 1.0);
    y = AP1_TO_SRGB * mix(vec3(dot(y, AP1_LUM)), y, 0.93);
    vec3 peak = clamp(y / max(max(max(y.r, y.g), y.b), 1e-5), 0.0, 1.0);
    float blend = clamp((dot(x, AP1_LUM) - 0.5) * (2.0 / 3.0), 0.0, 1.0);
    return clamp(mix(y, peak, blend), 0.0, 1.0);
  }
  vec3 toSrgb(vec3 c) {
    vec3 cs = max(c, vec3(0.0));
    return mix(cs * 12.92, 1.055 * pow(max(cs, vec3(1e-5)), vec3(1.0 / 2.4)) - 0.055, step(0.0031308, cs));
  }
  vec4 encodeSceneOut(vec3 hdr, float a) {
    vec3 clean = clamp(hdr, vec3(0.0), vec3(512.0));
    if (uHdrPass == 1) return vec4(clean, a);
    return vec4(toSrgb(acesModified(clean * uPostExposure)), a);
  }
  float fogLayerDensity(vec3 layer, float baseY, float deltaY) {
    // noclip render/sky/fog-shader.ts fogLayerDensity (Unreal's base-2 line integral).
    float x = max(-127.0, layer.y * deltaY);
    float integral = abs(x) > 5.96e-8 ? (1.0 - exp2(-x)) / x : 0.693147182 - 0.240226507 * x;
    return layer.x * exp2(-max(-127.0, layer.y * (baseY - layer.z))) * integral;
  }
  float fogTransmittance(vec3 eye, vec3 p) {
    // noclip fog-shader.ts height-fog step: two layers, max-opacity floor and exact start/cutoff ramps.
    vec3 d = p - eye;
    float len = length(d);
    float density = fogLayerDensity(uFogLayer0, eye.y, d.y) + fogLayerDensity(uFogLayer1, eye.y, d.y);
    float t = max(clamp(exp2(-density * len), 0.0, 1.0), uFogColor.w);
    float beforeStart = clamp((uFogRange.x - len) * uFogRange.y, 0.0, 1.0);
    float pastCutoff = clamp((len - uFogRange.z) * uFogRange.w, 0.0, 1.0);
    return clamp(t + beforeStart + pastCutoff, 0.0, 1.0);
  }
  uniform vec4 uAtmoExtinction; // rgb, start distance (km)
  uniform vec4 uAtmoRayleigh; // rgb, distance scale
  uniform vec4 uAtmoMie; // rgb, 1 / fall-off height
  uniform vec4 uAtmoAmbient; // rgb, start height / fall-off height
  uniform float uAtmoG; // mie anisotropy; < -1 = no atmosphere fog
  uniform vec4 uVfRange; // start distance, distance (0 = off), 1 / near fade-in, anisotropy
  uniform vec4 uVfAlbedo; // scattering albedo, extinction scale
  uniform vec3 uVfSun; // pre-exposed sun * direct scattering intensity
  uniform vec3 uVfSky; // ambient SH constant term * indirectDiffuse * sky scattering intensity / PI
  uniform vec3 uVfEmissive; // per metre
  float vfDensity(float y) {
    return uFogLayer0.x * exp2(-max(-127.0, uFogLayer0.y * (y - uFogLayer0.z))) +
      uFogLayer1.x * exp2(-max(-127.0, uFogLayer1.y * (y - uFogLayer1.z)));
  }
  vec4 volumetricFog(vec3 eye, vec3 dir, float dist, float sunVisFog) {
    float far = min(dist, uVfRange.y);
    if (uVfRange.y <= 0.0 || far <= uVfRange.x) return vec4(0.0, 0.0, 0.0, 1.0);
    float g = uVfRange.w;
    float hgBase = 1.0 + g * g - 2.0 * g * dot(dir, uAtmoSun);
    float phase = (1.0 - g * g) / max(4.0 * 3.14159265 * hgBase * sqrt(hgBase), 1e-4);
    vec3 light = uVfSun * (phase * sunVisFog) + uVfSky;
    float t0 = uVfRange.x + 0.5 / max(uVfRange.z, 1e-3);
    float len = max(far - t0, 0.0);
    float y0 = eye.y + dir.y * t0;
    float dy = dir.y * len;
    float tau = 0.5 * uVfAlbedo.w * len *
      max(fogLayerDensity(uFogLayer0.xyz, y0, dy) + fogLayerDensity(uFogLayer1.xyz, y0, dy), 0.0);
    float transmittance = exp(-tau);
    float opacity = 1.0 - transmittance;
    vec3 scattered = light * uVfAlbedo.rgb * opacity + uVfEmissive * (tau > 1e-4 ? len * opacity / tau : len);
    return vec4(scattered, transmittance);
  }
  vec3 applyFogWithShadow(vec3 c, vec3 eye, vec3 p, float sunVisFog) {
    vec3 d = p - eye;
    float dist = length(d);
    vec3 dir = d / max(dist, 1e-4);
    if (uAtmoG > -1.5) {
      float below = -p.y * uAtmoMie.w;
      float a = max(0.01, below + eye.y * uAtmoMie.w);
      float depth = max(0.0, dist * uAtmoRayleigh.w - uAtmoExtinction.w) * ((1.0 - exp(-a)) / a) *
        exp(below + uAtmoAmbient.w);
      vec3 atmo = exp(-uAtmoExtinction.rgb * depth);
      float mu = dot(dir, uAtmoSun);
      float g = uAtmoG;
      float hgBase = 1.0 + g * g - 2.0 * g * mu;
      float hg = (1.0 - g * g) / max(4.0 * 3.14159265 * hgBase * sqrt(hgBase), 0.001);
      float ray = 3.0 / (16.0 * 3.14159265) * (1.0 + mu * mu);
      vec3 scattered = clamp(uAtmoRayleigh.rgb * ray + uAtmoAmbient.rgb + uAtmoMie.rgb * hg, 0.0, 255.0);
      c = c * atmo + scattered * (1.0 - atmo);
    }
    float covered = uVfRange.y > 0.0 ? min(dist, uVfRange.y) : 0.0;
    float rest = dist - covered;
    float density = fogLayerDensity(uFogLayer0, eye.y + dir.y * covered, d.y * (rest / max(dist, 1e-4))) +
      fogLayerDensity(uFogLayer1, eye.y + dir.y * covered, d.y * (rest / max(dist, 1e-4)));
    float t = max(clamp(exp2(-density * rest), 0.0, 1.0), uFogColor.w);
    float beforeStart = clamp((uFogRange.x - dist) * uFogRange.y, 0.0, 1.0);
    float pastCutoff = clamp((dist - uFogRange.z) * uFogRange.w, 0.0, 1.0);
    t = clamp(t + beforeStart + pastCutoff, 0.0, 1.0);
    float towardLight = clamp(dot(dir, uFogDirVec.xyz), 0.0, 1.0);
    float dirDepth = density * max(rest - uFogDirVec.w, 0.0);
    vec3 dirInsc = uFogDirCol.rgb * (
      pow(towardLight, max(uFogDirCol.w, 0.1)) *
      (1.0 - clamp(exp2(-dirDepth), 0.0, 1.0)) *
      (1.0 - pastCutoff)
    );
    c = c * t + uFogColor.rgb * (1.0 - t) + dirInsc;
    vec4 vf = volumetricFog(eye, dir, dist, sunVisFog);
    return c * vf.a + vf.rgb;
  }
  vec3 applyFog(vec3 c, vec3 eye, vec3 p) {
    return applyFogWithShadow(c, eye, p, 1.0);
  }
  float atmoRaySphere(vec3 origin, vec3 dir, float radius) {
    float b = dot(origin, dir);
    float c = dot(origin, origin) - radius * radius;
    float disc = b * b - c;
    if (disc < 0.0) return -1.0;
    float s = sqrt(disc);
    float nearT = -b - s;
    float farT = -b + s;
    return nearT >= 0.0 ? nearT : (farT >= 0.0 ? farT : -1.0);
  }
  void atmoSampleMedium(vec3 p, out vec3 ray, out vec3 mie, out vec3 scat, out vec3 ext) {
    float h = max(length(p) - uSkyPlanet.x, 0.0);
    float dR = exp(-h / max(uSkyRayleigh.w, 1e-3));
    float dM = exp(-h / max(uSkyMieScat.w, 1e-3));
    float dO = clamp(uSkyOzoneTent.x * (1.0 - abs(h - uSkyOzone.w) / max(uSkyOzoneTent.y, 0.01)), 0.0, 1.0);
    ray = uSkyRayleigh.rgb * dR;
    mie = uSkyMieScat.rgb * dM;
    scat = ray + mie;
    ext = ray + uSkyMieExt * dM + uSkyOzone.rgb * dO;
  }
  vec3 atmoSkyRadiance(vec3 uDir, int steps) {
    // Physically based spherical-shell Hillaire atmosphere (atmosphere-shader.ts) in Unity coords.
    float bottomR = uSkyPlanet.x;
    float topR = uSkyPlanet.y;
    vec3 origin = vec3(0.0, bottomR + max(uEye.y * 0.001, 0.001), 0.0);
    float start = 0.0;
    if (length(origin) > topR) {
      float enter = atmoRaySphere(origin, uDir, topR);
      if (enter < 0.0) return vec3(0.0);
      start = enter;
    }
    float ground = atmoRaySphere(origin, uDir, bottomR);
    float top = atmoRaySphere(origin + uDir * (start + 1e-4), uDir, topR);
    float endT = start + max(top, 0.0);
    if (ground >= 0.0) endT = min(endT, ground);
    if (endT <= start) return vec3(0.0);

    float cosTheta = dot(uDir, uSkySunUnity);
    float phaseR = (3.0 / (16.0 * 3.14159265)) * (1.0 + cosTheta * cosTheta);
    float g = uSkyPlanet.z;
    float k = 1.0 + g * g - 2.0 * g * cosTheta;
    float phaseM = (1.0 - g * g) / max(4.0 * 3.14159265 * k * sqrt(k), 1e-5);
    float dt = (endT - start) / float(steps);
    vec3 throughput = vec3(1.0);
    vec3 radiance = vec3(0.0);
    for (int s = 0; s < 20; s++) {
      if (s >= steps) break;
      vec3 p = origin + uDir * (start + (float(s) + 0.3) * dt);
      vec3 ray, mie, scat, ext;
      atmoSampleMedium(p, ray, mie, scat, ext);
      vec3 stepT = exp(-ext * dt);
      vec3 sunTrans = vec3(0.0);
      if (atmoRaySphere(p, uSkySunUnity, bottomR) < 0.0) {
        float lTop = max(atmoRaySphere(p, uSkySunUnity, topR), 0.0);
        float lDt = lTop * 0.25;
        vec3 opt = vec3(0.0);
        for (int j = 0; j < 4; j++) {
          vec3 sr, sm, ss, se;
          atmoSampleMedium(p + uSkySunUnity * ((float(j) + 0.5) * lDt), sr, sm, ss, se);
          opt += se * lDt;
        }
        sunTrans = exp(-opt);
      }
      vec3 single = (ray * phaseR + mie * phaseM) * sunTrans;
      float cosSunZen = dot(normalize(p), uSkySunUnity);
      vec3 multiApprox = scat * (0.079577 * uSkyPlanet.w * clamp(cosSunZen * 0.5 + 0.5, 0.04, 1.0)) * exp(-ext * max(topR - length(p), 0.0) * 0.35);
      vec3 src = single + multiApprox;
      radiance += throughput * (src - src * stepT) / max(ext, vec3(1e-6));
      throughput *= stepT;
    }
    return radiance * uSkyIllum * clamp(1.0 + uDir.y * 10.0, 0.0, 1.0);
  }
  vec3 skyColor(vec3 dir) {
    if (uSkyPlanet.y > uSkyPlanet.x) {
      return atmoSkyRadiance(vec3(-dir.x, dir.y, dir.z), 8);
    }
    float up = clamp(dir.y, -1.0, 1.0);
    vec3 zenith = vec3(0.10, 0.22, 0.48);
    vec3 sky = mix(uFogColor.rgb, zenith, pow(max(up, 0.0), 0.55));
    sky = mix(sky, uFogColor.rgb * 0.55, clamp(-up * 4.0, 0.0, 1.0));
    float sun = max(dot(dir, uSun), 0.0);
    sky += vec3(1.0, 0.9, 0.75) * (pow(sun, 900.0) * 40.0 + pow(sun, 12.0) * 0.35);
    return sky;
  }`;

  // PRESENTATION ONLY: shared by cargo and its transparent band. The
  // recipe supplies the speed and the direction of each vertical rail.
  const VERTICAL_RAIL = `
  float railHeight(float timeSec) {
    float span = aM2.w - aM1.w;
    if (span == 0.0 || aM0.w <= 0.0) return aM3.y;
    float phase = (aM3.y - aM1.w) / span + timeSec * aM0.w / abs(span);
    return aM1.w + span * fract(phase);
  }`;

  const VS = `#version 300 es
  precision highp float;
  precision highp int;
  layout(location=0) in vec3 aPos;
  layout(location=1) in vec3 aNormal;
  layout(location=2) in vec2 aUv;
  layout(location=3) in vec4 aM0;
  layout(location=4) in vec4 aM1;
  layout(location=5) in vec4 aM2;
  layout(location=6) in vec4 aM3;
  layout(location=8) in vec2 aUv1;
  layout(location=9) in float aRigidPart;
  layout(location=11) in vec4 aJoints;
  layout(location=12) in vec4 aWeights;
  layout(location=13) in vec4 aNpcTangent;
  layout(location=14) in vec3 aOutlineNormal;
  uniform bool uArmIdle;
  uniform mat4 uArms[96]; // limbs (1..6), fingers (7..36), legs (37..42), head/spine (43..44), actor cloth/corrective helpers (45..96)
  uniform mat4 uNpcBody;
  uniform vec4 uPartA;
  uniform vec4 uPartB;
  uniform mat4 uView;
  uniform mat4 uProj;
  uniform vec3 uEye;
  uniform int uLook;
  uniform int uOutlinePass;
  uniform vec4 uOutlineParams; // width, offsetZ, useMask, useAverageNormal
  uniform vec2 uViewport;
  uniform sampler2D uOutlineMask;
  uniform vec4 uST;
  uniform vec4 uBeamCone;
  uniform vec4 uBeamDir;
  uniform vec4 uBeamFalloff;
  // x: 0=off, 1=modular Z-up A-pose arm-drop + idle, 2=posed Y-up idle; y: timeSec; z: phase; w: height.
  // Modes 1-2 retarget NPCs, 3 moves cargo, 4 spins a rigid local Z axis.
  uniform vec4 uNpcAnim;
  uniform int uAvatar;
  // Camera-centred terrain heightfield (R32F, viewer frame, -1e4 = no terrain):
  // minX, minZ, 1 / cell, enabled. Sampled per vertex for _TERRAIN_BLEND.
  uniform highp sampler2D uTerrainHt;
  uniform vec4 uTerrainHtRect;
  out vec3 vWorld;
  out vec3 vNormal;
  out vec4 vNpcTangent;
  out vec2 vUv;
  out vec2 vUv1;
  out vec3 vObjPos;
  out float vDepth;
  out float vBelow;
  out float vTerrainH;
  out vec3 vBeamSkewed;
  out vec4 vBeamCam;
  ${VERTICAL_RAIL}
  void main() {
    mat4 m = mat4(vec4(aM0.xyz, 0.0), vec4(aM1.xyz, 0.0), vec4(aM2.xyz, 0.0), vec4(aM3.xyz, 1.0));
    vec3 localPos = aPos;
    vec3 localNorm = aNormal;
    vec3 localOutlineN = (uOutlineParams.w > 0.5 && dot(aOutlineNormal, aOutlineNormal) > 0.25)
      ? aOutlineNormal
      : aNormal;
    vec3 localT = aNpcTangent.xyz;
    if (aRigidPart > 0.5) {
      vec4 pose = aRigidPart < 1.5 ? uPartA : uPartB;
      float c = cos(pose.w), s = sin(pose.w);
      mat2 spin = mat2(c, -s, s, c);
      localPos.xz = spin * localPos.xz;
      localPos += pose.xyz;
      localNorm.xz = spin * localNorm.xz;
    }
    if (uNpcAnim.x > 3.5) {
      float c = cos(uNpcAnim.y), s = sin(uNpcAnim.y);
      mat2 turn = mat2(c, s, -s, c);
      localPos.xy = turn * localPos.xy;
      localNorm.xy = turn * localNorm.xy;
    } else if (uNpcAnim.x > 2.5) {
      m[3].y = railHeight(uNpcAnim.y);
    } else if (uNpcAnim.x > 0.5) {
      bool isZUp = uNpcAnim.x < 1.5;
      float H = max(uNpcAnim.w, 0.8);
      float sc = H / 1.72;
      float t = uNpcAnim.y;
      float ph = uNpcAnim.z;
      float h = isZUp ? localPos.z : localPos.y;
      // Per-vertex bone indices are one-based. Untracked bones retain their
      // share of the bind pose. Zero weights also cover unskinned accessories.
      if (uArmIdle) {
        float weight = dot(aWeights, vec4(1.0));
        // Rigid accessories and the unassigned weight of a skinned vertex
        // both follow the sampled body, including crouches and forward lean.
        mat4 pose = uNpcBody;
        if (weight > 0.0) {
          ivec4 joint = max(ivec4(aJoints) - 1, ivec4(0));
          pose = (aWeights.x * uArms[joint.x] + aWeights.y * uArms[joint.y]
                     + aWeights.z * uArms[joint.z] + aWeights.w * uArms[joint.w]) / max(1.0, weight)
                     + uNpcBody * max(0.0, 1.0 - weight);
        }
        vec3 p = isZUp ? vec3(localPos.x, localPos.z, -localPos.y) : localPos;
        vec3 n = isZUp ? vec3(localNorm.x, localNorm.z, -localNorm.y) : localNorm;
        vec3 on = isZUp ? vec3(localOutlineN.x, localOutlineN.z, -localOutlineN.y) : localOutlineN;
        p = (pose * vec4(p, 1.0)).xyz;
        n = mat3(pose) * n;
        on = mat3(pose) * on;
        vec3 tRig = mat3(pose) * (isZUp ? vec3(localT.x, localT.z, -localT.y) : localT);
        localT = isZUp ? vec3(tRig.x, -tRig.z, tRig.y) : tRig;
        localPos = isZUp ? vec3(p.x, -p.z, p.y) : p;
        localNorm = isZUp ? vec3(n.x, -n.z, n.y) : n;
        localOutlineN = isZUp ? vec3(on.x, -on.z, on.y) : on;
      } else if (isZUp && uAvatar == 0) {
        float ax = abs(localPos.x);
        float sgn = localPos.x >= 0.0 ? 1.0 : -1.0;
        float armW = smoothstep(0.145 * sc, 0.255 * sc, ax)
                   * smoothstep(0.42 * H, 0.52 * H, h)
                   * (1.0 - smoothstep(0.84 * H, 0.90 * H, h));
        if (armW > 0.001) {
          float ang = (0.48 + sin(t * 1.15 + ph) * 0.028) * armW;
          float ca = cos(ang), sa = sin(ang);
          float px = sgn * 0.16 * sc;
          float pz = 0.81 * H;
          float dx = localPos.x - px;
          float dz = localPos.z - pz;
          // Rotate arm inward/downward toward torso
          float nx = dx * ca + sgn * dz * sa;
          float nz = -sgn * dx * sa + dz * ca;
          localPos.x = px + nx;
          localPos.z = pz + nz;
          // Slight natural forward elbow curve
          localPos.y -= smoothstep(0.24 * sc, 0.52 * sc, ax) * 0.045 * sc * armW;
          float nnx = localNorm.x * ca + sgn * localNorm.z * sa;
          float nnz = -sgn * localNorm.x * sa + localNorm.z * ca;
          localNorm.x = nnx;
          localNorm.z = nnz;
          float onx = localOutlineN.x * ca + sgn * localOutlineN.z * sa;
          float onz = -sgn * localOutlineN.x * sa + localOutlineN.z * ca;
          localOutlineN.x = onx;
          localOutlineN.z = onz;
          float tnx = localT.x * ca + sgn * localT.z * sa;
          float tnz = -sgn * localT.x * sa + localT.z * ca;
          localT.x = tnx;
          localT.z = tnz;
        }
      }
      // Never add procedural motion to a sampled clip or a fixed stand-in.
      if (!uArmIdle && t >= 0.0) {
        float breath = sin(t * (1.48 + 0.16 * sin(ph)) + ph) * 0.004 * smoothstep(0.55 * H, 0.82 * H, h);
        float sway = sin(t * 0.72 + ph * 1.3) * 0.006 * smoothstep(0.12 * H, 0.86 * H, h);
        localPos.x += sway;
        if (isZUp) {
          localPos.z += breath;
          localPos.y -= breath * 0.6;
        } else {
          localPos.y += breath;
          localPos.z += breath * 0.6;
        }
        float headW = smoothstep(0.83 * H, 0.89 * H, h);
        if (headW > 0.001) {
          float hy = sin(t * 0.42 + ph * 2.1) * 0.14 * headW;
          float cy = cos(hy), sy = sin(hy);
          if (isZUp) {
            vec2 pxy = vec2(localPos.x * cy - localPos.y * sy, localPos.x * sy + localPos.y * cy);
            localPos.xy = pxy;
            localNorm.xy = vec2(localNorm.x * cy - localNorm.y * sy, localNorm.x * sy + localNorm.y * cy);
            localOutlineN.xy = vec2(localOutlineN.x * cy - localOutlineN.y * sy, localOutlineN.x * sy + localOutlineN.y * cy);
            localT.xy = vec2(localT.x * cy - localT.y * sy, localT.x * sy + localT.y * cy);
          } else {
            vec2 pxz = vec2(localPos.x * cy + localPos.z * sy, -localPos.x * sy + localPos.z * cy);
            localPos.xz = pxz;
            localNorm.xz = vec2(localNorm.x * cy + localNorm.z * sy, -localNorm.x * sy + localNorm.z * cy);
            localOutlineN.xz = vec2(localOutlineN.x * cy + localOutlineN.z * sy, -localOutlineN.x * sy + localOutlineN.z * cy);
            localT.xz = vec2(localT.x * cy + localT.z * sy, -localT.x * sy + localT.z * cy);
          }
        }
      }
    }
    vBeamSkewed = vec3(0.0);
    vBeamCam = vec4(0.0);
    if (uLook == 5) {
      float rMax = max(max(uBeamCone.x, uBeamCone.y), 1e-6);
      vec3 bScale = vec3(rMax, rMax, uBeamFalloff.z);
      vec3 uPos = vec3(-aPos.x, aPos.y, aPos.z);
      float bz = uPos.z * uPos.z;
      float dzSafe = abs(uBeamDir.z) > 1e-5 ? uBeamDir.z : 1e-5;
      vec2 bxy = (uPos.xy * mix(uBeamCone.x, uBeamCone.y, bz)) / bScale.x;
      bxy += (uBeamDir.xy * (bz * bScale.z)) / (bScale.xy * dzSafe);
      vec3 uDef = vec3(bxy, bz);
      localPos = vec3(-uDef.x, uDef.y, uDef.z);
      vBeamSkewed = uDef * bScale;
      vec3 camObjMir = inverse(mat3(m)) * (uEye - aM3.xyz);
      vec3 camSkew = vec3(-camObjMir.x, camObjMir.y, camObjMir.z) * bScale;
      vBeamCam = vec4(camSkew.xy - uBeamDir.xy * (camSkew.z / dzSafe), camSkew.z, length(aM3.xyz - uEye));
    }
    vec4 w = m * vec4(localPos, 1.0);
    vWorld = w.xyz;
    vObjPos = localPos;
    // Height below the object origin in units of its Y scale (mist top fade).
    vBelow = (aM3.y - w.y) / max(length(aM1.xyz), 1e-6);
    vTerrainH = aM0.w > 100.0
      ? (w.y - ((aM0.w - 10000.0) + aM1.w * (w.x - aM3.x) + aM2.w * (w.z - aM3.z)))
      : 1e5;
    // _TERRAIN_BLEND compares against the terrain height under each point; the
    // per-instance plane above is only the fallback outside the heightfield.
    if (aM0.w > 100.0 && uTerrainHtRect.w > 0.5) {
      ivec2 tsz = textureSize(uTerrainHt, 0);
      vec2 tc = (w.xz - uTerrainHtRect.xy) * uTerrainHtRect.z - 0.5;
      if (tc.x >= 0.0 && tc.y >= 0.0 && tc.x < float(tsz.x - 1) && tc.y < float(tsz.y - 1)) {
        ivec2 i0 = ivec2(floor(tc));
        vec2 f = tc - vec2(i0);
        float h00 = texelFetch(uTerrainHt, i0, 0).r;
        float h10 = texelFetch(uTerrainHt, i0 + ivec2(1, 0), 0).r;
        float h01 = texelFetch(uTerrainHt, i0 + ivec2(0, 1), 0).r;
        float h11 = texelFetch(uTerrainHt, i0 + ivec2(1, 1), 0).r;
        if (min(min(h00, h10), min(h01, h11)) > -9000.0) {
          vTerrainH = w.y - mix(mix(h00, h10, f.x), mix(h01, h11, f.x), f.y);
        }
      }
    }
    vNormal = mat3(m) * localNorm;
    vNpcTangent = vec4(mat3(m) * localT, aNpcTangent.w);
    vUv = aUv;
    vUv1 = aUv1;
    vec4 v = uView * w;
    vDepth = -v.z;
    vec4 clipPos = uProj * v;
    if (uOutlinePass == 1) {
      vec3 outN = normalize(mat3(m) * localOutlineN);
      vec3 normalVS = mat3(uView) * outN;
      vec2 maskSample = uOutlineParams.z > 0.5
        ? textureLod(uOutlineMask, aUv * uST.xy + uST.zw, 0.0).rg
        : vec2(1.0);
      vec2 projN = vec2(uProj[0][0] * normalVS.x, uProj[1][1] * normalVS.y);
      float pLen = length(projN);
      projN = pLen > 1e-6 ? (projN / pLen) : vec2(0.0);
      float halfFov = max(atan(1.0 / max(abs(uProj[1][1]), 1e-5)), 1e-5);
      float widthScale = (0.39269909 / halfFov) * uOutlineParams.x;
      float depthFade = clamp(clipPos.w * halfFov * 4.5836625, 0.0, 1.0);
      vec2 vp = max(uViewport, vec2(1.0));
      vec2 off = depthFade * widthScale * projN * vec2(vp.y / vp.x, 1.0) * 0.005;
      vec2 minOff = min(1.5707964 / halfFov, max(clipPos.w, 0.0)) / vp;
      vec2 sgn = pLen > 1e-6 ? vec2(off.x >= 0.0 ? 1.0 : -1.0, off.y >= 0.0 ? 1.0 : -1.0) : vec2(0.0);
      clipPos.xy += sgn * max(abs(off), minOff) * maskSample.r;
      float depthOff = 0.1 * uOutlineParams.y * maskSample.g;
      if (abs(depthOff) > 1e-6) {
        vec4 shiftedClip = uProj * vec4(v.xy, v.z - depthOff, 1.0);
        clipPos.z = clipPos.w * shiftedClip.z / max(abs(shiftedClip.w), 1e-8);
      }
    }
    gl_Position = clipPos;
  }`;

  const FS = `#version 300 es
  precision highp float;
  precision highp int;
  in vec3 vWorld;
  in vec3 vNormal;
  in vec4 vNpcTangent;
  in vec2 vUv;
  in vec2 vUv1;
  in vec3 vObjPos;
  in float vDepth;
  in float vBelow;
  in float vTerrainH;
  in vec3 vBeamSkewed;
  in vec4 vBeamCam;
  // Per-slot exported UV1 selection (1 detail, 2 layer mask, 4 triMask, 8 emissive); 0 keeps UV0.
  uniform int uUv1Mask;
  vec2 slotUv(int bit) { return (uUv1Mask & bit) != 0 ? vUv1 : vUv; }
  uniform sampler2D uBase;
  uniform sampler2D uMro;
  uniform sampler2D uNormalMap;
  uniform sampler2D uEmissive;
  uniform sampler2D uParallaxMap;
  // Terrain close-up layers (noclip render/terrain/terrain.wgsl detail_surface).
  uniform highp sampler2DArray uLayerAlb;
  uniform highp sampler2DArray uLayerNrm;
  uniform sampler2D uControl;
  uniform sampler2D uTint;
  uniform highp uvec4 uCliffIdx[64]; // _C cliff index: 32 x 32 layer ordinals (2 m), 4 per u32, rows along +Z
  uniform int uHasCliff;
  uniform int uDetail;
  uniform highp uvec4 uCells[16];
  uniform vec4 uTileMin;
  uniform vec4 uLayerA[24];
  uniform vec4 uLayerB[24];
  uniform vec4 uLayerC[24];
  uniform vec4 uLayerD[24];
  uniform vec4 uLayerE[24];
  // Sun shadow map: two square layers side by side (near, far), compared in
  // hardware; see shadowLayers() for the fit (after endfield-noclip
  // render/shadows/shadow-map.ts).
  uniform highp sampler2DShadow uShadowMap;
  // Baked irradiance volume, coarsest level only (after endfield-noclip frame.wgsl
  // ambient_irradiance): A = L0 rgb, B = three slabs (R, G, B) of L1 directions.
  uniform highp sampler3D uIvA;
  uniform highp sampler3D uIvB;
  uniform vec4 uIvMin;   // xyz Unity-frame min corner (probe centre), w = 1 when loaded
  uniform vec4 uIvDims;  // xyz probe counts, w = spacing (m)
  uniform vec4 uIvDef[3]; // _IVDefaultSHAr/g/b: (L1 xyz in Unity frame, L0)
  // Finer IV levels 1 (2 m probes) and 0 (0.5 m probes) as camera-centred
  // clipmaps filled from published cells: same A/B layout, G-slab alpha =
  // probe present (missing probes fall back to the coarser level).
  uniform highp sampler3D uIvF1A;
  uniform highp sampler3D uIvF1B;
  uniform vec4 uIvF1Min;  // xyz Unity-frame first probe of the region, w = 1 when active
  uniform vec4 uIvF1Dims; // xyz probe counts, w = spacing
  uniform highp sampler3D uIvF0A;
  uniform highp sampler3D uIvF0B;
  uniform vec4 uIvF0Min;
  uniform vec4 uIvF0Dims;
  uniform mat4 uShadowMat0;
  uniform mat4 uShadowMat1;
  uniform vec4 uShadowInfo; // x on, y near texel (m), z far texel (m), w far fade start (m)
  uniform int uShadowPass;
  uniform int uHas; // 1 base, 2 mro, 4 normal, 8 emissive, 16 parallax, 32 baseSlot, 64 detail, 128 triMask, 256 layer, 512 layerMask/eroDetail, 1024 baseHeightMap, 2048 diffuse ramp, 4096 specular ramp
  const int FACE_MAPS = 8192 | 16384; // uMro SDF lightmap, uEmissive feature mask
  const int FACE_HIGHLIGHT = 65536; // uTint when no cloud or triplanar mask is bound
  const int SKIN_LUT = 32768; // uControl flattened colour lookup
  const int IRIS_MATCAP = 131072; // uMro iris MatCap texture
  const int HAIR_BROW_MASK = 262144; // uEmissive _HairBrowMask texture
  uniform int uLook; // 0 lit, 1 mist, 2 unlit, 3 water, 4 erosion
  uniform int uLayout;
  uniform int uBlend; // 0 opaque, 1 alpha test, 2 alpha, 3 premultiplied, 4 additive
  uniform vec4 uBaseColor; // linear
  uniform vec3 uEmissiveColor; // HDR linear, pre-exposed
  uniform vec3 uEmissiveColG;
  uniform vec3 uEmissiveColB;
  uniform vec3 uEmissiveColA;
  uniform float uIgnorePostExp;
  uniform ivec2 uEmission; // source (0 none, 1 map, 2 mask), mask channel
  uniform float uAlbedoAffect;
  uniform vec4 uLitFresnelCol; // linear HDR rgb, alpha
  uniform vec4 uLitFresnelParams; // bias, power, flip, affectOpacity (power <= 0 => off)
  uniform vec4 uLitSubsurface; // hue, sat, val, indirect (w < 0 => off)
  uniform vec3 uParallaxBright; // HDR linear, x _ParallaxIntensity
  uniform vec3 uParallaxDark;
  uniform vec4 uParallaxParams; // tilling, fresnel power, mean pulse, mask channel (-1 = off)
  uniform vec4 uST;
  uniform vec4 uNormalST;
  uniform vec4 uDetailST;
  uniform vec4 uDetailParams; // mode, maskMode, normalIntensity, pbrIntensity
  uniform vec4 uDetailFade; // falloffStart, falloffEnd, brighterScale, 0
  uniform vec4 uDetailOverlay; // linear rgb, cover
  uniform vec4 uTriMaskST;
  uniform vec4 uTriAlb[3]; // R, G, B linear rgb + alpha strength
  uniform vec3 uTriRough;
  uniform vec3 uTriMetal;
  uniform vec3 uTriScale;
  uniform vec3 uTriOffset;
  uniform ivec2 uLayerCfg; // source (0 top, 1 maskMap, 2 bumpA, 3 baseA, 4 normalA, 5 full), uvType
  uniform vec4 uLayerST;
  uniform vec3 uLayerTop; // withBump, threshold, smoothness
  uniform vec2 uLayerHeight; // on, transition
  uniform vec4 uLayerTint; // linear rgb * brighter, saturation
  uniform vec4 uLayerBlend; // blendMode, addIntensity, metalFromAlpha, metallic
  uniform vec4 uLayerNormal; // bumpScale, baseNormalInt, aoStrength, aoType
  uniform vec4 uLayerMossA; // coreDarkness, edgeBrightness, edgeShadowRange, edgeShadowOffset
  uniform vec4 uLayerMossB; // edgeShadowIntensity, darkPower, brightPower, normalStrength
  uniform vec4 uTerrainBlend; // factor (0=off), falloff, heightOffset, normalFactor
  uniform vec4 uTerrainTint; // level primary terrain linear rgb + roughness
  uniform vec4 uFolA; // kind (0 none, 1 grass, 2 leaf), bendUp, twoSidedNormal, transmission
  uniform vec3 uFolAo; // start, invRange, strength
  uniform vec4 uFolSun; // start, invRange, strength, diffVertNormal
  uniform vec2 uFolMask; // maskDiff, maskTrans
  uniform vec4 uFolBlendA; // linear rgb, strength
  uniform vec3 uFolBlendB; // normalAdd, normalPower, vertNormal
  uniform vec3 uEroMetalColor;
  uniform vec4 uEroScales; // normalScale, detailNormalScale, occlusionStrength, metallicOffset
  uniform vec3 uEroNoiseTint;
  uniform vec3 uEroNoiseAlphaTint;
  uniform vec4 uEroNoise; // depth, min, emissiveStrength, fadeDistance
  uniform vec3 uEroFlowTop;
  uniform vec3 uEroFlowBottom;
  uniform vec4 uEroFlow; // tiling, noiseStrength, colorOffset, colorStrength
  uniform vec2 uEroFlow2; // emissiveStrength, roughness
  vec3 reorientNormal(vec3 baseN, vec3 flippedDet) {
    vec3 b = baseN + vec3(0.0, 0.0, 1.0);
    return b * (dot(b, flippedDet) / max(1e-5, b.z)) - flippedDet;
  }
  uniform float uBrighter;
  uniform float uTintCover;
  uniform float uMetallic;
  uniform vec2 uRoughness;
  uniform float uOcclusion; // _OcclusionStrength: map occlusion = mix(1, map, strength)
  uniform float uNormalScale;
  uniform float uSpecBumpScale; // negative when there is no split BA normal
  uniform float uClip;
  uniform int uClipChannel;
  uniform vec4 uMist; // alpha intensity, noise intensity, top fade contrast, top fade offset
  uniform vec4 uMistFade; // distance start/end, near start/end
  // noclip looks/effects/mist.ts rows: card (useWind, wind noise intensity,
  // wind noise contrast, wind speed), wind (scale u, v, dir x, dir y),
  // light (lit, light factor, time, -), indirect colour, fresnel (on,
  // intensity, contrast, flip), noise texture _ST.
  uniform vec4 uMistCard;
  // Water flow/caustics: A (useFlowMap, has flow map, mapSize, has caustic map),
  // B (centre x, centre z, foamOpacity, foamShapeOffset), C (causticTilling,
  // causticOpacity, causticDistort, foamFadeDistance), D foam colour, E flow dir.
  uniform vec4 uWaterA;
  uniform vec4 uWaterB;
  uniform vec4 uWaterC;
  uniform vec3 uWaterD;
  uniform vec2 uWaterE;
  // Wave normals: F (normalTilling, normalScale, largeTilling, largeScale),
  // G (flowFullCycle, flowFullCycleLarge, distanceFade, distanceNormalMinStrength),
  // H (has wave texture, largeWaveInvDir, roughness, foamRoughness).
  uniform vec4 uWaterF;
  uniform vec4 uWaterG;
  uniform vec4 uWaterH;
  // noclip water.wgsl wave_normal: rg tangent xy scaled, z from the unscaled xy.
  vec3 waveNormal(vec2 rg, float strength) {
    vec2 xy = rg * 2.0 - 1.0;
    return vec3(xy * strength, sqrt(max(0.0, 1.0 - dot(xy, xy))));
  }
  // noclip wave_taps: two cycle-offset phases of the flow-advected sample.
  vec2 waveTaps(vec2 p, vec2 dir, float cycle) {
    float pa = 0.0;
    float pb = 0.5;
    float wa = 1.0 - abs(1.0 - 2.0 * pa);
    float wb = 1.0 - abs(1.0 - 2.0 * pb);
    vec2 a = texture(uNormalMap, p - dir * pa * cycle).rg;
    vec2 b = texture(uNormalMap, p - dir * pb * cycle + 0.5).rg;
    return (a * wa + b * wb) / max(wa + wb, 1e-4);
  }
  uniform vec4 uCloudLo; // HGRP/CloudCard: shadows rgb, w = on
  uniform vec3 uCloudHi;
  uniform vec4 uMistWind;
  uniform vec4 uMistLight;
  uniform vec3 uMistIndirect;
  uniform vec4 uMistFresnel;
  uniform vec4 uMistNoiseST;
  uniform int uAvatar;
  uniform vec3 uAvatarBase;
  uniform vec3 uAvatarTint;
  uniform vec3 uAvatarAdd;
  uniform bool uTextile;
  uniform bool uCrewLighting;
  uniform mat4 uView;
  uniform vec4 uStrands; // two shifts, secondary range, edge exponent
  uniform vec3 uStrandControls; // direction X, intensity, anisotropy
  uniform vec3 uStrandColor;
  uniform float uClothIridescence;
  uniform vec3 uSkinRim;
  uniform vec4 uFaceParams; // grazing scales, highlight UV shift
  uniform mat3 uNpcRenderer; // renderer right, up and forward in viewer space
  uniform vec3 uIrisTint;
  uniform vec3 uIrisHighlight;
  uniform vec3 uIrisScatter;
  uniform vec4 uIrisMatcap;
  uniform vec2 uIrisParams; // matcapNormalScale, parallaxScale
  uniform int uOutlinePass;
  uniform vec2 uOutlineColor; // brightness, saturation
  uniform float uDrawUnderBrow;
  uniform float uHairUnderBrow;
  uniform vec4 uSilkEdge;
  uniform vec3 uSilkDry;
  uniform vec4 uSilkParams; // enabled, minAffect, maxAffect, anisoDir
  uniform vec3 uSilkSpec; // specFalloff, specInt, specValue
  uniform vec4 uNprShadow; // x: shadowBrt, y: shadowSat, z: partKind (0 cloth, 1 face/skin, 2 hair, 3 iris), w: specScale
  uniform int uMode; // 0 shaded, 1 tier, 2 normals, 3 albedo, 4 lod
  uniform vec3 uTierColor;
  uniform vec3 uSunIlluminance;
  uniform vec3 uSkyL0;
  uniform vec3 uSkyL1;
  // Sky ambient SH packed as noclip derive.ts shaderSh (Unity ShadeSH9 vectors,
  // already scaled by indirectDiffuseFactor); uIndirect.y = indirectSpecularFactor.
  uniform vec4 uSh[7];
  uniform vec4 uIndirect;
// rain wetness after endfield-noclip environment/wetness.ts: (wetness, base porosity,
// porosity factor, range), (far factor, far wetness, sheltered wetness, vertical wetness)
uniform vec4 uWetA;
uniform vec4 uWetB;
  uniform vec4 uShadowCfg; // x: csmIntensity, y: disableCsmBlendFactor, z: csmSimulatedAttenuation, w: cloudShadowMode (0 off, 1 uTint, 2 uEmissive)
  uniform vec4 uCloudShA;  // xyz: center (Unity), w: scale
  uniform vec4 uCloudShB;  // xy: start/end, z: farScale, w: alpha
  uniform vec3 uCloudShProj;
  uniform vec3 uSceneDepthCfg; // x: hasOpaqueDepth (on uMro), y: proj[10], z: proj[14]
  uniform vec4 uBeamColor;
  uniform vec4 uBeamCone;
  uniform vec4 uBeamDir;
  uniform vec4 uBeamFalloff;
  // x: 0=off, 1=modular Z-up A-pose arm-drop + idle, 2=posed Y-up idle; y: timeSec; z: phase; w: height.
  // Modes 1-2 are stylized presentation only (no recovered animation clip); mode 3 is binary spline travel.
  uniform vec4 uNpcAnim;
  uniform vec4 uBeamAlpha;
  uniform vec4 uBeamGlare;
  uniform vec4 uBeamFade;
  uniform vec4 uBeamClip;
  uniform vec4 uBeamPlane;
  uniform vec4 uBeamTilt;
  uniform int uLightCount;
  uniform vec4 uLightPos[20];
  uniform vec4 uLightCol[20];
  uniform vec4 uLightDir[20];
  uniform vec4 uLightPrm[20];
  uniform vec4 uLightExt[20];
  uniform vec4 uLightBox0[20];
  uniform vec4 uLightBox1[20];
  uniform vec4 uLightBox2[20];
  layout(location=0) out vec4 outColor;
  layout(location=1) out vec4 outGbuf;
  vec2 octEncode(vec3 v) {
    vec2 p = v.xy / max(abs(v.x) + abs(v.y) + abs(v.z), 1e-6);
    if (v.z < 0.0) {
      p = (1.0 - abs(p.yx)) * vec2(p.x >= 0.0 ? 1.0 : -1.0, p.y >= 0.0 ? 1.0 : -1.0);
    }
    return p * 0.5 + 0.5;
  }
  float sampleOpaqueLinearDepth() {
    float d = texelFetch(uMro, ivec2(gl_FragCoord.xy), 0).r;
    return uSceneDepthCfg.z / ((d * 2.0 - 1.0) + uSceneDepthCfg.y);
  }
  vec3 ambientProbe(vec3 n) {
    vec4 n1 = vec4(n, 1.0);
    vec3 c = vec3(dot(uSh[0], n1), dot(uSh[1], n1), dot(uSh[2], n1));
    vec4 b = n.xyzz * n.yzzx;
    c += vec3(dot(uSh[3], b), dot(uSh[4], b), dot(uSh[5], b));
    c += uSh[6].xyz * (n.x * n.x - n.y * n.y);
    return max(c, vec3(0.0));
  }
  // noclip frame.wgsl ambient_irradiance with one static level: the probes' L1
  // SH scaled by indirectDiffuseFactor, plus _IVDefaultSH where the probes are
  // invalid (open to the sky) or the point is outside the volume. Without a
  // volume it falls back to ambientProbe (the phase sky SH).
  vec4 ivSh[3];
  float ivVal;
  float ivPres;
  void ivFetch(highp sampler3D ta, highp sampler3D tb, vec3 g, vec3 dims) {
    vec3 uvw = (clamp(g, vec3(0.0), dims - 1.0) + 0.5) / dims;
    vec3 l0 = texture(ta, uvw).rgb;
    float v = (clamp(g.y, 0.0, dims.y - 1.0) + 0.5) / (3.0 * dims.y);
    vec4 br = texture(tb, vec3(uvw.x, v, uvw.z));
    vec4 bg = texture(tb, vec3(uvw.x, v + 1.0 / 3.0, uvw.z));
    vec4 bb = texture(tb, vec3(uvw.x, v + 2.0 / 3.0, uvw.z));
    ivSh[0] = vec4((br.xyz * 4.0 - 2.0) * l0.x, l0.x);
    ivSh[1] = vec4((bg.xyz * 4.0 - 2.0) * l0.y, l0.y);
    ivSh[2] = vec4((bb.xyz * 4.0 - 2.0) * l0.z, l0.z);
    ivVal = br.w;
    ivPres = bg.w;
  }
  // A finer level replaces the coarser result where its probes exist (the
  // filtered presence), fading out over 4 probes at the clipmap edge, like
  // noclip's per-level fallback to the next coarser clipmap.
  void ivBlendFine(highp sampler3D ta, highp sampler3D tb, vec3 p, vec4 mn, vec4 dims,
                   inout vec4 sr, inout vec4 sg, inout vec4 sb, inout float validity) {
    vec3 g = (p - mn.xyz) / dims.w;
    vec3 e = min(g, dims.xyz - 1.0 - g);
    float w = clamp(min(e.x, min(e.y, e.z)) * 0.25, 0.0, 1.0);
    if (w <= 0.0) return;
    ivFetch(ta, tb, g, dims.xyz);
    float keep = 1.0 - w * ivPres;
    sr = ivSh[0] * w + sr * keep;
    sg = ivSh[1] * w + sg * keep;
    sb = ivSh[2] * w + sb * keep;
    validity = ivVal * w + validity * keep;
  }

  // EndfieldCharacterSkinRecovered's signed face-ramp input.
  float faceRamp(vec3 light, vec3 normal, vec2 uv, float feature, vec3 camera, out vec3 faceNormal) {
    vec3 right = uNpcRenderer[0], up = uNpcRenderer[1], ahead = uNpcRenderer[2];
    vec3 local = normalize(vec3(dot(light, right), 0.00006103515625, dot(light, ahead)));
    bool side = local.x > 0.0;
    vec2 coord = vec2(side ? uv.x : 1.0 - uv.x, uv.y);
    vec2 edge = 0.5 / vec2(textureSize(uMro, 0));
    vec3 sdf = textureLod(uMro, clamp(coord, edge, 1.0 - edge), 0.0).rgb;
    float x = (1.0 - 2.0 * sdf.b) * (side ? -1.0 : 1.0);
    vec3 flatN = normalize(right * x + up * 0.00006103515625 + ahead * (1.0 - abs(x)));
    faceNormal = normalize(mix(flatN, normal, feature));
    vec2 lightXZ = light.xz * inversesqrt(max(dot(light.xz,light.xz),1e-8));
    vec2 camXZ = camera.xz * inversesqrt(max(dot(camera.xz,camera.xz),1e-8));
    float back = clamp(-dot(lightXZ, camXZ), 0.0, 1.0) * max(-local.z, 0.0);
    float halfWrap = 0.5 * (local.z + 0.5 * back * (1.0 - local.z*local.z));
    float cut = 2.0 * clamp(0.5 - halfWrap, 0.001, 0.999);
    float band = smoothstep(max(cut - 1.0, 0.0), min(cut, 1.0), (sdf.r + sdf.g) * 0.5);
    return mix((band + ceil(halfWrap) * halfWrap) * 2.0 - 1.0, dot(normal, light), feature);
  }

  vec3 safeUnit(vec3 x) { return x * inversesqrt(max(dot(x,x), 1e-12)); }

  // CharacterNPR uses the scene light for its ramps. The map walk's draw
  // constants have the light-direction override and NPR range bias disabled.
  float wrappedCharacterLight(vec3 n, vec3 light, vec3 camera) {
    float facing = clamp(-dot(safeUnit(vec3(light.xz, 0.0)), safeUnit(vec3(camera.xz, 0.0))), 0.0, 1.0);
    float fade = smoothstep(0.0, 1.0, 2.0 * (0.75 - abs(camera.y)));
    float d = dot(n, light);
    return d + facing * fade * 0.5 * (1.0 - d*d);
  }

  vec3 specRampAt(vec2 uv) {
    vec2 edge = 0.5 / vec2(textureSize(uControl, 0));
    return textureLod(uControl, clamp(uv, edge, 1.0-edge), 0.0).rgb;
  }

  // Shared Skin and Cloth half vector and isotropic direct lobe.
  float characterGgx(vec3 n, vec3 v, vec3 light, vec3 camera, float visibility,
                     float raw, float iridescence, out float rampU) {
    camera.y = mix(0.5, light.y, visibility);
    vec3 h = safeUnit(light * visibility + safeUnit(camera) * 2.0 + v * (2.0 + visibility));
    float nh = dot(n, h), nv = clamp(dot(n,v), 0.0, 1.0);
    float a = max(raw*raw, 0.0078125), a2 = a*a;
    float d = (nh*a2 - nh)*nh + 1.0;
    float distribution = d*d == a2 ? 1.0 : a2 / max(d*d, 1e-12);
    rampU = mix(distribution * (a2 + 1e-4), nv*nv, iridescence);
    return clamp(distribution * 0.5 / (nv*2.0 + a + 1e-4) - 0.00006103515625, 0.0, 20.0);
  }

  // Lab CharacterHairRecovered, unshifted stroke texture variant. The
  // exported tangent sign already accounts for the reflected viewer frame.
  vec3 hairHighlight(vec3 n, vec3 v, vec3 light, vec3 tangent, float metal, float mask, float smoothness) {
    vec3 right = uNpcRenderer[0], up = uNpcRenderer[1], front = uNpcRenderer[2];
    vec3 direction = safeUnit(right * uStrandControls.x + up);
    vec3 bitangent = mix(-cross(n,direction), tangent, metal);
    vec3 basis = -mix(1.0, -vNpcTangent.w, metal) * cross(n,bitangent);
    vec3 vp = vec3(dot(v,right),dot(v,front),0.0);
    vec3 np = vec3(dot(n,right),dot(n,front),0.0);
    float facing = clamp(dot(safeUnit(vp),safeUnit(np)), 0.0, 1.0);
    float edge = uStrands.w > 0.0 ? pow(facing, uStrands.w) : 1.0;
    vec3 projected = right*vp.x + up*light.y + front*vp.y;
    vec3 h = safeUnit(safeUnit(light + 2.0*projected) + v);
    float t1 = dot(safeUnit(basis + n*(2.0*uStrands.x-1.0)), h);
    float t2 = dot(safeUnit(basis + n*(2.0*uStrands.y-1.0)), h);
    float first = clamp(pow(sqrt(max(1.0-t1*t1, 1e-8)), 200.0) * mask, 0.0, 1.0);
    vec3 strand = edge * first * specRampAt(vec2(first, t1 > 0.0 ? edge*edge : 0.0));
    float second = pow(sqrt(max(1.0-t2*t2, 1e-8)), floor(max(1.0-uStrands.z, 0.0)*200.0));
    vec3 tint = edge * second * smoothness * uStrandColor;
    float peak = max(max(strand.r, strand.g), strand.b);
    return (0.04 * mask * strand * (uStrandControls.y * 5.0) + tint * (1.0-peak))
           * clamp(uStrandControls.z, 0.0, 1.0);
  }

  vec3 ambientIrradiance(vec3 world, vec3 nView, out vec3 keyDir) {
    keyDir = vec3(0.0, 1.0, 0.0);
    if (uIvMin.w < 0.5) return ambientProbe(nView);
    vec3 n = vec3(-nView.x, nView.y, nView.z);           // viewer frame -> Unity frame
    vec3 p = vec3(-world.x, world.y, world.z) + n * 0.25;
    vec3 g = (p - uIvMin.xyz) / uIvDims.w;               // probe-grid coordinates
    vec3 d = max(max(-g, g - (uIvDims.xyz - 1.0)), vec3(0.0));
    float outside = clamp(max(d.x, max(d.y, d.z)) * 0.25, 0.0, 1.0);
    ivFetch(uIvA, uIvB, g, uIvDims.xyz);
    float w = 1.0 - outside;
    vec4 sr = ivSh[0] * w;
    vec4 sg = ivSh[1] * w;
    vec4 sb = ivSh[2] * w;
    float validity = ivVal * w + outside;
    if (uIvF1Min.w > 0.5) ivBlendFine(uIvF1A, uIvF1B, p, uIvF1Min, uIvF1Dims, sr, sg, sb, validity);
    if (uIvF0Min.w > 0.5) ivBlendFine(uIvF0A, uIvF0B, p, uIvF0Min, uIvF0Dims, sr, sg, sb, validity);
    sr *= uIndirect.x;
    sg *= uIndirect.x;
    sb *= uIndirect.x;
    float valid = clamp(validity * 2.0 - 1.0, 0.0, 1.0);
    float band = valid - outside;
    float fallback = (valid + outside) * 0.5;
    vec4 sh[3] = vec4[3](sr, sg, sb);
    vec3 c;
    vec3 lumaDir = vec3(0.0);
    const vec3 luma = vec3(0.2126, 0.7152, 0.0722);
    for (int i = 0; i < 3; i++) {
      vec4 dd = uIvDef[i];
      vec4 comb = sh[i] + vec4(dd.x * fallback, dd.y * fallback + dd.w * band * 0.5,
                               dd.z * fallback, dd.w * fallback + dd.y * band * 0.375);
      c[i] = max(dot(comb.xyz, n) + comb.w, 0.0);
      lumaDir += luma[i] * comb.xyz;
    }
    // CharacterNPR uses the luminance-weighted L1 direction, folded upward.
    // Convert Unity X back to viewer space only after combining the channels.
    if (uLayout == 4 && dot(lumaDir, lumaDir) > 1e-8)
      keyDir = normalize(vec3(-lumaDir.x, abs(lumaDir.y), lumaDir.z));
    return c;
  }
  // noclip frame.wgsl reflection_normalisation: scale the sky reflection by the
  // local diffuse irradiance against the sky SH luminance, so sheltered points
  // (low irradiance) do not reflect the open sky. p = Rec.709 luminance of the
  // L1 sky SH (uSh rows 0-2, already in the viewer frame).
  float reflectionNormalisation(vec3 irr, vec3 n) {
    float d = dot(irr, vec3(0.2126, 0.7152, 0.0722));
    vec4 luma = uSh[0] * 0.2126 + uSh[1] * 0.7152 + uSh[2] * 0.0722;
    float p = max(1e-4, max(0.0, dot(luma, vec4(n, 1.0))));
    return (2.0 * clamp(d / p, 0.0, 1.0) + d) / (2.0 + p);
  }
  // noclip post/composite.wgsl multi_bounce (Jimenez GTAO multi-bounce fit).
  float multiBounce(float ao, float lum) {
    float a = 2.0404 * lum - 0.3324;
    float b = -4.7951 * lum + 0.6417;
    float c = 2.7552 * lum + 0.6903;
    return max(ao, ((a * ao + b) * ao + c) * ao);
  }
  // Karis analytic environment BRDF (noclip frame.wgsl environment_brdf_terms).
  vec2 envBrdf(float rough, float nv) {
    vec4 r = rough * vec4(-1.0, -0.0275, -0.572, 0.022) + vec4(1.0, 0.0425, 1.04, -0.04);
    float a004 = min(r.x * r.x, exp2(-9.28 * nv)) * r.x + r.y;
    return vec2(-1.04, 1.04) * a004 + r.zw;
  }
  ${COMMON}

  // Lab EndfieldCharacterRecoveredCommon: a 32-cube in blue-slice order.
  // The lookup coordinates are sRGB. The sampled shadow colour is linear.
  vec3 skinShadow(vec3 albedo) {
    vec3 coord = clamp(toSrgb(albedo), 0.0, 1.0) * 31.0;
    float slice = floor(coord.b);
    vec2 uv = (coord.rg + 0.5) / vec2(1024.0, 32.0);
    vec2 uv0 = uv + vec2(slice / 32.0, 0.0);
    vec2 uv1 = uv + vec2(min(slice + 1.0, 31.0) / 32.0, 0.0);
    return mix(textureLod(uControl, uv0, 0.0).rgb, textureLod(uControl, uv1, 0.0).rgb, fract(coord.b));
  }

  // Shared CharacterNPR diffuse and direct specular terms for the
  // Dijiang walk. The draw constants select neutral ambient tint and unit
  // ambient exposure. The separate screen-space character shadow channel
  // is unavailable here, so use its unoccluded endpoint.
  vec3 crewLighting(vec3 n, vec3 v, vec3 camera, vec2 uv, vec3 mask,
                    vec3 base, vec4 ramp, vec3 shadow, float visibility, float rough,
                    bool face, bool cloth, float surfaceMask, float metal, vec3 specColor) {
    const vec3 Y = vec3(0.2126, 0.7152, 0.0722);
    float diffuseScale = 0.96 * (1.0 - metal);
    vec3 albedo = diffuseScale * base;
    float viewState = surfaceMask;
    if (face) {
      vec3 cameraPlane = safeUnit(vec3(dot(camera,uNpcRenderer[0]), dot(camera,uNpcRenderer[2]), 0.0));
      float area = mask.r * mix(clamp(cameraPlane.y + 0.5, 0.0, 1.0), 1.0, mask.g);
      float grazing = 0.85 * (1.0 - clamp(dot(n,v), 0.0, 1.0));
      float rim = clamp(grazing * area * mix(uFaceParams.x,uFaceParams.y,mask.b), 0.0, 1.0);
      albedo *= mix(vec3(1.0), uSkinRim, rim);
    } else if (cloth) {
      // Packed B masks the camera ramp in shade. Base alpha is coverage.
      float edge = 0.5 / float(textureSize(uParallaxMap, 0).x);
      float coord = clamp(0.5 + 0.5 * dot(n,camera), edge, 1.0-edge);
      viewState *= textureLod(uParallaxMap, vec2(coord, 0.5), 0.0).a;
    }
    vec3 scaled = shadow * (diffuseScale * 0.7);
    vec3 dark = scaled * 0.65;
    dark = mix(vec3(dot(dark,Y)), dark, 1.2);
    float weight = min(surfaceMask,ramp.a);
    vec3 rampBase = mix(mix(dark,scaled,min(viewState + ramp.a,1.0)), albedo, weight);
    float chroma = max(max(ramp.r,ramp.g),ramp.b) - min(min(ramp.r,ramp.g),ramp.b);
    vec3 tinted = rampBase * mix(vec3(1.0), ramp.rgb, chroma);
    tinted *= clamp(dot(rampBase,Y) / max(dot(tinted,Y),0.001), 0.0, 1.5);
    vec3 fallback = mix(scaled, mix(vec3(dot(albedo,Y)),albedo,1.2), viewState);
    vec3 diffuse = mix(fallback,tinted,visibility);

    // LightExtensions.GetCharacterLightColorAndIntensity, gameplay branch.
    float peak = max(uSunIlluminance.r,max(uSunIlluminance.g,uSunIlluminance.b));
    float raw = peak / 3.14159265;
    float intensity = mix(clamp(raw,0.75,1.25), raw, 0.25);
    vec3 sun = uSunIlluminance * (intensity / max(peak,1e-6));
    // The skin programs flatten the ambient normal into XZ (a tiny Y
    // prevents a zero length). Cloth retains the bumped normal. Using the
    // upward palm normal here adds a second highlight to resting hands.
    float ambientY = cloth ? n.y : 0.0;
    float ambient = 1.0 + 0.6 * clamp(ambientY + 0.15,0.0,1.0);
    vec3 energy = vec3(ambient) + visibility * mix(vec3(dot(sun,Y)),sun,weight);
    float state = mix(viewState, weight, visibility);
    float specEnergy = mix(0.7,1.0,state) * (0.5 + 0.5*state);
    float rampU;
    float ggx = characterGgx(n,v,uSun,camera,visibility,rough,cloth ? uClothIridescence : 0.0,rampU);
    vec3 specular = ggx * specColor;
    if (cloth) specular *= specRampAt(vec2(rampU,(1.0-metal)*rough));
    if (face && (uHas & FACE_HIGHLIGHT) != 0) {
      vec2 shift = vec2(dot(v,uNpcRenderer[0]),dot(v,uNpcRenderer[1])) * uFaceParams.zw;
      specular += texture(uTint, uv + shift).rgb;
    }
    return energy * (diffuse + specEnergy * specular);
  }

  float fadeRange(vec2 range, float depth) {
    float span = abs(range.y - range.x) < 1e-4 ? 1e-4 : range.y - range.x;
    return clamp((depth - range.x) / span, 0.0, 1.0);
  }

  float shadowLayer(mat4 m, vec3 p, float layer) {
    vec4 c = m * vec4(p, 1.0);
    vec3 q = c.xyz * 0.5 + 0.5;
    if (any(lessThan(q.xy, vec2(0.002))) || any(greaterThan(q.xy, vec2(0.998))) || q.z >= 1.0) return -1.0;
    vec2 size = vec2(textureSize(uShadowMap, 0));
    vec2 texel = 1.0 / size;
    vec2 uv = vec2((q.x + layer) * 0.5, q.y);
    float sum = 0.0;
    for (int y = -1; y <= 1; y++) {
      for (int x = -1; x <= 1; x++) {
        sum += texture(uShadowMap, vec3(uv + vec2(float(x), float(y)) * texel, q.z));
      }
    }
    return sum / 9.0;
  }
  float evalCloudShadow(vec3 worldPos) {
    if (uShadowCfg.w < 0.5 || uMode != 0) return 1.0;
    vec3 uW = vec3(-worldPos.x, worldPos.y, worldPos.z);
    vec3 diff = uW - uCloudShA.xyz;
    vec3 proj = diff + uCloudShProj * diff.y;
    vec2 uv = proj.xz * uCloudShA.w;
    float nearC = uShadowCfg.w < 1.5 ? textureLod(uTint, uv, 0.0).r : textureLod(uEmissive, uv, 0.0).r;
    float farC = uShadowCfg.w < 1.5 ? textureLod(uTint, uv * uCloudShB.z, 0.0).r : textureLod(uEmissive, uv * uCloudShB.z, 0.0).r;
    float t = clamp((length(diff.xz) - uCloudShB.x) / max(uCloudShB.y - uCloudShB.x, 1e-4), 0.0, 1.0);
    float cloud = mix(nearC, farC, t * t * (3.0 - 2.0 * t));
    return mix(1.0, cloud, uCloudShB.w);
  }
  // 1 lit, 0 in shadow; normal offset by 1.5 texels against acne, combined with shadowConfig & cloudShadow.
  float sunShadow(vec3 gn) {
    if (uMode != 0) return 1.0;
    float cld = evalCloudShadow(vWorld);
    if (uShadowCfg.y >= 0.995) {
      return mix(1.0, uShadowCfg.z, uShadowCfg.x);
    }
    float raw = 1.0;
    if (uShadowInfo.x >= 0.5) {
      float near = shadowLayer(uShadowMat0, vWorld + gn * uShadowInfo.y * 1.5, 0.0);
      if (near >= 0.0) {
        raw = near;
      } else {
        float far = shadowLayer(uShadowMat1, vWorld + gn * uShadowInfo.z * 1.5, 1.0);
        if (far >= 0.0) {
          float d = length(vWorld - uEye);
          raw = mix(far, 1.0, smoothstep(uShadowInfo.w, uShadowInfo.w * 1.25, d));
        }
      }
    }
    float blended = mix(raw * cld, uShadowCfg.z, uShadowCfg.y);
    return mix(1.0, min(1.0, blended), uShadowCfg.x);
  }
  float pointShadowTap(vec3 p) {
    vec4 c0 = uShadowMat0 * vec4(p, 1.0);
    vec3 q0 = c0.xyz * 0.5 + 0.5;
    if (all(greaterThan(q0.xy, vec2(0.004))) && all(lessThan(q0.xy, vec2(0.996))) && q0.z < 1.0) {
      return texture(uShadowMap, vec3(q0.x * 0.5, q0.y, q0.z));
    }
    vec4 c1 = uShadowMat1 * vec4(p, 1.0);
    vec3 q1 = c1.xyz * 0.5 + 0.5;
    if (all(greaterThan(q1.xy, vec2(0.004))) && all(lessThan(q1.xy, vec2(0.996))) && q1.z < 1.0) {
      return texture(uShadowMap, vec3((q1.x + 1.0) * 0.5, q1.y, q1.z));
    }
    return 1.0;
  }
  float fogShadowVis(vec3 eye, vec3 p) {
    if (uMode != 0 || uVfRange.y <= 0.0) return 1.0;
    if (uShadowCfg.y >= 0.995) return mix(1.0, uShadowCfg.z, uShadowCfg.x);
    if (uShadowInfo.x < 0.5) return evalCloudShadow(p);
    vec3 d = p - eye;
    float dist = length(d);
    float far = min(dist, uVfRange.y);
    float t0 = uVfRange.x + 0.5 / max(uVfRange.z, 1e-3);
    if (far <= t0) return 1.0;
    vec3 dir = d / max(dist, 1e-4);
    float s0 = pointShadowTap(eye + dir * mix(t0, far, 0.22));
    float s1 = pointShadowTap(eye + dir * mix(t0, far, 0.54));
    float s2 = pointShadowTap(eye + dir * mix(t0, far, 0.86));
    float raw = (s0 + s1 + s2) * (1.0 / 3.0) * evalCloudShadow(eye + dir * (far * 0.5));
    return mix(1.0, mix(raw, uShadowCfg.z, uShadowCfg.y), uShadowCfg.x);
  }
  // Exact Endfield local point, spot, tube, and OBB-boxed lights (shaders/local-lights.ts).
  vec3 evalLocalLights(vec3 worldPos, vec3 n, vec3 v, vec3 diffuseAlbedo, vec3 f0, float rough, bool isFol, float folTrans) {
    if (uLightCount <= 0 || uMode != 0) return vec3(0.0);
    float nv = clamp(dot(n, v), 1e-4, 1.0);
    vec3 r = reflect(-v, n);
    vec3 sum = vec3(0.0);
    for (int i = 0; i < 20; i++) {
      if (i >= uLightCount) break;
      vec4 p = uLightPos[i];
      vec3 toLight = p.xyz - worldPos;
      float d2 = dot(toLight, toLight);
      float x = d2 * p.w * p.w;
      if (x >= 1.0) continue;
      vec4 ext = uLightExt[i];
      float box = 1.0;
      if (ext.w > 0.5) {
        vec4 q = vec4(-toLight, 1.0);
        float m = max(abs(dot(uLightBox0[i], q)), max(abs(dot(uLightBox1[i], q)), abs(dot(uLightBox2[i], q))));
        float k = ext.z * 0.5;
        box = 1.0 - clamp((m - (0.5 + k)) / max(0.5 - k, 1e-4), 0.0, 1.0);
        box *= box;
        if (box < 0.001) continue;
      }
      vec4 colK = uLightCol[i];
      vec4 dirC = uLightDir[i];
      vec4 prm = uLightPrm[i];
      bool spot = colK.w < 0.5;
      float tubeLen = spot ? 0.0 : prm.y;
      vec3 segA = vec3(0.0), segB = vec3(0.0);
      float tubeAtt = 1.0;
      if (tubeLen > 0.0) {
        vec3 seg = dirC.xyz * tubeLen;
        segA = toLight - seg * 0.5;
        segB = toLight + seg * 0.5;
        tubeAtt = 1.0 / ((length(segA) * length(segB) + dot(segA, segB)) * 0.5 + 1.0);
      }
      float att = 0.0;
      if (prm.z < 0.0) {
        float win = clamp(1.0 - x * x, 0.0, 1.0);
        att = (tubeLen > 0.0 ? tubeAtt : (1.0 / (d2 + 1.0))) * win * win;
      } else {
        att = tubeAtt * pow(max(1.0 - x, 0.0), prm.z);
      }
      float invDist = inversesqrt(max(d2, 1e-8));
      vec3 l = toLight * invDist;
      if (spot) {
        float cone = clamp((dot(l, -dirC.xyz) - dirC.w) * prm.x, 0.0, 1.0);
        att *= cone * cone;
      }
      att *= box;
      if (att <= 1e-5) continue;
      vec3 lSpec = l;
      float nl = 0.0;
      float norm = 1.0;
      if (tubeLen > 0.0) {
        nl = clamp(0.5 * (dot(n, segA) / max(length(segA), 1e-5) + dot(n, segB) / max(length(segB), 1e-5)), 0.0, 1.0);
        vec3 seg = segB - segA;
        float rDotS = dot(r, seg);
        float t = clamp(dot(segA, r * rDotS - seg) / max(tubeLen * tubeLen - rDotS * rDotS, 1e-6), 0.0, 1.0);
        lSpec = normalize(segA + seg * t);
        float r2 = rough * rough;
        norm = r2 / clamp(r2 + 0.5 * clamp(tubeLen * invDist, 0.0, 1.0), 1e-6, 1.0);
      } else {
        nl = clamp(dot(n, l), 0.0, 1.0);
      }
      if (nl <= 0.0 && !isFol) continue;
      vec3 h = normalize(lSpec + v);
      float nh = clamp(dot(n, h), 0.0, 1.0);
      float vh = clamp(dot(v, h), 0.0, 1.0);
      float a = rough * rough;
      float soft = clamp(prm.w * invDist, 0.0, 1.0);
      if (soft > 0.0) a = clamp(a + (soft * soft) / (3.6 * vh + 0.4), 0.0, 1.0);
      float a2 = a * a;
      float dd = nh * nh * (a2 - 1.0) + 1.0;
      float distTerm = a2 / max(dd * dd, 1e-8);
      float visTerm = 0.5 / (max(nl, 1e-3) * sqrt(nv * nv * (1.0 - a2) + a2) + nv * sqrt(max(nl, 1e-3) * max(nl, 1e-3) * (1.0 - a2) + a2) + 1e-4);
      vec3 f = f0 + (1.0 - f0) * pow(1.0 - vh, 5.0);
      vec3 lobe = min(f * (distTerm * norm * visTerm), vec3(2048.0));
      vec3 spec = clamp(lobe * ext.x, vec3(0.0), vec3(1000.0));
      vec3 contrib = (spec + diffuseAlbedo) * nl;
      if (isFol) {
        contrib += diffuseAlbedo * folTrans * max(0.5 - dot(n, lSpec), 0.0);
      }
      sum += contrib * colK.rgb * att;
    }
    return min(sum, vec3(255.0));
  }
  vec3 evalLocalFogScatter(vec3 eye, vec3 worldPos) {
    if (uLightCount <= 0 || uMode != 0 || uVfRange.y <= 0.0) return vec3(0.0);
    vec3 ray = worldPos - eye;
    float rayLen = length(ray);
    float far = min(rayLen, min(uVfRange.y, 90.0));
    float t0 = uVfRange.x + 0.5 / max(uVfRange.z, 1e-3);
    float span = far - t0;
    if (span <= 0.25) return vec3(0.0);
    vec3 dir = ray / max(rayLen, 1e-4);
    float g = uVfRange.w;
    vec3 acc = vec3(0.0);
    const float taps[3] = float[3](0.22, 0.52, 0.82);
    float dt = span / 3.0;
    for (int s = 0; s < 3; s++) {
      vec3 sp = eye + dir * (t0 + span * taps[s]);
      float sigmaS = 0.5 * uVfAlbedo.w * max(vfDensity(sp.y), 0.0);
      if (sigmaS <= 1e-6) continue;
      for (int i = 0; i < 20; i++) {
        if (i >= uLightCount) break;
        vec4 ext = uLightExt[i];
        if (ext.y <= 0.001) continue;
        vec4 p = uLightPos[i];
        vec3 tl = p.xyz - sp;
        float d2 = dot(tl, tl);
        float x = d2 * p.w * p.w;
        if (x >= 1.0) continue;
        float box = 1.0;
        if (ext.w > 0.5) {
          vec4 q = vec4(-tl, 1.0);
          float m = max(abs(dot(uLightBox0[i], q)), max(abs(dot(uLightBox1[i], q)), abs(dot(uLightBox2[i], q))));
          float k = ext.z * 0.5;
          box = 1.0 - clamp((m - (0.5 + k)) / max(0.5 - k, 1e-4), 0.0, 1.0);
          box *= box;
          if (box < 0.001) continue;
        }
        vec4 colK = uLightCol[i];
        vec4 dirC = uLightDir[i];
        vec4 prm = uLightPrm[i];
        bool spot = colK.w < 0.5;
        float tubeLen = spot ? 0.0 : prm.y;
        float tubeAtt = 1.0;
        if (tubeLen > 0.0) {
          vec3 seg = dirC.xyz * tubeLen;
          vec3 segA = tl - seg * 0.5;
          vec3 segB = tl + seg * 0.5;
          tubeAtt = 1.0 / ((length(segA) * length(segB) + dot(segA, segB)) * 0.5 + 1.0);
        }
        float att = 0.0;
        if (prm.z < 0.0) {
          float win = clamp(1.0 - x * x, 0.0, 1.0);
          att = (tubeLen > 0.0 ? tubeAtt : (1.0 / (d2 + 1.0))) * win * win;
        } else {
          att = tubeAtt * pow(max(1.0 - x, 0.0), prm.z);
        }
        vec3 lDir = tl * inversesqrt(max(d2, 1e-8));
        if (spot) {
          float cone = clamp((dot(lDir, -dirC.xyz) - dirC.w) * prm.x, 0.0, 1.0);
          att *= cone * cone;
        }
        att *= box;
        if (att <= 1e-5) continue;
        float hgBase = 1.0 + g * g - 2.0 * g * dot(dir, lDir);
        float phase = (1.0 - g * g) / max(4.0 * 3.14159265 * hgBase * sqrt(hgBase), 1e-4);
        acc += colK.rgb * (att * ext.y * phase * sigmaS * dt);
      }
    }
    return min(acc * uVfAlbedo.rgb, vec3(16.0));
  }
  void main() {
    outGbuf = vec4(0.0);
    if (uLook == 5) {
      // Hidden/VLB_HGRP_SinglePass volumetric light beam (render/meshes/effects/light-beam.ts)
      if (uMode != 0) discard;
      float cap = vUv.x;
      float outside = vUv.y;
      float dzSafe = abs(uBeamDir.z) > 1e-5 ? uBeamDir.z : 1e-5;
      vec3 local = vec3(vBeamSkewed.xy - uBeamDir.xy * (vBeamSkewed.z / dzSafe), vBeamSkewed.z);
      vec3 viewDir = normalize(local - vBeamCam.xyz);
      float along = abs(vBeamSkewed.z) + vBeamSkewed.x * uBeamTilt.x + vBeamSkewed.y * uBeamTilt.y;
      float visible = 1.0;
      if (uBeamClip.w != 0.0) {
        vec3 uWorld = vec3(-vWorld.x, vWorld.y, vWorld.z);
        float side = clamp((dot(uBeamPlane.xyz, uWorld) + uBeamPlane.w) / max(uBeamTilt.z, 1e-4), 0.0, 1.0);
        visible = mix(1.0, side, uBeamClip.w);
      }
      if (uBeamClip.y > 0.0 && uSceneDepthCfg.x > 0.5) {
        float apexShare = clamp(abs(vBeamSkewed.z) / uBeamClip.y, 0.0, 1.0);
        float distB = mix(uBeamClip.y, uBeamClip.y * apexShare, uBeamClip.z);
        if (distB > 0.0) {
          float sceneZ = sampleOpaqueLinearDepth();
          float blendB = clamp((max(0.0, sceneZ - 0.5) - max(0.0, vDepth - 0.5)) / distB, 0.0, 1.0);
          visible *= mix(1.0, blendB, clamp(apexShare * 100.0, 0.0, 1.0));
        }
      }
      visible *= smoothstep(0.0, 1.0, clamp((abs(vDepth) - 0.5) / max(uBeamClip.x, 1e-4), 0.0, 1.0));
      visible *= (cap - 1e-5 <= uBeamDir.w ? 1.0 : 0.0) * (1.0 - outside * cap);
      vec2 radial = dot(local.xy, local.xy) > 1e-10 ? normalize(local.xy) : vec2(0.0);
      vec3 bNorm = vec3(radial * uBeamCone.z, -uBeamCone.w) * (outside * 2.0 - 1.0);
      vec3 toCam = -viewDir;
      vec3 fromApex = normalize(local + vec3(0.0, 0.0, uBeamGlare.z));
      float align = abs(dot(viewDir, uBeamDir.xyz));
      vec3 across = toCam - fromApex * dot(toCam, fromApex);
      vec3 acrossDir = dot(across, across) > 1e-10 ? normalize(across) : vec3(0.0);
      float fDot = smoothstep(0.0, 1.0, mix(dot(bNorm, acrossDir), dot(bNorm, toCam), align));
      float pwr = mix(uBeamAlpha.w, min(uBeamAlpha.w, 1.5 * (1.0 - mix(uBeamGlare.x, uBeamGlare.y, outside))), align);
      float fres = fDot > 0.0 ? pow(fDot, max(pwr, 1e-3)) : 0.0;
      float surf = mix(mix(fres, 1.001, cap), fres, outside);
      float origDist = vBeamCam.w;
      float dFadeB = clamp((origDist - uBeamFade.x) / (uBeamFade.y - uBeamFade.x), 0.0, 1.0)
        * clamp((origDist - uBeamFade.z) / (uBeamFade.w - uBeamFade.z), 0.0, 1.0);
      float tAlong = abs(uBeamFalloff.y - uBeamFalloff.x) > 1e-5
        ? clamp((along - uBeamFalloff.x) / (uBeamFalloff.y - uBeamFalloff.x), 0.0, 1.0)
        : (along >= uBeamFalloff.x ? 1.0 : 0.0);
      float linAtt = smoothstep(0.0, 1.0, 1.0 - tAlong);
      float quadAtt = (1.0 / (1.0 + 25.0 * tAlong * tAlong)) * (1.0 - smoothstep(0.8, 1.0, tAlong));
      float attB = mix(linAtt, quadAtt, uBeamAlpha.z);
      float startFade = mix(uBeamFalloff.w > 0.0 ? clamp(along / uBeamFalloff.w, 0.0, 1.0) : 1.0, 1.0, cap);
      float facingBack = clamp(1.0 - smoothstep(-1.0, 1.0, viewDir.z), 0.0, 1.0);
      float facingB = mix(facingBack, 1.0 - facingBack, outside);
      float intensity = visible * surf * dFadeB * attB * startFade * facingB;
      float opacity = uBeamColor.a * mix(uBeamAlpha.x, uBeamAlpha.y, outside);
      bool additiveB = uBeamGlare.w >= 0.5;
      float fogMul = (additiveB || uBeamTilt.w > 0.5) ? 1.0 : fogTransmittance(uEye, vWorld);
      vec3 beamHdr = max(uBeamColor.rgb * fogMul, vec3(0.0));
      float outA = clamp(opacity * intensity, 0.0, 1.0);
      if (uHdrPass == 1) {
        outColor = additiveB ? vec4(min(beamHdr * (opacity * intensity), vec3(512.0)), 0.0) : vec4(min(beamHdr * outA, vec3(512.0)), outA);
      } else {
        outColor = additiveB
          ? vec4(toSrgb(acesModified(beamHdr * (opacity * intensity) * uPostExposure)), 0.0)
          : vec4(toSrgb(acesModified(beamHdr * uPostExposure)) * outA, outA);
      }
      return;
    }
    vec2 uv = vUv * uST.xy + uST.zw;
    vec2 sampleUv = uv;
    if (uLayout == 4 && uNprShadow.z == 3.0 && (uHas & IRIS_MATCAP) != 0 && abs(vNpcTangent.w) > 0.5) {
      vec3 eyeN = normalize(vNormal);
      vec3 eyeTRaw = vNpcTangent.xyz - eyeN * dot(eyeN, vNpcTangent.xyz);
      if (dot(eyeTRaw, eyeTRaw) > 1e-8) {
        vec3 eyeT = normalize(eyeTRaw);
        vec3 eyeB = cross(eyeN, eyeT) * sign(vNpcTangent.w);
        vec3 eyeV = normalize(uEye - vWorld);
        vec3 viewTS = vec3(dot(eyeT, eyeV), dot(eyeB, eyeV), dot(eyeN, eyeV));
        float viewInvLen = inversesqrt(max(dot(viewTS, viewTS), 1e-4));
        vec2 cUv = fract(uv) - 0.5;
        float pRaw = clamp((dot(cUv, cUv) - 0.25) * -5.0, 0.0, 1.0);
        float pSmooth = pRaw * pRaw * (3.0 - 2.0 * pRaw);
        sampleUv -= (viewTS.xy * viewInvLen) * vec2(1.0, 0.25) * (uIrisParams.y * pSmooth);
      }
    }
    vec2 uvNorm = vUv * uNormalST.xy + uNormalST.zw;
    vec4 base = vec4(1.0);
    if ((uHas & 1) != 0) {
      base = texture(uBase, sampleUv);
      if (uAvatar == 1) {
        // Ear and tail masks use linear RGBA8 shading and tint weights.
        vec3 avMask = base.rgb;
        // The captured customized hair PS multiplies sRGB-decoded RGB by
        // the two linear tints interpolated with base alpha.
        if (uNprShadow.z == 2.0) base.rgb *= mix(uAvatarAdd, uAvatarBase, base.a);
        else base.rgb = mix(mix(uAvatarBase, uAvatarTint, avMask.g), uAvatarAdd, avMask.b) * avMask.r;
      }
    } else if (uAvatar == 1) {
      base = vec4(uAvatarBase, 1.0);
    } else if ((uHas & 32) != 0) {
      base = vec4(0.46, 0.48, 0.50, 1.0);
    }
    if (uLook == 3) {
      // Water surface (InitChunkData component 30, noclip water.md). Not the
      // game's water shader: a flat mirror of the viewer sky with Schlick
      // fresnel for IOR 1.33 (WaterConfig.waterIOR holds values such as
      // 0.27 and 1.0, so it is not used as a physical IOR), a body colour from WaterConfig absorptionTint2
      // lit by the sky ambient and sun, and a sun glint scaled by specular.
      // uBaseColor = body tint, uMist = (specular, envLightIntensity, IOR, -).
      vec3 wn = vec3(0.0, 1.0, 0.0);
      vec3 wv = normalize(uEye - vWorld);
      if (uWaterH.x > 0.5) {
        // Two wave layers (small + large) reoriented together, after noclip
        // water.wgsl; stand-in texture for both layers (see evidence).
        vec2 wxz = vec2(-vWorld.x, vWorld.z);
        vec4 fl = vec4(0.5, 0.5, 0.0, 1.0);
        if (uWaterA.x > 0.5 && uWaterA.y > 0.5) fl = texture(uBase, (wxz - uWaterB.xy) / max(uWaterA.z, 1.0) + 0.5);
        vec2 fdir = mix(uWaterE, fl.rg, uWaterA.x) * 2.0 - 1.0;
        float nv0 = clamp(abs(wv.y), 0.0, 1.0);
        float wd = length(uEye - vWorld);
        float near = max(0.0, 1.0 - clamp(wd * clamp(1.0 - nv0, 0.0, 1.0) / max(uWaterG.z, 1.0), 0.0, 1.0));
        float amp = fl.a;
        vec3 t = waveNormal(waveTaps(wxz * uWaterF.x, fdir, uWaterG.x), uWaterF.y * near * amp * nv0) + vec3(0.0, 0.0, 1.0);
        vec2 ldir = uWaterH.y > 0.5 ? -fdir : fdir;
        vec3 uu = waveNormal(waveTaps(wxz * uWaterF.z, ldir, uWaterG.y), uWaterF.w * max(uWaterG.w, near)) * vec3(-1.0, -1.0, 1.0);
        vec3 m = normalize(t * dot(t, uu) / t.z - uu);
        // tangent (x,y) -> viewer world (x negated, z), up = y.
        wn = normalize(vec3(-m.x, m.z, m.y));
      }
      float cosV = abs(dot(wn, wv));
      float r0 = (uMist.z - 1.0) / (uMist.z + 1.0);
      r0 *= r0;
      float fres = r0 + (1.0 - r0) * pow(1.0 - cosV, 5.0);
      vec3 refl = skyColor(reflect(-wv, wn));
      vec3 body = uBaseColor.rgb * 0.12 * (max(uSkyL0 + uSkyL1, vec3(0.0)) + uSunIlluminance * max(uSun.y, 0.0) / 3.14159);
      float glint = pow(max(dot(reflect(-wv, wn), uSun), 0.0), 600.0) * uMist.x;
      // Flow map, foam and caustics after noclip water.wgsl (frozen at time 0;
      // no wave normal arrays, no scene depth): foam = flow.b x foamOpacity
      // with the small-wave alpha taken as 0.5; caustics light the water body
      // instead of the ground under it.
      vec2 uxz = vec2(-vWorld.x, vWorld.z);
      vec4 flow = vec4(0.5, 0.5, 0.0, 1.0);
      if (uWaterA.x > 0.5 && uWaterA.y > 0.5) flow = texture(uBase, (uxz - uWaterB.xy) / max(uWaterA.z, 1.0) + 0.5);
      float wdist = length(uEye - vWorld);
      float foam = flow.b * clamp(0.5 - uWaterB.w, 0.0, 1.0) * uWaterB.z
        * (1.0 - clamp(wdist / max(uWaterC.w, 1.0), 0.0, 1.0)) * max(0.5, cosV);
      vec3 caus = vec3(0.0);
      if (uWaterA.w > 0.5 && uWaterC.y > 0.0) {
        float k = 0.02 / max(uWaterC.x, 1e-4);
        vec2 dir = (mix(uWaterE, flow.rg, uWaterA.x) * 2.0 - 1.0) * vec2(1.0, -1.0);
        vec2 distort = dir * uWaterC.z * 20.0 * k * 0.1;
        vec2 p = uxz * uWaterC.x;
        vec3 ca = texture(uParallaxMap, p + distort).rgb;
        vec3 cb = texture(uParallaxMap, p * vec2(1.0, -1.0) - distort).rgb;
        caus = (max(ca, cb) + ca * cb * 100.0) * uWaterC.y * (1.0 - clamp(wdist * 0.02, 0.0, 1.0));
      }
      body *= vec3(1.0) + caus;
      vec3 wc = mix(body, refl * mix(0.6, 1.0, uMist.y), fres) + uSunIlluminance * glint * 0.02;
      vec3 foamLit = clamp(uWaterD * foam, 0.0, 1.0)
        * (max(uSkyL0 + uSkyL1, vec3(0.0)) + uSunIlluminance * max(uSun.y, 0.0) / 3.14159);
      wc = mix(wc, foamLit, clamp(foam, 0.0, 1.0));
      wc = applyFogWithShadow(wc, uEye, vWorld, fogShadowVis(uEye, vWorld));
      outColor = encodeSceneOut(wc, max(mix(0.82, 1.0, fres), clamp(foam, 0.0, 1.0)));
      return;
    }
    if (uLook == 1) {
      // Mist card after noclip effect.wgsl fs_mist_card: wait for _MainTex (uHas & 1)
      // so huge 400m FogSimple quads never flash as opaque blue/purple rectangles while streaming.
      if (uMode != 0 || (uHas & 1) == 0) discard;
      bool hasNoise = (uHas & 16) != 0;
      float noise = hasNoise ? texture(uParallaxMap, vUv * uMistNoiseST.xy + uMistNoiseST.zw).x : 1.0;
      float a = base.r * uBaseColor.a * ((1.0 - uMist.y) + noise * uMist.y);
      vec3 mc = uBaseColor.rgb;
      if (uCloudLo.w > 0.5) {
        a = base.a * uBaseColor.a;
        mc = uBaseColor.rgb * mix(uCloudLo.rgb, uCloudHi, base.r);
      }
      if (uMistLight.x > 0.5) {
        vec3 vn = normalize(vNormal);
        if (dot(vn, uEye - vWorld) < 0.0) vn = -vn;
        float lit = (1.0 - uMistLight.y) + max(dot(vn, uSun), 0.0) * uMistLight.y;
        mc = mix(uMistIndirect, uBaseColor.rgb * uSunIlluminance / 3.14159, lit);
      }
      if (uMistCard.x > 0.0) {
        vec2 wuv = vUv * uMistWind.xy + vec2(-uMistWind.z, uMistWind.w) * (uMistLight.z * uMistCard.w);
        float gust = hasNoise ? texture(uParallaxMap, wuv).x : 1.0;
        float windy = 1.0 - uMistCard.x + ((1.0 - uMistCard.y) + clamp(mix(-uMistCard.z, uMistCard.z + 1.0, gust), 0.0, 1.0) * uMistCard.y) * uMistCard.x;
        mc *= windy;
        a *= windy;
      }
      if (uMistFresnel.x > 0.5) {
        float facing = clamp(abs(dot(normalize(uEye - vWorld), normalize(vNormal))), 0.0, 1.0);
        float fr = mix(1.0, pow(max(abs(mix(1.0 - facing, facing, uMistFresnel.w)), 0.00048828125), uMistFresnel.z), uMistFresnel.y);
        mc *= fr;
        a *= fr;
      }
      if (uMistFade.y > uMistFade.x) a *= fadeRange(uMistFade.xy, vDepth);
      if (uMistFade.w > uMistFade.z) a *= fadeRange(uMistFade.zw, vDepth);
      a *= clamp(vBelow * uMist.z + uMist.w, 0.0, 1.0);
      a = clamp(a * uMist.x, 0.0, 1.0);
      if (uMistLight.w > 0.0) {
        if (uSceneDepthCfg.x > 0.5) {
          // Exact _USE_SOFTBLEND depth fade against blitted opaque scene depth (mist.ts line 154)
          float sceneZ = sampleOpaqueLinearDepth();
          a *= clamp((sceneZ - vDepth) / uMistLight.w, 0.0, 1.0);
        } else {
          float edge = clamp(16.0 * vUv.x * (1.0 - vUv.x) * vUv.y * (1.0 - vUv.y), 0.0, 1.0);
          float lumMc = dot(mc, vec3(0.2126, 0.7152, 0.0722));
          a *= mix(edge, 1.0, clamp(lumMc * 2.5, 0.35, 1.0));
          if (lumMc < 0.25) a = min(a, 0.32);
        }
      }
      float t = fogTransmittance(uEye, vWorld);
      vec3 mistHdr = max(mc, vec3(0.0)) * t;
      if (uHdrPass == 1) {
        outColor = vec4(clamp(mistHdr, vec3(0.0), vec3(512.0)) * a, uBlend == 4 ? 0.0 : a);
      } else {
        outColor = vec4(toSrgb(acesModified(mistHdr * uPostExposure)) * a, uBlend == 4 ? 0.0 : a);
      }
      return;
    }
    vec4 nmTex = vec4(0.5, 0.5, 1.0, 1.0);
    if ((uHas & 4) != 0 && uLook != 4) nmTex = texture(uNormalMap, uvNorm);
    // Close-up terrain detail: world-space derivatives taken here, in uniform
    // control flow, so the triplanar layer reads below can use textureGrad.
    vec3 uw = vec3(-vWorld.x, vWorld.y, vWorld.z);
    vec3 uwdx = dFdx(uw), uwdy = dFdy(uw);
    float browMaskR = (uHas & HAIR_BROW_MASK) != 0 ? texture(uEmissive, uv).r : 1.0;
    float clipValue = uClipChannel == 1 ? nmTex.a : base.a;
    if (uBlend == 1 || (uLayout == 4 && uBlend == 2 && uClip > 0.0)) {
      if (uClipChannel == 1) {
        if ((uHas & 4) == 0 || clipValue < uClip) discard;
      } else {
        if (((uHas & 32) != 0 && (uHas & 1) == 0) || ((uHas & 1) != 0 && clipValue < uClip)) discard;
      }
    }
    if (uOutlinePass == 1 && uDrawUnderBrow >= 0.0 && browMaskR < uDrawUnderBrow) discard;
    if (uShadowPass == 1) { outColor = vec4(0.0); return; }
    vec3 geomN = normalize(vNormal);
    bool isGrass = uFolA.x > 0.5 && uFolA.x < 1.5;
    bool isLeaf = uFolA.x > 1.5;
    bool keepBackNormal = (isLeaf && uFolA.z < 0.5) || (isGrass && uFolA.z < 0.5);
    bool flipBack = !gl_FrontFacing && !keepBackNormal;
    vec3 n = flipBack ? -geomN : geomN;
    vec3 splitN = n;
    bool splitNormal = false;
    vec3 dp1 = dFdx(vWorld), dp2 = dFdy(vWorld);
    vec2 du1 = dFdx(vUv), du2 = dFdy(vUv);
    vec3 tRaw = dp1 * du2.y - dp2 * du1.y;
    vec3 bRaw = dp2 * du1.x - dp1 * du2.x;
    float tbLen = max(length(tRaw), length(bRaw));
    bool hasTangent = tbLen > 1e-8;
    vec3 tNorm = hasTangent ? normalize(tRaw) : vec3(1.0, 0.0, 0.0);
    vec3 bNorm = hasTangent ? normalize(bRaw) : vec3(0.0, 0.0, 1.0);
    if (uLayout == 4 && abs(vNpcTangent.w) > 0.5) {
      // AnimeStudio reflects both tangent X and W on export.
      vec3 t = vNpcTangent.xyz - geomN * dot(geomN, vNpcTangent.xyz);
      if (dot(t,t) > 1e-8) {
        hasTangent = true;
        tNorm = normalize(t);
        bNorm = cross(geomN, tNorm) * sign(vNpcTangent.w);
      }
    }

    // Pre-sample Lit detail & layer textures in uniform control flow when active on meshes.
    bool hasDetail = uDetail == 0 && uLook == 0 && (uHas & 64) != 0;
    vec4 detTex = hasDetail ? texture(uEmissive, slotUv(1) * uDetailST.xy + uDetailST.zw) : vec4(0.5, 0.5, 1.0, 1.0);
    float detailWeight = 0.0;
    if (hasDetail) {
      float dMode = uDetailParams.y;
      float baseA0 = (uHas & 1) != 0 ? base.a : 0.0;
      float dOwn = mix(mix(baseA0, nmTex.b, clamp(dMode - 2.0, 0.0, 1.0)), nmTex.a, clamp(dMode - 3.0, 0.0, 1.0));
      float dSpan = uDetailFade.y - uDetailFade.x;
      float dFadeW = abs(dSpan) > 1e-4 ? clamp((uDetailFade.y - vDepth) / dSpan, 0.0, 1.0) : 1.0;
      detailWeight = mix(mix(1.0, detTex.a, clamp(dMode, 0.0, 1.0)), dOwn, clamp(dMode - 1.0, 0.0, 1.0)) * dFadeW;
    }

    bool layered = uDetail == 0 && uLook == 0 && (uHas & 256) != 0;
    bool topLayer = layered && uLayerCfg.x == 0;
    vec4 layBase = vec4(0.0), layBump = vec4(0.5, 0.5, 1.0, 1.0);
    // HGRP/Lit declares _BaseHeightMap with Unity's built-in "grey" default texture
    // (Texture2D.grayTexture, sRGB 0.5 -> linear 0.21404114 in Linear color space).
    float baseHeight = 0.21404114;
    float rawCover = 0.0, layCover = 0.0;
    float tbWeight = 0.0;
    if (uDetail == 0 && uLook == 0 && uTerrainBlend.x > 0.0 && vTerrainH < 50.0) {
      float hTb = vTerrainH + uTerrainBlend.z;
      tbWeight = pow(clamp(1.0 - max(0.0, hTb) * uTerrainBlend.x, 0.0, 1.0), max(uTerrainBlend.y, 0.05));
    }
    if (layered) {
      // HGRP _LayerBlendUVType (lit.shader b357:198-199): 0 = UV0, 1 = worldXZ,
      // 2 = UV2 (absent on meshes and read by Unity/HGRP as UV0). Fall back to worldXZ only
      // when a mesh carries no UV coordinates at all.
      vec2 lCoord = (uLayerCfg.y == 1 || (!hasTangent && dot(vUv, vUv) < 1e-8))
        ? vec2(-vWorld.x, vWorld.z)
        : vUv;
      vec2 lUv = lCoord * uLayerST.xy + uLayerST.zw;
      layBase = texture(uParallaxMap, lUv);
      layBump = texture(uControl, lUv);
      if ((uHas & 1024) != 0) baseHeight = texture(uEmissive, lUv).r;
      if (!topLayer) {
        int lsrc = uLayerCfg.x;
        float maskR = (uHas & 512) != 0 ? texture(uEmissive, slotUv(2)).r : 0.0;
        float baseA0 = (uHas & 1) != 0 ? base.a : 0.0;
        float normA0 = (uHas & 4) != 0 ? nmTex.a : 0.0;
        rawCover = lsrc == 1 ? maskR : lsrc == 2 ? layBump.a : lsrc == 3 ? baseA0 : lsrc == 4 ? normA0 : 1.0;
        float cv = clamp(rawCover, 0.0, 1.0);
        if (uLayerHeight.x > 0.5) {
          vec2 wts = vec2(1.0 - cv, cv);
          vec2 htsL = wts * vec2(baseHeight, layBase.a);
          vec2 hw = (max(vec2(0.0), htsL + vec2(uLayerHeight.y) - vec2(max(htsL.x, htsL.y))) + vec2(1e-6)) * wts;
          layCover = hw.y / max(1e-6, hw.x + hw.y);
        } else {
          layCover = cv;
        }
      }
    }

    if (uLayout == 3 && (uHas & 4) != 0 && uMode != 1) {
      // Terrain N page (noclip terrain.md): r/g = world normal x/z * 2 - 1 in
      // the Unity frame; the viewer frame negates X.
      vec2 xz = nmTex.rg * 2.0 - 1.0;
      n = normalize(vec3(-xz.x, sqrt(max(1.0 - dot(xz, xz), 0.0)), xz.y));
    }
    float dFade = 0.0, dRough = 1.0, dAo = 1.0, dWet = 0.0;
    vec3 dAlbedo = vec3(0.0);
    if (uDetail == 1 && uMode != 1 && uMode != 4) {
      dFade = 1.0 - smoothstep(220.0, 310.0, length(vWorld - uEye));
      if (dFade > 0.0) {
        vec3 nb = vec3(-n.x, n.y, n.z);
        vec3 ax = pow(abs(nb), vec3(8.0));
        ax /= max(ax.x + ax.y + ax.z, 1e-5);
        vec2 local = uw.xz - uTileMin.xy;
        vec2 cellF = clamp(floor(local / uTileMin.w), vec2(0.0), vec2(7.0));
        vec2 inside = clamp(local / uTileMin.w - cellF, vec2(1.0 / 32.0), vec2(31.0 / 32.0));
        vec2 cuv = (cellF + inside) / 8.0;
        cuv.y = 1.0 - cuv.y;
        vec4 control = texture(uControl, cuv);
        vec4 tint = texture(uTint, vUv);
        int ci = int(cellF.y) * 8 + int(cellF.x);
        uint packedOrd = uCells[ci / 4][ci % 4];
        vec4 w4 = vec4(control.rgb, clamp(1.0 - control.r - control.g - control.b, 0.0, 1.0));
        if (uHasCliff == 1) {
          float cliffW = smoothstep(0.6, 0.85, length(nb.xz));
          if (cliffW > 0.0) {
            ivec2 ct = clamp(ivec2(local / 2.0), ivec2(0), ivec2(31));
            int ti = ct.y * 32 + ct.x;
            uint cOrd = (uCliffIdx[ti >> 4][(ti >> 2) & 3] >> uint(8 * (ti & 3))) & 255u;
            vec4 one = vec4(0.0);
            for (int i = 0; i < 4; i++) {
              if (((packedOrd >> uint(8 * i)) & 255u) == cOrd) { one[i] = 1.0; break; }
            }
            if (one != vec4(0.0)) w4 = mix(w4, one, cliffW);
          }
        }
        vec4 dif[4];
        vec4 nrm[4];
        vec4 hts = vec4(0.0), brd = vec4(0.0);
        for (int i = 0; i < 4; i++) {
          int o = int((packedOrd >> uint(8 * i)) & 255u);
          vec4 A = uLayerA[o];
          vec4 dsum = vec4(0.0), nsum = vec4(0.0);
          if (w4[i] > 0.0) {
            if (ax.y > 0.02) {
              vec2 st = uw.xz * A.x + A.yz;
              dsum += ax.y * textureGrad(uLayerAlb, vec3(st, A.w), uwdx.xz * A.x, uwdy.xz * A.x);
              nsum += ax.y * textureGrad(uLayerNrm, vec3(st, A.w), uwdx.xz * A.x, uwdy.xz * A.x);
            }
            if (ax.x > 0.02) {
              vec2 st = uw.zy * A.x + A.yz;
              dsum += ax.x * textureGrad(uLayerAlb, vec3(st, A.w), uwdx.zy * A.x, uwdy.zy * A.x);
              nsum += ax.x * textureGrad(uLayerNrm, vec3(st, A.w), uwdx.zy * A.x, uwdy.zy * A.x);
            }
            if (ax.z > 0.02) {
              vec2 st = uw.xy * A.x + A.yz;
              dsum += ax.z * textureGrad(uLayerAlb, vec3(st, A.w), uwdx.xy * A.x, uwdy.xy * A.x);
              nsum += ax.z * textureGrad(uLayerNrm, vec3(st, A.w), uwdx.xy * A.x, uwdy.xy * A.x);
            }
          }
          dif[i] = dsum;
          nrm[i] = nsum;
          hts[i] = dsum.a * uLayerC[o].x + uLayerC[o].y;
          brd[i] = max(uLayerB[o].w, 6.103515625e-05);
        }
        vec4 wh = hts * w4;
        float peak = max(max(wh.x, wh.y), max(wh.z, wh.w));
        vec4 raw = (max(vec4(0.0), wh - peak + brd) + 6.103515625e-05) * w4;
        vec4 bl = raw / max(raw.x + raw.y + raw.z + raw.w, 1e-6);
        vec3 mean = vec3(0.0);
        vec3 tNormSum = vec3(0.0);
        float rgh = 0.0, occ = 0.0;
        for (int i = 0; i < 4; i++) {
          int o = int((packedOrd >> uint(8 * i)) & 255u);
          dAlbedo += bl[i] * dif[i].rgb * uLayerB[o].rgb;
          mean += bl[i] * uLayerE[o].rgb;
          vec2 lxy = nrm[i].xy * 2.0 - 1.0;
          float lz = max(6.103515625e-05, sqrt(max(1.0 - clamp(dot(lxy, lxy), 0.0, 1.0), 0.0)));
          tNormSum += bl[i] * vec3(lxy * uLayerE[o].w, lz);
          rgh += bl[i] * (nrm[i].z * uLayerC[o].w + uLayerC[o].z);
          occ += bl[i] * (nrm[i].w * uLayerD[o].x + uLayerD[o].y);
        }
        float t2 = tint.a * tint.a;
        dAlbedo = max(dAlbedo + t2 * t2 * (tint.rgb - mean), vec3(0.0));
        dRough = clamp(rgh, 0.045, 1.0);
        dAo = clamp(occ, 0.0, 1.0);
        float dh = dot(hts, w4);
        vec3 tg = cross(nb, vec3(0.0, 0.0, 1.0));
        tg = dot(tg, tg) > 1e-6 ? normalize(tg) : vec3(1.0, 0.0, 0.0);
        vec3 bt = cross(tg, nb);
        vec3 dn = normalize(tg * tNormSum.x + bt * tNormSum.y + nb * tNormSum.z);
        vec3 un = normalize(mix(nb, dn, dFade));
        float ground = mix(0.5, dh, dFade);
        dWet = clamp((control.a - ground) / 0.46, 0.0, 1.0);
        un = normalize(mix(un, vec3(0.0, 1.0, 0.0), dWet * 0.98));
        n = vec3(-un.x, un.y, un.z);
      }
    } else if (uLook != 4 && (((uHas & 4) != 0 && uLayout != 3) || layered) && uMode != 1) {
      if (hasTangent) {
        vec3 tn = vec3(0.0, 0.0, 1.0);
        if ((uHas & 4) != 0) {
          splitNormal = uLayout == 4 && uSpecBumpScale >= 0.0;
          if (splitNormal) {
            // RG and BA are independent tangent normals on CharacterNPR hair.
            vec2 xy = nmTex.ba * 2.0 - 1.0;
            float z = sqrt(max(1e-8, 1.0 - dot(xy, xy)));
            splitN = normalize((tNorm * xy.x + bNorm * xy.y) * uSpecBumpScale + geomN * z);
          }
          vec2 nm = (uLayout == 0 || (uLayout == 4 && !splitNormal)) ? vec2(nmTex.r * nmTex.a, nmTex.g) : nmTex.rg;
          nm = nm * 2.0 - 1.0;
          nm = mix(nm, vec2(0.0), step(abs(nm), vec2(0.012)));
          if (isGrass) nm = mix(nm, vec2(0.0, 1.0), uFolA.y);
          // HGRP Lit b283:177 reconstructs nz from unscaled decoded xy; _NormalScale scales xy only.
          float nz = max(1e-8, sqrt(max(0.0, 1.0 - clamp(dot(nm, nm), 0.0, 1.0))));
          nm *= uNormalScale;
          tn = vec3(nm, nz);
          if (hasDetail) {
            vec2 dxy = detTex.rg * 2.0 - 1.0;
            dxy = mix(dxy, vec2(0.0), step(abs(dxy), vec2(0.012)));
            float dnz = sqrt(max(0.0, 1.0 - clamp(dot(dxy, dxy), 0.0, 1.0)));
            vec3 detN = vec3(dxy * (detailWeight * uDetailParams.z), dnz) * vec3(-1.0, -1.0, 1.0);
            tn = reorientNormal(tn, detN);
          }
        }
        if (topLayer) {
          vec3 bumpedW = normalize(tNorm * tn.x + bNorm * tn.y + n * tn.z);
          rawCover = clamp((mix(n.y, bumpedW.y, uLayerTop.x) - uLayerTop.y) / uLayerTop.z, 0.0, 1.0);
          if (uLayerHeight.x > 0.5) {
            vec2 wts = vec2(1.0 - rawCover, rawCover);
            vec2 htsL = wts * vec2(baseHeight, layBase.a);
            vec2 hw = (max(vec2(0.0), htsL + vec2(uLayerHeight.y) - vec2(max(htsL.x, htsL.y))) + vec2(1e-6)) * wts;
            layCover = hw.y / max(1e-6, hw.x + hw.y);
          } else {
            layCover = rawCover;
          }
        }
        if (layered) {
          layCover = max(layCover, tbWeight);
          vec2 lxy = layBump.rg * 2.0 - 1.0;
          lxy = mix(lxy, vec2(0.0), step(abs(lxy), vec2(0.012)));
          vec3 ltn = vec3(lxy * uLayerNormal.x, max(1e-5, sqrt(max(0.0, 1.0 - clamp(dot(lxy, lxy), 0.0, 1.0)))));
          vec3 reor = reorientNormal(tn, ltn * vec3(-1.0, -1.0, 1.0));
          tn = mix(tn, mix(ltn, reor, uLayerNormal.y), layCover);
        }
        n = normalize(tNorm * tn.x + bNorm * tn.y + n * tn.z);
      } else if (topLayer) {
        rawCover = clamp((n.y - uLayerTop.y) / uLayerTop.z, 0.0, 1.0);
        if (uLayerHeight.x > 0.5) {
          vec2 wts = vec2(1.0 - rawCover, rawCover);
          vec2 htsL = wts * vec2(baseHeight, layBase.a);
          vec2 hw = (max(vec2(0.0), htsL + vec2(uLayerHeight.y) - vec2(max(htsL.x, htsL.y))) + vec2(1e-6)) * wts;
          layCover = hw.y / max(1e-6, hw.x + hw.y);
        } else {
          layCover = rawCover;
        }
        layCover = max(layCover, tbWeight);
      } else if (layered) {
        layCover = max(layCover, tbWeight);
      }
    }
    if (!layered && tbWeight > 1e-3 && uMode != 1) {
      n = normalize(mix(n, vec3(0.0, 1.0, 0.0), tbWeight * max(uTerrainBlend.w, 0.28)));
    }

    float layerFacing = 0.0, layerEdge = 0.0;
    if (layered) {
      layerFacing = 1.0 - clamp(dot(n, normalize(uEye - vWorld)), 0.0, 1.0);
      float diffE = rawCover - uLayerMossA.w;
      layerEdge = clamp(1.0 - (diffE * diffE) / max(uLayerMossA.z, 1e-4), 0.0, 1.0);
      if (uLayerMossB.w != 0.0) {
        n = normalize(n - vec3(0.0, layerEdge * uLayerMossB.w, 0.0));
      }
    }

    vec3 albedo = vec3(1.0);
    vec3 emissive = vec3(0.0);
    float metal = uMetallic, rough = 0.5, ao = 1.0;
    float specMask = uLayout == 4 ? uNprShadow.w : 1.0;
    float materialShadow = 1.0;
    float silkCov = 0.0;
    float silkAniso = 0.0;
    float alpha = uHairUnderBrow >= 0.0
      ? (browMaskR >= uHairUnderBrow ? 1.0 : base.a * uBaseColor.a)
      : (uBlend >= 2 ? base.a * uBaseColor.a : 1.0);

    if (uLook == 4) {
      // HGRP/Erosion & HGRP/ErosionDynamic (erosion.ts): base/detail normals, MetalMixMap, NoisePatternMap, FlowRampMap, ColorLUTMap.
      bool isDynEro = uST.w > 0.5;
      vec4 eroPack = (uHas & 4) != 0 ? texture(uNormalMap, vUv * uST.x) : vec4(0.5, 0.5, 1.0, 1.0);
      vec4 eroMetal = (uHas & 2) != 0 ? texture(uMro, vUv) : vec4(1.0);
      vec4 eroDet = (uHas & 512) != 0 ? texture(uControl, vUv * uST.y) : vec4(0.5, 0.5, 1.0, 1.0);
      vec3 eroNoiseRgb = (uHas & 16) != 0 ? texture(uParallaxMap, vUv * uST.z).rgb : vec3(0.0);
      float rock = eroMetal.r;
      float metalVal = clamp(1.0 - rock, 0.0, 1.0);
      if (hasTangent && uMode != 1) {
        vec2 bxy = eroPack.rg * 2.0 - 1.0;
        vec2 dxy = vec2(eroDet.r * eroDet.a, eroDet.g) * 2.0 - 1.0;
        vec3 tnRaw = normalize(
          vec3(bxy * uEroScales.x, sqrt(max(0.0, 1.0 - clamp(dot(bxy, bxy), 0.0, 1.0)))) +
          vec3(dxy * uEroScales.y, sqrt(max(0.0, 1.0 - clamp(dot(dxy, dxy), 0.0, 1.0))))
        );
        vec3 tnEro = vec3(tnRaw.x, mix(tnRaw.y, 0.0, metalVal), tnRaw.z);
        n = normalize(tNorm * tnEro.x + bNorm * tnEro.y + n * tnEro.z);
      }
      if (uMode == 2) { outColor = vec4(n * 0.5 + 0.5, 1.0); return; }
      if (uMode == 1 || uMode == 4) {
        float l = 0.55 + 0.45 * max(dot(n, uSun), 0.0);
        outColor = vec4(uTierColor * l, 1.0);
        return;
      }
      vec3 vDir = normalize(uEye - vWorld);
      float eroFade = max(0.001, 1.0 - clamp(length(vWorld - uEye) / max(uEroNoise.w, 0.1), 0.0, 1.0));
      float flowMaskG = isDynEro ? eroMetal.a : eroMetal.g;
      float flowU = vObjPos.y * uEroFlow.x + flowMaskG * uEroFlow.y;
      vec3 ramp = (uHas & 8) != 0 ? textureLod(uEmissive, vec2(flowU, 0.5), 0.0).rgb : vec3(0.0);
      float below = abs(vObjPos.y) > 1e-5 ? clamp(uEroFlow.z / vObjPos.y, 0.0, 1.0) : (uEroFlow.z >= 0.0 ? 1.0 : 0.0);
      below = below * below * (3.0 - 2.0 * below);
      if (isDynEro) {
        vec3 rampGrey = vec3((ramp.r + ramp.g + ramp.b) / 3.0);
        vec3 flowCol = mix(rampGrey, ramp, below) * mix(uEroFlowBottom, uEroFlowTop, 1.0 - below);
        vec3 lut = (uHas & 1) != 0 ? textureLod(uBase, vec2(metalVal, 0.5), 0.0).rgb : vec3(1.0);
        vec3 eroNoiseDyn = mix(eroNoiseRgb * uEroNoiseTint, eroNoiseRgb, metalVal) * (max(dot(n, vDir), uEroNoise.y) * eroFade);
        float nm = rock - 0.2;
        float noiseMask = clamp(nm * nm * nm, 0.0, 1.0);
        albedo = clamp(lut * uBaseColor.rgb + eroNoiseDyn * noiseMask + flowCol * (uEroFlow.w * eroPack.a), 0.0, 1.0);
        rough = clamp(mix(mix(uRoughness.x * eroMetal.a, eroDet.a, uRoughness.y), 0.045, metalVal) - length(flowCol) * uEroFlow2.y, 0.045, 1.0);
        metal = clamp(uMetallic * (metalVal - uEroScales.w), 0.0, 1.0);
        ao = 1.0 - uEroScales.z + eroMetal.g * uEroScales.z;
        emissive = eroNoiseDyn * (uEroNoise.z * noiseMask * 10.0);
      } else {
        vec3 eroNoise = eroNoiseRgb * uEroNoiseTint * (eroPack.a * max(dot(n, vDir), uEroNoise.y) * eroFade);
        vec3 flowCol = ramp * mix(uEroFlowBottom, uEroFlowTop, 1.0 - below);
        albedo = clamp(
          mix(uBaseColor.rgb + eroNoise + uEroNoiseAlphaTint * metalVal, uEroMetalColor, metalVal) +
          flowCol * (uEroFlow.w * eroMetal.b),
          0.0, 1.0
        );
        rough = clamp(mix(mix(uRoughness.x * eroMetal.a, eroDet.a, uRoughness.y), 0.045, metalVal) - length(flowCol) * uEroFlow2.y, 0.045, 1.0);
        metal = clamp(uMetallic * (metalVal - uEroScales.w), 0.0, 1.0);
        ao = 1.0 - uEroScales.z + eroMetal.g * uEroScales.z;
        emissive = eroNoise * uEroNoise.z + flowCol * (uEroFlow2.x * clamp(1.0 - eroMetal.b, 0.0, 1.0));
      }
      if (uMode == 3) {
        outColor = vec4(toSrgb(albedo + emissive), 1.0);
        return;
      }
    } else {
      if (uMode == 2) { outColor = vec4(n * 0.5 + 0.5, 1.0); return; }
      if (uMode == 1 || uMode == 4) {
        float l = 0.55 + 0.45 * max(dot(n, uSun), 0.0);
        outColor = vec4(uTierColor * l, 1.0);
        return;
      }
      // HGRP Lit albedo: mix(saturate(base · _BaseColor · brighter), _BaseColor, tintCover).
      albedo = mix(clamp(base.rgb * uBaseColor.rgb * uBrighter, 0.0, 1.0), uBaseColor.rgb, uTintCover);
      if (uLayout == 4 && uNprShadow.z == 3.0) albedo *= uIrisTint;
      if (uOutlinePass == 1) {
        vec3 scaledOl = albedo * uOutlineColor.x;
        float olLuma = dot(scaledOl, vec3(0.212673, 0.715152, 0.072175));
        vec3 olAlb = max(mix(vec3(olLuma), scaledOl, uOutlineColor.y), vec3(0.0));
        vec3 olKey;
        vec3 olIrr = max(ambientIrradiance(vWorld, geomN, olKey), ambientProbe(geomN) * 0.32 + vec3(0.06));
        float olSun = sunShadow(geomN);
        vec3 olLit = olAlb * (max(olIrr, vec3(0.32, 0.33, 0.35)) + uSunIlluminance * (0.18 * olSun));
        if (uNpcAnim.x > 0.5 && uNpcAnim.x < 2.5) {
          olLit = mix(olLit, max(olLit, (olAlb * 0.52) / max(uPostExposure, 0.05)), 1.0 - clamp(olSun, 0.0, 1.0));
        }
        olLit = applyFogWithShadow(olLit, uEye, vWorld, fogShadowVis(uEye, vWorld)) + evalLocalFogScatter(uEye, vWorld);
        outColor = encodeSceneOut(olLit, 1.0);
        return;
      }
      if (uLayout == 4 && uSilkParams.x > 0.5) {
        // EndfieldCharacterClothRecovered _SILK_STOCKINGS non-advanced branch (dry state).
        silkCov = clamp(base.a + 1.0 - uSilkEdge.a, 0.0, 1.0);
        silkAniso = -mix(uSilkParams.w, 0.5, clamp(base.a * 0.5, 0.0, 1.0));
        float silkNdotV = clamp(dot(n, normalize(uEye - vWorld)), 0.0, 1.0);
        float silkView = min(pow(max(1.05 - silkNdotV, 0.0), 2.0 * silkCov), 1.0);
        float silkAffect = mix(uSilkParams.y, uSilkParams.z, silkView);
        albedo = mix(albedo * uSilkDry, uSilkEdge.rgb, silkAffect);
      }
      if (hasDetail) {
        vec3 dOv = mix(clamp(albedo * uDetailOverlay.rgb * uDetailFade.z, 0.0, 1.0), uDetailOverlay.rgb, uDetailOverlay.a);
        albedo = mix(albedo, dOv, detailWeight * clamp(1.0 - uDetailParams.x, 0.0, 1.0) * (1.0 - detTex.b));
      }
      if (dFade > 0.0) albedo = mix(albedo, dAlbedo, dFade) * mix(1.0, 0.65, dWet);

      float roughTex = 0.5;
      if (uLayout == 4) {
        // CharacterNPR cloth/hair: packed masks replace the scalar fallbacks.
        if ((uHas & 2) != 0) {
          vec4 mg = texture(uMro, uvNorm);
          metal = mg.r;
          specMask = mg.g;
          materialShadow = mg.b;
          roughTex = 1.0 - mg.a;
        } else {
          metal = uMetallic;
          roughTex = 1.0 - uRoughness.y;
        }
        rough = clamp(roughTex, 0.045, 1.0);
      } else if (uLayout == 0) {
        if ((uHas & 2) != 0) {
          // HGRP Lit b283:161 samples _MROMap with uvPbr (_NormalMap_ST), ignoring stale _MROMap_ST.
          vec3 mro = texture(uMro, uvNorm).rgb;
          metal = mro.r;
          roughTex = mro.g;
          ao = mro.b;
        } else {
          metal = uMetallic;
          roughTex = 1.0;
        }
        ao = mix(1.0, ao, uOcclusion);
        rough = clamp(mix(uRoughness.x, uRoughness.y, roughTex), 0.045, 1.0);
      } else {
        if ((uHas & 4) != 0) { roughTex = nmTex.b; ao = nmTex.a; }
        metal = uLayout == 1 ? ((uHas & 1) != 0 ? base.a : uMetallic) : uMetallic;
        ao = mix(1.0, ao, uOcclusion);
        rough = clamp(mix(uRoughness.x, uRoughness.y, roughTex), 0.045, 1.0);
      }

      if (hasDetail) {
        float detPbr = uDetailParams.w * detailWeight;
        rough = clamp(mix(rough, mix(detTex.a, detTex.b, clamp(uDetailParams.x, 0.0, 1.0)), detPbr), 0.045, 1.0);
        ao *= mix(1.0, mix(1.0, detTex.a, clamp(uDetailParams.x, 0.0, 1.0)), detPbr);
      }
      if (uDetail == 0 && (uHas & 128) != 0) {
        vec3 triM = texture(uTint, slotUv(4) * uTriMaskST.xy + uTriMaskST.zw).rgb;
        vec3 mw = clamp(uTriScale * 0.5 + mix(-uTriScale, vec3(1.0), triM + uTriOffset), 0.0, 1.0)
          * vec3(uTriAlb[0].a, uTriAlb[1].a, uTriAlb[2].a);
        // Exact HGRP B -> G -> R tri-channel blend order (surface.ts)
        albedo = mix(albedo, uTriAlb[2].rgb, mw.z);
        rough = clamp(mix(rough, uTriRough.z, mw.z), 0.045, 1.0);
        metal = mix(metal, uTriMetal.z, mw.z);
        albedo = mix(albedo, uTriAlb[1].rgb, mw.y);
        rough = clamp(mix(rough, uTriRough.y, mw.y), 0.045, 1.0);
        metal = mix(metal, uTriMetal.y, mw.y);
        albedo = mix(albedo, uTriAlb[0].rgb, mw.x);
        rough = clamp(mix(rough, uTriRough.x, mw.x), 0.045, 1.0);
        metal = mix(metal, uTriMetal.x, mw.x);
      }
      if (layered) {
        float luma = dot(layBase.rgb, vec3(0.2126, 0.7152, 0.0722));
        vec3 lTinted = mix(vec3(luma), layBase.rgb, uLayerTint.a) * uLayerTint.rgb * (1.0 - layerEdge * uLayerMossB.x);
        float core = mix(1.0 - uLayerMossA.x, 1.0, pow(max(layerFacing, 1e-4), uLayerMossB.y));
        float brt = core + uLayerMossA.y * 2.0 * dot(lTinted, vec3(0.213, 0.715, 0.072));
        float fuzz = mix(core, brt, pow(max(layerFacing, 1e-4), uLayerMossB.z));
        albedo = clamp(
          albedo * (1.0 - layCover * (1.0 - uLayerBlend.x)) +
          lTinted * (fuzz * layCover * mix(1.0, uLayerBlend.y, uLayerBlend.x)),
          0.0, 1.0
        );
        metal = mix(metal, uLayerBlend.z > 0.5 ? layBase.a : uLayerBlend.w, layCover);
        rough = clamp(mix(rough, layBump.b, layCover), 0.045, 1.0);
        ao = mix(ao, uLayerNormal.w > 0.5 ? 1.0 : mix(1.0, layBump.a, uLayerNormal.z), layCover);
      } else if (tbWeight > 1e-3) {
        albedo = mix(albedo, uTerrainTint.rgb, tbWeight);
        rough = clamp(mix(rough, uTerrainTint.w, tbWeight), 0.045, 1.0);
        metal = mix(metal, 0.0, tbWeight);
      }
      if (isLeaf && uFolBlendA.a > 0.001) {
        // HGRP/Foliage/Leaf _BLEND_COLOR (foliage.ts): blossom/leaf petal tinting
        float thin = (uHas & 4) != 0 ? clamp(1.0 - nmTex.a, 0.0, 1.0) : 1.0;
        float up = clamp(mix(n.y, geomN.y, uFolBlendB.z) + 0.5 + uFolBlendB.x, 0.0, 1.0);
        float keep = clamp(pow(max(up, 1e-4), uFolBlendB.y) + 1.0 - clamp(thin * uFolBlendA.a * 10.0, 0.0, 1.0), 0.0, 1.0);
        albedo = clamp(albedo * mix(uFolBlendA.rgb, uBaseColor.rgb, keep), 0.0, 1.0);
      }
      if (isGrass) {
        // HGRP/Foliage/Grass root-to-tip AO (foliage.ts grassSurface)
        float gh = max(vObjPos.y, 0.0);
        ao = 1.0 - uFolAo.z * (1.0 - clamp((gh - uFolAo.x) * uFolAo.y, 0.0, 1.0));
      }

      // Emission (surface.ts: multi-channel _EmissiveMap G/B/A + _IgnorePostExposure)
      vec3 rawEmis = vec3(0.0);
      if (uEmission.x == 1 && (uHas & 8) != 0) {
        vec4 glow = texture(uEmissive, slotUv(8) * uDetailST.xy + uDetailST.zw);
        rawEmis = uEmissiveColor * glow.r + uEmissiveColG * glow.g + uEmissiveColB * glow.b + uEmissiveColA * glow.a;
      } else if (uEmission.x == 2) {
        float c = base.a;
        if (uLayout != 0 && uLayout != 4) c = uEmission.y >= 3 ? nmTex.a : (uEmission.y == 2 ? nmTex.b : base.a);
        else if (uEmission.y >= 3) c = (uHas & 2) != 0 ? texture(uMro, uvNorm).a : 0.0;
        float strength = clamp((c - 0.05) / 0.9, 0.0, 1.0);
        rawEmis = uEmissiveColor * strength;
      }
      float expCancel = uHdrPass == 1 ? mix(1.0, 1.0 / max(uPostExposure, 1e-3), uIgnorePostExp) : 1.0;
      emissive = rawEmis * mix(albedo, vec3(1.0), uAlbedoAffect) * expCancel;
      if (uParallaxParams.w >= 0.0 && !layered) {
        float g = (uHas & 16) != 0 ? texture(uParallaxMap, vUv * uParallaxParams.x).g : 0.0;
        int ch = int(uParallaxParams.w) + 1;
        float m = base.a;
        if (uLayout != 0 && uLayout != 4) m = ch >= 3 ? nmTex.a : (ch == 2 ? nmTex.b : base.a);
        else if (ch >= 3) m = (uHas & 2) != 0 ? texture(uMro, uvNorm).a : 0.0;
        float nvp = max(dot(n, normalize(uEye - vWorld)), 0.0);
        emissive += mix(uParallaxDark, uParallaxBright, g) * m * m * pow(nvp, uParallaxParams.y) * uParallaxParams.z * expCancel;
      }
      if (uLitFresnelParams.y > 0.0) {
        float fDot = abs(dot(normalize(uEye - vWorld), n));
        float fTerm = pow(clamp(mix(1.0 - fDot, fDot, uLitFresnelParams.z) + uLitFresnelParams.x, 0.0, 1.0), uLitFresnelParams.y);
        emissive += mix(albedo, uLitFresnelCol.rgb, uLitFresnelCol.a) * fTerm * expCancel;
        alpha = clamp(alpha + fTerm * uLitFresnelParams.w * uLitFresnelCol.a, 0.0, 1.0);
      }
      if (uMode == 3 || uLook == 2) {
        if (uLook == 2) {
          // HGRP/MattePainting (matte-painting.ts): base * (_TintColor * _TintColorIntensity) + highlight + fog
          vec3 mp = base.rgb * uBaseColor.rgb;
          mp += max(vec3(0.0), mp - vec3(uMistFade.x)) * uMistFade.y;
          if (uMode == 3) { outColor = vec4(toSrgb(mp), alpha); return; }
          mp = applyFogWithShadow(mp, uEye, vWorld, fogShadowVis(uEye, vWorld));
          outColor = encodeSceneOut(mp, alpha);
          return;
        }
        vec3 c = albedo + rawEmis * mix(albedo, vec3(1.0), uAlbedoAffect);
        outColor = vec4(toSrgb(c), alpha);
        return;
      }
      if (dFade > 0.0) {
        rough = clamp(mix(mix(rough, dRough, dFade), 0.0, dWet), 0.045, 1.0);
        ao = mix(ao, dAo, dFade) * mix(1.0, 0.9, dWet);
      }
    }
    if (uWetA.x > 0.0) {
      // endfield-noclip frame.wgsl rain_wet_surface: everything counts as open to the
      // sky (no rain occlusion map) and standing water stays off (ripple threshold 0)
      vec3 rel = vWorld - uEye;
      float up = clamp(n.y, 0.0, 1.0);
      float facing = mix(uWetB.w, 1.0, up);
      float dd = max(abs(rel.x), abs(rel.z));
      float openSky = mix(facing, 1.0, smoothstep(0.7 * uWetA.w, 0.75 * uWetA.w, dd));
      float nearWet = mix(uWetB.z * facing, 1.0, openSky);
      float coverage = mix(nearWet, uWetB.y, smoothstep(uWetA.w, uWetB.x * uWetA.w, dd));
      float smoothness = 1.0 - rough;
      float porosity = mix(clamp(smoothness * uWetA.z + uWetA.y, 0.0, 1.0), 1.0, metal);
      float notDown = 1.0 - smoothstep(0.2, 0.5, -n.y);
      float darken = mix(1.0, 0.25, uWetA.x * porosity * (1.0 - metal) * notDown);
      float wetSmooth = min(max(clamp(mix(0.9, 0.6, porosity) + mix(-0.6, 0.4, sqrt(smoothness)), 0.0, 1.0), smoothness), 0.99);
      float kw = uWetA.x * clamp(2.0 - uWetA.x, 0.0, 1.0) * notDown * coverage;
      rough = clamp(mix(rough, 1.0 - mix(smoothness, wetSmooth, kw), coverage), 0.045, 1.0);
      albedo *= mix(1.0, darken, coverage);
    }
    vec3 v = normalize(uEye - vWorld);
    vec3 l = uSun;
    vec3 h = normalize(v + l);
    float sunVis = sunShadow(geomN * (dot(geomN, uSun) >= 0.0 ? 1.0 : -1.0));
    float sunMask = 1.0;
    float transScale = uFolA.w;
    if (isGrass) {
      float gh = max(vObjPos.y, 0.0);
      float dirM = 1.0 - uFolSun.z * (1.0 - clamp((gh - uFolSun.x) * uFolSun.y, 0.0, 1.0));
      float nmMask = (uHas & 4) != 0 ? nmTex.a : 1.0;
      float gDiff = dirM * mix(1.0, nmMask, uFolMask.x);
      float gTrans = dirM * mix(1.0, nmMask, uFolMask.y);
      sunMask = max(gDiff, gTrans);
      transScale *= 1.0 - abs(gDiff - gTrans);
    } else if (isLeaf) {
      float thin = (uHas & 4) != 0 ? clamp(1.0 - nmTex.a, 0.0, 1.0) : 1.0;
      transScale *= thin;
    }
    vec3 diffN = isLeaf ? normalize(mix(n, geomN, uFolSun.w)) : n;
    float nl = max(dot(diffN, l), 0.0) * sunVis * sunMask;
    float foliageTrans = (uFolA.x > 0.5 || (uBlend == 1 && uOcclusion == 0.0))
      ? max(transScale, 0.24) * max(0.5 - dot(n, l), 0.0) * (0.45 + 0.55 * sunVis) * sunMask
      : 0.0;
    float nv = max(dot(n, v), 1e-3);
    vec3 specN = splitNormal ? splitN : n;
    float nh = max(dot(specN, h), 0.0);
    float a = rough * rough;
    float a2 = a * a;
    float d = nh * nh * (a2 - 1.0) + 1.0;
    float D = a2 / (3.14159 * d * d);
    float k = a * 0.5;
    float G = (nl / (nl * (1.0 - k) + k)) * (nv / (nv * (1.0 - k) + k));
    vec3 f0 = mix(vec3(0.04), albedo, metal);
    vec3 F = f0 + (1.0 - f0) * pow(1.0 - max(dot(h, v), 0.0), 5.0);
    vec3 spec = D * G * F / max(4.0 * nl * nv, 1e-3);
    // HGRP Lit omits (1 - F) on direct diffuse (docs/game-data/lighting.md).
    vec3 diffuse = (1.0 - metal) * albedo / 3.14159;
    // Diffuse ambient = ShadeSH9 of the phase sky SH (noclip ambient_probe; the
    // irradiance volume is not decoded). Specular = the same SH sampled along the
    // reflection vector stands in for the sky reflection map, weighted by the
    // Karis env BRDF and indirectSpecularFactor.
    // After noclip frame.wgsl: rough-bent reflection vector, Lagarde specular
    // occlusion, reflection normalisation against the local irradiance, and
    // multi-bounce occlusion on the diffuse term (composite.wgsl).
    // Indoor / roof-occluded rooms lack local point/spot lights in InitChunkData
    // and bake near-zero sky irradiance; keep a hemisphere fill floor so rooms,
    // corridors, and shadowed chest/prop sides stay naturally lit.
    vec3 keyDir;
    vec3 ambientIrr = max(ambientIrradiance(vWorld, n, keyDir), ambientProbe(n) * 0.32 + vec3(0.03));
    vec2 ab = envBrdf(rough, nv);
    vec3 rDir = normalize(mix(reflect(-v, specN), specN, rough * rough));
    float nprSunVis = sunVis * sunMask;
    vec3 skyRefl = uLayout == 4
      ? mix(ambientProbe(rDir), min(skyColor(rDir), vec3(3.5)), (1.0 - rough * rough) * nprSunVis) * reflectionNormalisation(ambientIrr, n)
      : ambientProbe(rDir) * reflectionNormalisation(ambientIrr, n);
    float specOcc = clamp(pow(nv + ao, exp2(-16.0 * rough - 1.0)) - 1.0 + ao, 0.0, 1.0);
    float aoDiff = multiBounce(ao, dot(albedo, vec3(0.2126, 0.7152, 0.0722)));
    // HGRP_CharacterNPR (Reconstruction Lab Finding 798): characters keep a soft indoor/shadowed
    // key-fill energy (~0.525x) so faces, hair, ears, and uniforms stay readable inside spaceships
    // without blowing out from unoccluded outdoor sunlight.
    vec3 effAmbientIrr = uLayout == 4
      ? mix(max(ambientIrr, vec3(0.30, 0.31, 0.33)), ambientIrr, nprSunVis)
      : ambientIrr;
    vec3 ambient = aoDiff * effAmbientIrr * (1.0 - metal) * albedo
        + skyRefl * (f0 * ab.x + ab.y) * specOcc * uIndirect.y * specMask;
    if (uLayout == 4) {
      float rim = smoothstep(0.65, 1.0, 1.0 - nv) * max(dot(-v, l), 0.25) * nprSunVis;
      ambient += (f0 * 0.65 + vec3(0.35)) * rim * uSunIlluminance * 0.16 * ao;
    }
    if (uLitSubsurface.w >= 0.0) {
      vec3 subTint = hsv2rgb(clamp(rgb2hsv(max(albedo, vec3(1e-4))) * uLitSubsurface.xyz, vec3(0.0), vec3(1.0, 1.0, 4.0)));
      ambient += subTint * ambientIrr * uLitSubsurface.w * 0.35;
      diffuse += subTint * max(0.35 - dot(n, l), 0.0) * 0.25;
    }
    vec3 localNormal = n;
    vec3 sunDirect;
    vec3 bounceRamp = vec3(1.0);
    vec3 characterGlint = vec3(0.0);
    vec3 fillAlbedo = albedo;
    float indNl = dot(diffN, keyDir);
    if (uLayout == 4) {
      vec3 camera = vec3(uView[0].z, uView[1].z, uView[2].z);
      float rawNl = wrappedCharacterLight(diffN, l, camera);
      bool faceSdf = (uHas & FACE_MAPS) == FACE_MAPS && uNpcAnim.x > 0.5 && uNpcAnim.x < 2.5;
      vec3 faceMask = vec3(0.0);
      if (faceSdf) {
        faceMask = texture(uEmissive, uv).rgb;
        rawNl = faceRamp(l, diffN, uv, faceMask.g, camera, localNormal);
        indNl = rawNl;
        if (uSkinRim.x >= 0.0 && uNpcAnim.x >= 1.5) {
          vec3 camPlane = safeUnit(vec3(dot(camera, uNpcRenderer[0]), dot(camera, uNpcRenderer[2]), 0.0));
          float rimArea = faceMask.r * mix(clamp(camPlane.y + 0.5, 0.0, 1.0), 1.0, faceMask.g);
          float rimGrazing = 0.85 * (1.0 - clamp(dot(n, v), 0.0, 1.0));
          float faceRim = clamp(rimGrazing * rimArea * mix(uFaceParams.x, uFaceParams.y, faceMask.b), 0.0, 1.0);
          albedo *= mix(vec3(1.0), uSkinRim, faceRim);
        }
      } else if (uCrewLighting && uNprShadow.z == 1.0 && (uHas & SKIN_LUT) != 0) {
        // Body skin samples the signed light dot directly, without cloth wrap.
        rawNl = dot(diffN, l);
      }
      float luma = dot(albedo, vec3(0.2126, 0.7152, 0.0722));
      vec3 satAlb = max(mix(vec3(luma), albedo, uNprShadow.y), vec3(0.0));
      bool skinLut = (uHas & SKIN_LUT) != 0 && all(equal(textureSize(uControl, 0), ivec2(1024, 32)));
      vec3 nprShadowAlb = skinLut ? skinShadow(albedo) : satAlb * uNprShadow.x;
      float pKind = uNprShadow.z;
      float ramp = (pKind > 0.5 && pKind < 1.5)
        ? smoothstep(-0.22, 0.35, rawNl)
        : (pKind > 2.5
          ? mix(0.75, 1.0, smoothstep(-0.15, 0.25, rawNl))
          : smoothstep(-0.06, 0.22, rawNl));
      // Presentation approximation of the authored CharacterNPR ramps.
      // Keep sampling inside half a texel since scene textures use repeat.
      float indoorBand = smoothstep(-0.35, 0.45, indNl);
      vec3 litAlb = mix(nprShadowAlb, albedo, ramp * materialShadow);
      bounceRamp = mix(vec3(uNprShadow.x), vec3(1.0), materialShadow);
      if ((uHas & 2048) != 0) {
        float edge = 0.5 / float(textureSize(uParallaxMap, 0).x);
        vec4 rd = textureLod(uParallaxMap, vec2(clamp(0.5 + 0.5*rawNl, edge, 1.0-edge), 0.5), 0.0);
        bool crewSkin = skinLut && pKind == 1.0 && (!faceSdf || uSkinRim.x >= 0.0);
        bool crewCloth = uTextile && uClothIridescence >= 0.0 && (uHas & 4098) == 4098;
        if (uCrewLighting && (crewSkin || crewCloth) && uNpcAnim.x > 0.5 && uNpcAnim.x < 1.5 && (uHas & 1) != 0) {
          vec3 specColor = crewCloth ? mix(vec3(0.04 * specMask), albedo, metal)
                                     : vec3(0.04 * uNprShadow.w * (faceSdf ? faceMask.g : 1.0));
          vec3 shaded = crewLighting(n, v, camera, uv, faceMask, albedo, rd, nprShadowAlb,
                                     nprSunVis, rough, faceSdf, crewCloth,
                                     crewCloth ? materialShadow : base.a, metal, specColor);
          // The viewer's punctual lights remain an approximation.
          shaded += evalLocalLights(vWorld, localNormal, v, albedo * (0.96 * (1.0-metal)),
                                    specColor, rough, false, 0.0);
          shaded = applyFogWithShadow(shaded + emissive, uEye, vWorld, fogShadowVis(uEye, vWorld))
                   + evalLocalFogScatter(uEye, vWorld);
          outColor = encodeSceneOut(shaded, alpha);
          return;
        }
        vec4 ri = textureLod(uParallaxMap, vec2(clamp(0.5 + 0.5*indNl, edge, 1.0-edge), 0.5), 0.0);
        if (faceSdf || skinLut) indoorBand = min(base.a, ri.a);
        float lightWeight = (faceSdf || skinLut) ? min(base.a, rd.a) : rd.a * materialShadow;
        litAlb = mix(nprShadowAlb, albedo, lightWeight) * mix(vec3(1.0), rd.rgb, 0.38);
        bounceRamp *= mix(vec3(1.0), ri.rgb, 0.26) * mix(0.92, 1.08, ri.a);
      }
      bool hasRamp = (uHas & 4096) != 0;
      bool cloth = hasRamp && uClothIridescence >= 0.0;
      bool hair = hasRamp && pKind == 2.0 && splitNormal && uStrandControls.z >= 0.0
                && abs(vNpcTangent.w) > 0.5 && uNpcAnim.x > 0.5 && uNpcAnim.x < 2.5;
      if (cloth) {
        vec3 specColor = mix(vec3(0.04 * specMask), albedo, metal);
        float rampU;
        float ggx = characterGgx(n,v,l,camera,nprSunVis,rough,uClothIridescence,rampU);
        characterGlint = ggx * specColor * specRampAt(vec2(rampU,(1.0-metal)*rough));
      } else if (hair) {
        characterGlint = hairHighlight(specN, v, l, tNorm, metal, specMask, 1.0-rough);
      } else if (hasRamp) {
        spec *= specRampAt(vec2(nv, 1.0-rough));
      }
      if (uSilkParams.x > 0.5 && uSilkSpec.y > 0.0 && hasTangent) {
        float sFall = 1.0 - clamp(silkCov * uSilkSpec.x, 0.0, 1.0);
        float sRoughBase = max(rough * rough, 0.0078125);
        float sRx = max(sRoughBase * (1.0 + silkAniso * sFall), 1e-3);
        float sRy = max(sRoughBase * (1.0 - silkAniso * sFall), 1e-3);
        vec3 sT = normalize(tNorm - n * dot(tNorm, n));
        vec3 sB = cross(n, sT) * (abs(vNpcTangent.w) > 0.5 ? sign(vNpcTangent.w) : 1.0);
        vec3 sCam = vec3(camera.x, mix(0.5, l.y, nprSunVis), camera.z);
        vec3 sHalfBase = safeUnit(l * nprSunVis + safeUnit(sCam) * 2.0 + v * (2.0 + nprSunVis));
        vec3 sHalf = safeUnit(sHalfBase + v * uSilkSpec.z);
        float sProd = sRx * sRy;
        vec3 sDv = vec3(sRx * dot(sT, sHalf), sRy * dot(sB, sHalf), sProd * dot(n, sHalf));
        float sDen = dot(sDv, sDv);
        float sDen2 = sDen * sDen;
        float sNum = sProd * sProd * sProd;
        float sDist = sDen2 > 1e-12 ? clamp(sNum / sDen2, 0.0, 20.0) : 1.0;
        vec3 sSpecCol = mix(vec3(0.04 * specMask), albedo, metal);
        vec3 sRamp = hasRamp ? specRampAt(vec2(nv * nv, (1.0 - metal) * rough)) : vec3(1.0);
        characterGlint += (sDist * uSilkSpec.y) * sSpecCol * sRamp;
      }
      if (faceSdf && (uHas & FACE_HIGHLIGHT) != 0 && uNpcAnim.x >= 1.5) {
        vec2 hlShift = vec2(dot(v, uNpcRenderer[0]), dot(v, uNpcRenderer[1])) * uFaceParams.zw;
        characterGlint += texture(uTint, uv + hlShift).rgb * 0.35;
      }
      characterGlint *= materialShadow;
      if (skinLut || faceSdf) {
        fillAlbedo = mix(nprShadowAlb, albedo, indoorBand);
        ambient += aoDiff * effAmbientIrr * (1.0 - metal) * (fillAlbedo - albedo) * (1.0 - nprSunVis);
      }
      if (pKind == 3.0 && (uHas & 1) != 0) {
        // The authored highlight islands sit outside the centred iris disc.
        vec2 fracUv = fract(uv);
        vec2 delta = fracUv - 0.5;
        float outsideIris = step(0.25, dot(delta, delta));
        vec3 eye = mix(vec3(1.0), uIrisHighlight, outsideIris)
                 * mix(vec3(1.0), uIrisScatter, base.a);
        litAlb *= eye;
        fillAlbedo *= eye;
        ambient *= eye;
        if ((uHas & IRIS_MATCAP) != 0 && hasTangent) {
          vec2 sphereXY = fracUv * 2.0 - 1.0;
          float sphereZ = sqrt(clamp(1.0 - dot(sphereXY, sphereXY), 0.0, 1.0));
          vec2 scaledXY = -sphereXY * uIrisParams.x;
          vec3 matcapN = normalize(tNorm * scaledXY.x + bNorm * scaledXY.y + geomN * sphereZ);
          vec2 matcapUv = normalize(mat3(uView) * matcapN).xy * 0.5 + 0.5;
          vec4 mcSample = texture(uMro, matcapUv);
          vec3 mcCol = (mcSample.rgb * uIrisMatcap.a + mcSample.a * uIrisMatcap.rgb) * (1.0 - outsideIris) * 0.75;
          litAlb += mcCol;
          fillAlbedo += mcCol;
          ambient += mcCol * 0.25;
        }
      }
      vec3 nprDiff = (1.0 - metal) * litAlb / 3.14159;
      vec3 indoorKey = vec3(0.0);
      if (nprSunVis < 0.99) {
        // Soft overhead/front studio key fill for indoor & shadowed characters (prevents muddy dark faces/ears)
        float indRamp = (pKind > 0.5 && pKind < 1.5)
          ? indoorBand
          : (pKind > 2.5 ? 0.92 : smoothstep(-0.20, 0.40, indNl));
        vec3 indDiff = (1.0 - metal) * mix(nprShadowAlb, albedo, indRamp) / 3.14159;
        vec3 indLightCol = max(effAmbientIrr * 1.45, vec3(0.58, 0.60, 0.64));
        indoorKey = indDiff * bounceRamp * indLightCol * (1.0 - nprSunVis) * 0.85;
      }
      vec3 directSpec = (cloth || hair) ? characterGlint * nprSunVis : spec * nl * specMask * materialShadow;
      sunDirect = (nprDiff * nprSunVis + directSpec * uIndirect.z) * uSunIlluminance + indoorKey;
      ambient *= mix(uNprShadow.x, 1.0, materialShadow);
    } else {
      sunDirect = (diffuse * (nl + foliageTrans) + spec * nl * uIndirect.z) * uSunIlluminance;
    }
    vec3 localDirect = evalLocalLights(vWorld, localNormal, v, (1.0 - metal) * albedo, f0, rough, uFolA.x > 0.5, transScale);
    vec3 color = sunDirect + localDirect + ambient + emissive;
    if (uLayout == 4 && uNpcAnim.x > 0.5 && uNpcAnim.x < 2.5) {
      // PRESENTATION ONLY. Keep the indoor character fill in display-relative
      // units. The cabin exposure otherwise crushes facial and textile detail.
      float part = uNprShadow.z;
      float face = (part == 1.0 || part == 3.0) ? 1.0 : 0.0;
      float soft = smoothstep(-0.55, 0.75, indNl);
      float fill = mix(0.24, 0.63, soft) + 0.18 * face;
      // Dijiang's pale workwear needs diffuse bounce on the shadow side.
      // Retain the base map's dark panels, seam occlusion and metal fittings.
      if (uTextile) {
        float wrap = smoothstep(-0.68, 0.64, dot(n, keyDir));
        float rim = pow(1.0 - max(0.0, dot(n, v)), 3.0);
        fill = mix(fill, mix(0.40, 0.88, wrap) + 0.08 * rim, 1.0 - metal);
      }
      vec3 floorLight = (fillAlbedo * bounceRamp * fill * mix(0.62, 1.0, aoDiff) + characterGlint) / max(uPostExposure, 0.05);
      color = mix(color, max(color, floorLight + emissive), 1.0 - clamp(nprSunVis, 0.0, 1.0));
    }
    color = applyFogWithShadow(color, uEye, vWorld, fogShadowVis(uEye, vWorld)) + evalLocalFogScatter(uEye, vWorld);
    outColor = encodeSceneOut(color, alpha);
    // CharacterNPR shades the crew in its forward path. Keep their depth,
    // but leave the viewer's deferred Lit mask clear: its scene-scale GTAO,
    // contact shadow and SSR composite would relight the finished faces.
    bool crewForward = uLayout == 4 && uNpcAnim.x > 0.5 && uNpcAnim.x < 2.5;
    if (uBlend <= 1 && uMode == 0 && !crewForward) {
      float f0Max = max(f0.r, max(f0.g, f0.b));
      outGbuf = vec4(octEncode(n), rough, clamp(0.08 + f0Max * 0.92, 0.04, 1.0));
    }
  }`;

  const VFX_VS = `#version 300 es
  precision highp float;
  precision highp int;
  layout(location=0) in vec3 aPos;
  layout(location=1) in vec3 aNormal;
  layout(location=2) in vec2 aUv;
  layout(location=3) in vec4 aM0;
  layout(location=4) in vec4 aM1;
  layout(location=5) in vec4 aM2;
  layout(location=6) in vec4 aM3;
  layout(location=7) in vec4 aCustom;
  layout(location=10) in vec4 aMeshColor;
  layout(location=8) in vec4 aSheet; // texture-sheet tile scale xy + offset zw (UVModule)
  uniform mat4 uView;
  uniform mat4 uProj;
  uniform vec3 uEye;
  uniform float uCamPull;
  uniform float uVfxSpin;
  uniform vec3 uVfxConveyor; // enabled, timeSec, yOffset
  ${VERTICAL_RAIL}
  uniform int uIsParticle;
  uniform int uSheet;
  out vec3 vWorld;
  out vec3 vNormal;
  out vec2 vUv;
  out vec2 vQuadUv;
  out vec4 vInstColor;
  out vec4 vCustom;
  out vec4 vOriginDepth; // xyz = object world origin, w = origin view depth
  out float vDepth;
  void main() {
    mat4 m = mat4(vec4(aM0.xyz, 0.0), vec4(aM1.xyz, 0.0), vec4(aM2.xyz, 0.0), vec4(aM3.xyz, 1.0));
    vec3 lPos = aPos;
    vec3 lNorm = aNormal;
    if (uVfxConveyor.x > 0.5 && uIsParticle == 0) {
      m[3].y = railHeight(uVfxConveyor.y) + uVfxConveyor.z;
    }
    float spin = uVfxSpin;
    if (uVfxConveyor.x == 0.0 && uIsParticle == 0) spin += aM0.w * uVfxConveyor.y;
    if (spin != 0.0 && uIsParticle == 0) {
      // Spin Z-axis cylindrical rings around their true cylinder axis (local Z)
      float cs = cos(spin), sn = sin(spin);
      lPos = vec3(lPos.x * cs - lPos.y * sn, lPos.x * sn + lPos.y * cs, lPos.z);
      lNorm = vec3(lNorm.x * cs - lNorm.y * sn, lNorm.x * sn + lNorm.y * cs, lNorm.z);
    }
    vec4 w = m * vec4(lPos, 1.0);
    vec3 wPos = w.xyz;
    if (uCamPull != 0.0 && uIsParticle == 0) {
      vec3 toEye = uEye - wPos;
      float d = length(toEye);
      if (d > 1e-4) {
        float pull = min(max(0.0, d - 1.0), uCamPull) + 0.001;
        wPos += (toEye / d) * pull;
      }
    }
    vWorld = wPos;
    vNormal = mat3(m) * lNorm;
    vUv = uSheet == 1 ? (aUv * aSheet.xy + aSheet.zw) : aUv;
    vQuadUv = aUv;
    vInstColor = aMeshColor * (uIsParticle >= 1 ? vec4(aM0.w, aM1.w, aM2.w, aM3.w) : vec4(1.0));
    vCustom = uIsParticle >= 1 ? aCustom : vec4(0.0);
    vec4 origV = uView * vec4(aM3.xyz, 1.0);
    vOriginDepth = vec4(aM3.xyz, max(-origV.z, 0.1));
    vec4 v = uView * vec4(wPos, 1.0);
    vDepth = -v.z;
    gl_Position = uProj * v;
  }`;

  const VFX_FS = `#version 300 es
  precision highp float;
  precision highp int;
  in vec3 vWorld;
  in vec3 vNormal;
  in vec2 vUv;
  in vec2 vQuadUv;
  in vec4 vInstColor;
  in vec4 vCustom;
  in vec4 vOriginDepth;
  in float vDepth;
  uniform sampler2D uVfxTex0;
  uniform sampler2D uVfxTex1;
  uniform sampler2D uVfxTex2;
  uniform sampler2D uVfxTex3;
  uniform sampler2D uVfxTex4;
  uniform sampler2D uVfxTex5;
  uniform sampler2D uVfxTex6;
  uniform sampler2D uSceneDepth;
  uniform vec3 uSceneDepthCfg; // x: enabled, y: proj[10], z: proj[14]
  uniform vec2 uRenderSize;
  uniform vec3 uCamRight;
  uniform vec3 uCamUp;
  uniform float uTime;
  uniform int uIsParticle;
  uniform int uSlotCount;
  uniform ivec4 uSlotMeta[7]; // x: role (0 dist1, 1 dist2, 2 weight, 3 mask, 4 blend, 5 dissolve, 6 main, 7 none), y: src (-1 zero, 0 uv0, 1 uv1, 2 polar, 3 screen), z: redAlpha, w: disturbShare*1024
  uniform vec4 uSlotSt[7];
  uniform vec4 uSlotAnim[7]; // xy: scroll, zw: rot(cos, sin)
  uniform vec2 uSlotCust[7]; // custom scroll
  uniform vec4 uVfxTint;
  uniform vec4 uVfxBlendTint;
  uniform ivec4 uVfxFlags; // x: vertColor, y: masked, z: maskAlphaOnly, w: blendVertColor
  uniform vec4 uVfxDisturb; // u1, v1, u2, v2
  uniform vec3 uVfxDisturbCfg; // x: enabled, y: bias, z: disturb1Normal
  uniform vec3 uVfxWeight; // x: wDisturb, y: wDissolve, z: used
  uniform vec4 uVfxDissolve; // x: threshold, y: sharpness, z: edgeWidth, w: enabled
  uniform vec3 uVfxDissolveCol;
  uniform vec4 uVfxFresnel; // x: power (0=off), y: bias, z: flip, w: opacity
  uniform vec4 uVfxFresnelCol; // rgb, w: cover
  uniform int uVfxFresnelFacing;
  uniform vec4 uVfxSoft; // x: softDist (0=off), y: softBias, z: ignorePostExp, w: alphaPower
  uniform vec4 uVfxNear; // start, end, start2, end2
  uniform int uVfxHasNear;
  uniform vec2 uVfxBrighten; // threshold, intensity
  uniform vec4 uVfxBreathing; // minAlpha, speed, power, enabled
  uniform bool uPlanetEffect;
  uniform ivec4 uVfxMode; // x: blendMode, y: unfogged, z: screenFlags, w: dotted monitor
  ${COMMON}
  out vec4 outColor;

  // Derive the footprint before distortion. A polar seam is one turn,
  // not a jump across the texture's entire mip chain.
  vec2 slotGradient(int slot, vec2 g) {
    if (uSlotMeta[slot].y == 2) g.x -= round(g.x);
    vec2 r = uSlotAnim[slot].zw;
    return vec2(r.x * g.x - r.y * g.y, r.y * g.x + r.x * g.y) * uSlotSt[slot].xy;
  }

  // Keep derivatives out of the variable layer loop, including the
  // auxiliary polar masks. Each column is one screen-space derivative.
  mat2 uvGrad, polarGrad, screenGrad;
  vec4 sampleSlotTex(int slot, vec2 rawUv, bool clampUv) {
    int src = uSlotMeta[slot].y;
    mat2 g = src < 0 ? mat2(0.0) : src == 2 ? polarGrad : src == 3 ? screenGrad : uvGrad;
    vec2 dx = slotGradient(slot, g[0]);
    vec2 dy = slotGradient(slot, g[1]);
    vec2 uv = clampUv ? clamp(rawUv, vec2(0.002), vec2(0.998)) : rawUv;
    if (slot == 0) return textureGrad(uVfxTex0, uv, dx, dy);
    if (slot == 1) return textureGrad(uVfxTex1, uv, dx, dy);
    if (slot == 2) return textureGrad(uVfxTex2, uv, dx, dy);
    if (slot == 3) return textureGrad(uVfxTex3, uv, dx, dy);
    if (slot == 4) return textureGrad(uVfxTex4, uv, dx, dy);
    if (slot == 5) return textureGrad(uVfxTex5, uv, dx, dy);
    return textureGrad(uVfxTex6, uv, dx, dy);
  }

  vec2 computeBaseUv(int src, vec2 polarUv, vec2 screenUv) {
    if (src < 0) return vec2(0.0);
    if (src == 2) return polarUv;
    if (src == 3) return screenUv;
    return vUv;
  }

  vec2 slotTransformUv(int slot, vec2 baseUv) {
    vec4 anim = uSlotAnim[slot];
    vec4 st = uSlotSt[slot];
    vec2 cShift = uSlotCust[slot] * (slot == 0 ? vCustom.x : vCustom.y);
    vec2 p = baseUv + cShift + anim.xy * uTime - vec2(0.5);
    vec2 r = vec2(anim.z * p.x - anim.w * p.y, anim.w * p.x + anim.z * p.y) + vec2(0.5);
    return r * st.xy + st.zw;
  }

  float disturbValue(float red) {
    return red * (uVfxDisturbCfg.y + 1.0) - uVfxDisturbCfg.y;
  }

  // At grazing angles the inner ring's flow can cross several mask ridges
  // in one pixel. Integrate the displaced coverage on a 3x3 subpixel
  // grid. Filtering the flow alone still leaves broken lines in motion.
  float sampleFlowMask(vec2 uv) {
    float flow = sampleSlotTex(1, slotTransformUv(1, uv), (uSlotMeta[1].z & 2) != 0).r;
    vec2 offset = uVfxDisturb.xy * disturbValue(flow) * (float(uSlotMeta[0].w) / 1024.0);
    return sampleSlotTex(0, slotTransformUv(0, uv) + offset, (uSlotMeta[0].z & 2) != 0).r;
  }

  float readLinearSceneDepth() {
    if (uSceneDepthCfg.x < 0.5) return 1e6;
    float hwZ = texelFetch(uSceneDepth, ivec2(gl_FragCoord.xy), 0).r;
    if (hwZ >= 0.999999) return 1e6;
    return uSceneDepthCfg.z / (hwZ * 2.0 - 1.0 + uSceneDepthCfg.y);
  }

  void main() {
    if (uVfxMode.x == 3) { outColor = vec4(0.0); return; } // stencil geometry only
    vec2 centered = vUv - vec2(0.5);
    float ang = atan(centered.x, centered.y) * (1.0 / 6.28318530718);
    vec2 polarUv = vec2(ang + 0.5, length(centered) * 2.0);

    int sFlags = uVfxMode.z;
    vec2 q = floor(gl_FragCoord.xy);
    vec2 screenUv = vec2((2.0 * q.x) / max(uRenderSize.x, 1.0) - 1.0, (((2.0 * q.y) / max(uRenderSize.y, 1.0) - 1.0) * uRenderSize.y) / max(uRenderSize.x, 1.0));
    if ((sFlags & 4) != 0) {
      vec3 fromOrig = vWorld - vOriginDepth.xyz;
      screenUv = vec2(dot(fromOrig, uCamRight), dot(fromOrig, uCamUp));
    }
    if ((sFlags & 2) != 0) screenUv.y = vWorld.y;
    if ((sFlags & 1) != 0) screenUv *= max(1.0, vOriginDepth.w);

    uvGrad = mat2(dFdx(vUv), dFdy(vUv));
    polarGrad = mat2(dFdx(polarUv), dFdy(polarUv));
    screenGrad = mat2(dFdx(screenUv), dFdy(screenUv));

    vec4 tint = uVfxTint * (uVfxFlags.x != 0 ? vInstColor : vec4(1.0));
    if (uVfxBreathing.w > 0.5) {
      float wave = clamp(pow(max(cos(uTime * uVfxBreathing.y) * 0.5 + 0.5, 0.0), max(uVfxBreathing.z, 0.05)), 0.0, 1.0);
      tint.a *= mix(uVfxBreathing.x, 1.0, wave);
    }

    vec2 distOffset = vec2(0.0);
    vec4 weightSample = vec4(1.0 - uVfxWeight.z);
    vec4 maskSample = vec4(1.0 - float(uVfxFlags.y));
    vec4 blendSample = vec4(0.0);
    float dissolved = 0.0;

    ivec4 m0 = uSlotMeta[0], m1 = uSlotMeta[1];
    bool filterFlowMask = uPlanetEffect && uSlotCount == 2 && m0.y == 0 && m1.y == 0
      && (m0.z & 1) != 0 && m0.w != 0 && m1.x == 0 && (m1.z & 1) == 0
      && uVfxDisturbCfg.x > 0.5 && uVfxDisturbCfg.z < 0.5;
    for (int s = 1; s < 7; s++) {
      if (filterFlowMask || s >= uSlotCount) break;
      ivec4 meta = uSlotMeta[s];
      int role = meta.x;
      if (role >= 7) continue;
      // Exported OBJ meshes lack UV1; avoid dissolving or masking static VFX meshes with UV0 in place of UV1.
      if (uIsParticle == 0 && meta.y == 1) {
        if (role == 3) maskSample += vec4(1.0);
        else if (role == 5) dissolved = 1.0;
        continue;
      }
      float dShare = float(meta.w) / 1024.0;
      vec2 buv = computeBaseUv(meta.y, polarUv, screenUv);
      vec2 suv = slotTransformUv(s, buv) + distOffset * dShare;
      vec4 t = sampleSlotTex(s, suv, (meta.z & 2) != 0);
      if ((meta.z & 1) != 0) t = vec4(1.0, 1.0, 1.0, t.r);
      float centred = disturbValue(t.r);
      if (role == 0) {
        if (uVfxDisturbCfg.x > 0.5) {
          vec2 shift = uVfxDisturbCfg.z > 0.5
            ? (vec2(t.a * centred, t.g) * 2.0 - vec2(1.0)) * uVfxDisturb.x
            : uVfxDisturb.xy * centred;
          distOffset += shift;
        }
      } else if (role == 1) {
        if (uVfxDisturbCfg.x > 0.5) distOffset += uVfxDisturb.zw * centred;
      } else if (role == 2) {
        weightSample += t;
        distOffset *= (1.0 - uVfxWeight.x + weightSample.r * uVfxWeight.x);
      } else if (role == 3) {
        maskSample += t;
      } else if (role == 4) {
        blendSample += t;
      } else if (role == 5) {
        dissolved = t.r;
      }
    }

    // The ship monitor mask has a nine-texel dot pitch. Fade to its
    // mean coverage as a period approaches two pixels. Read derivatives
    // outside the variable layer loop and keep the lettering sharp.
    if (uVfxMode.w != 0) {
      vec2 size = vec2(textureSize(uVfxTex1, 0));
      vec2 footprint = (abs(uvGrad[0]) + abs(uvGrad[1])) * abs(uSlotSt[1].xy) * size;
      float unresolved = smoothstep(2.25, 4.5, max(footprint.x, footprint.y));
      int lastMip = int(floor(log2(max(size.x, size.y))));
      maskSample.a = mix(maskSample.a, texelFetch(uVfxTex1, ivec2(0), lastMip).r, unresolved);
    }

    vec4 mainTex;
    if (filterFlowMask) {
      float coverage = 0.0;
      for (int y = -1; y <= 1; y++) {
        for (int x = -1; x <= 1; x++) {
          coverage += sampleFlowMask(vUv + uvGrad * vec2(x, y) / 3.0);
        }
      }
      mainTex = vec4(1.0, 1.0, 1.0, coverage / 9.0);
    } else {
      vec2 mBase = computeBaseUv(m0.y, polarUv, screenUv);
      vec2 mUv = slotTransformUv(0, mBase) + distOffset * (float(m0.w) / 1024.0);
      mainTex = sampleSlotTex(0, mUv, (m0.z & 2) != 0);
      if ((m0.z & 1) != 0) mainTex = vec4(1.0, 1.0, 1.0, mainTex.r);
    }
    if (uVfxFlags.z != 0) maskSample = vec4(1.0, 1.0, 1.0, maskSample.a);

    vec4 c = tint * mainTex * maskSample;
    vec4 bTint = uVfxBlendTint * (uVfxFlags.w != 0 ? vInstColor : vec4(1.0));
    // PRESENTATION ONLY: Hue-preserving HDR clamp so vivid purple/cyan blend tints never desaturate toward white,
    // while keeping neutral white/warm HDR beam tints (e.g. M_fx_tombstone_midlight_01 = 110.1) luminous.
    float bMax = max(max(bTint.r, bTint.g), bTint.b);
    float bMin = min(min(bTint.r, bTint.g), bTint.b);
    float bSat = bMax > 1e-4 ? (bMax - bMin) / bMax : 0.0;
    float bCap = mix(120.0, 12.0, smoothstep(0.15, 0.45, bSat));
    if (!uPlanetEffect && bMax > bCap) bTint.rgb *= (bCap / bMax);
    vec3 color = c.rgb + blendSample.rgb * clamp((c.a + blendSample.a) * bTint.a, 0.0, 1.0) * bTint.rgb;
    // PRESENTATION ONLY: Masked VFX shells without a bound blend/main texture (e.g. skypyramid purple aura shells)
    // still carry their authored HDR purple/violet _BlendTint; blend it cleanly by mask & alpha.
    if (!uPlanetEffect && blendSample.a < 0.001 && bTint.a > 0.01 && uVfxFlags.y != 0 && (uSlotMeta[0].z & 4) == 0) {
      color += bTint.rgb * (maskSample.a * clamp(c.a, 0.0, 1.0) * 0.72);
    }
    float alpha = c.a;

    if (uVfxDissolve.w > 0.5) {
      float thresh = mix(-1.0, uVfxDissolve.x + vCustom.z * 2.02, 1.0 - uVfxWeight.y + weightSample.r * uVfxWeight.y);
      float v = dissolved - thresh;
      float edge = clamp((uVfxDissolve.z - v) * uVfxDissolve.y, 0.0, 1.0);
      alpha *= clamp(v * uVfxDissolve.y, 0.0, 1.0);
      color = mix(color, uVfxDissolveCol * edge, edge);
    }

    if (uVfxFresnel.x > 0.0) {
      vec3 fn = normalize(vNormal);
      if (uVfxFresnelFacing != 0 && !gl_FrontFacing) fn = -fn;
      vec3 vd = normalize(uEye - vWorld);
      float fRaw = pow(clamp(dot(vd, fn) + uVfxFresnel.y, 0.0, 1.0), max(uVfxFresnel.x, 0.05));
      float fr = mix(1.0 - fRaw, fRaw, uVfxFresnel.z);
      color = mix(color, uVfxFresnelCol.rgb, uVfxFresnelCol.a * fr);
      alpha = clamp(alpha, 0.0, 1.0) * mix(1.0, fr, uVfxFresnel.w);
    }

    if (uPlanetEffect || uVfxMode.w != 0) {
      // Preserve per-channel VFXBase gain through low-coverage masks.
      color += max(color - vec3(uVfxBrighten.x), vec3(0.0)) * uVfxBrighten.y;
    } else if (uVfxBrighten.y != 0.0) {
      float cPeak = max(max(color.r, color.g), color.b);
      if (cPeak > uVfxBrighten.x) {
        float excess = cPeak - uVfxBrighten.x;
        float gain = 1.0 + min(excess * uVfxBrighten.y, 2.2) / max(cPeak, 1e-4);
        color *= gain;
      }
    }

    float expCancel = uHdrPass == 1 ? mix(1.0, 1.0 / max(uPostExposure, 1e-3), uVfxSoft.z) : 1.0;
    // The planet's low-coverage blend layer exceeds 1000 in linear light.
    // Cap the contribution after coverage, preserving its RGB ratios.
    color = max(color * expCancel, vec3(0.0));
    if (!uPlanetEffect) color = min(color, vec3(512.0));

    float softFade = 1.0;
    float effSoftDist = (uIsParticle == 1 && uVfxMode.x != 2) ? max(uVfxSoft.x, 0.35) : uVfxSoft.x;
    if (effSoftDist > 0.0) {
      float effSoftBias = (uIsParticle == 0 && uVfxMode.x == 1) ? max(uVfxSoft.y, 0.0) : uVfxSoft.y;
      softFade = clamp((readLinearSceneDepth() - vDepth + effSoftBias) / effSoftDist, 0.0, 1.0);
      if (uIsParticle == 0 && uVfxMode.x == 1) softFade = mix(0.45, 1.0, softFade);
    }
    float quadEdgeFade = 1.0;
    if (!uPlanetEffect && uIsParticle == 1 && uVfxMode.x != 2) {
      float edgeDist = min(min(vQuadUv.x, 1.0 - vQuadUv.x), min(vQuadUv.y, 1.0 - vQuadUv.y));
      float radDist = length(vQuadUv - vec2(0.5)) * 2.0;
      quadEdgeFade = smoothstep(0.0, 0.14, edgeDist) * (1.0 - smoothstep(0.82, 1.04, radDist));
    }
    float nearFade = 1.0;
    if (uVfxHasNear != 0) {
      // noclip fadeRange(start, end) = saturate((depth - start) / (end - start)): in over [start, end], out over [start2, end2]
      vec2 span = uVfxNear.yw - uVfxNear.xz;
      vec2 fade = (vDepth - uVfxNear.xz) / mix(span, vec2(0.0001, -0.0001), equal(span, vec2(0.0)));
      nearFade = clamp(fade.x, 0.0, 1.0) * clamp(fade.y, 0.0, 1.0);
    }
    alpha = pow(clamp(clamp(alpha, 0.0, 1.0) * softFade * nearFade * quadEdgeFade, 0.0, 1.0), max(uVfxSoft.w, 0.05));
    // Premultiplied wisps and dim HDR halos retain smooth, low-alpha tails.
    if (alpha <= (uPlanetEffect ? 0.0 : 1e-4)) discard;
    if (uPlanetEffect) {
      float peak = max(max(color.r, color.g), color.b) * alpha;
      color *= 512.0 / max(512.0, peak);
    }

    if (uVfxMode.x == 2) {
      vec3 opRgb = uVfxMode.y != 0 ? (color * alpha) : applyFog(color * alpha, uEye, vWorld);
      outColor = encodeSceneOut(opRgb, 1.0);
      return;
    }
    if (uVfxMode.x == 1) {
      // Additive premultiplied light (a = 0) with hue-preserving soft-knee so stacked aurora shells keep purple/cyan hue
      vec3 addRgb = color * alpha;
      float aPeak = max(max(addRgb.r, addRgb.g), addRgb.b);
      if (!uPlanetEffect && aPeak > 2.2) addRgb *= (2.2 + log(1.0 + (aPeak - 2.2))) / aPeak;
      if (uHdrPass == 1) outColor = vec4(addRgb, 0.0);
      else outColor = vec4(toSrgb(acesModified(addRgb * uPostExposure)), 0.0);
      return;
    }
    vec3 premul = color * alpha;
    if (uVfxMode.y == 0) {
      vec3 fZero = applyFog(vec3(0.0), uEye, vWorld);
      vec3 fTrans = applyFog(vec3(1.0), uEye, vWorld) - fZero;
      premul = premul * fTrans + fZero * alpha;
    }
    if (uHdrPass == 1) outColor = vec4(clamp(premul, vec3(0.0), vec3(512.0)), alpha);
    else outColor = vec4(toSrgb(acesModified(premul * uPostExposure)), alpha);
  }`;

  const SKY_VS = `#version 300 es
  out vec2 vNdc;
  void main() {
    vec2 p = vec2((gl_VertexID & 1) * 4 - 1, (gl_VertexID >> 1) * 4 - 1);
    vNdc = p;
    gl_Position = vec4(p, 0.999999, 1.0);
  }`;
  const SKY_FS = `#version 300 es
  precision highp float;
  in vec2 vNdc;
  uniform mat4 uInvViewProj;
  uniform float uRayPixelAngle;
  uniform float uSkyDist;
  uniform ivec4 uSkyFlags; // hasNebula, hasCloud, planetCount, hasSunDisc
  uniform ivec2 uSkyStarFlags; // hasStars, hasRayPlanet
  uniform sampler2D uSkyNebulaTex;
  uniform sampler2D uSkyCloudTex;
  uniform sampler2D uSkyPl0Main;
  uniform sampler2D uSkyPl0Emis;
  uniform sampler2D uSkyPl1Main;
  uniform sampler2D uSkyPl1Emis;
  uniform sampler2D uSkyPl0Ring;
  uniform sampler2D uSkyPl1Ring;
  uniform sampler2D uSkyStarTex;
  uniform sampler2D uRayBase;
  uniform sampler2D uRayRsm;
  uniform sampler2D uRayClouds;
  uniform sampler2D uRayLut;
  uniform vec4 uSkyNebula; // tint.rgb, rotation (rad)
  uniform float uSkyNebulaMask;
  uniform vec4 uSkyCloudTint;
  uniform vec4 uSkyCloudParams; // rotation, contrast, singleChannel, afterPlanets
  uniform vec2 uSkyCloudOpacity;
  uniform vec4 uSkySunDiscDir; // dir.xyz (Unity), ramp
  uniform vec4 uSkySunDiscCol; // color.rgb, sharpness
  uniform vec4 uSkyStars[7];
  uniform vec4 uPlCenter[2]; // center.xyz, enabled
  uniform vec3 uPlUp[2];
  uniform vec3 uPlFwd[2];
  uniform vec3 uPlRight[2];
  uniform vec4 uPlLight[2]; // light.xyz, hasAtmo
  uniform vec4 uPlColor[2]; // color.rgb, unlit
  uniform vec4 uPlEmis[2]; // emissive.rgb, horizonFade
  uniform vec4 uPlParams[2]; // radius, sharpness, backFace, hasEmis
  uniform vec4 uPlRing[2]; // shadowScale, radialScale, radialOffset, shadowSoftness
  uniform vec4 uPlRingCol[2]; // linear rgb, alpha
  uniform vec4 uPlAtmo0[2]; // height, viewSamples, scattering, planetRadius
  uniform vec4 uPlAtmo1[2]; // lightSamples, falloff, brightness, hueShift
  uniform vec3 uPlOrigin[2];
  uniform vec4 uRayOrigin; // eye - center (Unity m), radius
  uniform vec4 uRayRadii; // groundR, topR, cloudR, steps
  uniform vec4 uRayHeights; // rayleighH, mieH, mieG, useLut
  uniform vec4 uRayRayleigh; // rgb, intensityMul
  uniform vec4 uRayMie; // rgb, cloudShadowFlag
  uniform vec3 uRayLight;
  uniform vec3 uRayLightCol;
  uniform vec3 uRayTilt0;
  uniform vec3 uRayTilt1;
  uniform vec3 uRayTilt2;
  uniform vec4 uRayUv; // spin, uOff, scaleX, scaleY
  uniform vec3 uRayTint;
  uniform vec3 uRaySeaShallow;
  uniform vec3 uRaySeaDeep;
  uniform vec3 uRayFresnel;
  uniform vec3 uRayIndirect;
  uniform vec3 uRayCloudShadow;
  uniform vec3 uRayAmbient;
  uniform vec4 uRaySurface; // cloudAlpha, cloudBrightness, roughness, useRoughMap
  uniform vec3 uRaySunIllum;
  uniform vec2 uPlanetBrightness; // disc gain, preview highlight compression
  out vec4 outColor;
  ${COMMON}

  vec2 rotatedSkyUv(vec3 uDir, float angle) {
    float c = cos(angle), s = sin(angle);
    float x = uDir.x * c - uDir.z * s;
    float z = uDir.x * s + uDir.z * c;
    return vec2(
      atan(x, z) / (2.0 * 3.14159265) + 0.5,
      clamp(asin(clamp(uDir.y, -1.0, 1.0)) / 3.14159265 + 0.5, 0.002, 0.998)
    );
  }
  float starHash(vec3 v) {
    vec3 h = fract(v * 0.1031);
    h += dot(h, h.yzx + vec3(33.33));
    return fract((h.x + h.y) * h.z);
  }
  vec3 evalSkyStars(vec3 uDir) {
    vec4 p0 = uSkyStars[0], p1 = uSkyStars[1], p2 = uSkyStars[2], p3 = uSkyStars[3], p4 = uSkyStars[4], p6 = uSkyStars[6];
    float angle = p3.w * 3.14159265 / 180.0;
    float c = cos(angle), s = sin(angle);
    vec3 p = normalize(vec3(uDir.x * c - uDir.z * s, uDir.y, uDir.x * s + uDir.z * c)) * (200.0 * p0.z);
    vec3 cell = floor(p);
    vec3 f = fract(p) - vec3(0.5);
    float r0 = starHash(cell + vec3(p6.y * 0.618034));
    float soft = clamp(p1.w, 0.0, 1.0);
    float w = max(mix(0.0, 0.01, soft), 1e-5);
    float sz = mix(p3.x, p3.y, starHash(vec3(r0 + p4.x * 0.618034, p4.x + 1.7, r0 * 3.13 + 0.11)));
    float r2 = dot(f, f);
    float g = mix(exp2(-r2 * sz), exp2(-r2 * sz * 0.24), mix(0.12, 0.68, soft));
    vec3 tint = mix(p1.rgb, p2.rgb, starHash(vec3(r0 + p6.x * 0.7548777, p6.x + 9.2, r0 * 5.27 + 0.37)));
    float density = textureLod(uSkyStarTex, rotatedSkyUv(uDir, angle), 0.0).r;
    float scale = smoothstep(p0.x - w, p0.x + w, r0)
      * mix(g * g, sqrt(clamp(g, 0.0, 1.0)), soft)
      * (1.0 + 3.0 * step(0.9995, r0))
      * 2.0 * p0.y
      * fract(r0 * 4.394 + p4.x)
      * clamp(density - p2.w, 0.0, 1.0);
    return tint * scale;
  }
  vec2 sphereSpan(vec3 origin, vec3 dir, vec3 center, float radius) {
    vec3 o = origin - center;
    float b = dot(o, dir);
    float disc = b * b - (dot(o, o) - radius * radius);
    if (disc <= 0.0) return vec2(0.0, -1.0);
    float root = sqrt(disc);
    float enter = max(0.0, -b - root);
    return vec2(enter, -b + root - enter);
  }
  vec3 evalPlanetAtmo(vec3 uDir, int idx) {
    vec4 a = uPlAtmo0[idx];
    vec4 b = uPlAtmo1[idx];
    vec3 center = uPlOrigin[idx];
    vec3 light = uPlLight[idx].xyz;
    float surface = a.w;
    float top = a.w + a.x;
    vec2 shell = sphereSpan(vec3(0.0), uDir, center, top);
    if (shell.y <= 0.0) return vec3(0.0);
    float len = shell.y;
    vec2 ground = sphereSpan(vec3(0.0), uDir, center, surface);
    if (ground.y > 0.0 && ground.x > 0.0) len = min(len, ground.x - shell.x);
    if (len <= 0.0) return vec3(0.0);
    vec3 beta = a.z * vec3(1.0 / 4096.0, 0.0012673497, 0.002668021);
    int vSteps = int(clamp(a.y, 1.0, 8.0));
    int lSteps = int(clamp(b.x, 1.0, 4.0));
    float stepLen = len / float(vSteps);
    vec3 p = uDir * (shell.x + 0.5 * stepLen);
    float depth = 0.0;
    vec3 sum = vec3(0.0);
    for (int i = 0; i < 8; i++) {
      if (i >= vSteps) break;
      float density = exp((-(distance(p, center) - surface) / max(a.x, 1e-3)) * b.y) * stepLen;
      depth += density;
      vec2 lSpan = sphereSpan(p, light, center, top);
      float lStep = max(lSpan.y, 0.0) / float(lSteps);
      vec3 q = p + light * (0.5 * lStep);
      float lDepth = 0.0;
      for (int j = 0; j < 4; j++) {
        if (j >= lSteps) break;
        lDepth += exp((-max(distance(q, center) - surface, 0.0) / max(a.x, 1e-3)) * b.y);
        q += light * lStep;
      }
      sum += exp(-beta * (lDepth * lStep + depth)) * density;
      p += uDir * stepLen;
    }
    float mu = dot(-uDir, light);
    vec3 inscat = sum * ((3.0 / (16.0 * 3.14159265)) * (1.0 + mu * mu) * b.z) * beta;
    vec3 hsv = rgb2hsv(max(inscat, vec3(0.0)));
    hsv.x = fract(abs(hsv.x) + b.w);
    return hsv2rgb(hsv);
  }
  vec4 evalSkyPlanet(vec3 uDir, int idx, sampler2D mainTex, sampler2D emisTex, sampler2D ringTex) {
    vec3 center = uPlCenter[idx].xyz;
    float radius = uPlParams[idx].x;
    float k = dot(uDir, center);
    float disc = radius * radius - 1.0 + k * k;
    bool hit = disc > 0.0 && k > 0.0;
    vec3 n = (uDir * (k - sqrt(max(disc, 0.0))) - center) / max(radius, 1e-5);
    vec3 up = uPlUp[idx];
    float h = -dot(n, up);
    vec3 eq = normalize(n + up * h + vec3(1e-6));
    float s = sign(dot(eq, uPlRight[idx]));
    if (s == 0.0) s = 1.0;
    float u = clamp(-s, 0.0, 1.0) + (s * acos(clamp(dot(eq, uPlFwd[idx]), -1.0, 1.0))) / (2.0 * 3.14159265);
    float v = clamp(0.5 - asin(clamp(-h, -1.0, 1.0)) / 3.14159265, 0.002, 0.998);
    float lit = clamp(clamp(dot(uPlLight[idx].xyz, n), 0.0, 1.0) * uPlParams[idx].y + uPlParams[idx].z, 0.0, 1.0);
    vec3 rgb = vec3(0.0);
    if (hit) {
      vec4 texel = textureLod(mainTex, vec2(u, v), 0.0);
      vec3 glow = uPlParams[idx].w > 0.5 ? textureLod(emisTex, vec2(u, v), 0.0).rgb * uPlEmis[idx].rgb : vec3(0.0);
      rgb = (texel.rgb * lit + glow) * (texel.a * texel.a);
    }
    vec4 rp = uPlRing[idx];
    if (rp.y != 0.0) {
      vec3 q = uDir * (abs(dot(up, center)) / max(abs(dot(up, uDir)), 1e-6)) - center;
      float r = length(q);
      vec3 qn = q / max(r, 1e-6);
      bool valid = abs(dot(up, q)) < 0.001 * max(r, 1.0);
      float rv = (valid ? r : 0.0) * rp.y + rp.z;
      float rs = sign(dot(qn, uPlRight[idx]));
      if (rs == 0.0) rs = 1.0;
      float ru = clamp(-rs, 0.0, 1.0) + (rs * acos(clamp(dot(qn, uPlFwd[idx]), -1.0, 1.0))) / (2.0 * 3.14159265);
      vec4 ringTexel = textureLod(ringTex, vec2(ru, clamp(rv, 0.002, 0.998)), 0.0);
      float rMask = (rv > 0.0 && rv < 1.0) ? 1.0 : 0.0;
      if (hit && dot(uDir, qn) >= 0.0) rMask = 0.0;
      float rc = clamp(-dot(uPlLight[idx].xyz, qn), 0.0, 1.0);
      float shadowed = 1.0 - clamp(max(((radius - r * sqrt(max(1.0 - rc * rc, 0.0))) * rp.x) / max(rp.w, 1e-4) + 1.0, 0.0), 0.0, 1.0);
      vec4 tinted = ringTexel * uPlRingCol[idx] * (shadowed * clamp(abs(dot(uPlLight[idx].xyz, up)) + 0.4, 0.0, 1.0));
      rgb += tinted.rgb * (tinted.a * rMask);
    }
    float horizon = mix(1.0, clamp(uDir.y, 0.0, 1.0), uPlEmis[idx].w);
    rgb *= uPlColor[idx].rgb * horizon;
    if (uPlLight[idx].w > 0.5) {
      vec3 rim = evalPlanetAtmo(uDir, idx);
      rgb += mix(rim * lit, rim, uPlColor[idx].w) * horizon;
    }
    return vec4(rgb, hit ? 1.0 : 0.0);
  }
  float sampleRayCloud(float u, float v) {
    float su = step(0.5, u), sv = step(0.5, v);
    vec4 mask = vec4((1.0 - su) * sv, su * sv, (1.0 - su) * (1.0 - sv), su * (1.0 - sv));
    ivec2 texel = ivec2(fract(vec2(u, v) * 2.0) * vec2(textureSize(uRayClouds, 0)));
    return dot(mask, texelFetch(uRayClouds, texel, 0));
  }
  vec2 rayPlanetUv(vec3 n) {
    vec3 t = vec3(dot(n, uRayTilt0), dot(n, uRayTilt1), dot(n, uRayTilt2));
    return vec2(atan(t.z, t.x) / (2.0 * 3.14159265) + uRayUv.x, (t.y + 1.0) * 0.5);
  }
  vec4 evalRayPlanet(vec3 uDir) {
    vec3 o = uRayOrigin.xyz;
    float radius = uRayOrigin.w;
    vec3 light = uRayLight;
    float b = dot(uDir, o);
    float c = dot(o, o);
    float disc = 4.0 * b * b - 4.0 * (c - radius * radius);
    bool hit = disc > 0.0 && b < 0.0;
    vec3 point = o + uDir * (-b - 0.5 * sqrt(max(disc, 0.0)));
    vec3 n = normalize(point);
    vec2 uv = rayPlanetUv(n);
    vec2 baseUv = vec2(uv.x + uRayUv.y, uv.y) * uRayUv.zw;
    // Project one pixel onto the sphere. The footprint grows at grazing
    // angles under the aurora. The cloud atlas still uses point sampling.
    float footprint = uRayPixelAngle * length(point - o)
      / (radius * max(dot(-uDir, n), 0.1) * 6.28318530718);
    vec4 base = textureLod(uRayBase, baseUv, log2(max(1.0, float(textureSize(uRayBase, 0).x) * footprint)));
    vec4 rsm = textureLod(uRayRsm, baseUv, log2(max(1.0, float(textureSize(uRayRsm, 0).x) * footprint)));
    vec3 surface = vec3(0.0);
    float rimMask = 1.0;
    if (hit) {
      float cl = sampleRayCloud(fract(uv.x * 2.0), uv.y);
      float clCol = cl * uRaySurface.x;
      float shadow = 1.0;
      if (uRayMie.w > 0.5) {
        float along = dot(point, light);
        float shell = uRayRadii.z;
        float toShell = sqrt(max(shell * shell - (radius * radius - along * along), 0.0)) - along;
        vec2 shUv = rayPlanetUv(normalize(point + light * toShell));
        float occ = sampleRayCloud(fract(shUv.x * 2.0), shUv.y);
        shadow = 1.0 - clamp(step(0.1, occ) * occ * (1.0 - cl), 0.0, 1.0) / (1.0 + toShell * toShell * 1e-7);
      }
      float rough = uRaySurface.z * (uRaySurface.w > 0.5 ? rsm.r : 1.0);
      rough = mix(rough, clCol, cl * uRaySurface.x);
      vec3 view = -uDir;
      float nDotL = dot(n, light);
      float a = max(rough * rough, 0.0078125);
      float a2 = a * a;
      vec3 hv = normalize(light + view);
      float nDotH = clamp(dot(n, hv), 0.0, 1.0);
      float lDotH = clamp(dot(light, hv), 0.0, 1.0);
      float denom = nDotH * nDotH * (a2 - 1.0) + 1.00001;
      float spec = (0.04 * a2) / (denom * denom * max(0.1, lDotH * lDotH) * (4.0 * a + 2.0));
      vec3 land = base.rgb * uRayTint;
      vec3 sea = mix(uRaySeaShallow, uRaySeaDeep, rsm.g);
      vec3 alb = mix(mix(land, sea, rsm.b), vec3(clCol * uRaySurface.y), cl) * 0.96;
      float term = 1.0 / (1.0 + exp(-20.0 * nDotL));
      surface = (vec3(spec) + alb) * term * uRayLightCol
        + uRayFresnel * ((1.0 - clamp(dot(view, n), 0.0, 1.0)) * max(0.0, nDotL))
        + uRayIndirect;
      surface = mix(surface * uRayCloudShadow, surface, shadow);
      float rimEdge = clamp(1.0 - smoothstep(0.0, 0.65, dot(n, view)), 0.0, 1.0);
      rimMask = mix(shadow, 1.0, rimEdge * rimEdge);
    }
    vec3 atmosphere = vec3(0.0);
    if (b <= 0.0) {
      float top = uRayRadii.y, ground = uRayRadii.x;
      float dist = sqrt(c);
      float cosine = -b / max(dist, 1e-4);
      float perp = dist * sqrt(max(1.0 - cosine * cosine, 0.0));
      float shell = sqrt(max(4.0 * b * b - 4.0 * (c - top * top), 0.0));
      float t = (-2.0 * b - shell) * 0.5;
      float misses = step(radius, perp);
      float endT = mix(
        max(dist * cosine - sqrt(max(radius * radius - perp * perp, 0.0)), 0.0),
        (-2.0 * b + shell) * 0.5,
        misses
      );
      int steps = int(clamp(uRayRadii.w, 1.0, 6.0));
      float dt = max(endT - t, 0.0) / float(steps);
      float mu = dot(uDir, light);
      float g = uRayHeights.z;
      float height = max(top - ground, 1e-3);
      vec2 depth = vec2(0.0);
      vec3 raySum = vec3(0.0), mieSum = vec3(0.0);
      for (int i = 0; i < 6; i++) {
        if (i >= steps) break;
        vec3 x = o + uDir * (t + dt * 0.5);
        float r = length(x);
        float h = r - ground;
        vec2 dens = exp(vec2(-h) / max(uRayHeights.xy, vec2(1e-3))) * dt;
        depth += dens;
        float along = dot(light, x);
        vec3 sunTr = vec3(1.0);
        if (uRayHeights.w > 0.5) {
          sunTr = textureLod(uRayLut, vec2(clamp(h / height, 0.0, 1.0), min((1.0 - along / max(r, 1e-3)) * 0.5, 0.99)), 0.0).rgb;
        } else {
          float span = max(-along + sqrt(max(along * along - (dot(x, x) - top * top), 0.0)), 0.0);
          vec2 lDepth = exp(vec2(-(length(x + light * (span * 0.5)) - ground)) / max(uRayHeights.xy, vec2(1e-3))) * span;
          sunTr = exp(-uRayMie.rgb * lDepth.y - uRayRayleigh.rgb * lDepth.x);
        }
        vec3 tr = exp(-uRayMie.rgb * depth.y - uRayRayleigh.rgb * depth.x) * sunTr;
        raySum += tr * dens.x;
        mieSum += tr * dens.y;
        t += dt;
      }
      float phR = ((1.0 + mu * mu) * 3.0) / (16.0 * 3.14159265);
      float phM = ((misses / 3.14159265) * (1.0 - g * g) * (mu * mu + 1.0))
        / max(pow(max(1.0 + g * g - 2.0 * mu * g, 0.0), 1.5) * (2.0 + g * g), 1e-4);
      atmosphere = (uRayRayleigh.rgb * phR * raySum + uRayMie.rgb * phM * mieSum + uRayAmbient * depth.x) * uRayRayleigh.w;
    }
    vec3 inscatter = max(atmosphere * (uRaySunIllum / 3.14159265), vec3(0.0)) * rimMask;
    return vec4(inscatter + surface, hit ? 1.0 : 0.0);
  }
  vec4 evalCloudLayer(vec3 uDir) {
    if (uSkyFlags.y == 0 || uDir.y <= 0.0) return vec4(0.0);
    float az = atan(uDir.x, uDir.z) - uSkyCloudParams.x;
    vec2 uv = vec2(fract(az / (2.0 * 3.14159265) + 0.5), clamp(2.0 * asin(clamp(uDir.y, -1.0, 1.0)) / 3.14159265, 0.002, 0.998));
    vec4 texel = textureLod(uSkyCloudTex, uv, 0.0);
    vec3 contrasted = (texel.rgb - 0.5) * uSkyCloudParams.y + 0.5;
    vec4 cloud = vec4(contrasted, texel.a) * vec4(uSkyCloudOpacity, 1.0, 1.0);
    cloud = mix(cloud, vec4(max(cloud.r, cloud.g)), uSkyCloudParams.z) * uSkyCloudTint;
    return vec4(max(cloud.rgb, vec3(0.0)), clamp(cloud.a, 0.0, 1.0));
  }
  vec3 evalSunDisc(vec3 uDir) {
    float c = pow(clamp(dot(uSkySunDiscDir.xyz, uDir), 0.0, 1.0), 20.0);
    float lobe = (0.0100164 * (1.0 + c * c)) / max(pow(max(1.9801 - 1.98 * c, 1e-5), uSkySunDiscCol.w), 1e-4);
    float shaped = mix(smoothstep(0.5, 1.0, lobe) * lobe, lobe, uSkySunDiscDir.w);
    return clamp(uSkySunDiscCol.rgb * shaped, vec3(0.0), vec3(3.0));
  }
  void main() {
    vec4 a = uInvViewProj * vec4(vNdc, -1.0, 1.0);
    vec4 b = uInvViewProj * vec4(vNdc, 1.0, 1.0);
    vec3 dir = normalize(b.xyz / b.w - a.xyz / a.w);
    if (uSkyPlanet.y <= uSkyPlanet.x) {
      outColor = encodeSceneOut(skyColor(dir), 1.0);
      return;
    }
    vec3 uDir = vec3(-dir.x, dir.y, dir.z);
    vec3 atmo = atmoSkyRadiance(uDir, 16);

    vec3 planets = vec3(0.0);
    float mask = 0.0;
    if (uPlCenter[0].w > 0.5) {
      vec4 p0 = evalSkyPlanet(uDir, 0, uSkyPl0Main, uSkyPl0Emis, uSkyPl0Ring);
      planets += p0.rgb;
      mask = max(mask, p0.a);
    }
    if (uPlCenter[1].w > 0.5) {
      vec4 p1 = evalSkyPlanet(uDir, 1, uSkyPl1Main, uSkyPl1Emis, uSkyPl1Ring);
      planets += p1.rgb;
      mask = max(mask, p1.a);
    }
    float unmasked = clamp(1.0 - mask, 0.0, 1.0);
    vec4 cloud = evalCloudLayer(uDir);
    float behind = 1.0 - uSkyCloudParams.w;
    float over = cloud.a * (1.0 - mask * behind);
    vec3 cel = planets * (1.0 - over) + cloud.rgb * over + planets * (cloud.a * behind * unmasked);
    vec3 nebTex = vec3(0.0);
    if (uSkyFlags.x != 0) {
      nebTex = textureLod(uSkyNebulaTex, rotatedSkyUv(uDir, uSkyNebula.w), 0.0).rgb;
      cel += nebTex * uSkyNebula.rgb * mix(1.0, unmasked, uSkyNebulaMask);
    }
    if (uSkyStarFlags.x != 0) {
      float starMask = unmasked
        * clamp(1.0 - length(nebTex) * uSkyStars[4].w, 0.0, 1.0)
        * mix(1.0, 1.0 - cloud.a, uSkyStars[3].z);
      cel += evalSkyStars(uDir) * starMask;
    }
    float skyVis = 1.0 - over;
    if (uSkyStarFlags.y != 0) {
      vec4 rp = evalRayPlanet(uDir);
      // Preview only. Apply the same luminance shoulder to the disc and
      // scattering on both sides of its silhouette, before HDR polar layers.
      float luminance = dot(max(rp.rgb, vec3(0.0)), vec3(0.2126, 0.7152, 0.0722));
      vec3 disc = rp.rgb / (1.0 + uPlanetBrightness.y * max(0.0, luminance - 0.18));
      cel = cel * (1.0 - rp.a) + disc * uPlanetBrightness.x;
      skyVis *= 1.0 - rp.a;
    }
    if (uSkyFlags.w != 0) {
      cel += evalSunDisc(uDir) * skyVis;
    }
    vec3 sky = atmo * skyVis + cel;
    sky = applyFog(sky, uEye, uEye + dir * max(uSkyDist, 100.0));
    outColor = encodeSceneOut(sky, 1.0);
  }`;

  const POST_VS = `#version 300 es
  out vec2 vUv;
  void main() {
    vec2 p = vec2((gl_VertexID & 1) * 4 - 1, (gl_VertexID >> 1) * 4 - 1);
    vUv = p * 0.5 + 0.5;
    gl_Position = vec4(p, 0.0, 1.0);
  }`;

  // Half-res XeGTAO + 8-step Screen-Space Contact Shadows (gtao-shader.ts + contact-shadow).
  // Outputs RG8: R = GTAO visibility [0.03..1], G = contact shadow visibility [0..1].
  const GTAO_FS = `#version 300 es
  precision highp float;
  in vec2 vUv;
  uniform sampler2D uDepth;
  uniform sampler2D uGbuf;
  uniform mat4 uView;
  uniform vec4 uProjInfo; // x: 1/proj[0], y: 1/proj[5], z: proj[10], w: proj[14]
  uniform vec2 uFullSize;
  uniform vec3 uSunView; // view-space unit vector towards sun (w > 0 via uSunOn)
  uniform float uSunOn;
  out vec4 outColor;

  vec3 octDecode(vec2 e) {
    vec2 f = e * 2.0 - 1.0;
    vec3 n = vec3(f.xy, 1.0 - abs(f.x) - abs(f.y));
    float t = clamp(-n.z, 0.0, 1.0);
    n.x += n.x >= 0.0 ? -t : t;
    n.y += n.y >= 0.0 ? -t : t;
    return normalize(n);
  }
  float linDepth(float d) {
    return uProjInfo.w / ((d * 2.0 - 1.0) + uProjInfo.z);
  }
  vec3 viewPosFromUv(vec2 uv, float d) {
    float z = linDepth(d);
    vec2 ndc = uv * 2.0 - 1.0;
    return vec3(ndc.x * uProjInfo.x * z, ndc.y * uProjInfo.y * z, -z);
  }
  vec2 uvFromViewPos(vec3 vp) {
    float z = max(-vp.z, 1e-4);
    return vec2((vp.x / (z * uProjInfo.x)) * 0.5 + 0.5, (vp.y / (z * uProjInfo.y)) * 0.5 + 0.5);
  }

  void main() {
    ivec2 fullPx = clamp(ivec2(vUv * uFullSize), ivec2(0), ivec2(uFullSize) - ivec2(1));
    float d0 = texelFetch(uDepth, fullPx, 0).r;
    vec4 gb = texelFetch(uGbuf, fullPx, 0);
    if (d0 >= 0.99999 || gb.a <= 0.001) {
      outColor = vec4(1.0, 1.0, 0.0, 1.0);
      return;
    }
    vec3 p = viewPosFromUv(vUv, d0);
    float z0 = -p.z;
    vec3 worldN = octDecode(gb.rg);
    vec3 n = normalize(mat3(uView) * worldN);
    vec3 v = normalize(-p);

    // 1. XeGTAO (3 slices x 3 steps per side, radius = 4 m, power = 2.2, thin = 2.0)
    ivec2 hp = ivec2(gl_FragCoord.xy);
    float noise = fract(52.9829189 * fract(0.06711056 * float(hp.x) + 0.00583715 * float(hp.y)));
    float jitter = fract(noise * 3.73 + float((hp.x + hp.y) & 3) * 0.25);
    const float RADIUS = 4.0;
    float screenRadius = clamp((RADIUS * 0.5) / max(z0 * uProjInfo.x, 1e-3), 0.003, 0.14);
    float vis = 0.0;
    for (int s = 0; s < 3; s++) {
      float phi = ((float(s) + noise) / 3.0) * 3.14159265;
      vec2 omega = vec2(cos(phi), sin(phi));
      vec3 dirV = vec3(omega.x, omega.y, 0.0);
      vec3 ortho = dirV - v * dot(dirV, v);
      vec3 axis = normalize(cross(ortho, v));
      vec3 projN = n - axis * dot(n, axis);
      float projLen = clamp(length(projN), 1e-4, 1.0);
      float cosN = clamp(dot(projN / projLen, v), -1.0, 1.0);
      float signN = dot(ortho, projN) >= 0.0 ? -1.0 : 1.0;
      float angleN = signN * acos(cosN);
      vec2 horizons = vec2(-1.0);
      for (int side = 0; side < 2; side++) {
        float sgn = side == 0 ? 1.0 : -1.0;
        for (int k = 0; k < 3; k++) {
          float fracStep = (float(k) + 0.3 + jitter * 0.7) / 3.0;
          vec2 suv = vUv + omega * (sgn * fracStep * screenRadius) * vec2(1.0, uFullSize.x / max(uFullSize.y, 1.0));
          if (suv.x < 0.001 || suv.x > 0.999 || suv.y < 0.001 || suv.y > 0.999) continue;
          float sd = textureLod(uDepth, suv, 0.0).r;
          if (sd >= 0.99999) continue;
          vec3 sp = viewPosFromUv(suv, sd);
          vec3 delta = sp - p;
          float lenSq = dot(delta, delta);
          if (lenSq <= 1e-6 || lenSq > RADIUS * RADIUS * 2.25) continue;
          float invLen = inversesqrt(lenSq);
          float hCos = dot(delta, v) * invLen;
          // Thin-occluder & distance falloff window
          float distNorm = (1.0 / invLen) / RADIUS;
          float wFalloff = clamp(1.25 - distNorm, 0.0, 1.0);
          float thinComp = clamp((-delta.z) * 0.35 + 1.0, 0.25, 1.0);
          hCos = mix(-1.0, hCos, wFalloff * thinComp);
          if (side == 0) horizons.x = max(horizons.x, hCos);
          else horizons.y = max(horizons.y, hCos);
        }
      }
      float h0 = -acos(clamp(horizons.x, -1.0, 1.0));
      float h1 =  acos(clamp(horizons.y, -1.0, 1.0));
      h0 = angleN + max(h0 - angleN, -1.5707963);
      h1 = angleN + min(h1 - angleN,  1.5707963);
      float arc0 = (cosN + 2.0 * h0 * sin(angleN) - cos(2.0 * h0 - angleN)) * 0.25;
      float arc1 = (cosN + 2.0 * h1 * sin(angleN) - cos(2.0 * h1 - angleN)) * 0.25;
      vis += projLen * (arc0 + arc1);
    }
    vis = clamp(vis / 3.0, 0.0, 1.0);
    float ao = max(pow(vis, 2.05), 0.06);

    // 2. 8-step Screen-Space Contact Shadow along sun ray (fine micro-detail crevices < 90 m)
    float contact = 1.0;
    if (uSunOn > 0.5 && z0 < 95.0 && dot(n, uSunView) > 0.02) {
      float maxLen = clamp(z0 * 0.06, 0.22, 1.85);
      float thickness = max(0.14, z0 * 0.032);
      vec3 startP = p + n * max(0.015, z0 * 0.0025);
      for (int i = 0; i < 8; i++) {
        float t = ((float(i) + 0.35 + noise * 0.65) / 8.0) * maxLen;
        vec3 rp = startP + uSunView * t;
        if (rp.z >= -0.25) break;
        vec2 ruv = uvFromViewPos(rp);
        if (ruv.x < 0.002 || ruv.x > 0.998 || ruv.y < 0.002 || ruv.y > 0.998) break;
        float sd = textureLod(uDepth, ruv, 0.0).r;
        if (sd >= 0.99999) continue;
        float sceneZ = linDepth(sd);
        float rayZ = -rp.z;
        float diff = rayZ - sceneZ;
        if (diff > max(0.012, z0 * 0.002) && diff < thickness) {
          contact = min(contact, mix(0.18, 1.0, smoothstep(70.0, 95.0, z0)));
          break;
        }
      }
    }
    outColor = vec4(ao, contact, 0.0, 1.0);
  }`;

  // 4x4 depth-aware bilateral upsample for half-res (XeGTAO, ContactShadow) -> full-res RG8 (gtao-shader.ts fsGtaoBlur)
  const GTAO_BLUR_FS = `#version 300 es
  precision highp float;
  in vec2 vUv;
  uniform sampler2D uAoHalf;
  uniform sampler2D uDepth;
  uniform vec2 uHalfTexel;
  uniform vec2 uProjZW; // proj[10], proj[14]
  out vec4 outColor;
  float linDepth(float d) {
    return uProjZW.y / ((d * 2.0 - 1.0) + uProjZW.x);
  }
  void main() {
    ivec2 px = ivec2(gl_FragCoord.xy);
    float d0 = texelFetch(uDepth, px, 0).r;
    if (d0 >= 0.99999) {
      outColor = vec4(1.0, 1.0, 0.0, 1.0);
      return;
    }
    float z0 = linDepth(d0);
    float thresh = 0.05 * z0 + 0.12;
    vec2 sum = vec2(0.0);
    float wSum = 0.0;
    for (int dy = -1; dy <= 1; dy++) {
      for (int dx = -1; dx <= 1; dx++) {
        vec2 tuv = vUv + vec2(float(dx), float(dy)) * uHalfTexel;
        float td = textureLod(uDepth, tuv, 0.0).r;
        float tz = linDepth(td);
        float w = abs(tz - z0) < thresh ? 1.0 : 0.0;
        sum += textureLod(uAoHalf, tuv, 0.0).rg * w;
        wSum += w;
      }
    }
    outColor = vec4(wSum > 0.0 ? sum / wSum : vec2(1.0), 0.0, 1.0);
  }`;

  // Half-res Screen-Space Reflections (ssr-shader.ts: linear/hierarchical screen march + mip cone sample)
  const SSR_FS = `#version 300 es
  precision highp float;
  in vec2 vUv;
  uniform sampler2D uDepth;
  uniform sampler2D uGbuf;
  uniform sampler2D uColor;
  uniform mat4 uView;
  uniform mat4 uProj;
  uniform vec4 uProjInfo; // 1/proj[0], 1/proj[5], proj[10], proj[14]
  uniform vec2 uFullSize;
  uniform float uHasMips;
  out vec4 outColor;

  vec3 octDecode(vec2 e) {
    vec2 f = e * 2.0 - 1.0;
    vec3 n = vec3(f.xy, 1.0 - abs(f.x) - abs(f.y));
    float t = clamp(-n.z, 0.0, 1.0);
    n.x += n.x >= 0.0 ? -t : t;
    n.y += n.y >= 0.0 ? -t : t;
    return normalize(n);
  }
  float linDepth(float d) {
    return uProjInfo.w / ((d * 2.0 - 1.0) + uProjInfo.z);
  }
  vec3 viewPosFromUv(vec2 uv, float d) {
    float z = linDepth(d);
    vec2 ndc = uv * 2.0 - 1.0;
    return vec3(ndc.x * uProjInfo.x * z, ndc.y * uProjInfo.y * z, -z);
  }
  vec3 projectView(vec3 vp) {
    vec4 clip = uProj * vec4(vp, 1.0);
    vec3 ndc = clip.xyz / max(clip.w, 1e-4);
    return vec3(ndc.xy * 0.5 + 0.5, ndc.z * 0.5 + 0.5);
  }

  void main() {
    ivec2 fullPx = clamp(ivec2(vUv * uFullSize), ivec2(0), ivec2(uFullSize) - ivec2(1));
    float d0 = texelFetch(uDepth, fullPx, 0).r;
    vec4 gb = texelFetch(uGbuf, fullPx, 0);
    float rough = gb.b;
    if (d0 >= 0.99999 || gb.a <= 0.001 || rough > 0.68) {
      outColor = vec4(0.0);
      return;
    }
    vec3 p = viewPosFromUv(vUv, d0);
    float z0 = -p.z;
    if (z0 > 220.0) {
      outColor = vec4(0.0);
      return;
    }
    vec3 v = normalize(-p);
    vec3 n = normalize(mat3(uView) * octDecode(gb.rg));
    vec3 r = normalize(mix(reflect(-v, n), n, rough * rough * 0.45));
    // Fade rays pointing nearly back towards the camera (DEFAULT_POST mirrorMul = 2, mirrorAdd = -1)
    float camFade = clamp(1.0 - clamp(r.z * 2.0 - 1.0, 0.0, 1.0), 0.0, 1.0);
    float roughFade = 1.0 - smoothstep(0.32, 0.68, rough);
    float distFade = 1.0 - smoothstep(140.0, 220.0, z0);
    float baseWeight = camFade * roughFade * distFade;
    if (baseWeight <= 0.01) {
      outColor = vec4(0.0);
      return;
    }

    float maxWorldDist = min(85.0, max(12.0, z0 * 1.35));
    // Clamp end point in front of camera near plane (-0.6)
    float maxT = r.z > 1e-4 ? min(maxWorldDist, (-0.6 - p.z) / r.z) : maxWorldDist;
    if (maxT <= 0.2) {
      outColor = vec4(0.0);
      return;
    }
    vec3 startUvD = vec3(vUv, d0);
    vec3 endUvD = projectView(p + r * maxT);
    vec3 delta = endUvD - startUvD;
    // Clip ray to [0.002..0.998] screen box
    float clipT = 1.0;
    if (delta.x > 1e-5) clipT = min(clipT, (0.998 - startUvD.x) / delta.x);
    else if (delta.x < -1e-5) clipT = min(clipT, (0.002 - startUvD.x) / delta.x);
    if (delta.y > 1e-5) clipT = min(clipT, (0.998 - startUvD.y) / delta.y);
    else if (delta.y < -1e-5) clipT = min(clipT, (0.002 - startUvD.y) / delta.y);
    clipT = clamp(clipT, 0.0, 1.0);
    delta *= clipT;
    if (dot(delta.xy * uFullSize, delta.xy * uFullSize) < 9.0) {
      outColor = vec4(0.0);
      return;
    }

    ivec2 hp = ivec2(gl_FragCoord.xy);
    float jitter = fract(52.9829189 * fract(0.06711056 * float(hp.x) + 0.00583715 * float(hp.y)));
    const int STEPS = 20;
    float prevT = 0.0;
    float hitT = -1.0;
    for (int i = 1; i <= STEPS; i++) {
      float u = (float(i) - 0.65 + jitter * 0.65) / float(STEPS);
      // Quadratic stride: fine steps close to contact, wider steps far away
      float t = mix(u, u * u, 0.55);
      vec3 cur = startUvD + delta * t;
      float sd = textureLod(uDepth, cur.xy, 0.0).r;
      if (sd >= 0.99999) { prevT = t; continue; }
      float rayZ = linDepth(cur.z);
      float sceneZ = linDepth(sd);
      float diff = rayZ - sceneZ;
      float thick = max(0.30, sceneZ * 0.065);
      if (diff > 0.02 && diff < thick) {
        // 3 binary-search refinement steps between prevT and t
        float lo = prevT, hi = t;
        for (int b = 0; b < 3; b++) {
          float mid = 0.5 * (lo + hi);
          vec3 mc = startUvD + delta * mid;
          float msd = textureLod(uDepth, mc.xy, 0.0).r;
          if (linDepth(mc.z) > linDepth(msd)) hi = mid;
          else lo = mid;
        }
        hitT = hi;
        break;
      }
      prevT = t;
    }
    if (hitT < 0.0) {
      outColor = vec4(0.0);
      return;
    }
    vec3 hitUvD = startUvD + delta * hitT;
    vec2 border = min(hitUvD.xy, 1.0 - hitUvD.xy);
    float edgeFade = clamp(min(border.x, border.y) / 0.10, 0.0, 1.0);
    float alpha = baseWeight * edgeFade * (1.0 - hitT * 0.35);
    if (alpha <= 0.005) {
      outColor = vec4(0.0);
      return;
    }
    float mip = uHasMips > 0.5 ? clamp(rough * 4.5, 0.0, 3.0) : 0.0;
    vec3 hitCol = max(textureLod(uColor, hitUvD.xy, mip).rgb, vec3(0.0));
    outColor = vec4(min(hitCol, vec3(64.0)), clamp(alpha, 0.0, 1.0));
  }`;

  // Opaque Screen-Space Composite: applies XeGTAO + Contact Shadows + SSR onto opaque HDR color before transparents.
  const SS_COMPOSITE_FS = `#version 300 es
  precision highp float;
  in vec2 vUv;
  uniform sampler2D uOpaqueColor;
  uniform sampler2D uDepth;
  uniform sampler2D uGbuf;
  uniform sampler2D uAoTex;
  uniform sampler2D uSsrTex;
  uniform mat4 uView;
  uniform vec4 uProjInfo; // 1/proj[0], 1/proj[5], proj[10], proj[14]
  out vec4 outColor;

  vec3 octDecode(vec2 e) {
    vec2 f = e * 2.0 - 1.0;
    vec3 n = vec3(f.xy, 1.0 - abs(f.x) - abs(f.y));
    float t = clamp(-n.z, 0.0, 1.0);
    n.x += n.x >= 0.0 ? -t : t;
    n.y += n.y >= 0.0 ? -t : t;
    return normalize(n);
  }
  vec2 envBrdf(float rough, float nv) {
    vec4 r = rough * vec4(-1.0, -0.0275, -0.572, 0.022) + vec4(1.0, 0.0425, 1.04, -0.04);
    float a004 = min(r.x * r.x, exp2(-9.28 * nv)) * r.x + r.y;
    return vec2(-1.04, 1.04) * a004 + r.zw;
  }

  void main() {
    ivec2 px = ivec2(gl_FragCoord.xy);
    vec4 baseHdr = texelFetch(uOpaqueColor, px, 0);
    float d0 = texelFetch(uDepth, px, 0).r;
    vec4 gb = texelFetch(uGbuf, px, 0);
    if (d0 >= 0.99999 || gb.a <= 0.001) {
      outColor = baseHdr;
      return;
    }
    float z0 = uProjInfo.w / ((d0 * 2.0 - 1.0) + uProjInfo.z);
    // Fade screen-space AO & SSR cleanly with distance so distant atmospheric fog stays untouched
    float nearWeight = exp(-max(z0 - 8.0, 0.0) * 0.0075);
    vec2 aoContact = textureLod(uAoTex, vUv, 0.0).rg;
    float ao = mix(1.0, aoContact.r, nearWeight * 0.88);
    float contact = mix(1.0, aoContact.g, nearWeight * 0.72);
    vec3 lit = baseHdr.rgb * (ao * mix(0.68, 1.0, contact));

    vec4 ssr = textureLod(uSsrTex, vUv, 0.0);
    if (ssr.a > 0.004) {
      vec2 ndc = vUv * 2.0 - 1.0;
      vec3 vp = vec3(ndc.x * uProjInfo.x * z0, ndc.y * uProjInfo.y * z0, -z0);
      vec3 v = normalize(-vp);
      vec3 n = normalize(mat3(uView) * octDecode(gb.rg));
      float nv = clamp(abs(dot(n, v)), 1e-3, 1.0);
      float rough = gb.b;
      float f0Approx = clamp((gb.a - 0.08) / 0.92, 0.04, 1.0);
      vec2 ab = envBrdf(rough, nv);
      float specOcc = clamp(pow(nv + ao, exp2(-16.0 * rough - 1.0)) - 1.0 + ao, 0.0, 1.0);
      float brdfWeight = (f0Approx * ab.x + ab.y) * specOcc;
      lit += ssr.rgb * brdfWeight * ssr.a * nearWeight;
    }
    outColor = vec4(max(lit, vec3(0.0)), baseHdr.a);
  }`;

  // HDRP Bloom prefilter, separable Gaussian downsample & bicubic B-spline upsample (bloom-shader.ts)
  const BLOOM_PREFILTER_FS = `#version 300 es
  precision highp float;
  in vec2 vUv;
  uniform sampler2D uSrc;
  uniform vec2 uTexel;
  uniform vec4 uBloomKnee; // threshold, threshold - knee, 2 * knee, 0.25 / knee
  uniform float uExposure;
  out vec4 outColor;
  vec3 thresholdTap(vec2 off) {
    vec3 c = max(textureLod(uSrc, vUv + off * uTexel, 0.0).rgb, vec3(0.0));
    float br = max(c.r, max(c.g, c.b));
    float soft = clamp(br - uBloomKnee.y, 0.0, uBloomKnee.z);
    float mult = max(uBloomKnee.w * soft * soft, br - uBloomKnee.x) / max(br, 1e-4);
    return c * (mult * uExposure);
  }
  void main() {
    const vec2 offs[5] = vec2[5](vec2(0.0, 0.0), vec2(0.9, -0.4), vec2(-0.9, 0.4), vec2(0.4, 0.9), vec2(-0.4, -0.9));
    vec3 sum = vec3(0.0);
    float wSum = 0.0;
    for (int i = 0; i < 5; i++) {
      vec3 c = thresholdTap(offs[i]);
      float w = 1.0 / (dot(c, vec3(0.2126, 0.7152, 0.0722)) + 1.0);
      sum += c * w;
      wSum += w;
    }
    outColor = vec4(sum / max(wSum, 1e-5), 1.0);
  }`;

  const BLOOM_BLUR_H_FS = `#version 300 es
  precision highp float;
  in vec2 vUv;
  uniform sampler2D uSrc;
  uniform vec2 uTexel;
  out vec4 outColor;
  vec3 tap(float dx) { return textureLod(uSrc, vUv + vec2(dx * uTexel.x, 0.0), 0.0).rgb; }
  void main() {
    vec3 c = tap(0.0) * 0.22702703;
    c += (tap(-2.0) + tap(2.0)) * 0.19459459;
    c += (tap(-4.0) + tap(4.0)) * 0.12162162;
    c += (tap(-6.0) + tap(6.0)) * 0.05405405;
    c += (tap(-8.0) + tap(8.0)) * 0.01621622;
    outColor = vec4(c, 1.0);
  }`;

  const BLOOM_BLUR_V_FS = `#version 300 es
  precision highp float;
  in vec2 vUv;
  uniform sampler2D uSrc;
  uniform vec2 uTexel;
  out vec4 outColor;
  vec3 tap(float dy) { return textureLod(uSrc, vUv + vec2(0.0, dy * uTexel.y), 0.0).rgb; }
  void main() {
    vec3 c = tap(0.0) * 0.22702703;
    c += (tap(-1.38461538) + tap(1.38461538)) * 0.31621622;
    c += (tap(-3.23076923) + tap(3.23076923)) * 0.07027027;
    outColor = vec4(c, 1.0);
  }`;

  const BLOOM_UP_FS = `#version 300 es
  precision highp float;
  in vec2 vUv;
  uniform sampler2D uSrc;
  uniform sampler2D uHigh;
  uniform vec2 uLowSize;
  uniform float uScatter;
  out vec4 outColor;
  vec3 bicubic(vec2 uv) {
    vec2 p = uv * uLowSize + vec2(0.5);
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 w0 = vec2(1.0 / 6.0) + f * (vec2(-0.5) + f * (vec2(0.5) - f * (1.0 / 6.0)));
    vec2 w1 = vec2(2.0 / 3.0) + f * f * (vec2(-1.0) + 0.5 * f);
    vec2 w2 = vec2(1.0 / 6.0) + f * (vec2(0.5) + f * (vec2(0.5) - 0.5 * f));
    vec2 w3 = f * f * f * (1.0 / 6.0);
    vec2 g0 = w0 + w1;
    vec2 g1 = w2 + w3;
    vec2 h0 = vec2(-1.0) + w1 / max(g0, vec2(1e-5));
    vec2 h1 = vec2(1.0) + w3 / max(g1, vec2(1e-5));
    vec2 texel = vec2(1.0) / uLowSize;
    vec2 uv00 = (i + vec2(h0.x, h0.y) - vec2(0.5)) * texel;
    vec2 uv10 = (i + vec2(h1.x, h0.y) - vec2(0.5)) * texel;
    vec2 uv01 = (i + vec2(h0.x, h1.y) - vec2(0.5)) * texel;
    vec2 uv11 = (i + vec2(h1.x, h1.y) - vec2(0.5)) * texel;
    vec3 s = textureLod(uSrc, uv00, 0.0).rgb * g0.x + textureLod(uSrc, uv10, 0.0).rgb * g1.x;
    vec3 t = textureLod(uSrc, uv01, 0.0).rgb * g0.x + textureLod(uSrc, uv11, 0.0).rgb * g1.x;
    return s * g0.y + t * g1.y;
  }
  void main() {
    vec3 near = textureLod(uHigh, vUv, 0.0).rgb;
    outColor = vec4(mix(near, bicubic(vUv), uScatter), 1.0);
  }`;

  // Auto-exposure histogram sample packer (auto-exposure-shader.ts): 64x36 RGBA8 = (bin/255, frac, weight, 1)
  const METER_FS = `#version 300 es
  precision highp float;
  in vec2 vUv;
  uniform sampler2D uSrc;
  uniform vec3 uMeterParams; // evMin, evMax, centerWeight
  out vec4 outColor;
  void main() {
    vec3 color = max(textureLod(uSrc, vUv, 0.0).rgb, vec3(0.0));
    float lum = max(dot(color, vec3(0.2126729, 0.7151522, 0.072175)), 0.01);
    float ev = clamp(log2(lum), uMeterParams.x, uMeterParams.y);
    float x = ((ev - uMeterParams.x) / max(uMeterParams.y - uMeterParams.x, 1e-4)) * (16.0 - 0.0002);
    float bin = min(floor(x), 15.0);
    float f = fract(x);
    vec2 d = vUv - vec2(0.5);
    float weight = uMeterParams.z * (exp2(-170.56233 * dot(d, d)) - 1.0) + 1.0;
    outColor = vec4(bin / 255.0, f, clamp(weight, 0.0, 1.0), 1.0);
  }`;

  // Final Uber Tonemap + Bloom + Light Shafts + Vignette + URP/ACEScg Grading + Dither (tonemap-shader.ts)
  const POST_TONEMAP_FS = `#version 300 es
  precision highp float;
  in vec2 vUv;
  uniform sampler2D uScene;
  uniform sampler2D uBloom;
  uniform sampler2D uDepth;
  uniform int uMode;
  uniform vec4 uBloomKnee; // threshold, threshold - knee, 2 * knee, 0.25 / knee
  uniform vec4 uBloomTint; // tint.rgb, intensity (0 = off)
  uniform float uBloomSubtract;
  uniform vec4 uShaftUv; // sunUv.xy, blurIntensity, enabled
  uniform vec4 uShaftBloom; // tint.rgb * 2 * scale, threshold
  uniform vec2 uShaftRange; // maxBrightness, aspect
  uniform vec2 uVignette; // intensity, smoothness
  uniform float uFrameJitter;
  out vec4 outColor;
  ${COMMON}

  float gradNoise(vec2 px) {
    return fract(52.9829189 * fract(dot(px, vec2(0.06711056, 0.00583715))));
  }
  vec3 evalLightShaft(vec2 uv) {
    if (uShaftUv.w < 0.5) return vec3(0.0);
    vec2 toSun = uShaftUv.xy - uv;
    float reach = min(uShaftUv.z * 0.65, 0.92);
    vec2 stepUv = toSun * (reach / 12.0);
    vec2 p = uv;
    vec3 acc = vec3(0.0);
    for (int i = 0; i < 12; i++) {
      vec2 sp = clamp(p, vec2(0.002), vec2(0.998));
      float d = textureLod(uDepth, sp, 0.0).r;
      float skyMask = smoothstep(0.9965, 0.99995, d);
      if (skyMask > 0.0) {
        vec3 sc = max(textureLod(uScene, sp, 0.0).rgb, vec3(0.0));
        float lum = dot(sc, vec3(0.2126, 0.7152, 0.0722));
        float ex = clamp(lum - uShaftBloom.w, 0.0, uShaftRange.x) / max(lum, 1e-4);
        vec2 delta = (uShaftUv.xy - sp) * vec2(uShaftRange.y, 1.0);
        float radial = clamp(1.0 - 1.35 * length(delta), 0.0, 1.0);
        float edge = clamp(12.0 * sp.x * (1.0 - sp.x) * sp.y * (1.0 - sp.y), 0.0, 1.0);
        acc += sc * (ex * skyMask * radial * radial * edge);
      }
      p += stepUv;
    }
    return (acc / 12.0) * uShaftBloom.rgb;
  }
  void main() {
    ivec2 px = ivec2(gl_FragCoord.xy);
    vec3 color = max(texelFetch(uScene, px, 0).rgb, vec3(0.0));
    if (uMode != 0) {
      // Unlit / Tier / Normals / LOD debug views wrote display-ready sRGB into hdrTex when uHdrPass == 0
      outColor = vec4(color, 1.0);
      return;
    }
    color += evalLightShaft(vUv);
    color *= uPostExposure;
    if (uBloomTint.w > 0.0) {
      float br = max(color.r, max(color.g, color.b));
      float soft = clamp(br - uBloomKnee.y, 0.0, uBloomKnee.z);
      vec3 above = color * (max(uBloomKnee.w * soft * soft, br - uBloomKnee.x) / max(br, 1e-4));
      vec3 bloom = max(textureLod(uBloom, vUv, 0.0).rgb, vec3(0.0));
      vec3 compressed = pow(max(bloom, vec3(1e-5)), vec3(0.33)) * 1.4938 - vec3(0.7);
      bloom = mix(bloom, compressed, step(vec3(0.3), bloom * (1.0 - uBloomSubtract)));
      color += (bloom * uBloomTint.rgb - above * uBloomSubtract) * uBloomTint.w;
    }
    if (uVignette.x > 0.0) {
      vec2 dist = clamp(abs(vUv - vec2(0.5)) * (uVignette.x * 3.0), vec2(0.0), vec2(1.0));
      float factor = pow(clamp(1.0 - dot(dist, dist), 0.0, 1.0), uVignette.y * 5.0);
      color *= factor;
    }
    float dither = (gradNoise(gl_FragCoord.xy + vec2(uFrameJitter * 5.588238)) - 0.5) / 255.0;
    vec3 srgb = toSrgb(acesModified(max(color, vec3(0.0))));
    outColor = vec4(clamp(srgb + vec3(dither), 0.0, 1.0), 1.0);
  }`;

  function compile(gl, type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      throw new Error(gl.getShaderInfoLog(shader) || "shader compile failed");
    }
    return shader;
  }

  // ---------------------------------------------------------------- shadows
  // A WebGL2 reduction of endfield-noclip (0BSD)
  // packages/viewer/src/render/shadows/shadow-map.ts: noclip renders three
  // sharp cascades (12/30/80 m) plus an 800 m far layer at 2048 px each, fits
  // each layer as a sphere in a sun-aligned frame snapped to whole texels, and
  // pushes casters 1500 m back along the sun. Here: one sharp layer (80 m) and
  // the far layer, 2048 px each in one 4096x2048 depth atlas, 3x3 hardware PCF,
  // slope-scaled polygon offset plus a normal offset. Casters are the camera's
  // opaque selection and terrain only, so off-screen casters (noclip keeps them
  // within 250 m) are missing.
  // _TERRAIN_BLEND heightfield: texture unit (vertex stage; units 0-15 are the
  // fragment samplers), size, metres per texel, recentring snap.
  const TERRAIN_HT_UNIT = 16;
  // VFX and lit batches interleave. Preserve the 2D comparison texture on
  // unit 5. Unit 8's irradiance volume uses a separate TEXTURE_3D binding.
  const VFX_TEXTURE_UNITS = [0, 1, 2, 3, 4, 8, 6];
  const TERRAIN_HT_N = 256;
  const TERRAIN_HT_CELL = 1.0;
  const TERRAIN_HT_SNAP = 32;
  const SHADOW_SIZE = 2048;
  const SHADOW_SHARP = 80;
  const SHADOW_FAR = 800;
  const SHADOW_FAR_SNAP = 32;
  const SHADOW_CASTER_REACH = 1500;

  function createShadowTarget(gl) {
    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texStorage2D(gl.TEXTURE_2D, 1, gl.DEPTH_COMPONENT24, SHADOW_SIZE * 2, SHADOW_SIZE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_COMPARE_MODE, gl.COMPARE_REF_TO_TEXTURE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_COMPARE_FUNC, gl.LEQUAL);
    const fbo = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, tex, 0);
    gl.drawBuffers([gl.NONE]);
    gl.readBuffer(gl.NONE);
    const ok = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    return ok ? { tex, fbo, keys: [] } : null;
  }

  // Light-space matrix of one layer: sphere centre c (world) and radius r,
  // after shadow-map.ts fit(); column-major, maps to clip space [-1, 1].
  function shadowMatrix(towardsSun, c, r) {
    const z = towardsSun.map((v) => -v);
    const ref = Math.abs(z[1]) > 0.99 ? [1, 0, 0] : [0, 1, 0];
    const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
    const norm = (a) => { const l = Math.hypot(...a) || 1; return a.map((v) => v / l); };
    const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    const x = norm(cross(ref, z));
    const y = cross(z, x);
    // Snap the centre to whole texels in the light frame (stable edges).
    const texel = (2 * r) / SHADOW_SIZE;
    const cx = Math.round(dot(c, x) / texel) * texel;
    const cy = Math.round(dot(c, y) / texel) * texel;
    const cz = dot(c, z);
    const back = r + SHADOW_CASTER_REACH;
    const range = back + r;
    // clip.x = (p.x - cx) / r, clip.y = (p.y - cy) / r,
    // clip.z = 2 * (p.z - cz + back) / range - 1
    const rows = [
      [x[0] / r, x[1] / r, x[2] / r, -cx / r],
      [y[0] / r, y[1] / r, y[2] / r, -cy / r],
      [(2 * z[0]) / range, (2 * z[1]) / range, (2 * z[2]) / range, (2 * (back - cz)) / range - 1],
      [0, 0, 0, 1],
    ];
    const m = new Float32Array(16);
    for (let row = 0; row < 4; row += 1) for (let col = 0; col < 4; col += 1) m[col * 4 + row] = rows[row][col];
    return { m, texel };
  }

  const SHADOW_VIEW_REFRESH = 1000; // ms between view-only far-layer refreshes
  const SHADOW_LOAD_REFRESH = 4000; // ms between them while content is streaming
  const SHADOW_SHARP_SNAP = 4;
  const SHADOW_SHARP_CENTRE_SNAP = 4; // m: sharp-layer caster reuse cell and padding
  const IDENTITY = new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);

  function shadowLayers(cam) {
    const { fwd } = cameraBasis(cam);
    // The sharp layer covers the first SHADOW_SHARP metres of the view.
    const half = SHADOW_SHARP / 2;
    // The centre is snapped to SHADOW_SHARP_CENTRE_SNAP so the layer's matrix
    // (and with it the redraw key in renderShadows) only changes when the
    // camera crosses a snap cell; the texel grid is already world-snapped.
    const sharpCentre = cam.pos.map((v, i) => Math.round((v + fwd[i] * half) / SHADOW_SHARP_CENTRE_SNAP) * SHADOW_SHARP_CENTRE_SNAP);
    // padded by the snap so the snapped layer still covers the unsnapped one
    const sharpRadius = Math.hypot(half, SHADOW_SHARP * Math.tan(activeFovRad(cam) / 2) * 1.8) + SHADOW_SHARP_CENTRE_SNAP / 2;
    const snap = (v) => Math.round(v / SHADOW_FAR_SNAP) * SHADOW_FAR_SNAP;
    const farCentre = cam.pos.map(snap);
    return [
      { ...shadowMatrix(S.sun, sharpCentre, sharpRadius), casterDistance: SHADOW_SHARP * 2, centre: sharpCentre, radius: sharpRadius },
      { ...shadowMatrix(S.sun, farCentre, SHADOW_FAR + SHADOW_FAR_SNAP), casterDistance: SHADOW_FAR },
    ];
  }

  function renderShadows(ctx, layers) {
    const { gl, u, shadow } = ctx;
    gl.bindFramebuffer(gl.FRAMEBUFFER, shadow.fbo);
    gl.viewport(0, 0, SHADOW_SIZE * 2, SHADOW_SIZE);
    gl.depthMask(true);
    gl.enable(gl.DEPTH_TEST);
    gl.enable(gl.SCISSOR_TEST);
    gl.enable(gl.POLYGON_OFFSET_FILL);
    gl.polygonOffset(1.5, 2.0);
    gl.activeTexture(gl.TEXTURE5);
    gl.bindTexture(gl.TEXTURE_2D, null);
    gl.uniform1i(u.uShadowPass, 1);
    gl.uniform4f(u.uShadowInfo, 0, 0, 0, 0);
    gl.uniformMatrix4fv(u.uView, false, IDENTITY);
    const counted = [S.stats.drawn, S.stats.triangles];
    layers.forEach((layer, index) => {
      // The far layer is snapped to SHADOW_FAR_SNAP, so it is redrawn only when
      // its matrix, the loaded content, the sun or the view quadrant changed;
      // the sharp layer follows the camera and is redrawn every frame.
      const cam = S.camera;
      let casters = null;
      const casterView = [S.canvas.width, S.canvas.height, activeFovRad(cam), S.lodBias].join("|");
      if (index > 0) {
        // Matrix (32 m snap), sun and canvas changes redraw at once. View
        // changes (off-screen caster culling follows the camera) and newly
        // streamed content refresh at most every SHADOW_VIEW_REFRESH ms; a
        // deferred refresh sets S.shadowPending, which asks frame() for an
        // idle redraw without bumping contentGen. (Setting S.dirty here used
        // to bump contentGen on the next frame, which changed this key and
        // forced a full far redraw at every 8 m cell the camera crossed, and
        // every finished fetch bumped it too while streaming.)
        const key = `${Array.from(layer.m).join(",")}|${S.sun.join(",")}|${casterView}`;
        const view = `${Math.round(cam.yaw / 0.25)}|${Math.round(cam.pitch / 0.25)}`
          + `|${cam.pos.map((v) => Math.round(v / 8)).join(",")}`;
        const gen = S.contentGen || 0;
        const now = performance.now();
        if (shadow.keys[index] === key) {
          if (shadow.view === view && shadow.gen === gen) return;
          // While chunks or meshes are still streaming in, each refresh
          // (a cold ~2000-call far redraw, 20-45 ms) would repeat every
          // second; wait longer until loading settles.
          const loading = S.queue.length > 0 || S.fetches > 0 || (S.uploads && S.uploads.length > 0);
          const wait = loading ? SHADOW_LOAD_REFRESH : SHADOW_VIEW_REFRESH;
          if (now - (shadow.viewAt || 0) < wait) { S.shadowPending = true; return; }
        }
        shadow.keys[index] = key;
        shadow.view = view;
        shadow.gen = gen;
        shadow.viewAt = now;
      } else {
        // Sharp layer: it follows the camera, so it is drawn every frame, but
        // its caster list is selected for a padded volume and reused while the
        // camera stays in the same 4 m cell and 0.1 rad heading.
        const selKey = `${layer.centre.map((v) => Math.round(v / SHADOW_SHARP_SNAP)).join(",")}`
          + `|${Math.round(cam.yaw / 0.1)}|${Math.round(cam.pitch / 0.1)}|${S.contentGen || 0}|${S.sun.join(",")}|${casterView}`;
        if (shadow.sharpKey !== selKey || !shadow.sharpSel) {
          const padded = shadowMatrix(S.sun, layer.centre, layer.radius + SHADOW_SHARP_SNAP * 2);
          shadow.sharpSel = selectDraws(padded.m, true, layer.casterDistance + SHADOW_SHARP_SNAP * 2, "sharp").opaque;
          shadow.sharpKey = selKey;
        }
        casters = shadow.sharpSel;
        // Skip the redraw while the matrix and the caster list (its key holds
        // the content generation and sun) are unchanged: the atlas region
        // still holds the same depth.
        const drawKey = `${Array.from(layer.m).join(",")}|${selKey}|${S.canvas.height}`;
        if (shadow.keys[0] === drawKey) return;
        shadow.keys[0] = drawKey;
      }
      S.perf.shadowLayers += 1;
      gl.viewport(index * SHADOW_SIZE, 0, SHADOW_SIZE, SHADOW_SIZE);
      gl.scissor(index * SHADOW_SIZE, 0, SHADOW_SIZE, SHADOW_SIZE);
      gl.clear(gl.DEPTH_BUFFER_BIT);
      gl.uniformMatrix4fv(u.uProj, false, layer.m);
      ctx.boundMat = null;
      for (const batch of casters || selectDraws(layer.m, true, layer.casterDistance).opaque) drawItem(ctx, batch);
      drawTerrain(ctx);
    });
    [S.stats.drawn, S.stats.triangles] = counted;
    gl.disable(gl.SCISSOR_TEST);
    gl.disable(gl.POLYGON_OFFSET_FILL);
    gl.uniform1i(u.uShadowPass, 0);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }

  function link(gl, vs, fs, names) {
    const program = gl.createProgram();
    gl.attachShader(program, compile(gl, gl.VERTEX_SHADER, vs));
    gl.attachShader(program, compile(gl, gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      throw new Error(gl.getProgramInfoLog(program) || "program link failed");
    }
    const u = {};
    for (const name of names) u[name] = gl.getUniformLocation(program, name);
    return { program, u };
  }

  // Count GL draw calls for the debug frame readout: one increment per call.
  function countDrawCalls(gl) {
    for (const name of ["drawElementsInstanced", "drawArrays", "drawElements", "drawArraysInstanced"]) {
      const fn = gl[name].bind(gl);
      gl[name] = (...args) => { S.perf.calls += 1; fn(...args); };
    }
  }

  function perfBegin(ctx) {
    const { gl } = ctx;
    const perf = S.perf;
    perf.calls = 0;
    perf.shadowLayers = 0;
    perf.t0 = performance.now();
    if (ctx.timer === undefined) ctx.timer = gl.getExtension("EXT_disjoint_timer_query_webgl2");
    const ext = ctx.timer;
    if (!ext) return;
    if (perf.query) {
      // the previous redraw's query: read it once it is ready, else drop it
      const ready = gl.getQueryParameter(perf.query, gl.QUERY_RESULT_AVAILABLE);
      if (ready && !gl.getParameter(ext.GPU_DISJOINT_EXT)) {
        perf.gpuMs = gl.getQueryParameter(perf.query, gl.QUERY_RESULT) / 1e6;
      }
      gl.deleteQuery(perf.query);
      perf.query = null;
    }
    perf.query = gl.createQuery();
    gl.beginQuery(ext.TIME_ELAPSED_EXT, perf.query);
  }

  function perfEnd(ctx) {
    const perf = S.perf;
    if (perf.query) ctx.gl.endQuery(ctx.timer.TIME_ELAPSED_EXT);
    perf.cpuMs = performance.now() - perf.t0;
  }

  // Benchmark hook: redraw the current view n times (each finished with a
  // 1-pixel readPixels so GPU work is included) and return per-frame averages.
  // move > 0: walk the camera `move` metres forward and turn 0.01 rad per
  // frame (a moving-camera path; streaming is paused), then restore it.
  function bench(n = 30, cold = false, move = 0) {
    const ctx = S.gl;
    if (!ctx || !S.level) return null;
    const { gl } = ctx;
    const canvas = S.canvas;
    const w = canvas.width;
    const h = canvas.height;
    const px = new Uint8Array(4);
    render("bench", performance.now(), w, h);
    gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
    let cpu = 0;
    let wall = 0;
    let gpu = 0;
    let gpuN = 0;
    let sel = 0;
    let sh = 0;
    let layersDrawn = 0;
    const cam = S.camera;
    const saved = { pos: cam.pos.slice(), yaw: cam.yaw, pitch: cam.pitch };
    for (let i = 0; i < n; i += 1) {
      if (cold && ctx.shadow) { ctx.shadow.keys = []; ctx.shadow.sharpKey = null; }
      if (move) {
        const { fwd } = cameraBasis(cam);
        const flat = Math.hypot(fwd[0], fwd[2]) || 1;
        cam.pos = [cam.pos[0] + (fwd[0] / flat) * move, cam.pos[1], cam.pos[2] + (fwd[2] / flat) * move];
        cam.yaw += 0.01;
      }
      const t = performance.now();
      render("bench", t, w, h);
      gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
      wall += performance.now() - t;
      cpu += S.perf.cpuMs;
      sel += S.perf.selectMs;
      sh += S.perf.shadowMs;
      layersDrawn += S.perf.shadowLayers;
      if (S.perf.gpuMs !== null) { gpu += S.perf.gpuMs; gpuN += 1; }
    }
    S.lastSignature = "";
    if (move) Object.assign(cam, saved);
    return {
      n, width: w, height: h, move,
      wallMs: +(wall / n).toFixed(2),
      cpuMs: +(cpu / n).toFixed(2),
      selectMs: +(sel / n).toFixed(2),
      shadowMs: +(sh / n).toFixed(2),
      gpuMs: gpuN ? +(gpu / gpuN).toFixed(2) : null,
      fps: +(1000 / (wall / n)).toFixed(1),
      calls: S.perf.calls,
      shadowLayers: layersDrawn,
      instances: S.stats.drawn,
      triangles: S.stats.triangles,
      meshes: S.meshes.size,
    };
  }

  const RES_SCALES = [1, 0.75, 0.5];

  function readResScale() {
    try {
      const v = Number(window.localStorage.getItem("ms3d.resScale"));
      return [1, 0.75, 0.5].includes(v) ? v : 1; // S is built before RES_SCALES
    } catch (error) {
      return 1;
    }
  }

  function setResolutionScale(value) {
    const v = RES_SCALES.includes(Number(value)) ? Number(value) : 1;
    S.resScale = v;
    try { window.localStorage.setItem("ms3d.resScale", String(v)); } catch (error) { /* private mode */ }
    S.lastSignature = "";
    const select = S.host && S.host.querySelector(".ms3d-res");
    if (select) select.value = String(v);
    return v;
  }

  // ---------------------------------------------------------------- HDR + Bloom + Auto-Exposure
  const AE_BINS = 16;
  const AE_METER_W = 64;
  const AE_METER_H = 36;
  // Default post-processing profile (default-profile.ts + derive.ts bloomLook):
  // thresholdHighQuality 0.95 -> linear 0.89001, intensityHighQuality 0.5 -> 2^0.5 - 1 = 0.41421,
  // scatterHighQuality 0.4 -> 0.05 + 0.9 * 0.4 = 0.41, blendMode 2 -> subtract = 1.
  const DEFAULT_BLOOM_THRESHOLD = srgbToLinear(0.95);
  const DEFAULT_BLOOM_INTENSITY = Math.SQRT2 - 1;
  const DEFAULT_BLOOM_SCATTER = 0.41;
  const DEFAULT_BLOOM_SUBTRACT = 1.0;

  function evalMeteredExposure(bins, ae) {
    let total = 0;
    for (let i = 0; i < AE_BINS; i += 1) total += bins[i];
    if (total <= 0) return 1.0;
    const p0 = ae.percentiles ? ae.percentiles[0] : 0.05;
    const p1 = ae.percentiles ? ae.percentiles[1] : 0.95;
    const lo = p0 * total;
    const hi = p1 * total;
    const first = ae.meteringRange ? ae.meteringRange[0] : -9.0;
    const last = ae.meteringRange ? ae.meteringRange[1] : 9.0;
    const b0 = ae.binRange ? ae.binRange[0] : first;
    const b1 = ae.binRange ? ae.binRange[1] : last;
    let below = 0;
    let sum = 0;
    for (let i = 0; i < AE_BINS; i += 1) {
      const count = bins[i];
      if (count === 0) continue;
      const ev = Math.min(b1, Math.max(b0, first + ((last - first) * i) / AE_BINS));
      const kept = Math.max(0, Math.min(below + count, hi) - Math.max(below, lo));
      sum += kept * ev;
      below += count;
    }
    const avg = sum / Math.max(1, total);
    const comp = Number.isFinite(ae.compensation) ? ae.compensation : 0;
    return ((2 ** comp) * 0.18) / Math.min(8.0, Math.max(0.01, 2 ** avg));
  }

  function evalTargetExposure(metered, ae) {
    if (!ae) return 1.0;
    const wanted = ae.mode === "manual"
      ? (2 ** (Number.isFinite(ae.manualEv) ? ae.manualEv : 0))
      : (metered !== null && Number.isFinite(metered) ? metered : 1.0);
    const loEv = ae.evLimits ? ae.evLimits[0] : 0.0;
    const hiEv = ae.evLimits ? ae.evLimits[1] : 0.0;
    return Math.min(2 ** hiEv, Math.max(2 ** loEv, wanted));
  }

  function pollAutoExposureReadback(ctx, dt) {
    const hdr = ctx && ctx.hdr;
    const ae = S.autoExposure;
    if (!ae) {
      S.exposure = 1.0;
      S.targetExposure = 1.0;
      return false;
    }
    if (ae.mode === "manual") {
      const tgt = evalTargetExposure(null, ae);
      S.targetExposure = tgt;
      S.exposure = tgt;
      return false;
    }
    if (hdr && hdr.pbos && hdr.pbos.length) {
      const { gl } = ctx;
      const bins = hdr.binsScratch;
      for (const slot of hdr.pbos) {
        if (!slot.sync) continue;
        const st = gl.clientWaitSync(slot.sync, 0, 0);
        if (st === gl.ALREADY_SIGNALED || st === gl.CONDITION_SATISFIED) {
          gl.deleteSync(slot.sync);
          slot.sync = null;
          gl.bindBuffer(gl.PIXEL_PACK_BUFFER, slot.pbo);
          gl.getBufferSubData(gl.PIXEL_PACK_BUFFER, 0, hdr.meterBuf);
          gl.bindBuffer(gl.PIXEL_PACK_BUFFER, null);
          bins.fill(0);
          const buf = hdr.meterBuf;
          for (let o = 0; o < buf.length; o += 4) {
            const b = buf[o] & 15;
            const nxt = b < 15 ? b + 1 : 15;
            const f = buf[o + 1] / 255;
            const w = buf[o + 2] / 255;
            bins[b] += Math.round((1 - f) * w * 1024);
            bins[nxt] += Math.round(f * w * 1024);
          }
          S.exposureMetered = evalMeteredExposure(bins, slot.ae || ae);
        } else if (st === gl.WAIT_FAILED) {
          gl.deleteSync(slot.sync);
          slot.sync = null;
        }
      }
    }
    const target = evalTargetExposure(S.exposureMetered, ae);
    S.targetExposure = target;
    if (S.exposureMetered !== null && S.exposureSnap) {
      S.exposure = target;
      S.exposureSnap = false;
      return true;
    }
    const speed = S.exposure < target ? (ae.upSpeed ?? 3.0) : (ae.downSpeed ?? 1.0);
    const k = dt > 0 ? Math.min(1.0, Math.max(0.0, speed * dt)) : 0.35;
    const next = S.exposure + (target - S.exposure) * k;
    const changed = Math.abs(Math.log2(Math.max(next, 1e-4) / Math.max(S.exposure, 1e-4))) > 0.002;
    S.exposure = next;
    return changed || Math.abs(Math.log2(Math.max(target, 1e-4) / Math.max(S.exposure, 1e-4))) > 0.01;
  }

  function releaseHdrTargets(ctx) {
    if (!ctx || !ctx.hdr) return;
    const { gl, hdr } = ctx;
    for (const fbo of [hdr.fbo, hdr.compositeFbo, hdr.opaqueDepthFbo, hdr.opaqueColorFbo, hdr.aoHalfFbo, hdr.aoBlurFbo, hdr.ssrFbo, hdr.meterFbo]) {
      if (fbo) gl.deleteFramebuffer(fbo);
    }
    for (const tex of [hdr.colorTex, hdr.gbufTex, hdr.depthTex, hdr.opaqueDepthTex, hdr.opaqueColorTex, hdr.aoHalfTex, hdr.aoBlurTex, hdr.ssrTex, hdr.meterTex]) {
      if (tex) gl.deleteTexture(tex);
    }
    for (const lv of hdr.bloom || []) {
      if (lv.downTex) gl.deleteTexture(lv.downTex);
      if (lv.downFbo) gl.deleteFramebuffer(lv.downFbo);
      if (lv.blurTex) gl.deleteTexture(lv.blurTex);
      if (lv.blurFbo) gl.deleteFramebuffer(lv.blurFbo);
      if (lv.upTex) gl.deleteTexture(lv.upTex);
      if (lv.upFbo) gl.deleteFramebuffer(lv.upFbo);
    }
    for (const slot of hdr.pbos || []) {
      if (slot.sync) gl.deleteSync(slot.sync);
      if (slot.pbo) gl.deleteBuffer(slot.pbo);
    }
    ctx.hdr = null;
  }

  function ensureHdrTargets(ctx, w, h) {
    if (!ctx || !ctx.floatColor || !ctx.post) return null;
    if (ctx.hdr && ctx.hdr.w === w && ctx.hdr.h === h) return ctx.hdr;
    releaseHdrTargets(ctx);
    const { gl } = ctx;
    const makeFloatTex = (tw, th, linear = true, mips = 1) => {
      const tex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texStorage2D(gl.TEXTURE_2D, mips, gl.RGBA16F, tw, th);
      const canLin = linear && ctx.floatLinear;
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, canLin ? (mips > 1 ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR) : gl.NEAREST);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, canLin ? gl.LINEAR : gl.NEAREST);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      return tex;
    };
    const makeRgTex = (tw, th) => {
      const tex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RG8, tw, th);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      return tex;
    };
    const makeDepthTex = (tw, th) => {
      const tex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texStorage2D(gl.TEXTURE_2D, 1, gl.DEPTH24_STENCIL8, tw, th);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      return tex;
    };
    const makeColorFbo = (tex) => {
      const fbo = gl.createFramebuffer();
      gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
      const ok = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
      if (!ok) gl.deleteFramebuffer(fbo);
      return ok ? fbo : null;
    };

    const colorTex = makeFloatTex(w, h, true, 1);
    const gbufTex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, gbufTex);
    gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, w, h);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    const depthTex = makeDepthTex(w, h);

    const fbo = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, colorTex, 0);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT1, gl.TEXTURE_2D, gbufTex, 0);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_STENCIL_ATTACHMENT, gl.TEXTURE_2D, depthTex, 0);
    gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1]);
    if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) {
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.deleteFramebuffer(fbo);
      gl.deleteTexture(colorTex);
      gl.deleteTexture(gbufTex);
      gl.deleteTexture(depthTex);
      ctx.floatColor = null;
      return null;
    }

    // The composite samples gbufTex. Disabling writes to attachment 1
    // leaves it attached and WebGL rejects the draw as a feedback loop.
    // Share only the HDR color target, without another full-size texture.
    const compositeFbo = makeColorFbo(colorTex);
    const opaqueDepthTex = makeDepthTex(w, h);
    const opaqueDepthFbo = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, opaqueDepthFbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_STENCIL_ATTACHMENT, gl.TEXTURE_2D, opaqueDepthTex, 0);
    gl.drawBuffers([gl.NONE]);
    gl.readBuffer(gl.NONE);

    const opaqueMips = ctx.floatLinear ? Math.min(4, Math.max(1, Math.floor(Math.log2(Math.min(w, h))))) : 1;
    const opaqueColorTex = makeFloatTex(w, h, true, opaqueMips);
    const opaqueColorFbo = makeColorFbo(opaqueColorTex);

    const hw = Math.max(1, w >> 1), hh = Math.max(1, h >> 1);
    const aoHalfTex = makeRgTex(hw, hh);
    const aoHalfFbo = makeColorFbo(aoHalfTex);
    const aoBlurTex = makeRgTex(w, h);
    const aoBlurFbo = makeColorFbo(aoBlurTex);
    const ssrTex = makeFloatTex(hw, hh, true, 1);
    const ssrFbo = makeColorFbo(ssrTex);

    const refScale = h > 1080 ? 1080 / h : 1;
    const levelCount = Math.min(5, Math.max(1, Math.floor(Math.log2(Math.max(w * refScale, h * refScale)) - 2)));
    const bloom = [];
    for (let i = 0; i < levelCount; i += 1) {
      const bw = Math.max(1, Math.round((w * refScale) / (2 ** (i + 1))));
      const bh = Math.max(1, Math.round((h * refScale) / (2 ** (i + 1))));
      const downTex = makeFloatTex(bw, bh, true);
      const downFbo = makeColorFbo(downTex);
      const upTex = makeFloatTex(bw, bh, true);
      const upFbo = makeColorFbo(upTex);
      let blurTex = null, blurFbo = null;
      if (i > 0) {
        blurTex = makeFloatTex(bw, bh, true);
        blurFbo = makeColorFbo(blurTex);
      }
      bloom.push({ w: bw, h: bh, downTex, downFbo, blurTex, blurFbo, upTex, upFbo });
    }

    const meterTex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, meterTex);
    gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, AE_METER_W, AE_METER_H);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    const meterFbo = makeColorFbo(meterTex);
    const meterBytes = AE_METER_W * AE_METER_H * 4;
    const pbos = [0, 1].map(() => {
      const pbo = gl.createBuffer();
      gl.bindBuffer(gl.PIXEL_PACK_BUFFER, pbo);
      gl.bufferData(gl.PIXEL_PACK_BUFFER, meterBytes, gl.STREAM_READ);
      return { pbo, sync: null, ae: null };
    });
    gl.bindBuffer(gl.PIXEL_PACK_BUFFER, null);
    gl.bindTexture(gl.TEXTURE_2D, null);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);

    ctx.hdr = {
      w, h, hw, hh, fbo, compositeFbo, colorTex, gbufTex, depthTex,
      opaqueDepthTex, opaqueDepthFbo, opaqueColorTex, opaqueColorFbo, opaqueMips,
      aoHalfTex, aoHalfFbo, aoBlurTex, aoBlurFbo, ssrTex, ssrFbo,
      bloom, meterTex, meterFbo, pbos, pboIdx: 0,
      meterBuf: new Uint8Array(meterBytes),
      binsScratch: new Float64Array(AE_BINS),
      frameNo: 0,
    };
    return ctx.hdr;
  }

  function runOpaqueScreenSpacePass(ctx, hdr, view, proj, w, h) {
    const { gl, post, skyVao } = ctx;
    if (!hdr || !post || !hdr.compositeFbo || !hdr.opaqueColorFbo || !hdr.aoHalfFbo || !hdr.aoBlurFbo || !hdr.ssrFbo) return false;
    const hw = hdr.hw, hh = hdr.hh;

    // 1. Copy opaque depth -> opaqueDepthTex & opaque HDR color -> opaqueColorTex (+ mip chain for rough SSR)
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, hdr.fbo);
    gl.readBuffer(gl.COLOR_ATTACHMENT0);
    gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, hdr.opaqueDepthFbo);
    gl.blitFramebuffer(0, 0, w, h, 0, 0, w, h, gl.DEPTH_BUFFER_BIT, gl.NEAREST);
    gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, hdr.opaqueColorFbo);
    gl.blitFramebuffer(0, 0, w, h, 0, 0, w, h, gl.COLOR_BUFFER_BIT, gl.NEAREST);
    if (hdr.opaqueMips > 1) {
      gl.bindTexture(gl.TEXTURE_2D, hdr.opaqueColorTex);
      gl.generateMipmap(gl.TEXTURE_2D);
    }

    gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.BLEND);
    gl.disable(gl.CULL_FACE);
    gl.depthMask(false);
    gl.bindVertexArray(skyVao);

    const invP0 = 1.0 / Math.max(Math.abs(proj[0]), 1e-5);
    const invP5 = 1.0 / Math.max(Math.abs(proj[5]), 1e-5);
    const p10 = proj[10];
    const p14 = proj[14];
    const s = S.sun || [0.3, 0.8, 0.5];
    const svx = view[0] * s[0] + view[4] * s[1] + view[8] * s[2];
    const svy = view[1] * s[0] + view[5] * s[1] + view[9] * s[2];
    const svz = view[2] * s[0] + view[6] * s[1] + view[10] * s[2];
    const svLen = Math.hypot(svx, svy, svz) || 1;
    const shCfg = S.shadowCfg;
    const sunOn = (!shCfg || ((shCfg.override ?? 0) < 0.98 && (shCfg.strength ?? 1) > 0.02)) ? 1.0 : 0.0;

    // 2. Half-res XeGTAO + Screen-Space Contact Shadows
    gl.bindFramebuffer(gl.FRAMEBUFFER, hdr.aoHalfFbo);
    gl.viewport(0, 0, hw, hh);
    gl.useProgram(post.gtao.program);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, hdr.opaqueDepthTex);
    gl.uniform1i(post.gtao.u.uDepth, 0);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, hdr.gbufTex);
    gl.uniform1i(post.gtao.u.uGbuf, 1);
    gl.uniformMatrix4fv(post.gtao.u.uView, false, view);
    gl.uniform4f(post.gtao.u.uProjInfo, invP0, invP5, p10, p14);
    gl.uniform2f(post.gtao.u.uFullSize, w, h);
    gl.uniform3f(post.gtao.u.uSunView, svx / svLen, svy / svLen, svz / svLen);
    gl.uniform1f(post.gtao.u.uSunOn, sunOn);
    gl.drawArrays(gl.TRIANGLES, 0, 3);

    // 3. Depth-aware bilateral upsample to full-res
    gl.bindFramebuffer(gl.FRAMEBUFFER, hdr.aoBlurFbo);
    gl.viewport(0, 0, w, h);
    gl.useProgram(post.gtaoBlur.program);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, hdr.aoHalfTex);
    gl.uniform1i(post.gtaoBlur.u.uAoHalf, 0);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, hdr.opaqueDepthTex);
    gl.uniform1i(post.gtaoBlur.u.uDepth, 1);
    gl.uniform2f(post.gtaoBlur.u.uHalfTexel, 1 / hw, 1 / hh);
    gl.uniform2f(post.gtaoBlur.u.uProjZW, p10, p14);
    gl.drawArrays(gl.TRIANGLES, 0, 3);

    // 4. Half-res Screen-Space Reflections
    gl.bindFramebuffer(gl.FRAMEBUFFER, hdr.ssrFbo);
    gl.viewport(0, 0, hw, hh);
    gl.useProgram(post.ssr.program);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, hdr.opaqueDepthTex);
    gl.uniform1i(post.ssr.u.uDepth, 0);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, hdr.gbufTex);
    gl.uniform1i(post.ssr.u.uGbuf, 1);
    gl.activeTexture(gl.TEXTURE2);
    gl.bindTexture(gl.TEXTURE_2D, hdr.opaqueColorTex);
    gl.uniform1i(post.ssr.u.uColor, 2);
    gl.uniformMatrix4fv(post.ssr.u.uView, false, view);
    gl.uniformMatrix4fv(post.ssr.u.uProj, false, proj);
    gl.uniform4f(post.ssr.u.uProjInfo, invP0, invP5, p10, p14);
    gl.uniform2f(post.ssr.u.uFullSize, w, h);
    gl.uniform1f(post.ssr.u.uHasMips, hdr.opaqueMips > 1 ? 1.0 : 0.0);
    gl.drawArrays(gl.TRIANGLES, 0, 3);

    // 5. Composite AO, contact shadows and SSR into the shared color texture.
    gl.bindFramebuffer(gl.FRAMEBUFFER, hdr.compositeFbo);
    gl.viewport(0, 0, w, h);
    gl.useProgram(post.ssComp.program);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, hdr.opaqueColorTex);
    gl.uniform1i(post.ssComp.u.uOpaqueColor, 0);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, hdr.opaqueDepthTex);
    gl.uniform1i(post.ssComp.u.uDepth, 1);
    gl.activeTexture(gl.TEXTURE2);
    gl.bindTexture(gl.TEXTURE_2D, hdr.gbufTex);
    gl.uniform1i(post.ssComp.u.uGbuf, 2);
    gl.activeTexture(gl.TEXTURE3);
    gl.bindTexture(gl.TEXTURE_2D, hdr.aoBlurTex);
    gl.uniform1i(post.ssComp.u.uAoTex, 3);
    gl.activeTexture(gl.TEXTURE4);
    gl.bindTexture(gl.TEXTURE_2D, hdr.ssrTex);
    gl.uniform1i(post.ssComp.u.uSsrTex, 4);
    gl.uniformMatrix4fv(post.ssComp.u.uView, false, view);
    gl.uniform4f(post.ssComp.u.uProjInfo, invP0, invP5, p10, p14);
    gl.drawArrays(gl.TRIANGLES, 0, 3);

    gl.bindFramebuffer(gl.FRAMEBUFFER, hdr.fbo);
    gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.NONE]);
    gl.bindVertexArray(null);
    gl.enable(gl.DEPTH_TEST);
    gl.depthMask(true);
    gl.activeTexture(gl.TEXTURE0);
    return true;
  }

  function runPostPipeline(ctx, hdr, viewProj, w, h) {
    const { gl, post, skyVao } = ctx;
    gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.BLEND);
    gl.disable(gl.CULL_FACE);
    gl.depthMask(false);
    gl.bindVertexArray(skyVao);

    const threshold = DEFAULT_BLOOM_THRESHOLD;
    const knee = threshold * 0.5 + 1e-5;
    const kneeVec = [threshold, threshold - knee, 2 * knee, 0.25 / knee];
    const shaded = S.mode === "shaded";

    // 1. Auto-exposure histogram metering pass -> async PBO readback
    const ae = S.autoExposure;
    if (shaded && ae && ae.mode !== "manual" && hdr.meterFbo) {
      const slot = hdr.pbos[hdr.pboIdx % hdr.pbos.length];
      if (!slot.sync) {
        hdr.pboIdx += 1;
        gl.bindFramebuffer(gl.FRAMEBUFFER, hdr.meterFbo);
        gl.viewport(0, 0, AE_METER_W, AE_METER_H);
        gl.useProgram(post.meter.program);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, hdr.colorTex);
        gl.uniform1i(post.meter.u.uSrc, 0);
        const mr = ae.meteringRange || [-9, 9];
        gl.uniform3f(post.meter.u.uMeterParams, mr[0], mr[1], ae.centerWeighted ? 0.75 : 0.0);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
        gl.bindBuffer(gl.PIXEL_PACK_BUFFER, slot.pbo);
        gl.readPixels(0, 0, AE_METER_W, AE_METER_H, gl.RGBA, gl.UNSIGNED_BYTE, 0);
        gl.bindBuffer(gl.PIXEL_PACK_BUFFER, null);
        slot.ae = ae;
        slot.sync = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0);
      }
    }

    // 2. HDRP Bloom chain (prefilter -> separable H/V Gaussian -> bicubic B-spline upsample)
    let bloomResult = ctx.white;
    if (shaded && hdr.bloom.length > 0 && hdr.bloom[0].downFbo) {
      const lv0 = hdr.bloom[0];
      gl.bindFramebuffer(gl.FRAMEBUFFER, lv0.downFbo);
      gl.viewport(0, 0, lv0.w, lv0.h);
      gl.useProgram(post.prefilter.program);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, hdr.colorTex);
      gl.uniform1i(post.prefilter.u.uSrc, 0);
      gl.uniform2f(post.prefilter.u.uTexel, 1 / w, 1 / h);
      gl.uniform4f(post.prefilter.u.uBloomKnee, kneeVec[0], kneeVec[1], kneeVec[2], kneeVec[3]);
      gl.uniform1f(post.prefilter.u.uExposure, S.exposure);
      gl.drawArrays(gl.TRIANGLES, 0, 3);

      for (let i = 1; i < hdr.bloom.length; i += 1) {
        const prev = hdr.bloom[i - 1];
        const cur = hdr.bloom[i];
        if (!cur.blurFbo || !cur.downFbo) break;
        gl.bindFramebuffer(gl.FRAMEBUFFER, cur.blurFbo);
        gl.viewport(0, 0, cur.w, cur.h);
        gl.useProgram(post.blurH.program);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, prev.downTex);
        gl.uniform1i(post.blurH.u.uSrc, 0);
        gl.uniform2f(post.blurH.u.uTexel, 1 / prev.w, 1 / prev.h);
        gl.drawArrays(gl.TRIANGLES, 0, 3);

        gl.bindFramebuffer(gl.FRAMEBUFFER, cur.downFbo);
        gl.viewport(0, 0, cur.w, cur.h);
        gl.useProgram(post.blurV.program);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, cur.blurTex);
        gl.uniform1i(post.blurV.u.uSrc, 0);
        gl.uniform2f(post.blurV.u.uTexel, 1 / cur.w, 1 / cur.h);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
      }

      if (hdr.bloom.length === 1) {
        bloomResult = lv0.downTex;
      } else {
        gl.useProgram(post.up.program);
        gl.uniform1i(post.up.u.uSrc, 0);
        gl.uniform1i(post.up.u.uHigh, 1);
        gl.uniform1f(post.up.u.uScatter, DEFAULT_BLOOM_SCATTER);
        for (let i = hdr.bloom.length - 2; i >= 0; i -= 1) {
          const cur = hdr.bloom[i];
          const low = hdr.bloom[i + 1];
          const lowTex = i === hdr.bloom.length - 2 ? low.downTex : low.upTex;
          gl.bindFramebuffer(gl.FRAMEBUFFER, cur.upFbo);
          gl.viewport(0, 0, cur.w, cur.h);
          gl.activeTexture(gl.TEXTURE0);
          gl.bindTexture(gl.TEXTURE_2D, lowTex);
          gl.activeTexture(gl.TEXTURE1);
          gl.bindTexture(gl.TEXTURE_2D, cur.downTex);
          gl.uniform2f(post.up.u.uLowSize, low.w, low.h);
          gl.drawArrays(gl.TRIANGLES, 0, 3);
        }
        bloomResult = hdr.bloom[0].upTex;
      }
    }

    // 3. Final Uber Tonemap composite onto default MSAA canvas
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, w, h);
    gl.useProgram(post.tonemap.program);
    setEnvironment(ctx, post.tonemap.u);
    gl.uniform1i(post.tonemap.u.uMode, { shaded: 0, tier: 1, normals: 2, unlit: 3, lod: 4 }[S.mode] ?? 0);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, hdr.colorTex);
    gl.uniform1i(post.tonemap.u.uScene, 0);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, bloomResult);
    gl.uniform1i(post.tonemap.u.uBloom, 1);
    gl.activeTexture(gl.TEXTURE2);
    gl.bindTexture(gl.TEXTURE_2D, hdr.depthTex);
    gl.uniform1i(post.tonemap.u.uDepth, 2);
    gl.uniform4f(post.tonemap.u.uBloomKnee, kneeVec[0], kneeVec[1], kneeVec[2], kneeVec[3]);
    gl.uniform4f(post.tonemap.u.uBloomTint, 1.0, 1.0, 1.0, shaded ? DEFAULT_BLOOM_INTENSITY : 0.0);
    gl.uniform1f(post.tonemap.u.uBloomSubtract, DEFAULT_BLOOM_SUBTRACT);

    // Project lightShaft sun direction (post-processing.md#light-shafts)
    let shaftOn = 0, sunUvX = 0.5, sunUvY = 0.5, shaftBlur = 0.5;
    const ls = S.lightShaft;
    if (shaded && ls && ls.dir) {
      const sx = S.camera.pos[0] + ls.dir[0] * 1000.0;
      const sy = S.camera.pos[1] + ls.dir[1] * 1000.0;
      const sz = S.camera.pos[2] + ls.dir[2] * 1000.0;
      const cx = viewProj[0] * sx + viewProj[4] * sy + viewProj[8] * sz + viewProj[12];
      const cy = viewProj[1] * sx + viewProj[5] * sy + viewProj[9] * sz + viewProj[13];
      const cw = viewProj[3] * sx + viewProj[7] * sy + viewProj[11] * sz + viewProj[15];
      if (cw > 1.0) {
        sunUvX = (cx / cw) * 0.5 + 0.5;
        sunUvY = (cy / cw) * 0.5 + 0.5;
        if (sunUvX > -0.45 && sunUvX < 1.45 && sunUvY > -0.45 && sunUvY < 1.45) {
          shaftOn = 1;
          shaftBlur = ls.blurIntensity ?? 0.5;
          const st = ls.tint || [1, 1, 1];
          const sc = (ls.scale ?? 1) * 2.0;
          gl.uniform4f(post.tonemap.u.uShaftBloom, st[0] * sc, st[1] * sc, st[2] * sc, ls.threshold ?? 1.0);
          gl.uniform2f(post.tonemap.u.uShaftRange, ls.maxBrightness ?? 10.0, w / Math.max(h, 1));
        }
      }
    }
    gl.uniform4f(post.tonemap.u.uShaftUv, sunUvX, sunUvY, shaftBlur, shaftOn);
    gl.uniform2f(post.tonemap.u.uVignette, shaded ? 0.22 : 0.0, 0.2);
    hdr.frameNo = (hdr.frameNo + 1) % 1024;
    gl.uniform1f(post.tonemap.u.uFrameJitter, hdr.frameNo);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    gl.bindVertexArray(null);
    gl.activeTexture(gl.TEXTURE0);
  }

  function createGl(canvas) {
    const gl = canvas.getContext("webgl2", { antialias: true, stencil: true });
    if (!gl) return null;
    countDrawCalls(gl);
    const floatColor = gl.getExtension("EXT_color_buffer_float");
    const floatLinear = gl.getExtension("OES_texture_float_linear");
    const env = [
      "uEye", "uHdrPass", "uPostExposure", "uFogColor", "uFogLayer0", "uFogLayer1", "uFogRange",
      "uFogDirCol", "uFogDirVec", "uSun", "uAtmoSun",
      "uAtmoExtinction", "uAtmoRayleigh", "uAtmoMie", "uAtmoAmbient", "uAtmoG",
      "uVfRange", "uVfAlbedo", "uVfSun", "uVfSky", "uVfEmissive",
      "uGradeExpSat", "uGradeBalance", "uGradeFilter", "uGradeShadows", "uGradeMidtones", "uGradeHighlights", "uGradeLimits",
      "uGradeLift", "uGradeGamma", "uGradeGain",
      "uSkyPlanet", "uSkyRayleigh", "uSkyMieScat", "uSkyMieExt", "uSkyOzone", "uSkyOzoneTent", "uSkyIllum", "uSkySunUnity",
    ];
    const main = link(gl, VS, FS, [
      ...env, "uView", "uProj", "uBase", "uMro", "uNormalMap", "uEmissive", "uHas", "uLook", "uLayout", "uBlend",
      "uBaseColor", "uEmissiveColor", "uEmissiveColG", "uEmissiveColB", "uEmissiveColA", "uIgnorePostExp",
      "uEmission", "uAlbedoAffect", "uLitFresnelCol", "uLitFresnelParams", "uLitSubsurface",
      "uParallaxMap", "uParallaxBright", "uParallaxDark", "uParallaxParams", "uST",
      "uNormalST", "uDetailST", "uDetailParams", "uDetailFade", "uDetailOverlay",
      "uTriMaskST", "uTriAlb", "uTriRough", "uTriMetal", "uTriScale", "uTriOffset", "uUv1Mask",
      "uLayerCfg", "uLayerST", "uLayerTop", "uLayerHeight", "uLayerTint", "uLayerBlend", "uLayerNormal", "uLayerMossA", "uLayerMossB",
      "uTerrainBlend", "uTerrainTint", "uTerrainHt", "uTerrainHtRect",
      "uFolA", "uFolAo", "uFolSun", "uFolMask", "uFolBlendA", "uFolBlendB",
      "uEroMetalColor", "uEroScales", "uEroNoiseTint", "uEroNoiseAlphaTint", "uEroNoise", "uEroFlowTop", "uEroFlowBottom", "uEroFlow", "uEroFlow2",
      "uBrighter", "uTintCover", "uMetallic", "uRoughness", "uOcclusion", "uNormalScale",
      "uAvatar", "uAvatarBase", "uAvatarTint", "uAvatarAdd", "uNprShadow", "uTextile", "uSpecBumpScale",
      "uNpcRenderer", "uIrisTint", "uIrisHighlight", "uIrisScatter", "uIrisMatcap", "uIrisParams",
      "uOutlinePass", "uOutlineParams", "uOutlineColor", "uOutlineMask", "uViewport", "uDrawUnderBrow", "uHairUnderBrow",
      "uSilkEdge", "uSilkDry", "uSilkParams", "uSilkSpec",
      "uStrands", "uStrandControls", "uStrandColor", "uClothIridescence",
      "uSkinRim", "uFaceParams", "uCrewLighting",
      "uClip", "uClipChannel", "uMist", "uMistFade", "uMistCard", "uMistWind", "uMistLight", "uMistIndirect", "uWaterA", "uWaterB", "uWaterC", "uWaterD", "uWaterE", "uWaterF", "uWaterG", "uWaterH", "uCloudLo", "uCloudHi", "uMistFresnel", "uMistNoiseST", "uMode", "uTierColor", "uSunIlluminance", "uSkyL0", "uSkyL1", "uSh", "uIndirect", "uWetA", "uWetB",
      "uShadowCfg", "uCloudShA", "uCloudShB", "uCloudShProj", "uSceneDepthCfg",
      "uBeamColor", "uBeamCone", "uBeamDir", "uBeamFalloff", "uBeamAlpha", "uBeamGlare", "uBeamFade", "uBeamClip", "uBeamPlane", "uBeamTilt", "uNpcAnim", "uArms", "uNpcBody", "uArmIdle",
      "uPartA", "uPartB",
      "uLightCount", "uLightPos", "uLightCol", "uLightDir", "uLightPrm", "uLightExt", "uLightBox0", "uLightBox1", "uLightBox2",
      "uIvA", "uIvB", "uIvMin", "uIvDims", "uIvDef", "uIvF1A", "uIvF1B", "uIvF1Min", "uIvF1Dims", "uIvF0A", "uIvF0B", "uIvF0Min", "uIvF0Dims",
      "uShadowMap", "uShadowMat0", "uShadowMat1", "uShadowInfo", "uShadowPass",
      "uLayerAlb", "uLayerNrm", "uControl", "uTint", "uCliffIdx", "uHasCliff", "uDetail", "uCells", "uTileMin",
      "uLayerA", "uLayerB", "uLayerC", "uLayerD", "uLayerE",
    ]);
    gl.useProgram(main.program);
    gl.uniform1i(main.u.uLayerAlb, 12);
    gl.uniform1i(main.u.uLayerNrm, 13);
    gl.uniform1i(main.u.uControl, 14);
    gl.uniform1i(main.u.uTint, 15);
    const plNames = [];
    for (let pi = 0; pi < 2; pi += 1) {
      for (const base of ["uPlCenter", "uPlUp", "uPlFwd", "uPlRight", "uPlLight", "uPlColor", "uPlEmis", "uPlParams", "uPlRing", "uPlRingCol", "uPlAtmo0", "uPlAtmo1", "uPlOrigin"]) {
        plNames.push(`${base}[${pi}]`);
      }
    }
    const starNames = [];
    for (let si = 0; si < 7; si += 1) starNames.push(`uSkyStars[${si}]`);
    const sky = link(gl, SKY_VS, SKY_FS, [
      ...env, "uInvViewProj", "uRayPixelAngle", "uSkyDist", "uSkyFlags", "uSkyStarFlags",
      "uSkyNebulaTex", "uSkyCloudTex", "uSkyPl0Main", "uSkyPl0Emis", "uSkyPl1Main", "uSkyPl1Emis",
      "uSkyPl0Ring", "uSkyPl1Ring", "uSkyStarTex", "uRayBase", "uRayRsm", "uRayClouds", "uRayLut",
      "uSkyNebula", "uSkyNebulaMask", "uSkyCloudTint", "uSkyCloudParams", "uSkyCloudOpacity",
      "uSkySunDiscDir", "uSkySunDiscCol", ...starNames, ...plNames,
      "uRayOrigin", "uRayRadii", "uRayHeights", "uRayRayleigh", "uRayMie", "uRayLight", "uRayLightCol",
      "uRayTilt0", "uRayTilt1", "uRayTilt2", "uRayUv", "uRayTint", "uRaySeaShallow", "uRaySeaDeep",
      "uRayFresnel", "uRayIndirect", "uRayCloudShadow", "uRayAmbient", "uRaySurface", "uRaySunIllum", "uPlanetBrightness",
    ]);
    gl.useProgram(sky.program);
    gl.uniform1i(sky.u.uSkyNebulaTex, 0);
    gl.uniform1i(sky.u.uSkyCloudTex, 1);
    gl.uniform1i(sky.u.uSkyPl0Main, 2);
    gl.uniform1i(sky.u.uSkyPl0Emis, 3);
    gl.uniform1i(sky.u.uSkyPl1Main, 4);
    gl.uniform1i(sky.u.uSkyPl1Emis, 5);
    gl.uniform1i(sky.u.uSkyPl0Ring, 6);
    gl.uniform1i(sky.u.uSkyPl1Ring, 7);
    gl.uniform1i(sky.u.uSkyStarTex, 8);
    gl.uniform1i(sky.u.uRayBase, 9);
    gl.uniform1i(sky.u.uRayRsm, 10);
    gl.uniform1i(sky.u.uRayClouds, 11);
    gl.uniform1i(sky.u.uRayLut, 12);
    const post = floatColor ? {
      gtao: link(gl, POST_VS, GTAO_FS, ["uDepth", "uGbuf", "uView", "uProjInfo", "uFullSize", "uSunView", "uSunOn"]),
      gtaoBlur: link(gl, POST_VS, GTAO_BLUR_FS, ["uAoHalf", "uDepth", "uHalfTexel", "uProjZW"]),
      ssr: link(gl, POST_VS, SSR_FS, ["uDepth", "uGbuf", "uColor", "uView", "uProj", "uProjInfo", "uFullSize", "uHasMips"]),
      ssComp: link(gl, POST_VS, SS_COMPOSITE_FS, ["uOpaqueColor", "uDepth", "uGbuf", "uAoTex", "uSsrTex", "uView", "uProjInfo"]),
      prefilter: link(gl, POST_VS, BLOOM_PREFILTER_FS, ["uSrc", "uTexel", "uBloomKnee", "uExposure"]),
      blurH: link(gl, POST_VS, BLOOM_BLUR_H_FS, ["uSrc", "uTexel"]),
      blurV: link(gl, POST_VS, BLOOM_BLUR_V_FS, ["uSrc", "uTexel"]),
      up: link(gl, POST_VS, BLOOM_UP_FS, ["uSrc", "uHigh", "uLowSize", "uScatter"]),
      meter: link(gl, POST_VS, METER_FS, ["uSrc", "uMeterParams"]),
      tonemap: link(gl, POST_VS, POST_TONEMAP_FS, [
        ...env, "uMode", "uScene", "uBloom", "uDepth", "uBloomKnee", "uBloomTint", "uBloomSubtract",
        "uShaftUv", "uShaftBloom", "uShaftRange", "uVignette", "uFrameJitter",
      ]),
    } : null;
    const vfx = link(gl, VFX_VS, VFX_FS, [
      ...env, "uView", "uProj", "uCamPull", "uVfxSpin", "uVfxConveyor", "uIsParticle",
      "uVfxTex0", "uVfxTex1", "uVfxTex2", "uVfxTex3", "uVfxTex4", "uVfxTex5", "uVfxTex6", "uSceneDepth",
      "uSceneDepthCfg", "uRenderSize", "uCamRight", "uCamUp", "uTime",
      "uSlotCount", "uSlotMeta", "uSlotSt", "uSlotAnim", "uSlotCust", "uSheet",
      "uVfxTint", "uVfxBlendTint", "uVfxFlags", "uVfxDisturb", "uVfxDisturbCfg",
      "uVfxWeight", "uVfxDissolve", "uVfxDissolveCol",
      "uVfxFresnel", "uVfxFresnelCol", "uVfxFresnelFacing",
      "uVfxSoft", "uVfxNear", "uVfxHasNear", "uVfxBrighten", "uVfxBreathing", "uVfxMode", "uPlanetEffect",
    ]);
    gl.useProgram(vfx.program);
    VFX_TEXTURE_UNITS.forEach((unit, ti) => gl.uniform1i(vfx.u[`uVfxTex${ti}`], unit));
    gl.uniform1i(vfx.u.uSceneDepth, 7);
    gl.useProgram(main.program);
    gl.uniform1i(main.u.uMro, 1);
    gl.uniform1i(main.u.uOutlineMask, 1);
    gl.uniform1i(main.u.uTerrainHt, TERRAIN_HT_UNIT);
    const white = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, white);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([255, 255, 255, 255]));
    const dummyArr = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D_ARRAY, dummyArr);
    gl.texImage3D(gl.TEXTURE_2D_ARRAY, 0, gl.RGBA8, 1, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([255, 255, 255, 255]));
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, white);
    gl.activeTexture(gl.TEXTURE12);
    gl.bindTexture(gl.TEXTURE_2D_ARRAY, dummyArr);
    gl.activeTexture(gl.TEXTURE13);
    gl.bindTexture(gl.TEXTURE_2D_ARRAY, dummyArr);
    gl.activeTexture(gl.TEXTURE14);
    gl.bindTexture(gl.TEXTURE_2D, white);
    gl.activeTexture(gl.TEXTURE15);
    gl.bindTexture(gl.TEXTURE_2D, white);
    gl.activeTexture(gl.TEXTURE0);
    gl.vertexAttrib4f(10, 1, 1, 1, 1); // white for quads and OBJs without #@color
    gl.vertexAttrib3f(14, 0, 0, 0);
    const skyVao = gl.createVertexArray();
    const shadow = createShadowTarget(gl);
    return { gl, program: main.program, u: main.u, sky, vfx, post, floatColor, floatLinear, hdr: null, skyVao, white, dummyArr, shadow };
  }

  // ---------------------------------------------------------------- OBJ
  // AnimeStudio writes one `g <Name>` vertex block followed by one
  // `g <Name>_<k>` face group per submesh, with X negated and the winding
  // reversed, so faces stay counter-clockwise in the mirrored frame.
  // Newer exports append `#@uv1 u v` (and other `#@<stream>`) records in
  // vertex order; standard readers ignore them as comments.
  function parseObj(text, armGroups = null, isNpc = false) {
    const wantNpcStreams = Boolean(armGroups || isNpc);
    const arms = [], tangents = [];
    const pos = [], nor = [], uv = [], uv1 = [], colors = [];
    let minU = Infinity, maxU = -Infinity, minV = Infinity, maxV = -Infinity;
    const groups = [];
    let current = null;
    const len = text.length;
    let lineStart = 0;
    const nums = [0, 0, 0];
    const readFloats = (from, to, count) => {
      let p = from;
      for (let k = 0; k < count; k += 1) {
        while (p < to && text.charCodeAt(p) <= 32) p += 1;
        if (p >= to) { nums[k] = 0; continue; }
        const s = p;
        while (p < to && text.charCodeAt(p) > 32) p += 1;
        nums[k] = +text.slice(s, p);
      }
    };
    const faceToks = [];
    while (lineStart < len) {
      let lineEnd = text.indexOf("\n", lineStart);
      if (lineEnd < 0) lineEnd = len;
      const effEnd = (lineEnd > lineStart && text.charCodeAt(lineEnd - 1) === 13) ? lineEnd - 1 : lineEnd;
      if (effEnd - lineStart >= 2) {
        const c0 = text.charCodeAt(lineStart);
        const c1 = text.charCodeAt(lineStart + 1);
        if (c0 === 118) { // v
          if (c1 === 32) {
            readFloats(lineStart + 2, effEnd, 3);
            pos.push(nums[0], nums[1], nums[2]);
          } else if (c1 === 110 && text.charCodeAt(lineStart + 2) === 32) {
            readFloats(lineStart + 3, effEnd, 3);
            nor.push(nums[0], nums[1], nums[2]);
          } else if (c1 === 116 && text.charCodeAt(lineStart + 2) === 32) {
            readFloats(lineStart + 3, effEnd, 2);
            const uVal = nums[0], vVal = nums[1];
            uv.push(uVal, vVal);
            if (uVal < minU) minU = uVal;
            if (uVal > maxU) maxU = uVal;
            if (vVal < minV) minV = vVal;
            if (vVal > maxV) maxV = vVal;
          }
        } else if (c0 === 102 && c1 === 32) { // f
          if (!current) { current = { submesh: 0, faces: [] }; groups.push(current); }
          faceToks.length = 0;
          let p = lineStart + 2;
          while (p < effEnd) {
            while (p < effEnd && text.charCodeAt(p) <= 32) p += 1;
            if (p >= effEnd) break;
            const s = p;
            while (p < effEnd && text.charCodeAt(p) > 32) p += 1;
            faceToks.push(text.slice(s, p));
          }
          const t0 = faceToks[0];
          for (let k = 1; k + 1 < faceToks.length; k += 1) {
            current.faces.push(t0, faceToks[k], faceToks[k + 1]);
          }
        } else if (c0 === 103 && c1 === 32) { // g
          const name = text.slice(lineStart + 2, effEnd).trim();
          const match = /_(\d+)$/.exec(name);
          current = { submesh: match ? Number(match[1]) : groups.length, faces: [] };
          groups.push(current);
        } else if (c0 === 35 && c1 === 64) { // #@
          if (wantNpcStreams && text.startsWith("#@tangent ", lineStart)) {
            readFloats(lineStart + 10, effEnd, 4);
            tangents.push(nums[0], nums[1], nums[2], nums[3]);
          } else if (armGroups && text.startsWith("#@skin ", lineStart)) {
            readFloats(lineStart + 7, effEnd, 8);
            const offset = arms.length;
            arms.push(0, 0, 0, 0, 0, 0, 0, 0);
            for (let k = 0; k < 4; k++) {
              const group = armGroups[nums[k]];
              if (!(group > 0 && group <= 96 && nums[k + 4] > 0)) continue;
              arms[offset + k] = group;
              arms[offset + k + 4] = Math.round(255 * Math.min(1, nums[k + 4]));
            }
          } else if (text.startsWith("#@uv1 ", lineStart)) {
            readFloats(lineStart + 6, effEnd, 2);
            uv1.push(nums[0], nums[1]);
          } else if (text.startsWith("#@color ", lineStart)) {
            readFloats(lineStart + 8, effEnd, 4);
            for (let k = 0; k < 4; k++) colors.push(Math.round(Math.max(0, Math.min(1, nums[k])) * 255));
          }
        }
      }
      lineStart = lineEnd + 1;
    }
    const faceGroups = groups.filter((g) => g.faces.length);
    // Index submeshes by their order among face groups, which matches the
    // renderer's submesh index for AnimeStudio OBJ output.
    const remap = new Map();
    const outPos = [], outNor = [], outUv = [], outUv1 = [];
    // The optional stream follows position indices even across UV seams.
    const outArms = arms.length && arms.length === (pos.length / 3) * 8 ? [] : null;
    const outT = wantNpcStreams && tangents.length === (pos.length / 3) * 4 && tangents.every(Number.isFinite) ? [] : null;
    const outColors = colors.length && colors.length === (pos.length / 3) * 4 ? [] : null;
    const hasUv1 = uv1.length > 0 && uv1.length === (pos.length / 3) * 2;
    const submeshes = [];
    const indices = [];
    for (let gi = 0; gi < faceGroups.length; gi += 1) {
      const start = indices.length;
      const faces = faceGroups[gi].faces;
      for (let fi = 0; fi < faces.length; fi += 1) {
        const token = faces[fi];
        let index = remap.get(token);
        if (index === undefined) {
          const s1 = token.indexOf("/");
          let vi = 0, ti = -1, ni = -1;
          if (s1 < 0) {
            vi = (parseInt(token, 10) - 1) * 3;
          } else {
            vi = (parseInt(token.slice(0, s1), 10) - 1) * 3;
            const s2 = token.indexOf("/", s1 + 1);
            if (s2 < 0) {
              if (s1 + 1 < token.length) ti = (parseInt(token.slice(s1 + 1), 10) - 1) * 2;
            } else {
              if (s2 > s1 + 1) ti = (parseInt(token.slice(s1 + 1, s2), 10) - 1) * 2;
              if (s2 + 1 < token.length) ni = (parseInt(token.slice(s2 + 1), 10) - 1) * 3;
            }
          }
          index = outPos.length / 3;
          outPos.push(pos[vi], pos[vi + 1], pos[vi + 2]);
          if (ni >= 0) outNor.push(nor[ni], nor[ni + 1], nor[ni + 2]);
          else outNor.push(0, 1, 0);
          if (ti >= 0) outUv.push(uv[ti], uv[ti + 1]);
          else outUv.push(0, 0);
          if (hasUv1) outUv1.push(uv1[(vi / 3) * 2], uv1[(vi / 3) * 2 + 1]);
          if (outT) {
            const ti = (vi / 3) * 4;
            outT.push(tangents[ti], tangents[ti+1], tangents[ti+2], tangents[ti+3]);
          }
          if (outArms) {
            const ai = (vi / 3) * 8;
            for (let k = 0; k < 8; ++k) outArms.push(arms[ai + k]);
          }
          if (outColors) {
            const ci = (vi / 3) * 4;
            outColors.push(colors[ci], colors[ci + 1], colors[ci + 2], colors[ci + 3]);
          }
          remap.set(token, index);
        }
        indices.push(index);
      }
      submeshes.push({ start, count: indices.length - start });
    }
    let outlineNormals = null;
    if (wantNpcStreams && outPos.length >= 9) {
      const vCount = outPos.length / 3;
      outlineNormals = new Float32Array(vCount * 3);
      const buckets = new Map();
      for (let i = 0; i < vCount; i += 1) {
        const o = i * 3;
        const k = `${Math.round(outPos[o] * 1e5)},${Math.round(outPos[o + 1] * 1e5)},${Math.round(outPos[o + 2] * 1e5)}`;
        let acc = buckets.get(k);
        if (!acc) { acc = [0, 0, 0]; buckets.set(k, acc); }
        acc[0] += outNor[o];
        acc[1] += outNor[o + 1];
        acc[2] += outNor[o + 2];
      }
      for (let i = 0; i < vCount; i += 1) {
        const o = i * 3;
        const k = `${Math.round(outPos[o] * 1e5)},${Math.round(outPos[o + 1] * 1e5)},${Math.round(outPos[o + 2] * 1e5)}`;
        const acc = buckets.get(k);
        const nLen = Math.hypot(acc[0], acc[1], acc[2]);
        if (nLen > 1e-6) {
          outlineNormals[o] = acc[0] / nLen;
          outlineNormals[o + 1] = acc[1] / nLen;
          outlineNormals[o + 2] = acc[2] / nLen;
        } else {
          outlineNormals[o] = outNor[o];
          outlineNormals[o + 1] = outNor[o + 1];
          outlineNormals[o + 2] = outNor[o + 2];
        }
      }
    }
    const uvTiled = uv.length > 0 && (minU < -0.1 || maxU > 1.85 || minV < -0.1 || maxV > 1.85) ? 1 : 0;
    return {
      positions: new Float32Array(outPos),
      normals: new Float32Array(outNor),
      uvs: new Float32Array(outUv),
      uv1s: hasUv1 ? new Float32Array(outUv1) : null,
      armWeights: outArms ? new Uint8Array(outArms) : null,
      tangents: outT ? new Float32Array(outT) : null,
      outlineNormals,
      colors: outColors,
      indices: outPos.length / 3 > 65535 ? new Uint32Array(indices) : new Uint16Array(indices),
      submeshes,
      uvTiled,
    };
  }

  // One interleaved vertex array (position 3, normal 3, uv 2 = 32 bytes per
  // vertex, optional UV1 and normalized RGBA8 streams), built where
  // the OBJ is parsed (normally a worker) so the main thread uploads one
  // vertex buffer per mesh instead of several.
  function interleaveMesh(parsed) {
    const n = parsed.positions.length / 3;
    const hasUv1 = Boolean(parsed.uv1s);
    const hasColor = Boolean(parsed.colors);
    const stride = (hasUv1 ? 10 : 8) + (hasColor ? 1 : 0);
    const vertices = new Float32Array(n * stride);
    const bytes = hasColor ? new Uint8Array(vertices.buffer) : null;
    const pos = parsed.positions, nor = parsed.normals, uv = parsed.uvs, uv1 = parsed.uv1s;
    for (let i = 0; i < n; i += 1) {
      const o = i * stride;
      vertices[o] = pos[i * 3]; vertices[o + 1] = pos[i * 3 + 1]; vertices[o + 2] = pos[i * 3 + 2];
      vertices[o + 3] = nor[i * 3]; vertices[o + 4] = nor[i * 3 + 1]; vertices[o + 5] = nor[i * 3 + 2];
      vertices[o + 6] = uv[i * 2]; vertices[o + 7] = uv[i * 2 + 1];
      if (hasUv1) { vertices[o + 8] = uv1[i * 2]; vertices[o + 9] = uv1[i * 2 + 1]; }
      if (bytes) {
        const offset = (o + stride - 1) * 4;
        for (let k = 0; k < 4; k++) bytes[offset + k] = parsed.colors[i * 4 + k];
      }
    }
    return { vertices, armWeights: parsed.armWeights, tangents: parsed.tangents, outlineNormals: parsed.outlineNormals, indices: parsed.indices, submeshes: parsed.submeshes, uvTiled: parsed.uvTiled || 0, hasUv1, hasColor };
  }

  // GPU uploads (mesh buffers, textures) wait in S.uploads and are applied
  // from frame() within UPLOAD_BUDGET_MS per frame, so a burst of finished
  // fetches spreads over several frames instead of stalling one. At least one
  // upload runs per frame.
  const UPLOAD_BUDGET_MS = 4;

  // Longest single main-thread task per load step (debug: status().stalls).
  function stallNote(name, t0) {
    const ms = performance.now() - t0;
    const st = S.perf.stalls || (S.perf.stalls = {});
    if (!(ms <= (st[name] || 0))) st[name] = Math.round(ms * 10) / 10;
  }

  function scheduleUpload(fn, priority = false) {
    const list = S.uploads || (S.uploads = []);
    if (priority) list.unshift(fn);
    else list.push(fn);
  }

  function runUploads() {
    const list = S.uploads;
    if (!list || !list.length) return;
    const t0 = performance.now();
    const budget = S.keys.size || S.flight ? UPLOAD_BUDGET_MS : 12;
    let done = 0;
    while (list.length && (done === 0 || performance.now() - t0 < budget)) {
      const fn = list.shift();
      const tu = performance.now();
      try { fn(); } catch (error) { /* a failed upload leaves its entry pending */ }
      stallNote("upload", tu);
      done += 1;
    }
    S.perf.uploads = (S.perf.uploads || 0) + done;
    S.dirty = true;
  }

  // OBJ & JSON fetch + parse runs in a worker pool so streaming new cells does
  // not block the main thread; the worker source is parseObj itself (one
  // definition), and the typed arrays come back as transferables. If workers
  // are unavailable the main thread parses as before.
  const PARSE_WORKERS = Math.min(6, Math.max(2, (typeof navigator !== "undefined" && navigator.hardwareConcurrency ? navigator.hardwareConcurrency - 2 : 4)));

  function parseWorkers() {
    if (S.parseWorkers !== undefined) return S.parseWorkers;
    S.parseWorkers = null;
    try {
      const source = `${parseObj.toString()}
${interleaveMesh.toString()}
self.onmessage = async (event) => {
  const { id, url, kind } = event.data;
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), kind === "json" ? 30000 : 15000);
  try {
    const response = await fetch(url, { signal: ctrl.signal });
    if (!response.ok) { self.postMessage({ id, status: response.status }); return; }
    if (kind === "json") {
      const data = JSON.parse(await response.text());
      self.postMessage({ id, status: 200, data });
      return;
    }
    const parsed = interleaveMesh(parseObj(await response.text(), event.data.armGroups, event.data.isNpc));
    const transfer = [parsed.vertices.buffer, parsed.indices.buffer];
    if (parsed.armWeights) transfer.push(parsed.armWeights.buffer);
    if (parsed.tangents) transfer.push(parsed.tangents.buffer);
    if (parsed.outlineNormals) transfer.push(parsed.outlineNormals.buffer);
    self.postMessage({ id, status: 200, parsed }, transfer);
  } catch (error) {
    self.postMessage({ id, status: 0, error: String(error) });
  } finally {
    clearTimeout(timer);
  }
};`;
      const url = URL.createObjectURL(new Blob([source], { type: "text/javascript" }));
      const pool = { url, workers: [], inFlight: new Uint32Array(PARSE_WORKERS), seq: 0, pending: new Map() };
      for (let i = 0; i < PARSE_WORKERS; i += 1) {
        const worker = new Worker(url);
        const wIdx = i;
        worker.onmessage = (event) => {
          const job = pool.pending.get(event.data.id);
          if (pool.inFlight[wIdx] > 0) pool.inFlight[wIdx] -= 1;
          if (!job) return;
          pool.pending.delete(event.data.id);
          job(event.data);
        };
        pool.workers.push(worker);
      }
      S.parseWorkers = pool;
    } catch (error) {
      S.parseWorkers = null;
    }
    return S.parseWorkers;
  }

  function pickParseWorker(pool) {
    let best = 0;
    let minLoad = pool.inFlight[0];
    for (let i = 1; i < pool.workers.length; i += 1) {
      if (pool.inFlight[i] < minLoad) {
        minLoad = pool.inFlight[i];
        best = i;
      }
    }
    pool.inFlight[best] += 1;
    return pool.workers[best];
  }

  function releaseParseWorkers() {
    const pool = S.parseWorkers;
    S.parseWorkers = undefined;
    if (!pool) return;
    for (const worker of pool.workers) worker.terminate();
    for (const job of pool.pending.values()) job({ status: 0, error: "released" });
    URL.revokeObjectURL(pool.url);
  }

  async function fetchWithTimeout(url, ms = 15000, signal = null) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), ms);
    const onAbort = () => ctrl.abort();
    if (signal) {
      if (signal.aborted) { clearTimeout(timer); throw new DOMException("Aborted", "AbortError"); }
      signal.addEventListener("abort", onAbort, { once: true });
    }
    try {
      return await fetch(url, { signal: ctrl.signal });
    } finally {
      clearTimeout(timer);
      if (signal) signal.removeEventListener("abort", onAbort);
    }
  }

  async function loadJsonWorker(href, signal = null) {
    if (signal && signal.aborted) return { status: 0, data: null };
    const pool = parseWorkers();
    if (pool) {
      const id = (pool.seq += 1);
      const worker = pickParseWorker(pool);
      const reply = await new Promise((resolve) => {
        pool.pending.set(id, resolve);
        worker.postMessage({ id, kind: "json", url: new URL(href, window.location.href).href });
      });
      if (reply.data !== undefined) return { status: 200, data: reply.data };
      if (reply.status) return { status: reply.status, data: null };
    }
    const response = await fetchWithTimeout(href, 30000, signal);
    if (!response.ok) return { status: response.status, data: null };
    const t0 = performance.now();
    const data = JSON.parse(await response.text());
    stallNote("chunkJson", t0);
    return { status: 200, data };
  }

  async function loadObj(rel, armGroups, isNpc = false) {
    const ver = String(rel).includes("/npc3d/") ? NPC_DATA_VER : SCENE_DATA_VER;
    const href = String(rel).startsWith("data/") ? `${rel}?v=${ver}` : exportHref(rel);
    const pool = parseWorkers();
    if (pool) {
      const id = (pool.seq += 1);
      const worker = pickParseWorker(pool);
      const reply = await new Promise((resolve) => {
        pool.pending.set(id, resolve);
        worker.postMessage({ id, kind: "obj", armGroups, isNpc, url: new URL(href, window.location.href).href });
      });
      if (reply.parsed) return { status: 200, parsed: reply.parsed };
      if (reply.status) return { status: reply.status };
      // worker failed for another reason: fall through to the main thread
    }
    const response = await fetchWithTimeout(href);
    if (!response.ok) return { status: response.status };
    const text = await response.text();
    const t0 = performance.now();
    const parsed = interleaveMesh(parseObj(text, armGroups, isNpc));
    S.perf.parseMainMs = (S.perf.parseMainMs || 0) + performance.now() - t0;
    return { status: 200, parsed };
  }

  function exportHref(rel) {
    return `/export_full/game/${String(rel).split("/").map(encodeURIComponent).join("/")}`;
  }

  // ---------------------------------------------------------------- loading
  // Numeric priority queue (lower number = higher priority; boolean true -> 15, false -> 50).
  function normPriority(p) {
    if (typeof p === "number" && Number.isFinite(p)) return p;
    return p ? 15 : 50;
  }

  function enqueueJob(entry, job, priority = 50) {
    const prio = normPriority(priority);
    const item = { entry, job, prio, gen: S.generation };
    if (entry) {
      entry.job = item;
      entry.started = false;
    }
    S.queue.push(item);
    pump();
  }

  function promoteJob(entry, priority = 15) {
    if (!entry || entry.started || !entry.job) return;
    const prio = normPriority(priority);
    if (prio < entry.job.prio) entry.job.prio = prio;
  }

  function pump() {
    while (S.fetches < MAX_FETCHES && S.queue.length) {
      let bestIdx = -1;
      let bestPrio = Infinity;
      for (let i = S.queue.length - 1; i >= 0; i -= 1) {
        const it = S.queue[i];
        if (it.gen !== S.generation || (it.entry && it.entry.cancelled)) {
          S.queue.splice(i, 1);
          continue;
        }
        if (it.prio <= bestPrio) {
          bestPrio = it.prio;
          bestIdx = i;
        }
      }
      if (bestIdx < 0) break;
      const item = S.queue.splice(bestIdx, 1)[0];
      if (item.entry) item.entry.started = true;
      S.fetches += 1;
      item.job().catch(() => {}).finally(() => {
        S.fetches -= 1;
        S.dirty = true;
        pump();
      });
    }
  }

  // Meshes load lazily, when a selected LOD first needs them.
  function requestMeshInfo(cacheKey, info, priority = 50, isNpc = false) {
    const prio = normPriority(priority);
    let entry = S.meshes.get(cacheKey);
    if (entry) {
      if (entry.state === "pending") promoteJob(entry, prio);
      return entry;
    }
    entry = { state: "pending", info };
    S.meshes.set(cacheKey, entry);
    if (!info || !info.rel) { entry.state = "missing"; return entry; }
    const generation = S.generation;
    enqueueJob(entry, async () => {
      entry.started = true;
      const { status, parsed } = await loadObj(info.rel, info.armGroups, isNpc);
      if (!parsed) { entry.state = "missing"; throw new Error(`HTTP ${status}`); }
      if (generation !== S.generation || !S.gl) return;
      scheduleUpload(() => {
      if (generation !== S.generation || !S.gl) return;
      const { gl } = S.gl;
      const vao = gl.createVertexArray();
      gl.bindVertexArray(vao);
      const buffers = [];
      const vbo = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
      gl.bufferData(gl.ARRAY_BUFFER, parsed.vertices, gl.STATIC_DRAW);
      const vStride = (parsed.hasUv1 ? 40 : 32) + (parsed.hasColor ? 4 : 0);
      if (parsed.hasColor) {
        gl.enableVertexAttribArray(10);
        gl.vertexAttribPointer(10, 4, gl.UNSIGNED_BYTE, true, vStride, vStride - 4);
      }
      for (const [loc, size, offset] of [[0, 3, 0], [1, 3, 12], [2, 2, 24]]) {
        gl.enableVertexAttribArray(loc);
        gl.vertexAttribPointer(loc, size, gl.FLOAT, false, vStride, offset);
      }
      if (parsed.hasUv1) {
        gl.enableVertexAttribArray(8);
        gl.vertexAttribPointer(8, 2, gl.FLOAT, false, vStride, 32);
      }
      buffers.push(vbo);
      if (parsed.armWeights) {
        const weights = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, weights);
        gl.bufferData(gl.ARRAY_BUFFER, parsed.armWeights, gl.STATIC_DRAW);
        gl.enableVertexAttribArray(11);
        gl.vertexAttribPointer(11, 4, gl.UNSIGNED_BYTE, false, 8, 0);
        gl.enableVertexAttribArray(12);
        gl.vertexAttribPointer(12, 4, gl.UNSIGNED_BYTE, true, 8, 4);
        buffers.push(weights);
      }
      if (parsed.tangents) {
        const tangents = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, tangents);
        gl.bufferData(gl.ARRAY_BUFFER, parsed.tangents, gl.STATIC_DRAW);
        gl.enableVertexAttribArray(13);
        gl.vertexAttribPointer(13, 4, gl.FLOAT, false, 0, 0);
        buffers.push(tangents);
      }
      if (parsed.outlineNormals) {
        const outlineBuf = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, outlineBuf);
        gl.bufferData(gl.ARRAY_BUFFER, parsed.outlineNormals, gl.STATIC_DRAW);
        gl.enableVertexAttribArray(14);
        gl.vertexAttribPointer(14, 3, gl.FLOAT, false, 0, 0);
        buffers.push(outlineBuf);
      }
      if (info.motion && info.rigidParts?.length === parsed.vertices.byteLength / vStride) {
        const parts = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, parts);
        gl.bufferData(gl.ARRAY_BUFFER, new Uint8Array(info.rigidParts), gl.STATIC_DRAW);
        gl.enableVertexAttribArray(9);
        gl.vertexAttribPointer(9, 1, gl.UNSIGNED_BYTE, false, 0, 0);
        buffers.push(parts);
        entry.motion = info.motion;
      }
      const ibo = gl.createBuffer();
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, parsed.indices, gl.STATIC_DRAW);
      buffers.push(ibo);
      const instanceBuffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, instanceBuffer);
      for (let k = 0; k < 4; k += 1) {
        gl.enableVertexAttribArray(3 + k);
        gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, k * 16);
        gl.vertexAttribDivisor(3 + k, 1);
      }
      buffers.push(instanceBuffer);
      gl.bindVertexArray(null);
      Object.assign(entry, {
        state: "ready",
        vao,
        buffers,
        instanceBuffer,
        indexType: parsed.indices instanceof Uint32Array ? gl.UNSIGNED_INT : gl.UNSIGNED_SHORT,
        indexBytes: parsed.indices.BYTES_PER_ELEMENT,
        submeshes: parsed.submeshes,
        uvTiled: Boolean(parsed.uvTiled),
        hasUv1: Boolean(parsed.hasUv1),
      });
      }, prio <= 25);
    }, prio);
    return entry;
  }

  function requestMesh(meshIdx, priority = 35) {
    const info = S.level && S.level.meshes[meshIdx];
    const isData = Boolean(info && info.rel && String(info.rel).startsWith("data/"));
    const prio = isData ? Math.min(normPriority(priority), 10) : normPriority(priority);
    return requestMeshInfo(meshIdx, info, prio);
  }

  function requestNpcMesh(npcMeshIdx) {
    const info = S.npcCatalog && S.npcCatalog.meshes && S.npcCatalog.meshes[npcMeshIdx];
    return requestMeshInfo(`npc:${npcMeshIdx}`, info, 18, true);
  }

  function requestPropMesh(propMeshIdx) {
    const info = S.propCatalog && S.propCatalog.meshes && S.propCatalog.meshes[propMeshIdx];
    return requestMeshInfo(`prop:${propMeshIdx}`, info, 22);
  }

  // Colour textures (base, emissive) are sampled as sRGB; data textures
  // (MRO, normal) as linear values with no browser colour conversion.
  function requestTexture(rel, srgb, priority = 50, clamp = false) {
    const prio = normPriority(priority);
    const isTerrainPage = clamp || rel.startsWith(`${DATA_ROOT}/`);
    const key = `${rel}|${srgb ? 1 : 0}|${isTerrainPage ? 1 : 0}`;
    let entry = S.textures.get(key);
    if (entry) {
      if (entry.state === "pending") promoteJob(entry, prio);
      return entry;
    }
    entry = { state: "pending", tex: null };
    S.textures.set(key, entry);
    const generation = S.generation;
    enqueueJob(entry, async () => {
      entry.started = true;
      // Paths under the published scene3d data (terrain albedo/normal/control/tint) are served as-is.
      const response = await fetchWithTimeout(rel.startsWith(`${DATA_ROOT}/`) ? rel : exportHref(rel));
      if (!response.ok) { entry.state = "missing"; throw new Error(rel); }
      const bitmap = await createImageBitmap(await response.blob(), {
        imageOrientation: "flipY", colorSpaceConversion: "none", premultiplyAlpha: "none",
      });
      if (generation !== S.generation || !S.gl) { bitmap.close(); return; }
      scheduleUpload(() => {
      if (generation !== S.generation || !S.gl) { bitmap.close(); return; }
      const { gl } = S.gl;
      const tex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texImage2D(gl.TEXTURE_2D, 0, srgb ? gl.SRGB8_ALPHA8 : gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, bitmap);
      S.perf.newTex = (S.perf.newTex || 0) + 1;
      if (isTerrainPage) {
        // Terrain page textures use LINEAR_CLAMP with no cross-edge mip bleed (terrain-renderer.ts).
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      } else {
        gl.generateMipmap(gl.TEXTURE_2D);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.REPEAT);
        const aniso = gl.getExtension("EXT_texture_filter_anisotropic");
        if (aniso) gl.texParameterf(gl.TEXTURE_2D, aniso.TEXTURE_MAX_ANISOTROPY_EXT, 8);
      }
      bitmap.close();
      entry.tex = tex;
      entry.state = "ready";
      }, prio <= 25);
    }, prio);
    return entry;
  }

  function chunkUrl(key, stateIndex = null) {
    if (Number.isInteger(stateIndex) && stateIndex >= 0) {
      return `${DATA_ROOT}/${encodeURIComponent(S.levelId)}/states/${stateIndex}/chunks/${encodeURIComponent(key)}.json?v=${SCENE_DATA_VER}`;
    }
    return `${DATA_ROOT}/${encodeURIComponent(S.levelId)}/chunks/${encodeURIComponent(key)}.json?v=${SCENE_DATA_VER}`;
  }

  function cameraBillboardMatrix(inst, basis) {
    // Mode 0 uses the camera's world rotation times a local Euler offset.
    // Mirroring X for OBJ coordinates negates the first column only.
    const m = inst.m, out = new Float32Array(m);
    const r = inst.billboardRotation;
    for (let col = 0; col < 3; col++) {
      const j = col * 4, k = col * 3;
      let scale = Math.hypot(m[j], m[j + 1], m[j + 2]);
      if (col === 0 && !inst.mirrored) scale *= -1;
      for (let axis = 0; axis < 3; axis++) {
        out[j + axis] = scale * (basis.right[axis] * r[k] + basis.up[axis] * r[k + 1] + basis.fwd[axis] * r[k + 2]);
      }
    }
    return out;
  }

  function prepareInstance(inst) {
    if (!(inst.m instanceof Float32Array)) inst.m = new Float32Array(inst.m);
    inst.dc = Number.isInteger(inst.dc) && inst.dc >= 0 ? inst.dc : -1;
    inst.mirrored = det3(inst.m) < 0;
    if (inst.cameraBillboard) {
      inst.billboardRotation = new Float32Array(9);
      eulerRadToMat3(...inst.cameraBillboard.map((angle) => angle * Math.PI / 180), inst.billboardRotation);
    }
    inst.meetingModel = S.level.meetingModels?.includes(inst.n);
    // The fixed narrow/wide door slabs are separate from the deep frame meshes.
    inst.shipLeaf = S.levelId === SHIP_LEVEL && /^P_mod_map01_zmddoor[+]1_002_m0[34](?: |_|$)/.test(inst.n);
    if (inst.shipLeaf) inst.door = shipFixture("door", inst.b);
    if (S.levelId === SHIP_LEVEL && inst.n === "SpaceShipManufactureMachinePostmodel"
        && inst.d.some(([idx]) => S.level.meshes[idx]?.motion)) {
      inst.machine = shipFixture("factory", inst.b);
    }
    // PRESENTATION ONLY. Open the grow box's opaque curved cover, retaining
    // the chassis, glass and inner tray in the same postmodel.
    inst.growCover = S.levelId === SHIP_LEVEL && inst.n === "SpaceshipGrowCabinBoxPostmodel"
      && S.level.meshes[inst.d[0]?.[0]]?.rel?.includes("zmdmachine+1_006_m02_");
    // Store the presentation rail in the unused affine row. Both the opaque
    // pod and its transparent band consume the same per-instance motion.
    if (inst.verticalRail) {
      const [start, end, speed] = inst.verticalRail;
      inst.m[3] = speed;
      inst.m[7] = start;
      inst.m[11] = end;
    } else if (inst.spinZ) {
      inst.m[3] = inst.spinZ;
    }
    if (inst.b) {
      inst.radius = Math.hypot(inst.b[3], inst.b[4], inst.b[5]);
      inst.size = Math.max(inst.b[3], inst.b[4], inst.b[5]);
    } else {
      inst.b = [inst.m[12], inst.m[13], inst.m[14], 0, 0, 0];
      inst.radius = 1e5;
      inst.size = 1e5;
    }
    if (inst.h !== undefined) {
      const size = S.level.chunkSize || 128;
      inst.cell = [Math.floor(-inst.b[0] / size), Math.floor(inst.b[2] / size)];
    }
    // per-row facts selectDraws needs every frame, resolved once: material
    // flags and the interned batch key (no per-frame string building)
    const mats = S.level.materials;
    let hasTb = false;
    inst.rows = inst.d.map((row) => {
      const [meshIdx, submesh, matIdx, lod, maxSq, minSq] = row;
      const mat = mats[matIdx] || {};
      if (mat.terrainBlend) hasTb = true;
      const animVfx = Boolean(
        mat.emissivePulse || S.level.meshes[meshIdx]?.rigidSpinZ || mat.refraction || mat.vfx && (
          mat.vfx.breathing ||
          (mat.vfx.layers || []).some((l) => l.scroll && (Math.abs(l.scroll[0]) > 1e-5 || Math.abs(l.scroll[1]) > 1e-5))
        ),
      );
      return {
        meshIdx, submesh, matIdx, lod, maxSq, minSq,
        hidden: mat.look === "hidden" || /shadowproxy/i.test(mat.name || "") || /shadowproxy/i.test(mat.path || ""),
        blended: !!(
          (mat.blend && !["opaque", "alphaTest"].includes(mat.blend))
          || (mat.look === "unlit" && mat.family === "vfxDitherAlpha" && mat.blend === "alphaTest")
        ),
        animVfx,
        key: `${meshIdx}:${submesh}:${matIdx}:${inst.mirrored ? 1 : 0}:0`,
        keyId: batchKeyId(`${meshIdx}:${submesh}:${matIdx}:${inst.mirrored ? 1 : 0}:0` + (inst.machine?.key || "")),
        mesh: null,
      };
    });
    inst.hasTb = hasTb;
  }

  // Batch keys are interned per level, so selectDraws can find a batch by
  // array index and a per-call stamp instead of a string-keyed Map.
  function batchKeyId(key) {
    if (!S.batchKeys) S.batchKeys = new Map();
    let id = S.batchKeys.get(key);
    if (id === undefined) { id = S.batchKeys.size; S.batchKeys.set(key, id); }
    return id;
  }

  // Bounding sphere around every instance sphere of a chunk, so selectDraws
  // can reject a whole chunk with one test per frustum plane.
  function chunkSphere(instances) {
    if (!instances.length) return null;
    const lo = [Infinity, Infinity, Infinity];
    const hi = [-Infinity, -Infinity, -Infinity];
    for (const inst of instances) {
      for (let i = 0; i < 3; i += 1) {
        lo[i] = Math.min(lo[i], inst.b[i] - inst.radius);
        hi[i] = Math.max(hi[i], inst.b[i] + inst.radius);
      }
    }
    const c = [0, 1, 2].map((i) => (lo[i] + hi[i]) / 2);
    return { c, r: Math.hypot(hi[0] - c[0], hi[1] - c[1], hi[2] - c[2]) };
  }

  // Spatial groups inside a chunk: instances bucketed by centre on a
  // GROUP_CELL grid, each bucket with a bounding sphere. Selection tests the
  // group spheres against the frustum once (out / wholly in / partial) and
  // only partial groups test their instances, so the per-instance loop keeps
  // its original order (identical batches) but mostly reads one flag.
  const GROUP_CELL = 32;
  function chunkGroups(instances) {
    const keys = new Map();
    const groups = [];
    for (const inst of instances) {
      const k = `${Math.floor(inst.b[0] / GROUP_CELL)},${Math.floor(inst.b[1] / GROUP_CELL)},${Math.floor(inst.b[2] / GROUP_CELL)}`;
      let g = keys.get(k);
      if (g === undefined) {
        g = groups.length;
        keys.set(k, g);
        groups.push([]);
      }
      inst.g = g;
      groups[g].push(inst);
    }
    const spheres = new Float32Array(groups.length * 4);
    groups.forEach((list, g) => {
      const sp = chunkSphere(list);
      spheres[g * 4] = sp.c[0]; spheres[g * 4 + 1] = sp.c[1]; spheres[g * 4 + 2] = sp.c[2];
      spheres[g * 4 + 3] = sp.r * 1.0001 + 1e-3;
    });
    return { count: groups.length, spheres, state: new Uint8Array(groups.length) };
  }

  function loadChunk(row, stateIndex = null, priority = 20) {
    const mapKey = Number.isInteger(stateIndex) && stateIndex >= 0 ? `st:${stateIndex}:${row.key}` : row.key;
    const ctrl = new AbortController();
    const record = { row, stateIndex, mapKey, state: "pending", instances: [], ctrl, cancelled: false };
    S.chunks.set(mapKey, record);
    const generation = S.generation;
    const prio = normPriority(priority);
    enqueueJob(record, async () => {
      if (record.cancelled || generation !== S.generation || S.chunks.get(mapKey) !== record) return;
      const { status, data } = await loadJsonWorker(chunkUrl(row.key, stateIndex), ctrl.signal);
      if (record.cancelled || generation !== S.generation || S.chunks.get(mapKey) !== record) return;
      if (!data) { record.state = "failed"; throw new Error(`HTTP ${status}`); }
      const rawInsts = data.instances || [];
      const finalize = () => {
        if (record.cancelled || generation !== S.generation || S.chunks.get(mapKey) !== record) return;
        const tf = performance.now();
        record.instances = rawInsts;
        record.sphere = chunkSphere(rawInsts);
        record.groups = chunkGroups(rawInsts);
        stallNote("chunkPrepare", tf);
        record.state = "ready";
        S.hlodVersion = (S.hlodVersion || 0) + 1;
        S.dirty = true;
      };
      if (rawInsts.length <= 1500) {
        const t1 = performance.now();
        for (let i = 0; i < rawInsts.length; i += 1) prepareInstance(rawInsts[i]);
        stallNote("chunkPrepare", t1);
        finalize();
      } else {
        // Time-slice large chunks (e.g. map02 global.json / dense cells) across frames
        let cursor = 0;
        const SLICE = 1200;
        const stepPrepare = () => {
          if (record.cancelled || generation !== S.generation || S.chunks.get(mapKey) !== record) return;
          const t1 = performance.now();
          const end = Math.min(cursor + SLICE, rawInsts.length);
          for (; cursor < end; cursor += 1) prepareInstance(rawInsts[cursor]);
          stallNote("chunkPrepare", t1);
          if (cursor < rawInsts.length) scheduleUpload(stepPrepare, prio <= 20);
          else finalize();
        };
        scheduleUpload(stepPrepare, prio <= 20);
      }
    }, prio);
  }

  function unloadChunk(key) {
    const rec = S.chunks.get(key);
    if (!rec) return;
    rec.cancelled = true;
    if (rec.ctrl) { try { rec.ctrl.abort(); } catch { /* ignore */ } }
    S.chunks.delete(key);
    S.hlodVersion = (S.hlodVersion || 0) + 1;
    S.dirty = true;
  }

  function cameraCell() {
    const size = S.level.chunkSize || 128;
    return [Math.floor(-S.camera.pos[0] / size), Math.floor(S.camera.pos[2] / size)];
  }

  function resolveActiveStateEntries() {
    const levelStates = (S.level && S.level.sceneStates) || [];
    if (!levelStates.length || S.stateMode === "base") return [];
    const byIdx = new Map(levelStates.map((st) => [Number(st.index), st]));
    const byName = new Map(levelStates.map((st) => [String(st.name), st]));
    if (S.stateMode.startsWith("state:")) {
      const wanted = Number(S.stateMode.slice(6));
      const hit = byIdx.get(wanted);
      return hit ? [hit] : [];
    }
    const missionStates = window.WebUI?.mapRecovery?.currentActiveSceneStates?.() || [];
    const matched = [];
    for (const ms of missionStates) {
      const hit = byName.get(String(ms.name)) || byIdx.get(Number(ms.index));
      if (hit && !matched.includes(hit)) matched.push(hit);
    }
    if (matched.length) return matched;
    // Fallback when viewing a stateful scene with no mission states (e.g. indie_dg006 / indie_tower001):
    // activate state 0 if the base 0_0 scene has <= 5 draws or state 0 is named default/Morning
    const baseDraws = Number((S.level?.stats || {}).drawsPublished || 0);
    const st0 = byIdx.get(0) || levelStates[0];
    if (st0 && (baseDraws <= 5 || /^(?:default|001_normal|Morning|tower001_default|Nefarp_human_green)$/i.test(st0.name))) {
      return [st0];
    }
    return [];
  }

  function stateEnvFallback(activeEntries) {
    const env = S.level.environment;
    const phases = env.phases || [];
    const joined = activeEntries.map((e) => String(e.name || "").toLowerCase()).join(" ");
    let wanted = "";
    const findPhase = (re) => phases.find((p) => re.test(String(p.name || "")))?.name || "";
    if (/rainy|_rain\b|^rain$/i.test(joined)) wanted = findPhase(/rain|overcast/i);
    else if (/night/i.test(joined)) wanted = findPhase(/night/i);
    else if (/dusk|evening/i.test(joined)) wanted = findPhase(/dusk|evening/i);
    else if (/afternoon/i.test(joined)) wanted = findPhase(/afternoon/i);
    else if (/morning/i.test(joined)) wanted = findPhase(/morning|day/i);
    else if (/sunny|\bday\b/i.test(joined)) wanted = findPhase(/sunny|day|default/i);
    return wanted || pickDefaultEnvPhase(env, S.mapLevelId, S.levelId);
  }

  const FOLIAGE_GRASS_MAX_DIST = 135;
  const FOLIAGE_TREE_MAX_DIST = 340;

  function loadFoliageIndex(levelId) {
    const generation = S.generation;
    fetch(`${DATA_ROOT}/${encodeURIComponent(levelId)}/foliage/index.json`)
      .then((r) => (r.ok ? r.json() : null))
      .then((doc) => {
        if (!doc || generation !== S.generation || S.levelId !== levelId || !S.level) return;
        const mats = S.level.materials || [];
        const chains = (doc.chains || []).map((rows) => rows.map((row) => {
          const [meshIdx, submesh, matIdx, lod, maxSq, minSq, sparsity] = row;
          const mat = mats[matIdx] || {};
          const k0 = `${meshIdx}:${submesh}:${matIdx}:0:0`;
          const k1 = `${meshIdx}:${submesh}:${matIdx}:1:0`;
          return {
            meshIdx,
            submesh,
            matIdx,
            lod,
            maxSq,
            minSq,
            sparsity: Number.isFinite(sparsity) ? sparsity : 1,
            hidden: mat.look === "hidden" || mat.tier === "unresolved",
            blended: !!(
          (mat.blend && !["opaque", "alphaTest"].includes(mat.blend))
          || (mat.look === "unlit" && mat.family === "vfxDitherAlpha" && mat.blend === "alphaTest")
        ),
            keyId0: batchKeyId(k0),
            keyId1: batchKeyId(k1),
            mesh: null,
          };
        }));
        S.foliage = {
          levelId,
          chains,
          chainTypes: doc.chainTypes || [],
          chunks: doc.chunks || [],
          cells: new Map(),
        };
        streamChunks();
        S.lastSignature = "";
        S.dirty = true;
      })
      .catch(() => {});
  }

  function loadFoliageCell(fol, row, priority = 58) {
    const ctrl = new AbortController();
    const rec = { row, state: "pending", count: 0, tableU32: null, tableF32: null, matsF32: null, sphere: null, ctrl, cancelled: false };
    fol.cells.set(row.key, rec);
    const generation = S.generation;
    enqueueJob(rec, async () => {
      if (rec.cancelled || generation !== S.generation || S.foliage !== fol || fol.cells.get(row.key) !== rec) return;
      const r = await fetchWithTimeout(`${DATA_ROOT}/${encodeURIComponent(fol.levelId)}/foliage/${encodeURIComponent(row.key)}.bin`, 20000, ctrl.signal);
      if (!r.ok) { rec.state = "failed"; throw new Error(`HTTP ${r.status}`); }
      const buf = await r.arrayBuffer();
      if (rec.cancelled || generation !== S.generation || S.foliage !== fol || fol.cells.get(row.key) !== rec) return;
      if (buf.byteLength < 16) { rec.state = "failed"; throw new Error("short EFOL"); }
      const head = new Uint32Array(buf, 4, 3);
      const nClust = head[1], nInst = head[2];
      const tableBytes = nClust * 36;
      if (buf.byteLength < 16 + tableBytes + nInst * 64) { rec.state = "failed"; throw new Error("truncated EFOL"); }
      rec.count = nClust;
      rec.tableU32 = new Uint32Array(buf, 16, nClust * 9);
      rec.tableF32 = new Float32Array(buf, 16, nClust * 9);
      rec.matsF32 = new Float32Array(buf, 16 + tableBytes, nInst * 16);
      if (row.bounds && row.bounds.length === 2) {
        const [lo, hi] = row.bounds;
        const c = [(lo[0] + hi[0]) * 0.5, (lo[1] + hi[1]) * 0.5, (lo[2] + hi[2]) * 0.5];
        rec.sphere = { c, r: Math.hypot(hi[0] - c[0], hi[1] - c[1], hi[2] - c[2]) };
      }
      rec.state = "ready";
      S.lastSignature = "";
      S.dirty = true;
    }, priority);
  }

  function streamChunks() {
    if (!S.level) return;
    const [cx, cz] = cameraCell();
    // Every eligible cell is queued on entry. A turn in place changes draw
    // visibility, but not cell membership. Foliage arrives independently.
    const activeEntries = resolveActiveStateEntries();
    const stateKey = activeEntries.map((e) => e.index).join(",");
    const prev = S.streamWindow;
    const sameScene = prev && prev.map === S.mapLevelId;
    if (sameScene && prev.cx === cx && prev.cz === cz && prev.foliage === S.foliage
        && prev.stateKey === stateKey && prev.mode === S.stateMode) return;
    // Chunk membership, dynamic controls, lights and volumes must agree on
    // one resolved set, even while Story is changing steps.
    const activeSet = new Set(activeEntries.map((e) => Number(e.index)));
    S.streamWindow = { cx, cz, map: S.mapLevelId, foliage: S.foliage, stateKey, activeSet, mode: S.stateMode };
    if (!sameScene || prev.stateKey !== stateKey || prev.mode !== S.stateMode) {
      if (!sameScene) S.dynFocus = null;
      const names = activeEntries.map((e) => e.name);
      S.stateTransition = sameScene && prev.stateKey !== stateKey ? { from: S.activeStateNames, to: names } : null;
      if (S.stateTransition && S.gl?.shadow) S.gl.shadow.keys = [];
      S.activeStateNames = names;
      syncIrradiance(names);
      S.stateEnv = S.level.environment ? stateEnvFallback(activeEntries) : "";
      fillStateSelect();
      if (!S.level.dynamicControls?.length) syncDynControlsUi();
    }
    const { fwd } = cameraBasis(S.camera);
    const cellSize = S.level.chunkSize || 128;
    const camX = S.camera.pos[0], camZ = S.camera.pos[2];
    const chunkViewScore = (row, dist) => {
      const wx = -((row.x + 0.5) * cellSize);
      const wz = (row.z + 0.5) * cellSize;
      const dx = wx - camX, dz = wz - camZ;
      const d = Math.hypot(dx, dz) || 1;
      const dotF = (dx * fwd[0] + dz * fwd[2]) / d; // +1 dead ahead, -1 behind
      const frontBonus = dotF > 0.35 ? -1.4 : (dotF > -0.1 ? -0.5 : 1.2);
      const prio = Math.max(1, Math.min(58, Math.round((dist === 0 ? 2 : (dist === 1 ? 14 : 34)) + (1 - dotF) * 8)));
      return { score: dist + frontBonus, prio };
    };
    const toLoad = [];
    for (const row of S.level.chunks) {
      const resident = S.chunks.has(row.key);
      if (row.x === null || row.x === undefined) {
        if (!resident) toLoad.push({ row, stateIndex: null, dist: 0.5, score: 0.2, prio: 4 });
        continue;
      }
      const dist = Math.max(Math.abs(row.x - cx), Math.abs(row.z - cz));
      if (!resident && dist <= LOAD_RADIUS_CHUNKS) {
        const vs = chunkViewScore(row, dist);
        toLoad.push({ row, stateIndex: null, dist, score: vs.score, prio: vs.prio });
      } else if (resident && dist > UNLOAD_RADIUS_CHUNKS) {
        unloadChunk(row.key);
      }
    }
    if (S.foliage && S.foliage.levelId === S.levelId) {
      const fol = S.foliage;
      const folLoad = [];
      for (const row of fol.chunks) {
        const resident = fol.cells.has(row.key);
        const loadRad = row.trees ? LOAD_RADIUS_CHUNKS : 1;
        const unloadRad = row.trees ? UNLOAD_RADIUS_CHUNKS : 2;
        const dist = Math.max(Math.abs(row.x - cx), Math.abs(row.z - cz));
        if (!resident && dist <= loadRad) folLoad.push({ row, dist });
        else if (resident && dist > unloadRad) {
          const old = fol.cells.get(row.key);
          if (old) {
            old.cancelled = true;
            if (old.ctrl) { try { old.ctrl.abort(); } catch { /* ignore */ } }
          }
          fol.cells.delete(row.key);
          S.dirty = true;
        }
      }
      folLoad.sort((a, b) => a.dist - b.dist);
      for (const item of folLoad) loadFoliageCell(fol, item.row, 55 + item.dist * 5);
    }

    // Stream dynamic MapConfig sceneState chunk overlays & unload deactivated states
    for (const key of [...S.chunks.keys()]) {
      if (!key.startsWith("st:")) continue;
      const parts = key.split(":");
      const sIdx = Number(parts[1]);
      if (!activeSet.has(sIdx)) unloadChunk(key);
    }
    for (const entry of activeEntries) {
      const sIdx = Number(entry.index);
      for (const row of entry.chunks || []) {
        const mapKey = `st:${sIdx}:${row.key}`;
        const resident = S.chunks.has(mapKey);
        if (row.x === null || row.x === undefined) {
          if (!resident) toLoad.push({ row, stateIndex: sIdx, dist: 0.6, prio: 6 });
          continue;
        }
        const dist = Math.max(Math.abs(row.x - cx), Math.abs(row.z - cz));
        if (!resident && dist <= LOAD_RADIUS_CHUNKS) {
          const prio = dist === 0 ? 3 : (dist === 1 ? 20 : 44);
          toLoad.push({ row, stateIndex: sIdx, dist, prio });
        } else if (resident && dist > UNLOAD_RADIUS_CHUNKS) {
          unloadChunk(mapKey);
        }
      }
    }
    if (toLoad.length) {
      toLoad.sort((a, b) => (a.score ?? a.dist) - (b.score ?? b.dist));
      for (const item of toLoad) loadChunk(item.row, item.stateIndex, item.prio);
    }
  }

  // ---------------------------------------------------------------- selection
  // HLOD links (builder: StreamingChunkData HLODInfo, after noclip
  // streaming-chunk-data.ts hlodLink and docs/game-data/world.md "LOD and
  // HLOD"): a cluster hides once every child is loaded, and a child hides while
  // its parent is loaded and a sibling is not. "Loaded" here is the viewer's
  // own streaming: a detail entity is loaded when its cell is resident, an
  // HLOD0 cluster within two cells of the detail ring, an HLOD1 cluster always.
  // A cluster with no published child never counts as covered.
  function evaluateDynamicControls() {
    const controls = (S.level && S.level.dynamicControls) || [];
    if (!controls.length) {
      if (S.dynControlsActive !== null) {
        S.dynControlsActive = null;
        S.lastDynSig = "";
      }
      return;
    }
    const overlay = activeStoryOverlayForScene();
    const curStepKey = `${overlay?.missionId || ""}:${overlay?.stepNum ?? -1}:${overlay?.stepKey || ""}`;
    if (curStepKey !== S.lastDecorStepKey) {
      S.lastDecorStepKey = curStepKey;
      S.stepDecorPhase = "pre";
      S.directorShotIdx = 0;
    }
    const activeDecor = (S.stepDecorPhase === "post" && overlay?.postActiveDecor)
      ? overlay.postActiveDecor
      : (overlay?.activeDecor || null);
    const activeQuest = overlay?.activeQuestId || "";
    const activeMission = overlay?.missionId || S.missionId || "";
    const completedList = overlay?.completedQuestIds || [];
    const curLevelIdNum = window.WebUI?.mapRecovery?.currentLevelIdNum?.() || 0;
    const blackboxScriptUid = curLevelIdNum > 0 ? `${curLevelIdNum}00000001` : "";
    const sig = [
      S.levelId,
      S.mapLevelId,
      curLevelIdNum,
      S.dynMode,
      S.stateMode,
      activeMission,
      curStepKey,
      S.stepDecorPhase,
      activeQuest,
      completedList.join(","),
      activeDecor ? JSON.stringify(activeDecor) : "",
      S.streamWindow?.stateKey,
      S.dynOverrides.size ? [...S.dynOverrides.entries()].map(([k, v]) => `${k}:${v}`).join(",") : "",
    ].join("|");
    if (sig === S.lastDynSig && S.dynControlsActive && S.dynControlsActive.length === controls.length) return;
    S.lastDynSig = sig;
    if (S.lastDynLayer === S.streamWindow?.stateKey) S.stateTransition = null;
    S.lastDynLayer = S.streamWindow?.stateKey;

    const completedSet = new Set(completedList);
    const activeStateIdxSet = S.streamWindow?.activeSet || new Set();
    const hasLevelStates = Boolean(S.level?.sceneStates?.length);
    const previous = S.dynControlsActive;
    const flags = new Uint8Array(controls.length);

    const questStateOf = (qid) => {
      if (!qid) return 0;
      if (completedSet.has(qid)) return 3;
      if (qid === activeQuest) return 2;
      return 0;
    };
    const missionStateOf = (mid) => {
      if (!mid) return 0;
      if (mid === activeMission) return 2;
      return 0;
    };

    const isFreeRoam = !activeMission || activeMission === "__world__";
    let anyMissionGateOn = false;
    let anyTouchedActiveMission = false;
    let missionGateCount = 0;

    for (let i = 0; i < controls.length; i += 1) {
      const ctrl = controls[i];
      if (S.dynOverrides.has(ctrl.id)) {
        flags[i] = S.dynOverrides.get(ctrl.id) ? 1 : 0;
        continue;
      }
      if (S.dynMode === "all") {
        flags[i] = 1;
        continue;
      }
      if (S.dynMode === "init") {
        flags[i] = ctrl.defaultOn ? 1 : 0;
        continue;
      }
      if (hasLevelStates && ctrl.states && ctrl.states.length) {
        if (!ctrl.states.some((stIdx) => activeStateIdxSet.has(Number(stIdx)))) {
          flags[i] = 0;
          continue;
        }
        if (ctrl.kind === "state" && !(ctrl.gates && ctrl.gates.length)) {
          flags[i] = 1;
          continue;
        }
      }
      if (ctrl.kind === "script" || ctrl.kind === "seq") {
        const keyLookup = ctrl.kind === "seq" ? ctrl.id : ctrl.uid;
        if (activeDecor && keyLookup && Object.prototype.hasOwnProperty.call(activeDecor, keyLookup)) {
          flags[i] = activeDecor[keyLookup] ? 1 : 0;
        } else if (ctrl.kind === "script" && blackboxScriptUid && String(ctrl.uid || "") === blackboxScriptUid) {
          flags[i] = 1;
        } else {
          flags[i] = ctrl.defaultOn ? 1 : 0;
        }
        continue;
      }
      if (ctrl.kind === "mission") missionGateCount += 1;
      if (ctrl.gates && ctrl.gates.length && !isFreeRoam) {
        const mGates = ctrl.gates.filter((g) => g.kind === "mission" && g.conditions?.length);
        if (mGates.length) {
          const touchesActiveMission = mGates.some((g) =>
            g.conditions.some((c) => {
              const cid = String(c.id || "");
              return c.isQuest ? cid.startsWith(activeMission + "_") : cid === activeMission;
            }),
          );
          if (touchesActiveMission) {
            anyTouchedActiveMission = true;
            let visible = true;
            for (const g of mGates) {
              const vals = g.conditions.map((c) => {
                const actual = c.isQuest ? questStateOf(c.id) : missionStateOf(c.id);
                return c.same ? actual === c.state : actual !== c.state;
              });
              const sat = g.all ? vals.every(Boolean) : vals.some(Boolean);
              if (sat !== Boolean(g.loadWhen)) {
                visible = false;
                break;
              }
            }
            flags[i] = visible ? 1 : 0;
            if (visible) anyMissionGateOn = true;
            continue;
          }
        }
      }
      flags[i] = ctrl.defaultOn ? 1 : 0;
      if (ctrl.kind === "mission" && flags[i]) anyMissionGateOn = true;
    }

    // Free-roam / later-mission fallback for pure mission-interior sub-maps (e.g. indie_dg004)
    // where 0 mission:* controls are visible at state 0: evaluate prerequisite mission/quest gates
    // against completed state 3 so revisited interiors keep their unlocked floor and monuments.
    if (S.dynMode === "auto" && (isFreeRoam || !anyTouchedActiveMission) && missionGateCount > 0 && !anyMissionGateOn) {
      for (let i = 0; i < controls.length; i += 1) {
        const ctrl = controls[i];
        if (ctrl.kind !== "mission" || S.dynOverrides.has(ctrl.id) || !ctrl.gates?.length) continue;
        if (hasLevelStates && ctrl.states?.length && !ctrl.states.some((idx) => activeStateIdxSet.has(Number(idx)))) continue;
        const mGates = ctrl.gates.filter((g) => g.kind === "mission" && g.conditions?.length);
        if (!mGates.length) continue;
        let visible = true;
        for (const g of mGates) {
          const vals = g.conditions.map((c) => (c.same ? 3 === c.state : 3 !== c.state));
          const sat = g.all ? vals.every(Boolean) : vals.some(Boolean);
          if (sat !== Boolean(g.loadWhen)) { visible = false; break; }
        }
        flags[i] = visible ? 1 : 0;
      }
    }

    // Enforce mutual exclusion between pre-sequence actors (`kind === "seq"`, `exclusiveWith`)
    // and their post-sequence replacement decorations so neither Show All nor manual toggles
    // double-stack pre/post states or leave a blank gap when switching states.
    const idxById = new Map(controls.map((c, idx) => [c.id, idx]));
    for (let i = 0; i < controls.length; i += 1) {
      const ctrl = controls[i];
      if (!ctrl.exclusiveWith || !ctrl.exclusiveWith.length) continue;
      if (S.dynOverrides.has(ctrl.id)) continue;
      const anyPostOn = ctrl.exclusiveWith.some((postId) => {
        const pIdx = idxById.get(postId);
        return pIdx !== undefined && Boolean(flags[pIdx]);
      });
      flags[i] = anyPostOn ? 0 : 1;
    }

    S.changedControls.clear();
    if (previous) {
      for (let i = 0; i < flags.length; i += 1) {
        if (flags[i] !== previous[i]) S.changedControls.add(i);
      }
    }
    if (!S.changedControls.size) S.changedOnly = false;
    S.dynControlsActive = flags;
    syncDynControlsUi();
    if (previous && !S.changedControls.size) return;
    S.hlodVersion = (S.hlodVersion || 0) + 1;
    if (S.gl?.shadow) S.gl.shadow.keys = [];
    S.shadowPending = true;
    S.lastSignature = "";
    S.dirty = true;
  }

  function hlodClusterLoaded(inst, cx, cz) {
    if (inst.h !== 0) return true;
    const d = Math.max(Math.abs(inst.cell[0] - cx), Math.abs(inst.cell[1] - cz));
    return d <= LOAD_RADIUS_CHUNKS + 2;
  }
  function updateHlodLinks(cx, cz) {
    const key = `${cx},${cz},${S.hlodVersion || 0}`;
    if (S.hlodKey === key) return;
    S.hlodKey = key;
    const clusters = new Map();
    const linked = [];
    const dynFlags = S.dynControlsActive;
    for (const record of S.chunks.values()) {
      if (record.state !== "ready") continue;
      for (const inst of record.instances) {
        if (inst.dc >= 0 && dynFlags && !dynFlags[inst.dc]) continue;
        if (inst.hc !== undefined) {
          clusters.set(inst.id, inst);
          inst.hLoaded = hlodClusterLoaded(inst, cx, cz);
          inst.hKids = 0;
        }
        if (inst.hp !== undefined || inst.hc !== undefined) linked.push(inst);
      }
    }
    for (const inst of linked) {
      if (inst.hp === undefined) continue;
      const parent = clusters.get(inst.hp);
      if (parent && (inst.hc === undefined || inst.hLoaded)) parent.hKids += 1;
    }
    for (const inst of linked) {
      let visible = inst.hc === undefined || (inst.hLoaded && !(inst.hc > 0 && inst.hKids >= inst.hc));
      const parent = inst.hp !== undefined ? clusters.get(inst.hp) : null;
      if (visible && parent && parent.hLoaded && !(parent.hc > 0 && parent.hKids >= parent.hc)) visible = false;
      inst.hVis = visible;
    }
  }
  // Data without links (older builds): HLOD0 just outside the detail ring,
  // HLOD1 beyond it.
  function hlodVisible(inst, cx, cz) {
    if (inst.hVis !== undefined) return inst.hVis;
    const d = Math.max(Math.abs(inst.cell[0] - cx), Math.abs(inst.cell[1] - cz));
    if (d <= LOAD_RADIUS_CHUNKS) return false;
    return inst.h === 0 ? d <= LOAD_RADIUS_CHUNKS + 2 : d > LOAD_RADIUS_CHUNKS + 2;
  }

  // casters: select shadow casters for one shadow layer instead (opaque only,
  // culled against that layer's light frustum, LOD still chosen from the eye),
  // so objects outside the camera frustum still cast, as noclip's per-cascade
  // caster culling does. Off-screen casters follow noclip mesh-selection.ts:
  // culled below CASTER_MIN_PIXELS (16 px as if on screen) or beyond the
  // layer's caster distance. noclip streams them at CASTER_PRIORITY 0.1 of an
  // on-screen row's priority; here an off-screen caster starts a mesh download
  // only when that scaled size still reaches CASTER_MIN_PIXELS (160 px as if on
  // screen), and smaller ones only reuse meshes already loaded.
  const CASTER_MIN_PIXELS = 16;
  const CASTER_PRIORITY = 0.1;
  // Instance arenas: each selection slot ("main", "sharp", "far") packs all of
  // its instance matrices into one reused Float32Array and uploads it to one
  // GPU buffer per selection; drawItem then only re-points the VAO's instance
  // attributes at the item's offset. No per-batch arrays, no upload per draw.
  function instanceArena(slot, floats) {
    const arenas = S.arenas || (S.arenas = {});
    let a = arenas[slot];
    if (!a || a.data.length < floats) {
      let size = a ? a.data.length : 4096;
      while (size < floats) size *= 2;
      a = { data: new Float32Array(size), buffer: a ? a.buffer : null, gpuFloats: a ? a.gpuFloats : 0 };
      arenas[slot] = a;
    }
    return a;
  }

  function uploadArena(a, used) {
    const { gl } = S.gl;
    if (!a.buffer) a.buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, a.buffer);
    if (a.gpuFloats < used) {
      a.gpuFloats = a.data.length;
      gl.bufferData(gl.ARRAY_BUFFER, a.data.byteLength, gl.DYNAMIC_DRAW);
    }
    if (used) gl.bufferSubData(gl.ARRAY_BUFFER, 0, a.data, 0, used);
  }

  function mainSelection(viewProj) {
    // The main arena is independent of shadow and prop uploads. Animated
    // shaders can redraw it unchanged while the camera and content are stable.
    const prev = S.selection;
    const key = [S.contentGen, S.terrainHeightVer, S.lodBias, S.mode, S.canvas.height].join("|");
    if (prev?.key === key && viewProj.every((v, i) => v === prev.viewProj[i])) return prev;
    const next = selectDraws(viewProj);
    next.key = key;
    next.viewProj = viewProj;
    return next;
  }

  function selectDraws(viewProj, casters = false, casterDistance = Infinity, slot = casters ? "far" : "main") {
    const planes = frustumPlanes(viewProj);
    const camPlanes = casters ? S.planes : null;
    const basis = cameraBasis(S.camera);
    const cFwd = basis.fwd;
    const fovNow = activeFovRad(S.camera);
    const pixelFactor = (S.canvas && S.canvas.height ? S.canvas.height : 900) / (2 * Math.tan(fovNow / 2));
    if (!casters) S.planes = planes;
    const eye = S.camera.pos;
    const tanHalf = Math.tan(fovNow / 2);
    const [cx, cz] = cameraCell();
    const batches = new Map();
    const order = [];
    const slots = S.batchSlots || (S.batchSlots = {});
    const byId = slots[slot] || (slots[slot] = []);
    const stamp = (S.selectStamp = (S.selectStamp || 0) + 1);
    const blended = [];
    const lodMode = S.mode === "lod";
    let hlod = 0;
    let hasAnim = false;
    const tbVer = S.terrainHeightVer || 0;
    updateHlodLinks(cx, cz);
    for (const record of S.chunks.values()) {
      if (record.state !== "ready") continue;
      const cs = record.sphere;
      let whole = false;
      if (cs) {
        let chunkIn = true;
        whole = true;
        for (const p of planes) {
          const d = p[0] * cs.c[0] + p[1] * cs.c[1] + p[2] * cs.c[2] + p[3];
          if (d < -cs.r) { chunkIn = false; break; }
          if (d < cs.r) whole = false;
        }
        if (!chunkIn) continue;
      }
      // 0 = outside, 1 = wholly inside, 2 = partial (test each instance).
      const grp = record.groups;
      if (grp) {
        const gs = grp.spheres, st = grp.state;
        for (let g = 0; g < grp.count; g += 1) {
          if (whole) { st[g] = 1; continue; }
          const x = gs[g * 4], y = gs[g * 4 + 1], z = gs[g * 4 + 2], r = gs[g * 4 + 3];
          let state = 1;
          for (const p of planes) {
            const d = p[0] * x + p[1] * y + p[2] * z + p[3];
            if (d < -r) { state = 0; break; }
            if (d < r) state = 2;
          }
          st[g] = state;
        }
      }
      const gstate = grp ? grp.state : null;
      const dynFlags = S.dynControlsActive;
      for (const inst of record.instances) {
        if ((inst.meetingModel && S.propMode !== "all" && S.propMode !== "device")
            || (inst.door && !S.shipDisabled.has(inst.door.key)) || inst.growCover
            || (inst.machineState && inst.machineState !== machineState(inst))
            || (inst.dc >= 0 && dynFlags && !dynFlags[inst.dc])) continue;
        const b = inst.b;
        const gst = gstate ? gstate[inst.g] : 2;
        if (gst === 0) continue;
        if (gst === 2) {
          let inside = true;
          for (const p of planes) {
            if (p[0] * b[0] + p[1] * b[1] + p[2] * b[2] + p[3] < -inst.radius) { inside = false; break; }
          }
          if (!inside) continue;
        }
        if ((inst.h !== undefined || inst.hVis !== undefined) && !hlodVisible(inst, cx, cz)) continue;
        const dx = b[0] - eye[0], dy = b[1] - eye[1], dz = b[2] - eye[2];
        const distSq = dx * dx + dy * dy + dz * dz;
        let castOnly = false;
        let castFetch = false;
        if (camPlanes) {
          for (const p of camPlanes) {
            if (p[0] * b[0] + p[1] * b[1] + p[2] * b[2] + p[3] < -inst.radius) { castOnly = true; break; }
          }
          if (castOnly) {
            const dist = Math.max(Math.sqrt(distSq), 0.1);
            const pixels = (inst.radius * pixelFactor) / dist;
            if (pixels < CASTER_MIN_PIXELS) continue;
            castFetch = pixels * CASTER_PRIORITY >= CASTER_MIN_PIXELS;
            if (dist - inst.radius > casterDistance) continue;
          }
        }
        let squared;
        const bias = S.lodBias || 1;
        if (inst.dl) squared = distSq / (bias * bias);
        else {
          const rel = (inst.size * bias) / (Math.max(Math.sqrt(distSq), 0.1) * tanHalf);
          squared = rel * rel;
        }
        if (inst.h !== undefined) hlod += 1;
        if (!casters && inst.hasTb && tbVer > 0 && inst._tbVer !== tbVer) {
          inst._tbVer = tbVer;
          const gx0 = inst.m[12], gz0 = inst.m[14];
          const gy = sampleTerrainOnlyY(gx0, gz0);
          if (Number.isFinite(gy)) {
            const step = Math.max(1.0, Math.min(4.0, inst.radius * 0.35));
            const gyX = sampleTerrainOnlyY(gx0 + step, gz0);
            const gyZ = sampleTerrainOnlyY(gx0, gz0 + step);
            inst.m[3] = gy + 10000.0;
            inst.m[7] = Number.isFinite(gyX) ? (gyX - gy) / step : 0.0;
            inst.m[11] = Number.isFinite(gyZ) ? (gyZ - gy) / step : 0.0;
          } else {
            inst.m[3] = 0.0;
            inst.m[7] = 0.0;
            inst.m[11] = 0.0;
          }
        }
        for (const row of inst.rows) {
          const { meshIdx, submesh, matIdx, lod, maxSq, minSq } = row;
          if (!(squared > minSq && (maxSq < 0 || squared <= maxSq))) continue;
          if (row.hidden) continue;
          let mesh = row.mesh;
          if (!mesh) {
            if (castOnly && !castFetch) {
              const known = S.meshes.get(meshIdx);
              if (!known || known.state !== "ready") continue;
            }
            const distM = Math.sqrt(distSq);
            const dotCenter = distM > 0.1
              ? ((b[0] - eye[0]) * cFwd[0] + (b[1] - eye[1]) * cFwd[1] + (b[2] - eye[2]) * cFwd[2]) / distM
              : 1.0;
            const centerBias = Math.max(0, 1.0 - Math.max(0, dotCenter)) * 12;
            const meshPrio = castOnly
              ? 65
              : (inst.h !== undefined ? 8 : Math.min(48, Math.round(4 + distM / 12 + centerBias)));
            mesh = row.mesh = requestMesh(meshIdx, meshPrio);
          }
          if (mesh.state !== "ready") continue;
          if ((row.animVfx || inst.spinZ) && !casters) hasAnim = true;
          if (row.blended) {
            if (casters) continue;
            const m = inst.billboardRotation ? cameraBillboardMatrix(inst, basis) : inst.m;
            blended.push({ meshIdx, submesh, matIdx, lod, hlod: inst.h, machine: inst.machine, mirrored: inst.mirrored, m,
              dist: distSq, order: inst.sortingOrder || 0, queue: S.level.materials[matIdx]?.queue || 3000 });
            continue;
          }
          if (!lodMode) {
            let batch = byId[row.keyId];
            if (!batch || batch.stamp !== stamp) {
              batch = { meshIdx, submesh, matIdx, lod, hlod: inst.h, machine: inst.machine, mirrored: inst.mirrored, matrices: [], stamp };
              byId[row.keyId] = batch;
              order.push(batch);
            }
            batch.matrices.push(inst.m);
            continue;
          }
          const key = `${meshIdx}:${submesh}:${matIdx}:${inst.mirrored ? 1 : 0}:${inst.h !== undefined ? "h" : lod}` + (inst.machine?.key || "");
          let batch = batches.get(key);
          if (!batch) {
            batch = { meshIdx, submesh, matIdx, lod, hlod: inst.h, machine: inst.machine, mirrored: inst.mirrored, matrices: [] };
            batches.set(key, batch);
            order.push(batch);
          }
          batch.matrices.push(inst.m);
        }
      }
    }
    // Scattered GrassGrid_* and TreeGrid_* foliage clusters (main pass + TreeGrid sharp shadows)
    if (S.foliage && S.foliage.levelId === S.levelId && slot !== "far") {
      const fol = S.foliage;
      const chains = fol.chains;
      const chainTypes = fol.chainTypes;
      const grassMaxSq = FOLIAGE_GRASS_MAX_DIST * FOLIAGE_GRASS_MAX_DIST;
      const treeMaxSq = FOLIAGE_TREE_MAX_DIST * FOLIAGE_TREE_MAX_DIST;
      const bias = S.lodBias || 1;
      for (const cell of fol.cells.values()) {
        if (cell.state !== "ready" || !cell.count) continue;
        const cs = cell.sphere;
        let whole = false;
        if (cs) {
          let cellIn = true;
          whole = true;
          for (const p of planes) {
            const d = p[0] * cs.c[0] + p[1] * cs.c[1] + p[2] * cs.c[2] + p[3];
            if (d < -cs.r) { cellIn = false; break; }
            if (d < cs.r) whole = false;
          }
          if (!cellIn) continue;
        }
        const u32 = cell.tableU32;
        const f32 = cell.tableF32;
        const mats = cell.matsF32;
        const nClust = cell.count;
        for (let ci = 0; ci < nClust; ci += 1) {
          const base = ci * 9;
          const cword = u32[base];
          const cidx = cword & 0x7fffffff;
          const isTree = chainTypes[cidx] === 9;
          if (casters && !isTree) continue;
          const bx = f32[base + 3], by = f32[base + 4], bz = f32[base + 5], rad = f32[base + 6];
          const dx = bx - eye[0], dy = by - eye[1], dz = bz - eye[2];
          const distSq = dx * dx + dy * dy + dz * dz;
          if (distSq > (isTree ? treeMaxSq : grassMaxSq)) continue;
          if (!whole) {
            let inside = true;
            for (const p of planes) {
              if (p[0] * bx + p[1] * by + p[2] * bz + p[3] < -rad) { inside = false; break; }
            }
            if (!inside) continue;
          }
          const dist = Math.max(Math.sqrt(distSq), 0.1);
          if (casters && dist - rad > casterDistance) continue;
          const halfSize = f32[base + 7];
          const rel = (halfSize * bias) / (dist * tanHalf);
          const squared = rel * rel;
          const firstInst = u32[base + 1];
          const totalInst = u32[base + 2];
          const mirrored = (cword & 0x80000000) !== 0;
          const distThin = isTree || dist <= 55 ? 1 : Math.max(0.28, 1 - (dist - 55) / 115);
          const chain = chains[cidx];
          if (!chain) continue;
          for (let ri = 0; ri < chain.length; ri += 1) {
            const row = chain[ri];
            if (!(squared > row.minSq && (row.maxSq < 0 || squared <= row.maxSq))) continue;
            if (row.hidden || row.blended) continue;
            let mesh = row.mesh;
            if (!mesh) mesh = row.mesh = requestMesh(row.meshIdx, isTree ? 34 : 48);
            if (mesh.state !== "ready") continue;
            const drawCnt = isTree ? totalInst : Math.min(totalInst, Math.max(1, Math.round(totalInst * row.sparsity * distThin)));
            const keyId = mirrored ? row.keyId1 : row.keyId0;
            if (!lodMode) {
              let batch = byId[keyId];
              if (!batch || batch.stamp !== stamp) {
                batch = { meshIdx: row.meshIdx, submesh: row.submesh, matIdx: row.matIdx, lod: row.lod, mirrored, matrices: [], folSlices: null, folFloats: 0, stamp };
                byId[keyId] = batch;
                order.push(batch);
              }
              if (!batch.folSlices) batch.folSlices = [];
              batch.folSlices.push(mats, firstInst * 16, drawCnt * 16);
              batch.folFloats = (batch.folFloats || 0) + drawCnt * 16;
            } else {
              const key = `${row.meshIdx}:${row.submesh}:${row.matIdx}:${mirrored ? 1 : 0}:${row.lod}`;
              let batch = batches.get(key);
              if (!batch) {
                batch = { meshIdx: row.meshIdx, submesh: row.submesh, matIdx: row.matIdx, lod: row.lod, mirrored, matrices: [], folSlices: null, folFloats: 0 };
                batches.set(key, batch);
                order.push(batch);
              }
              if (!batch.folSlices) batch.folSlices = [];
              batch.folSlices.push(mats, firstInst * 16, drawCnt * 16);
              batch.folFloats = (batch.folFloats || 0) + drawCnt * 16;
            }
          }
        }
      }
    }
    // Dedicated 0x400 architectural shadow-only blockers (roof caps, cave ceilings, unseen facades)
    if (casters && S.shadowCasters && S.shadowCasters.length) {
      const dynFlags = S.dynControlsActive;
      const bias = S.lodBias || 1;
      for (const inst of S.shadowCasters) {
        if (inst.dc >= 0 && dynFlags && !dynFlags[inst.dc]) continue;
        const b = inst.b;
        let inside = true;
        for (const p of planes) {
          if (p[0] * b[0] + p[1] * b[1] + p[2] * b[2] + p[3] < -inst.radius) { inside = false; break; }
        }
        if (!inside) continue;
        const dx = b[0] - eye[0], dy = b[1] - eye[1], dz = b[2] - eye[2];
        const distSq = dx * dx + dy * dy + dz * dz;
        let castOnly = false;
        let castFetch = false;
        if (camPlanes) {
          for (const p of camPlanes) {
            if (p[0] * b[0] + p[1] * b[1] + p[2] * b[2] + p[3] < -inst.radius) { castOnly = true; break; }
          }
          if (castOnly) {
            const dist = Math.max(Math.sqrt(distSq), 0.1);
            const pixels = (inst.radius * pixelFactor) / dist;
            if (pixels < CASTER_MIN_PIXELS) continue;
            castFetch = pixels * CASTER_PRIORITY >= CASTER_MIN_PIXELS;
            if (dist - inst.radius > casterDistance) continue;
          }
        }
        const rel = (inst.size * bias) / (Math.max(Math.sqrt(distSq), 0.1) * tanHalf);
        const squared = rel * rel;
        for (const row of inst.rows) {
          const { meshIdx, submesh, matIdx, lod, maxSq, minSq } = row;
          if (!(squared > minSq && (maxSq < 0 || squared <= maxSq))) continue;
          let mesh = row.mesh;
          if (!mesh) {
            if (castOnly && !castFetch) {
              const known = S.meshes.get(meshIdx);
              if (!known || known.state !== "ready") continue;
            }
            mesh = row.mesh = requestMesh(meshIdx, 62);
          }
          if (mesh.state !== "ready") continue;
          if (!lodMode) {
            let batch = byId[row.keyId];
            if (!batch || batch.stamp !== stamp) {
              batch = { meshIdx, submesh, matIdx, lod, mirrored: inst.mirrored, matrices: [], stamp };
              byId[row.keyId] = batch;
              order.push(batch);
            }
            batch.matrices.push(inst.m);
          } else {
            const key = `${meshIdx}:${submesh}:${matIdx}:${inst.mirrored ? 1 : 0}:${lod}`;
            let batch = batches.get(key);
            if (!batch) {
              batch = { meshIdx, submesh, matIdx, lod, mirrored: inst.mirrored, matrices: [] };
              batches.set(key, batch);
              order.push(batch);
            }
            batch.matrices.push(inst.m);
          }
        }
      }
    }
    const opaque = order;
    let floats = blended.length * 16;
    for (const batch of opaque) floats += batch.matrices.length * 16 + (batch.folFloats || 0);
    const arena = instanceArena(slot, floats);
    const data = arena.data;
    let offset = 0;
    for (const batch of opaque) {
      batch.arena = arena;
      batch.offset = offset;
      for (const m of batch.matrices) { data.set(m, offset); offset += 16; }
      let count = batch.matrices.length;
      batch.matrices = null;
      if (batch.folSlices) {
        const fs = batch.folSlices;
        for (let i = 0; i < fs.length; i += 3) {
          const src = fs[i], start = fs[i + 1], len = fs[i + 2];
          data.set(src.subarray(start, start + len), offset);
          offset += len;
        }
        count += (batch.folFloats || 0) >> 4;
        batch.folSlices = null;
        batch.folFloats = 0;
      }
      batch.count = count;
    }
    // Opaque before alpha-tested, then transparent back to front.
    opaque.sort((a, b) => {
      const qa = (S.level.materials[a.matIdx] || {}).queue || 2000;
      const qb = (S.level.materials[b.matIdx] || {}).queue || 2000;
      // then by material and winding so drawItem can skip rebinding
      return (qa - qb) || (a.matIdx - b.matIdx) || ((a.mirrored ? 1 : 0) - (b.mirrored ? 1 : 0));
    });
    // Signed renderer order precedes queue. The glow behind the portal
    // shares its queue with the tunnel, but has a lower sorting order.
    blended.sort((a, b) => compareLayers(a, b) || (b.dist - a.dist));
    for (const item of blended) {
      item.arena = arena;
      item.offset = offset;
      data.set(item.m, offset);
      offset += 16;
      item.count = 1;
    }
    uploadArena(arena, offset);
    return { opaque, blended, hlod, hasAnim };
  }

  // ---------------------------------------------------------------- draw
  const BLEND_CODES = { opaque: 0, alphaTest: 1, alphaBlend: 2, custom: 2, premultiplied: 3, additive: 4 };

  // Lit _EMISSIVE_ANIM uses _Time.x (seconds/20) and a smooth triangular
  // phase. Alpha is pulse depth, independent of the surface's opacity.
  function emissionGain(pulse, time) {
    if (!pulse) return 1;
    const [rate, phase, interval, floor, depth] = pulse;
    const t = time * rate + phase;
    const x = Math.abs(Math.min(1, (t - Math.floor(t)) * interval) * 2 - 1);
    return 1 - depth * (1 - Math.min(0.999, floor)) * x * x * (3 - 2 * x);
  }

  function bindMaterial(ctx, mat, batch, mesh = null) {
    const { gl, u, white } = ctx;
    let has = 0;
    const uvTiled = Boolean(mesh && mesh.uvTiled);
    // Exports that carry `#@uv1` sample UV1-authored slots with the real UV1; older
    // UV0-only OBJs keep the suppression below (UV0 stands in for missing UV1).
    const hasUv1 = Boolean(mesh && mesh.hasUv1);
    const uv1Missing = uvTiled && !hasUv1;
    const priority = Boolean(
      (batch && batch.meshIdx < -1) ||
      (mat && (mat.blend === "alphaTest" || mat.foliage || mat.layer || mat.triMask))
    );
    const bindTex = (unit, texObj, bit, uniform, srgb) => {
      if (texObj && texObj.rel && unit === 0) has |= 32;
      const entry = texObj && texObj.rel ? requestTexture(texObj.rel, srgb, unit === 0 || priority) : null;
      gl.activeTexture(gl.TEXTURE0 + unit);
      if (entry && entry.state === "ready") { gl.bindTexture(gl.TEXTURE_2D, entry.tex); has |= bit; }
      else gl.bindTexture(gl.TEXTURE_2D, white);
      if (uniform) gl.uniform1i(uniform, unit);
    };
    const av = mat && Array.isArray(mat.avatar) && mat.avatar.length === 3 ? mat.avatar : null;
    const ero = mat && mat.erosion ? mat.erosion : null;
    const rawLay = !ero && mat && mat.layer ? mat.layer : null;
    const lay = rawLay && !(rawLay.source === 1 && rawLay.mask && rawLay.mask.uv1 && uv1Missing) ? rawLay : null;
    const rawDet = !ero && mat && mat.detail ? mat.detail : null;
    // UV0-only OBJs: suppress UV1-authored baked detail/triMask/emissive maps when UV0 is a
    // repeating trim-sheet (`uvTiled`) or an untiled 1x1 UV1 weathering/overlay detail map.
    const det = rawDet && (hasUv1 || !(rawDet.uv1 && (!rawDet.tex?.st || (rawDet.params && rawDet.params[0] < 0.5)) && (uvTiled || (rawDet.params && rawDet.params[0] < 0.5))))
      ? rawDet
      : null;
    const rawTri = !ero && mat && mat.triMask ? mat.triMask : null;
    const tri = rawTri && !(rawTri.uv1 && uv1Missing) ? rawTri : null;
    const uv1Mask = hasUv1
      ? ((det && det.uv1 ? 1 : 0) | (lay && lay.mask && lay.mask.uv1 ? 2 : 0) | (tri && tri.uv1 ? 4 : 0)
        | (mat && mat.textures && mat.textures.emissive && mat.textures.emissive.uv1 ? 8 : 0))
      : 0;
    if (u.uUv1Mask) gl.uniform1i(u.uUv1Mask, uv1Mask);
    const fol = !ero && mat && mat.foliage ? mat.foliage : null;
    const px = !ero && !lay && mat && mat.parallax && !mat.parallax.worldSpace ? mat.parallax : null;
    const mtex = (mat && mat.textures) || {};

    const look = mat ? mat.look : "lit";
    let cloudShadowMode = 0;
    if (ero) {
      const et = ero.textures || {};
      bindTex(0, ero.dynamic ? et.colorLut : null, 1, u.uBase, true);
      bindTex(1, et.metalMix, 2, u.uMro, false);
      bindTex(2, et.baseNormal, 4, u.uNormalMap, false);
      bindTex(3, et.flowRamp, 8, u.uEmissive, true);
      bindTex(4, et.noisePattern, 16, u.uParallaxMap, false);
      bindTex(14, et.detailNormal, 512, null, false);
      bindTex(15, null, 0, null, false);
    } else {
      const isHlod = Boolean(mat && mat.family === "hlod");
      const hasEmMap = Boolean(mat && mat.emission === "map" && mtex.emissive && mtex.emissive.rel && !(mtex.emissive.uv1 && uv1Missing));
      const hasLayMask = Boolean(lay && lay.source === 1 && lay.mask && lay.mask.rel && !hasEmMap);
      const useDetSlot = Boolean(det && det.tex && det.tex.rel && !hasEmMap && !hasLayMask);
      const hasBaseHt = Boolean(lay && lay.heightMap && lay.heightMap.rel && !hasEmMap && !hasLayMask && !useDetSlot);
      bindTex(0, mtex.base, 1, u.uBase, !(mat?.linearBase || (av && mat.nprShadow?.[2] !== 2)));
      // Skin has no packed metal map or emission. Keep the sampler budget
      // fixed, and require both face textures before enabling the SDF path.
      const faceSdf = mat?.layout === 4 && mtex.faceSdf && mtex.faceMask && !mtex.mro && !hasEmMap;
      const irisMatcap = mat?.layout === 4 && Array.isArray(mat.irisMatcap) && mtex.matcap && !mtex.mro;
      const hairBrow = mat?.layout === 4 && (mat.drawUnderBrow !== undefined || mat.hairUnderBrowChild !== undefined)
        && mtex.hairBrowMask && !hasEmMap;
      if (ctx.opaqueDepthReady && (look === "mist" || look === "beam" || look === "water") && ctx.hdr && ctx.hdr.opaqueDepthTex) {
        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, ctx.hdr.opaqueDepthTex);
        gl.uniform1i(u.uMro, 1);
      } else if (faceSdf) {
        bindTex(1, mtex.faceSdf, 8192, u.uMro, false);
      } else if (irisMatcap) {
        bindTex(1, mtex.matcap, 131072, u.uMro, true);
      } else {
        bindTex(1, mtex.mro, 2, u.uMro, false);
      }
      // HGRP/LitHLOD _NormalMap is baked HLOD data, not tangent-space normal (surfaces/lit.ts)
      bindTex(2, isHlod ? null : mtex.normal, 4, u.uNormalMap, false);
      if (faceSdf) bindTex(3, mtex.faceMask, 16384, u.uEmissive, false);
      else if (hairBrow) bindTex(3, mtex.hairBrowMask, 262144, u.uEmissive, false);
      else if (hasEmMap) bindTex(3, mtex.emissive, 8, u.uEmissive, true);
      else if (hasLayMask) bindTex(3, lay.mask, 512, u.uEmissive, false);
      else if (useDetSlot) bindTex(3, det.tex, 64, u.uEmissive, false);
      else if (hasBaseHt) bindTex(3, lay.heightMap, 1024, u.uEmissive, /_D_p[0-9A-F]+\.png$/i.test(lay.heightMap.rel));
      else bindTex(3, null, 0, u.uEmissive, false);

      const mist = look === "mist" ? mat.mistCard : null;
      if (mat?.layout === 4 && (mtex.diffRamp || mtex.specRamp || mtex.shadowLut)) {
        // CharacterNPR has no Lit layer. Reuse its two sampler units.
        // Character draws bind UNORM ramps and an sRGB skin LUT.
        bindTex(4, mtex.diffRamp, 2048, u.uParallaxMap, false);
        if (mtex.shadowLut && !mtex.specRamp) bindTex(14, mtex.shadowLut, 32768, null, true);
        else bindTex(14, mtex.specRamp, 4096, null, false);
      } else if (lay) {
        // Require both _Layer1BaseMap (unit 4) and _Layer1BumpMap (unit 14) ready before enabling layer blend
        const bEntry = requestTexture(lay.base.rel, true, priority);
        const nEntry = requestTexture(lay.bump.rel, false, priority);
        const bothReady = bEntry && bEntry.state === "ready" && nEntry && nEntry.state === "ready";
        gl.activeTexture(gl.TEXTURE4);
        gl.bindTexture(gl.TEXTURE_2D, bothReady ? bEntry.tex : white);
        gl.uniform1i(u.uParallaxMap, 4);
        gl.activeTexture(gl.TEXTURE14);
        gl.bindTexture(gl.TEXTURE_2D, bothReady ? nEntry.tex : white);
        if (bothReady) has |= 256;
      } else {
        const t4 = px ? px.pattern : mist && mist.noise;
        bindTex(4, t4, 16, u.uParallaxMap, false);
        bindTex(14, null, 0, null, false);
      }
      if (tri) {
        bindTex(15, tri.tex, 128, null, false);
      } else if (S.cloudShadow && S.cloudShadow.rel) {
        const csEntry = requestTexture(S.cloudShadow.rel, false, true);
        gl.activeTexture(gl.TEXTURE15);
        if (csEntry && csEntry.state === "ready") {
          gl.bindTexture(gl.TEXTURE_2D, csEntry.tex);
          cloudShadowMode = 1;
        } else {
          gl.bindTexture(gl.TEXTURE_2D, white);
        }
      } else if (faceSdf && mat.highlightShift && mtex.faceHighlight) {
        bindTex(15, mtex.faceHighlight, 65536, null, false);
      } else {
        bindTex(15, null, 0, null, false);
      }
    }
    gl.activeTexture(gl.TEXTURE0);
    gl.uniform1i(u.uHas, has);
    const shCfg = S.shadowCfg;
    gl.uniform4f(u.uShadowCfg, shCfg ? (shCfg.strength ?? 1) : 1, shCfg ? (shCfg.override ?? 0) : 0, shCfg ? (shCfg.attenuation ?? 0) : 0, cloudShadowMode);

    if (av) {
      gl.uniform1i(u.uAvatar, 1);
      gl.uniform3f(u.uAvatarBase, srgbToLinear(av[0][0]), srgbToLinear(av[0][1]), srgbToLinear(av[0][2]));
      gl.uniform3f(u.uAvatarTint, srgbToLinear(av[1][0]), srgbToLinear(av[1][1]), srgbToLinear(av[1][2]));
      gl.uniform3f(u.uAvatarAdd, srgbToLinear(av[2][0]), srgbToLinear(av[2][1]), srgbToLinear(av[2][2]));
    } else {
      gl.uniform1i(u.uAvatar, 0);
    }
    gl.uniform1i(u.uTextile, mat?.textile ? 1 : 0);
    gl.uniform1f(u.uSpecBumpScale, mat?.specBumpScale ?? -1);
    if (mat?.layout === 4) {
      gl.uniform1i(u.uCrewLighting, S.levelId === SHIP_LEVEL ? 1 : 0);
      gl.uniform1f(u.uClothIridescence, mat.clothIridescence ?? -1);
      const rim = mat.skinRim;
      if (rim) {
        gl.uniform3f(u.uSkinRim, rim[0], rim[1], rim[2]);
        gl.uniform4f(u.uFaceParams, rim[3], rim[4], mat.highlightShift?.[0] ?? 0, mat.highlightShift?.[1] ?? 0);
      } else gl.uniform3f(u.uSkinRim, -1, -1, -1);
      const lobes = mat.hairLobes;
      if (lobes && mat.hairSecondary) {
        gl.uniform4f(u.uStrands, lobes[0], lobes[1], lobes[2], lobes[3]);
        gl.uniform3f(u.uStrandControls, lobes[4], lobes[5], lobes[6]);
        gl.uniform3fv(u.uStrandColor, mat.hairSecondary);
      } else gl.uniform3f(u.uStrandControls, 0, 0, -1);
      const silk = mat.silkStockings;
      if (silk && silk.length >= 13) {
        gl.uniform4f(u.uSilkEdge, silk[0], silk[1], silk[2], silk[3]);
        gl.uniform3f(u.uSilkDry, silk[4], silk[5], silk[6]);
        gl.uniform4f(u.uSilkParams, 1, silk[7], silk[8], silk[9]);
        gl.uniform3f(u.uSilkSpec, silk[10], silk[11], silk[12]);
      } else {
        gl.uniform4f(u.uSilkParams, 0, 0, 0, 0);
      }
    } else {
      gl.uniform4f(u.uSilkParams, 0, 0, 0, 0);
    }
    const npr = mat && mat.nprShadow;
    if (npr?.[2] === 3) {
      gl.uniform3fv(u.uIrisTint, mat.irisTint || [1, 1, 1]);
      gl.uniform3fv(u.uIrisHighlight, mat.irisHighlight || [1, 1, 1]);
      gl.uniform3fv(u.uIrisScatter, mat.irisScatter || [1, 1, 1]);
      const imc = mat.irisMatcap;
      if (imc && imc.length >= 6) {
        gl.uniform4f(u.uIrisMatcap, imc[0], imc[1], imc[2], imc[3]);
        gl.uniform2f(u.uIrisParams, imc[4], imc[5]);
      } else {
        gl.uniform4f(u.uIrisMatcap, 0, 0, 0, 0);
        gl.uniform2f(u.uIrisParams, 1, 0);
      }
    }
    gl.uniform1f(u.uDrawUnderBrow, mat && Number.isFinite(mat.drawUnderBrow) ? mat.drawUnderBrow : -1);
    gl.uniform1f(u.uHairUnderBrow, mat && Number.isFinite(mat.hairUnderBrowChild) ? mat.hairUnderBrowChild : -1);
    if (npr && npr.length >= 4) {
      gl.uniform4f(u.uNprShadow, npr[0], npr[1], npr[2], npr[3]);
    } else {
      gl.uniform4f(u.uNprShadow, 0.58, 1.2, 0, 0.8);
    }
    if (px) {
      gl.uniform3f(u.uParallaxBright, px.bright[0], px.bright[1], px.bright[2]);
      gl.uniform3f(u.uParallaxDark, px.dark[0], px.dark[1], px.dark[2]);
      gl.uniform4f(u.uParallaxParams, px.tilling || 1, px.fresnelPower || 0,
        0.5 * (1 + (px.pulseMinimum || 0)), px.maskChannel || 0);
    } else {
      gl.uniform4f(u.uParallaxParams, 1, 1, 1, -1);
    }
    gl.uniform1i(u.uLook, ero ? 4 : look === "beam" ? 5 : look === "mist" ? 1 : look === "unlit" ? 2 : look === "water" ? 3 : 0);
    if (look === "beam" && mat && mat.beam) {
      const bm = mat.beam;
      gl.uniform4f(u.uBeamColor, ...bm.color);
      gl.uniform4f(u.uBeamCone, ...bm.cone);
      gl.uniform4f(u.uBeamDir, ...bm.dir);
      gl.uniform4f(u.uBeamFalloff, ...bm.falloff);
      gl.uniform4f(u.uBeamAlpha, ...bm.alpha);
      gl.uniform4f(u.uBeamGlare, ...bm.glare);
      gl.uniform4f(u.uBeamFade, ...bm.fade);
      gl.uniform4f(u.uBeamClip, ...bm.clip);
      gl.uniform4f(u.uBeamPlane, ...bm.plane);
      gl.uniform4f(u.uBeamTilt, ...bm.tilt);
    }
    const isFoliageMat = Boolean(mat && ["leaf", "grass", "cardMesh", "foliageGlow", "mushroom"].includes(mat.family));
    const matLayout = mat && Number.isFinite(mat.layout)
      ? (isFoliageMat && mat.layout === 0 ? 2 : mat.layout)
      : 2;
    gl.uniform1i(u.uLayout, matLayout);
    const blendCode = BLEND_CODES[(mat && mat.blend) || "opaque"] ?? 0;
    gl.uniform1i(u.uBlend, blendCode);
    const bc = (mat && mat.baseColor) || [1, 1, 1, 1];
    const mp = look === "unlit" && mat && mat.mattePainting ? mat.mattePainting : null;
    if (ero) {
      const ebc = ero.baseColor || [1, 1, 1];
      gl.uniform4f(u.uBaseColor, ebc[0], ebc[1], ebc[2], 1);
    } else if (mp && mp.color) {
      gl.uniform4f(u.uBaseColor, mp.color[0], mp.color[1], mp.color[2], bc[3] ?? 1);
    } else if (mat && Array.isArray(mat.linearBaseColor)) {
      const lbc = mat.linearBaseColor;
      gl.uniform4f(u.uBaseColor, lbc[0], lbc[1], lbc[2], lbc[3] ?? 1);
    } else if (mat && mat.family === "hlod") {
      // HGRP/LitHLOD ignores _BaseColor and always tints by [1, 1, 1] (surfaces/lit.ts)
      gl.uniform4f(u.uBaseColor, 1, 1, 1, 1);
    } else if (look === "mist" || look === "water") {
      gl.uniform4f(u.uBaseColor, bc[0], bc[1], bc[2], bc[3] ?? 1);
    } else {
      gl.uniform4f(u.uBaseColor, srgbToLinear(bc[0]), srgbToLinear(bc[1]), srgbToLinear(bc[2]), bc[3] ?? 1);
    }
    const em = mat && mat.emission && mat.emissiveColor ? mat.emissiveColor : [0, 0, 0];
    const pulse = emissionGain(mat?.emissivePulse, ctx.frameTimeSec || 0);
    gl.uniform3f(u.uEmissiveColor, em[0] * pulse, em[1] * pulse, em[2] * pulse);
    const emCh = mat && Array.isArray(mat.emissiveChannels) && mat.emissiveChannels.length === 3 ? mat.emissiveChannels : null;
    if (emCh) {
      gl.uniform3f(u.uEmissiveColG, emCh[0][0], emCh[0][1], emCh[0][2]);
      gl.uniform3f(u.uEmissiveColB, emCh[1][0], emCh[1][1], emCh[1][2]);
      gl.uniform3f(u.uEmissiveColA, emCh[2][0], emCh[2][1], emCh[2][2]);
    } else {
      gl.uniform3f(u.uEmissiveColG, 0, 0, 0);
      gl.uniform3f(u.uEmissiveColB, 0, 0, 0);
      gl.uniform3f(u.uEmissiveColA, 0, 0, 0);
    }
    gl.uniform1f(u.uIgnorePostExp, mat && Number.isFinite(mat.ignorePostExposure) ? mat.ignorePostExposure : 1);
    gl.uniform2i(u.uEmission, mat && mat.emission === "map" ? 1 : mat && mat.emission === "mask" ? 2 : 0,
      (mat && mat.emissiveMaskChannel) || 0);
    gl.uniform1f(u.uAlbedoAffect, mat && Number.isFinite(mat.albedoAffectEmissive) ? mat.albedoAffectEmissive : 1);
    const lfr = mat && mat.fresnel ? mat.fresnel : null;
    if (lfr && lfr.color && lfr.params) {
      gl.uniform4f(u.uLitFresnelCol, lfr.color[0], lfr.color[1], lfr.color[2], lfr.color[3] ?? 0);
      gl.uniform4f(u.uLitFresnelParams, lfr.params[0], lfr.params[1], lfr.params[2], lfr.params[3]);
    } else {
      gl.uniform4f(u.uLitFresnelCol, 0, 0, 0, 0);
      gl.uniform4f(u.uLitFresnelParams, 0, 0, 0, 0);
    }
    const lss = mat && Array.isArray(mat.subsurface) && mat.subsurface.length === 4 ? mat.subsurface : null;
    if (lss) gl.uniform4f(u.uLitSubsurface, lss[0], lss[1], lss[2], lss[3]);
    else gl.uniform4f(u.uLitSubsurface, 1, 1, 1, -1);

    const num = (key, fallback) => (mat && Number.isFinite(mat[key]) ? mat[key] : fallback);
    if (ero) {
      const etil = ero.tiling || [1, 1, 1];
      const esurf = ero.surface || [0.5, 0, 0, 0];
      const esc = ero.scales || [1, 1, 1];
      const en = ero.noise || [0, 0, 0, 1];
      const ef = ero.flow || [0, 0, 0, 0, 0, 0];
      const emc = ero.metalColor || [1, 1, 1];
      const ent = ero.noiseTint || [1, 1, 1];
      const enat = ero.noiseAlphaTint || [0, 0, 0];
      const eft = ero.flowTop || [1, 1, 1];
      const efb = ero.flowBottom || [1, 1, 1];
      gl.uniform4f(u.uST, etil[0], etil[1], etil[2], ero.dynamic ? 1 : 0);
      gl.uniform4f(u.uNormalST, 1, 1, 0, 0);
      gl.uniform2f(u.uRoughness, esurf[0], esurf[1]);
      gl.uniform1f(u.uMetallic, esurf[2]);
      gl.uniform3f(u.uEroMetalColor, emc[0], emc[1], emc[2]);
      gl.uniform4f(u.uEroScales, esc[0], esc[1], esc[2], esurf[3]);
      gl.uniform3f(u.uEroNoiseTint, ent[0], ent[1], ent[2]);
      gl.uniform3f(u.uEroNoiseAlphaTint, enat[0], enat[1], enat[2]);
      gl.uniform4f(u.uEroNoise, en[0], en[1], en[2], en[3]);
      gl.uniform3f(u.uEroFlowTop, eft[0], eft[1], eft[2]);
      gl.uniform3f(u.uEroFlowBottom, efb[0], efb[1], efb[2]);
      gl.uniform4f(u.uEroFlow, ef[0], ef[1], ef[2], ef[3]);
      gl.uniform2f(u.uEroFlow2, ef[4] || 0, ef[5] || 0);
      gl.uniform1f(u.uBrighter, 1);
      gl.uniform1f(u.uTintCover, 0);
      gl.uniform1f(u.uOcclusion, 1);
      gl.uniform1f(u.uNormalScale, 1);
    } else {
      const st = (mtex.base && mtex.base.st) || [1, 1, 0, 0];
      const nst = (mtex.normal && mtex.normal.st) || [1, 1, 0, 0];
      gl.uniform4f(u.uST, st[0], st[1], st[2], st[3]);
      gl.uniform4f(u.uNormalST, nst[0], nst[1], nst[2], nst[3]);
      if ((has & 8) !== 0) {
        const est = (mtex.emissive && mtex.emissive.st) || st;
        gl.uniform4f(u.uDetailST, est[0], est[1], est[2], est[3]);
      }
      gl.uniform1f(u.uBrighter, num("BaseColorBrighterScale", 1));
      const hasBaseSlot = Boolean(mtex.base && mtex.base.rel);
      const isHlodMat = Boolean(mat && mat.family === "hlod");
      gl.uniform1f(u.uTintCover, !hasBaseSlot && !av ? 1 : (isHlodMat ? 0 : num("BaseColorTintCover", 0)));
      gl.uniform1f(u.uMetallic, num("Metallic", 0));
      gl.uniform2f(u.uRoughness, num("RoughnessMin", 0), num("RoughnessMax", 1));
      gl.uniform1f(u.uOcclusion, isFoliageMat ? 0 : num("OcclusionStrength", 1));
      gl.uniform1f(u.uNormalScale, num("NormalScale", 1));
    }

    if (det && (has & 64) !== 0) {
      const dst = (det.tex && det.tex.st) || [1, 1, 0, 0];
      const dp = det.params || [1, 0, 1, 0];
      const df = det.fade || [0, 0, 1];
      const dov = det.overlay || [0, 0, 0, 0];
      gl.uniform4f(u.uDetailST, dst[0], dst[1], dst[2], dst[3]);
      gl.uniform4f(u.uDetailParams, dp[0], dp[1], dp[2], dp[3]);
      gl.uniform4f(u.uDetailFade, df[0], df[1], df[2], 0);
      gl.uniform4f(u.uDetailOverlay, dov[0], dov[1], dov[2], dov[3]);
    }
    if (tri && (has & 128) !== 0) {
      const tst = (tri.tex && tri.tex.st) || [1, 1, 0, 0];
      const ta = tri.alb || [[1, 1, 1, 0], [1, 1, 1, 0], [1, 1, 1, 0]];
      const tr = tri.rough || [1, 1, 1];
      const tm = tri.metal || [0, 0, 0];
      const ts = tri.scale || [0, 0, 0];
      const to = tri.offset || [0, 0, 0];
      const triBuf = S.triScratch || (S.triScratch = new Float32Array(12));
      for (let i = 0; i < 3; i += 1) {
        triBuf[i * 4] = ta[i][0];
        triBuf[i * 4 + 1] = ta[i][1];
        triBuf[i * 4 + 2] = ta[i][2];
        triBuf[i * 4 + 3] = ta[i][3];
      }
      gl.uniform4f(u.uTriMaskST, tst[0], tst[1], tst[2], tst[3]);
      gl.uniform4fv(u.uTriAlb, triBuf);
      gl.uniform3f(u.uTriRough, tr[0], tr[1], tr[2]);
      gl.uniform3f(u.uTriMetal, tm[0], tm[1], tm[2]);
      gl.uniform3f(u.uTriScale, ts[0], ts[1], ts[2]);
      gl.uniform3f(u.uTriOffset, to[0], to[1], to[2]);
    }
    if (lay && (has & 256) !== 0) {
      const lst = lay.st || [1, 1, 0, 0];
      const ltop = lay.top || [0, 0.5, 0.5];
      const lht = lay.height || [0, 1];
      const ltint = lay.tint || [1, 1, 1, 1];
      const lbl = lay.blend || [0, 1, 0, 0];
      const lnrm = lay.normal || [1, 0, 1, 0];
      const lmoss = lay.moss;
      gl.uniform2i(u.uLayerCfg, lay.source || 0, lay.uvType || 0);
      gl.uniform4f(u.uLayerST, lst[0], lst[1], lst[2], lst[3]);
      gl.uniform3f(u.uLayerTop, ltop[0], ltop[1], ltop[2]);
      gl.uniform2f(u.uLayerHeight, lht[0], lht[1]);
      gl.uniform4f(u.uLayerTint, ltint[0], ltint[1], ltint[2], ltint[3]);
      gl.uniform4f(u.uLayerBlend, lbl[0], lbl[1], lbl[2], lbl[3]);
      gl.uniform4f(u.uLayerNormal, lnrm[0], lnrm[1], lnrm[2], lnrm[3]);
      if (lmoss) {
        gl.uniform4f(u.uLayerMossA, lmoss[0], lmoss[1], lmoss[2], lmoss[3]);
        gl.uniform4f(u.uLayerMossB, lmoss[4], lmoss[5], lmoss[6], lmoss[7]);
      } else {
        gl.uniform4f(u.uLayerMossA, 0, 0, 1, 0);
        gl.uniform4f(u.uLayerMossB, 0, 1, 1, 0);
      }
    }
    const tb = !ero && mat && Array.isArray(mat.terrainBlend) && mat.terrainBlend.length >= 4 ? mat.terrainBlend : null;
    if (tb) {
      const tt = levelTerrainTint();
      gl.uniform4f(u.uTerrainBlend, tb[0], tb[1], tb[2], tb[3]);
      gl.uniform4f(u.uTerrainTint, tt[0], tt[1], tt[2], tt[3]);
    } else {
      gl.uniform4f(u.uTerrainBlend, 0, 1, 0, 0);
    }
    if (fol) {
      if (fol.kind === "grass") {
        const fao = fol.ao || [0, 0, 0];
        const fsun = fol.sunMask || [0, 0, 0];
        gl.uniform4f(u.uFolA, 1, fol.bendUp || 0, fol.twoSidedNormal || 0, fol.transmission ?? 0.1);
        gl.uniform3f(u.uFolAo, fao[0], fao[1], fao[2]);
        gl.uniform4f(u.uFolSun, fsun[0], fsun[1], fsun[2], 0);
        gl.uniform2f(u.uFolMask, fol.maskDiff || 0, fol.maskTrans || 0);
        gl.uniform4f(u.uFolBlendA, 1, 1, 1, 0);
      } else {
        const fbl = fol.blend;
        gl.uniform4f(u.uFolA, 2, 0, fol.twoSidedNormal || 0, fol.transmission ?? 0.2);
        gl.uniform4f(u.uFolSun, 0, 0, 0, fol.diffVertNormal || 0);
        if (fbl && fbl.color) {
          gl.uniform4f(u.uFolBlendA, fbl.color[0], fbl.color[1], fbl.color[2], fbl.color[3]);
          gl.uniform3f(u.uFolBlendB, fbl.normalAdd || 0, fbl.normalPower ?? 1, fbl.vertNormal || 0);
        } else {
          gl.uniform4f(u.uFolBlendA, 1, 1, 1, 0);
        }
      }
    } else {
      gl.uniform4f(u.uFolA, 0, 0, 0, 0);
      gl.uniform4f(u.uFolBlendA, 1, 1, 1, 0);
    }

    const defaultClip = matLayout === 4 && blendCode >= 2 ? -1 : 0.5;
    gl.uniform1f(u.uClip, mp && Number.isFinite(mp.clip) ? mp.clip : num("clip", defaultClip));
    gl.uniform1i(u.uClipChannel, num("clipChannel", 0));
    if (look === "water") gl.uniform4f(u.uMist, num("specular", 0.5), num("envLightIntensity", 0.2), 1.33, 0);
    else gl.uniform4f(u.uMist, num("BaseAlphaIntensity", 1), num("FogNoiseIntensity", 0),
      num("TopFadeContract", 1), num("TopFadeOffset", 0));
    if (mp && mp.highlight) {
      gl.uniform4f(u.uMistFade, mp.highlight[0] ?? 1, mp.highlight[1] ?? 0, 0, 0);
    } else {
      gl.uniform4f(u.uMistFade, num("DistanceFadeStart", 0), num("DistanceFadeEnd", 0),
        num("NearCameraFadeDistanceStart", 0), num("NearCameraFadeDistanceEnd", 0));
    }
    const mc = look === "mist" && mat.mistCard ? mat.mistCard : null;
    const softDist = look === "mist" ? num("SoftDistance", 0) : 0;
    if (mc) {
      const w = mc.wind || [0, 0, 1, 1, 0];
      const d = mc.windDir || [1, 0];
      const ind = mc.indirect || [0, 0, 0];
      const fr = mc.fresnel;
      const nst = (mc.noise && mc.noise.st) || [1, 1, 0, 0];
      gl.uniform4f(u.uMistCard, mc.useWind || 0, w[0], w[1], w[4]);
      gl.uniform4f(u.uMistWind, w[2], w[3], d[0], d[1]);
      gl.uniform4f(u.uMistLight, mc.lit ? 1 : 0, mc.lightFactor || 0, 0, softDist);
      gl.uniform3f(u.uMistIndirect, ind[0], ind[1], ind[2]);
      const cl = mc.cloud;
      if (cl) {
        gl.uniform4f(u.uCloudLo, cl.shadows[0], cl.shadows[1], cl.shadows[2], 1);
        gl.uniform3f(u.uCloudHi, cl.highlights[0], cl.highlights[1], cl.highlights[2]);
      } else {
        gl.uniform4f(u.uCloudLo, 1, 1, 1, 0);
      }
      gl.uniform4f(u.uMistFresnel, fr ? 1 : 0, fr ? fr[0] : 0, fr ? fr[1] : 1, fr ? fr[2] : 0);
      gl.uniform4f(u.uMistNoiseST, nst[0], nst[1], nst[2], nst[3]);
    } else {
      gl.uniform4f(u.uMistCard, 0, 0, 0, 0);
      gl.uniform4f(u.uMistLight, 0, 0, 0, softDist);
      gl.uniform4f(u.uMistFresnel, 0, 0, 1, 0);
      gl.uniform4f(u.uMistNoiseST, 1, 1, 0, 0);
      gl.uniform4f(u.uCloudLo, 1, 1, 1, 0);
    }
    let color;
    if (S.mode === "lod") color = batch.hlod !== undefined ? HLOD_COLOR : LOD_COLORS[Math.min(batch.lod, LOD_COLORS.length - 1)];
    else {
      const meshTier = (S.level.meshes[batch.meshIdx] || {}).tier || "none";
      const matTier = mat ? mat.tier || "none" : "none";
      const tier = meshTier === "exact" && matTier === "exact" ? "exact"
        : meshTier === "unresolved" ? "unresolved" : (mat ? "conditional" : "none");
      color = TIER_COLORS[tier];
    }
    gl.uniform3f(u.uTierColor, color[0], color[1], color[2]);
    const cull = mat && Number.isFinite(mat.cull) ? mat.cull : 2;
    if (cull === 0 || S.mode === "tier" || S.mode === "lod") gl.disable(gl.CULL_FACE);
    else {
      gl.enable(gl.CULL_FACE);
      // Unity CullMode 1 = front, 2 = back; a mirrored instance flips winding.
      gl.cullFace(cull === 1 ? gl.FRONT : gl.BACK);
      gl.frontFace(batch.mirrored ? gl.CW : gl.CCW);
    }
    if (blendCode >= 2 && S.mode !== "tier" && S.mode !== "lod") {
      gl.enable(gl.BLEND);
      // Mist and volumetric beams write premultiplied / additive HDR colour.
      if (look === "mist" || look === "beam") gl.blendFunc(gl.ONE, blendCode === 4 ? gl.ONE : gl.ONE_MINUS_SRC_ALPHA);
      else if (blendCode === 4) gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
      else if (blendCode === 3) gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      else gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.depthMask(Boolean(mat && mat.zWrite));
    } else {
      gl.disable(gl.BLEND);
      gl.depthMask(true);
    }
  }

  function setEnvironment(ctx, u) {
    const { gl } = ctx;
    const sun = S.sun;
    const cam = S.camera;
    gl.uniform3f(u.uEye, cam.pos[0], cam.pos[1], cam.pos[2]);
    if (u.uHdrPass !== undefined && u.uHdrPass !== null) gl.uniform1i(u.uHdrPass, ctx.hdrActive ? 1 : 0);
    if (u.uPostExposure !== undefined && u.uPostExposure !== null) gl.uniform1f(u.uPostExposure, S.exposure || 1);
    const hf = S.heightFog;
    if (hf) {
      gl.uniform4f(u.uFogColor, hf.inscatter[0], hf.inscatter[1], hf.inscatter[2], 1 - (hf.maxOpacity ?? 1));
      gl.uniform3f(u.uFogLayer0, ...hf.layers[0]);
      gl.uniform3f(u.uFogLayer1, ...hf.layers[1]);
      gl.uniform4f(
        u.uFogRange,
        hf.startDistance ?? 0,
        hf.startTransition ?? 1000,
        hf.cutoffDistance ?? 1e5,
        hf.cutoffTransition ?? 1000,
      );
      const dCol = hf.directional || [0, 0, 0];
      const dVec = hf.directionalDirection || sun;
      gl.uniform4f(u.uFogDirCol, dCol[0], dCol[1], dCol[2], hf.directionalExponent ?? 4);
      gl.uniform4f(u.uFogDirVec, dVec[0], dVec[1], dVec[2], hf.directionalStartDistance ?? 0);
    } else {
      const fog = FOG.inscatter.map((v) => v * 0.45);
      gl.uniform4f(u.uFogColor, fog[0], fog[1], fog[2], 0);
      gl.uniform3f(u.uFogLayer0, FOG.density, FOG.falloff, S.fogBase);
      gl.uniform3f(u.uFogLayer1, 0, 0, 0);
      gl.uniform4f(u.uFogRange, 0, 1000, 1e9, 1000);
      gl.uniform4f(u.uFogDirCol, 0, 0, 0, 4);
      gl.uniform4f(u.uFogDirVec, sun[0], sun[1], sun[2], 0);
    }
    gl.uniform3f(u.uSun, sun[0], sun[1], sun[2]);
    const at = S.atmosphereFog;
    const vf = S.volumetricFog;
    const atmoSun = (at && at.sunDir) || (vf && vf.sunDir) || sun;
    gl.uniform3f(u.uAtmoSun, atmoSun[0], atmoSun[1], atmoSun[2]);
    if (at) {
      gl.uniform4f(u.uAtmoExtinction, ...at.extinction, at.startDistance);
      gl.uniform4f(u.uAtmoRayleigh, ...at.rayleigh, at.distanceScale);
      gl.uniform4f(u.uAtmoMie, ...at.mie, 1 / at.fallOffHeight);
      gl.uniform4f(u.uAtmoAmbient, ...at.ambient, at.startHeight / at.fallOffHeight);
      gl.uniform1f(u.uAtmoG, at.mieAnisotropy);
    } else {
      gl.uniform1f(u.uAtmoG, -2);
    }
    if (vf && vf.sun && S.heightFog) {
      const kd = S.lighting && Number.isFinite(S.lighting.indirectDiffuse) ? S.lighting.indirectDiffuse : 1;
      const k = (vf.skyScale * kd) / Math.PI;
      gl.uniform4f(u.uVfRange, vf.startDistance, vf.distance, 1 / Math.max(vf.nearFadeIn, 1e-3), vf.anisotropy);
      gl.uniform4f(u.uVfAlbedo, ...vf.albedo, vf.extinctionScale);
      gl.uniform3f(u.uVfSun, ...vf.sun.map((c) => c * vf.directScale));
      const shv = S.lighting ? S.lighting.skyAmbientSH : DEFAULT_SKY_SH;
      gl.uniform3f(u.uVfSky, ...[0, 9, 18].map((o) => shv[o] * k));
      gl.uniform3f(u.uVfEmissive, ...vf.emissive.map((c) => c * 0.001));
    } else {
      gl.uniform4f(u.uVfRange, 0, 0, 1, 0);
    }
    const gr = S.grading;
    if (gr) {
      gl.uniform4f(u.uGradeExpSat, gr.exposure ?? 1, gr.hueSatCon[0], gr.hueSatCon[1], gr.hueSatCon[2]);
      gl.uniform3f(u.uGradeBalance, ...gr.balance);
      gl.uniform3f(u.uGradeFilter, ...gr.filter);
      gl.uniform3f(u.uGradeShadows, ...gr.shadows);
      gl.uniform3f(u.uGradeMidtones, ...gr.midtones);
      gl.uniform3f(u.uGradeHighlights, ...gr.highlights);
      gl.uniform4f(u.uGradeLimits, ...gr.limits);
      gl.uniform3f(u.uGradeLift, ...gr.lift);
      gl.uniform3f(u.uGradeGamma, ...gr.gamma);
      gl.uniform3f(u.uGradeGain, ...gr.gain);
    } else {
      gl.uniform4f(u.uGradeExpSat, 1, 0, 1, 1);
      gl.uniform3f(u.uGradeBalance, 1, 1, 1);
      gl.uniform3f(u.uGradeFilter, 1, 1, 1);
      gl.uniform3f(u.uGradeShadows, 1, 1, 1);
      gl.uniform3f(u.uGradeMidtones, 1, 1, 1);
      gl.uniform3f(u.uGradeHighlights, 1, 1, 1);
      gl.uniform4f(u.uGradeLimits, 0, 0.3, 0.55, 1);
      gl.uniform3f(u.uGradeLift, 0, 0, 0);
      gl.uniform3f(u.uGradeGamma, 1, 1, 1);
      gl.uniform3f(u.uGradeGain, 1, 1, 1);
    }
    const sky = S.sky;
    const sunUnity = S.skySunUnity || [-sun[0], sun[1], sun[2]];
    gl.uniform3f(u.uSkySunUnity, sunUnity[0], sunUnity[1], sunUnity[2]);
    if (sky && sky.planet) {
      gl.uniform4f(u.uSkyPlanet, ...sky.planet);
      gl.uniform4f(u.uSkyRayleigh, ...sky.rayleigh);
      gl.uniform4f(u.uSkyMieScat, ...sky.mieScattering);
      gl.uniform3f(u.uSkyMieExt, ...sky.mieExtinction);
      gl.uniform4f(u.uSkyOzone, ...sky.ozone);
      gl.uniform2f(u.uSkyOzoneTent, ...sky.ozoneTent);
      gl.uniform3f(u.uSkyIllum, ...sky.illuminance);
    } else {
      gl.uniform4f(u.uSkyPlanet, 6360, 6360, 0.8, 1);
    }
  }

  function bindSkyCelestial(ctx) {
    const { gl, white } = ctx;
    const u = ctx.sky.u;
    const sky = S.sky;
    if (!sky) {
      gl.uniform1f(u.uSkyDist, 5000);
      gl.uniform4i(u.uSkyFlags, 0, 0, 0, 0);
      gl.uniform2i(u.uSkyStarFlags, 0, 0);
      gl.uniform4f(u["uPlCenter[0]"], 0, 1, 0, 0);
      gl.uniform4f(u["uPlCenter[1]"], 0, 1, 0, 0);
      return;
    }
    const tSky = ctx.frameTimeSec || 0;
    gl.uniform1f(u.uSkyDist, sky.distance || 5000);
    let hasNeb = 0;
    if (sky.nebula && sky.nebula.rel) {
      const nt = requestTexture(sky.nebula.rel, true, true);
      if (nt && nt.state === "ready") {
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, nt.tex);
        gl.uniform4f(u.uSkyNebula, sky.nebula.tint[0], sky.nebula.tint[1], sky.nebula.tint[2], (sky.nebula.rotation || 0) + tSky * 0.0008);
        gl.uniform1f(u.uSkyNebulaMask, sky.nebula.planetMask || 0);
        hasNeb = 1;
      }
    }
    if (!hasNeb) {
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, white);
    }

    let hasCloud = 0;
    if (sky.cloud && sky.cloud.rel) {
      const ct = requestTexture(sky.cloud.rel, true, true);
      if (ct && ct.state === "ready") {
        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, ct.tex);
        gl.uniform4f(u.uSkyCloudTint, ...sky.cloud.tint);
        gl.uniform4f(u.uSkyCloudParams, (sky.cloud.rotation || 0) + tSky * 0.0018, sky.cloud.contrast ?? 1, sky.cloud.singleChannel ? 1 : 0, sky.cloud.afterPlanets ? 1 : 0);
        gl.uniform2f(u.uSkyCloudOpacity, sky.cloud.opacity[0], sky.cloud.opacity[1]);
        hasCloud = 1;
      }
    }
    if (!hasCloud) {
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, white);
    }

    const pls = sky.planets || [];
    let plCount = 0;
    for (let pi = 0; pi < 2; pi += 1) {
      const pl = pls[pi];
      const unitMain = 2 + pi * 2;
      const unitEmis = 3 + pi * 2;
      const unitRing = 6 + pi;
      if (pl && pl.main) {
        const mt = requestTexture(pl.main, true, true);
        const et = pl.emissiveTex ? requestTexture(pl.emissiveTex, true, true) : null;
        const rt = pl.ringTex ? requestTexture(pl.ringTex, true, true) : null;
        if (mt && mt.state === "ready") {
          gl.activeTexture(gl.TEXTURE0 + unitMain);
          gl.bindTexture(gl.TEXTURE_2D, mt.tex);
          const hasEmis = Boolean(et && et.state === "ready");
          gl.activeTexture(gl.TEXTURE0 + unitEmis);
          gl.bindTexture(gl.TEXTURE_2D, hasEmis ? et.tex : white);
          const hasRing = Boolean(rt && rt.state === "ready" && Array.isArray(pl.ring) && pl.ring[1] !== 0);
          gl.activeTexture(gl.TEXTURE0 + unitRing);
          gl.bindTexture(gl.TEXTURE_2D, hasRing ? rt.tex : white);
          gl.uniform4f(u[`uPlCenter[${pi}]`], pl.center[0], pl.center[1], pl.center[2], 1);
          gl.uniform3f(u[`uPlUp[${pi}]`], ...pl.up);
          gl.uniform3f(u[`uPlFwd[${pi}]`], ...pl.forward);
          gl.uniform3f(u[`uPlRight[${pi}]`], ...pl.right);
          const atmo = pl.atmosphere;
          gl.uniform4f(u[`uPlLight[${pi}]`], pl.light[0], pl.light[1], pl.light[2], atmo ? 1 : 0);
          gl.uniform4f(u[`uPlColor[${pi}]`], pl.color[0], pl.color[1], pl.color[2], atmo ? atmo.unlit : 0);
          gl.uniform4f(u[`uPlEmis[${pi}]`], pl.emissive[0], pl.emissive[1], pl.emissive[2], pl.horizonFade || 0);
          gl.uniform4f(u[`uPlParams[${pi}]`], pl.radius, pl.sharpness ?? 1, pl.backFace ?? 0, hasEmis ? 1 : 0);
          if (hasRing) {
            const rc = pl.ringColor || [1, 1, 1, 1];
            gl.uniform4f(u[`uPlRing[${pi}]`], pl.ring[0], pl.ring[1], pl.ring[2], pl.ringShadowSoftness || 0.02);
            gl.uniform4f(u[`uPlRingCol[${pi}]`], rc[0], rc[1], rc[2], rc[3] ?? 1);
          } else {
            gl.uniform4f(u[`uPlRing[${pi}]`], 0, 0, 0, 0.02);
            gl.uniform4f(u[`uPlRingCol[${pi}]`], 0, 0, 0, 0);
          }
          if (atmo) {
            gl.uniform4f(u[`uPlAtmo0[${pi}]`], atmo.height, atmo.viewSamples, atmo.scattering, atmo.planetRadius);
            gl.uniform4f(u[`uPlAtmo1[${pi}]`], atmo.lightSamples, atmo.falloff, atmo.brightness, atmo.hueShift);
            const dist = atmo.distance || 50000;
            gl.uniform3f(u[`uPlOrigin[${pi}]`], pl.center[0] * dist, pl.center[1] * dist, pl.center[2] * dist);
          }
          plCount += 1;
          continue;
        }
      }
      gl.activeTexture(gl.TEXTURE0 + unitMain);
      gl.bindTexture(gl.TEXTURE_2D, white);
      gl.activeTexture(gl.TEXTURE0 + unitEmis);
      gl.bindTexture(gl.TEXTURE_2D, white);
      gl.activeTexture(gl.TEXTURE0 + unitRing);
      gl.bindTexture(gl.TEXTURE_2D, white);
      gl.uniform4f(u[`uPlCenter[${pi}]`], 0, 1, 0, 0);
      gl.uniform4f(u[`uPlRing[${pi}]`], 0, 0, 0, 0.02);
    }

    let hasStars = 0;
    if (sky.stars && Array.isArray(sky.stars.params) && sky.stars.params.length === 7) {
      const stEntry = sky.stars.densityTex ? requestTexture(sky.stars.densityTex, false, true) : null;
      gl.activeTexture(gl.TEXTURE8);
      gl.bindTexture(gl.TEXTURE_2D, stEntry && stEntry.state === "ready" ? stEntry.tex : white);
      for (let si = 0; si < 7; si += 1) {
        const p = sky.stars.params[si];
        gl.uniform4f(u[`uSkyStars[${si}]`], p[0], p[1], p[2], p[3]);
      }
      hasStars = 1;
    } else {
      gl.activeTexture(gl.TEXTURE8);
      gl.bindTexture(gl.TEXTURE_2D, white);
    }

    let hasRay = 0;
    // Inspect the effect against the sky without changing its own exposure.
    const setting = isPlanetView() ? S.planetBrightness : "auto";
    const brightness = setting === "auto" ? 1 : setting;
    const compress = S.levelId === SHIP_LEVEL && setting === "auto";
    gl.uniform2f(u.uPlanetBrightness, brightness, compress ? 1 : 0);
    const rp = brightness ? sky.rayPlanet : null;
    if (rp && rp.textures) {
      const bt = requestTexture(rp.textures.base, true, true);
      const rt = requestTexture(rp.textures.rsm, false, true);
      const ct = requestTexture(rp.textures.clouds, false, true);
      const lt = rp.textures.lut ? requestTexture(rp.textures.lut, false, true) : null;
      if (bt && bt.state === "ready" && rt && rt.state === "ready" && ct && ct.state === "ready") {
        gl.activeTexture(gl.TEXTURE9);
        gl.bindTexture(gl.TEXTURE_2D, bt.tex);
        gl.activeTexture(gl.TEXTURE10);
        gl.bindTexture(gl.TEXTURE_2D, rt.tex);
        gl.activeTexture(gl.TEXTURE11);
        gl.bindTexture(gl.TEXTURE_2D, ct.tex);
        const lutReady = Boolean(lt && lt.state === "ready");
        gl.activeTexture(gl.TEXTURE12);
        gl.bindTexture(gl.TEXTURE_2D, lutReady ? lt.tex : white);
        const ux = -S.camera.pos[0], uy = S.camera.pos[1], uz = S.camera.pos[2];
        gl.uniform4f(u.uRayOrigin, ux - rp.center[0], uy - rp.center[1], uz - rp.center[2], rp.radius);
        gl.uniform4f(u.uRayRadii, ...rp.radii);
        gl.uniform4f(u.uRayHeights, rp.heights[0], rp.heights[1], rp.heights[2], lutReady && rp.heights[3] > 0.5 ? 1 : 0);
        gl.uniform4f(u.uRayRayleigh, ...rp.rayleigh);
        gl.uniform4f(u.uRayMie, ...rp.mie);
        gl.uniform3f(u.uRayLight, ...rp.light);
        gl.uniform3f(u.uRayLightCol, ...rp.lightColor);
        gl.uniform3f(u.uRayTilt0, ...rp.tilt[0]);
        gl.uniform3f(u.uRayTilt1, ...rp.tilt[1]);
        gl.uniform3f(u.uRayTilt2, ...rp.tilt[2]);
        // Dijiang's PlanetBillboard sets _PlanetRotateSpeed and
        // _CloudsSpeedMain to zero. The polar layers scroll independently.
        const drift = S.levelId === SHIP_LEVEL ? 0 : tSky;
        gl.uniform4f(u.uRayUv, rp.uv[0] + drift * 0.0016, rp.uv[1] + drift * 0.0032, rp.uv[2], rp.uv[3]);
        gl.uniform3f(u.uRayTint, ...rp.tint);
        gl.uniform3f(u.uRaySeaShallow, ...rp.seaShallow);
        gl.uniform3f(u.uRaySeaDeep, ...rp.seaDeep);
        gl.uniform3f(u.uRayFresnel, ...rp.fresnel);
        gl.uniform3f(u.uRayIndirect, ...rp.indirect);
        gl.uniform3f(u.uRayCloudShadow, ...rp.cloudShadow);
        gl.uniform3f(u.uRayAmbient, ...rp.ambient);
        gl.uniform4f(u.uRaySurface, ...rp.surface);
        const si = S.sunIlluminance || [SUN_COLOR[0] * SUN_LUX * PRE_EXPOSURE, SUN_COLOR[1] * SUN_LUX * PRE_EXPOSURE, SUN_COLOR[2] * SUN_LUX * PRE_EXPOSURE];
        gl.uniform3f(u.uRaySunIllum, si[0], si[1], si[2]);
        hasRay = 1;
      }
    }
    if (!hasRay) {
      for (const unit of [9, 10, 11, 12]) {
        gl.activeTexture(gl.TEXTURE0 + unit);
        gl.bindTexture(gl.TEXTURE_2D, white);
      }
    }

    let hasDisc = 0;
    if (sky.sunDisc) {
      gl.uniform4f(u.uSkySunDiscDir, sky.sunDisc.dir[0], sky.sunDisc.dir[1], sky.sunDisc.dir[2], sky.sunDisc.ramp ?? 0.4);
      gl.uniform4f(u.uSkySunDiscCol, sky.sunDisc.color[0], sky.sunDisc.color[1], sky.sunDisc.color[2], sky.sunDisc.sharpness ?? 1.5);
      hasDisc = 1;
    }
    gl.uniform4i(u.uSkyFlags, hasNeb, hasCloud, plCount, hasDisc);
    gl.uniform2i(u.uSkyStarFlags, hasStars, hasRay);
    if (hasRay || hasCloud || hasNeb) S.hasActiveAnim = true;
    gl.activeTexture(gl.TEXTURE0);
  }

  const VFX_ROLE_IDS = { disturb1: 0, disturb2: 1, weight: 2, mask: 3, blend: 4, dissolve: 5, main: 6 };

  // VFXRefract variant with polar normal UV, a UV0 mask and RGB separation.
  const REFRACTION_FS = `#version 300 es
  precision highp float;
  in vec2 vUv;
  in float vDepth;
  uniform highp sampler2D uScene, uNormal, uMask;
  uniform vec4 uFade;
  uniform vec4 uNormalST, uMaskST, uSpeed, uDisplace;
  uniform vec3 uChannels[3];
  uniform float uTime, uShift, uSplit;
  out vec4 color;
  void main() {
    vec2 q = vUv - 0.5;
    vec2 polar = vec2(fract(atan(q.x, q.y) / 6.28318530718), length(q) * 2.0);
    vec4 n = texture(uNormal, (polar + uTime * uSpeed.xy) * uNormalST.xy + uNormalST.zw);
    vec2 normal = vec2(n.r * n.a, n.g) * 2.0 - 1.0;
    float mask = texture(uMask, (vUv + uTime * uSpeed.zw) * uMaskST.xy + uMaskST.zw).r;
    vec2 uv = gl_FragCoord.xy / vec2(textureSize(uScene, 0));
    vec2 p = uv + normal * uDisplace.xy * mask;
    vec3 c = textureLod(uScene, p, 0.0).rgb;
    vec3 separated = max(c * uChannels[0], max(
      textureLod(uScene, p + uDisplace.zw, 0.0).rgb * uChannels[1],
      textureLod(uScene, p + uShift * uDisplace.zw, 0.0).rgb * uChannels[2]));
    float fade = clamp((vDepth - uFade.x) / max(uFade.y - uFade.x, 0.0001), 0.0, 1.0)
               * clamp((uFade.z - vDepth) / max(uFade.z - uFade.w, 0.0001), 0.0, 1.0);
    color = vec4(mix(c, separated, uSplit), mask * fade);
  }`;

  function bindRefraction(ctx, fx) {
    if (!ctx.hdrActive) return false;
    const normal = requestTexture(fx.normal, false, true);
    const mask = requestTexture(fx.mask, true, true);
    if (normal?.state !== "ready" || mask?.state !== "ready") return false;
    const { gl } = ctx;
    const { program, u } = ctx.refract ||= link(gl, VFX_VS, REFRACTION_FS, [
      "uView", "uProj", "uScene", "uNormal", "uMask", "uTime", "uNormalST", "uMaskST",
      "uFade", "uSpeed", "uDisplace", "uChannels[0]", "uShift", "uSplit",
    ]);
    gl.useProgram(program);
    gl.uniformMatrix4fv(u.uView, false, ctx.frameView);
    gl.uniformMatrix4fv(u.uProj, false, ctx.frameProj);
    gl.uniform1f(u.uTime, ctx.frameTimeSec);
    gl.uniform4fv(u.uFade, fx.near || [0, 0, 1e6, 1e6]);
    gl.uniform4fv(u.uNormalST, fx.normalST);
    gl.uniform4fv(u.uMaskST, fx.maskST);
    gl.uniform4f(u.uSpeed, ...fx.normalSpeed, ...fx.maskSpeed);
    gl.uniform4f(u.uDisplace, fx.direction[0] * fx.strength * fx.alpha, fx.direction[1] * fx.strength * fx.alpha,
      fx.offset[0] * 0.01 * fx.strength, fx.offset[1] * 0.01 * fx.strength);
    gl.uniform3fv(u["uChannels[0]"], fx.channels.flat());
    gl.uniform1f(u.uShift, fx.shift);
    gl.uniform1f(u.uSplit, fx.split);
    for (const [unit, slot, tex] of [[0, u.uScene, ctx.hdr.opaqueColorTex], [1, u.uNormal, normal.tex], [2, u.uMask, mask.tex]]) {
      gl.activeTexture(gl.TEXTURE0 + unit);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.uniform1i(slot, unit);
    }
    gl.disable(gl.CULL_FACE);
    gl.enable(gl.BLEND);
    gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE);
    gl.depthMask(false);
    return true;
  }

  function bindVfxMaterial(ctx, mat, mirrored, isParticle, timeSec, view, proj, w, h) {
    const { gl, vfx, white } = ctx;
    const vu = vfx.u;
    const fx = mat && mat.vfx;
    if (!fx) return false;
    const layers = fx.layers || [];
    const slotCount = Math.min(layers.length, 7);
    // Skip non-particle VFX meshes whose main
    // layer requires UV1 without a bound main/mask texture, or whose main/mask/dissolve layers are all unbound (solid white card).
    const hasBoundMask = layers.some((l) => l.role === "mask" && Boolean(l.rel));
    const hasBoundDissolve = layers.some((l) => l.role === "dissolve" && Boolean(l.rel));
    if (!isParticle && slotCount > 0 && !mat.portalStencil?.write) {
      if (layers[0].src === 1 && !layers[0].rel && !hasBoundMask) return false;
      if (!layers[0].rel && !hasBoundMask && !hasBoundDissolve && (!fx.masked || fx.vertColor)) return false;
    }
    // Skip quad billboard particles with an unbound main texture and no bound mask (otherwise renders a solid square card).
    if (isParticle === 1 && (slotCount === 0 || (!layers[0].rel && !hasBoundMask))) return false;
    const planetEffect = mat.name?.startsWith("M_fx_base01_lv001_planetcorrode_");
    const metaBuf = S.vfxMetaScratch || (S.vfxMetaScratch = new Int32Array(28));
    const stBuf = S.vfxStScratch || (S.vfxStScratch = new Float32Array(28));
    const animBuf = S.vfxAnimScratch || (S.vfxAnimScratch = new Float32Array(28));
    const custBuf = S.vfxCustScratch || (S.vfxCustScratch = new Float32Array(14));
    metaBuf.fill(0);
    for (let s = 0; s < 7; s += 1) {
      metaBuf[s * 4] = 7;
      stBuf[s * 4] = 1; stBuf[s * 4 + 1] = 1; stBuf[s * 4 + 2] = 0; stBuf[s * 4 + 3] = 0;
      animBuf[s * 4] = 0; animBuf[s * 4 + 1] = 0; animBuf[s * 4 + 2] = 1; animBuf[s * 4 + 3] = 0;
      custBuf[s * 2] = 0; custBuf[s * 2 + 1] = 0;
    }
    for (let s = 0; s < slotCount; s += 1) {
      const l = layers[s];
      const roleId = VFX_ROLE_IDS[l.role] ?? 7;
      // Installed Texture2D m_ColorSpace shows VFX textures (_D, _M, _Sub across main/mask/blend/dissolve/flow)
      // are authored sRGB (m_ColorSpace=1); only normal maps (_N / disturb1Normal) are linear (m_ColorSpace=0).
      const isNormalTex = Boolean(l.rel && /_N_p[0-9A-F]{16}\.png$/i.test(l.rel)) || (roleId === 0 && Boolean(fx.disturb && fx.disturb[5]));
      const isSrgb = !isNormalTex;
      let tex = white;
      if (l.rel) {
        const entry = requestTexture(l.rel, isSrgb, true);
        if (!entry || entry.state !== "ready") {
          // A white placeholder in the planet's HDR blend slot flashes through
          // the whole shell. Wait for the distortion and blend inputs too.
          if (planetEffect || roleId === 6 || roleId === 3 || roleId === 5) return false;
        } else {
          tex = entry.tex;
        }
      }
      gl.activeTexture(gl.TEXTURE0 + VFX_TEXTURE_UNITS[s]);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      metaBuf[s * 4] = roleId;
      metaBuf[s * 4 + 1] = l.src ?? 0;
      const clampBit = l.rel && /_[cC](?:_|\.)/.test(l.rel) ? 2 : 0;
      const texBit = l.rel ? 4 : 0;
      metaBuf[s * 4 + 2] = (l.red ? 1 : 0) | clampBit | texBit;
      metaBuf[s * 4 + 3] = Math.round((l.dist || 0) * 1024);
      const st = l.st || [1, 1, 0, 0];
      stBuf[s * 4] = st[0]; stBuf[s * 4 + 1] = st[1]; stBuf[s * 4 + 2] = st[2]; stBuf[s * 4 + 3] = st[3];
      const sc = l.scroll || [0, 0];
      const rt = l.rot || [1, 0];
      animBuf[s * 4] = sc[0]; animBuf[s * 4 + 1] = sc[1]; animBuf[s * 4 + 2] = rt[0]; animBuf[s * 4 + 3] = rt[1];
      if (l.cscroll) {
        custBuf[s * 2] = l.cscroll[0];
        custBuf[s * 2 + 1] = l.cscroll[1];
      }
    }
    for (let s = slotCount; s < VFX_TEXTURE_UNITS.length; s += 1) {
      gl.activeTexture(gl.TEXTURE0 + VFX_TEXTURE_UNITS[s]);
      gl.bindTexture(gl.TEXTURE_2D, white);
    }
    gl.activeTexture(gl.TEXTURE7);
    if (ctx.opaqueDepthReady && ctx.hdr && ctx.hdr.opaqueDepthTex) {
      gl.bindTexture(gl.TEXTURE_2D, ctx.hdr.opaqueDepthTex);
      gl.uniform3f(vu.uSceneDepthCfg, 1, proj[10], proj[14]);
    } else {
      gl.bindTexture(gl.TEXTURE_2D, white);
      gl.uniform3f(vu.uSceneDepthCfg, 0, proj[10], proj[14]);
    }
    gl.activeTexture(gl.TEXTURE0);

    setEnvironment(ctx, vu);
    gl.uniformMatrix4fv(vu.uView, false, view);
    gl.uniformMatrix4fv(vu.uProj, false, proj);
    gl.uniform2f(vu.uRenderSize, w, h);
    const { right, up } = cameraBasis(S.camera);
    gl.uniform3f(vu.uCamRight, right[0], right[1], right[2]);
    gl.uniform3f(vu.uCamUp, up[0], up[1], up[2]);
    gl.uniform1f(vu.uTime, timeSec);
    // PRESENTATION ONLY: M_fx_tombston_log_cam03_03 (midlog) sits at z=650.55 inside the monolith (front face z=649.97);
    // pull it forward like its sibling cam03_02 / cam03mesh_01 (_VertCameraOffset=1.0) so the glowing
    // astronomical rings appear on the front face of the monolith.
    const isTombstoneFrontLog = !isParticle && Boolean(mat.name && /^M_fx_tombston_log_cam03_03$/i.test(mat.name));
    const isTombstoneTopMesh = !isParticle && Boolean(mat.name && /^M_fx_tombston_log_cam03mesh_01$/i.test(mat.name));
    gl.uniform1f(vu.uCamPull, isTombstoneFrontLog ? Math.max(fx.camPull || 0, 1.15) : (fx.camPull || 0));
    // Lockstep vertical shaft travel + gentle local-Z spin for OMV Dijiang pod rings;
    // leave ceiling ship_line_07/carshield rings to their authored UV scroll (no off-axis tumbling).
    let spinAngle = 0;
    let convOn = 0, convYOff = 0;
    if (!isParticle && mat.name) {
      const mn = mat.name;
      if (/^M_dijiang_pod_ring_/i.test(mn)) {
        const dir = mn.endsWith("0") ? 1 : -1;
        spinAngle = timeSec * dir * 0.85;
        convOn = 1;
        // PRESENTATION ONLY: Center ring band around the lower-middle of the m01 cargo pod body (matching retail reference)
        convYOff = -0.08;
        S.hasActiveAnim = true;
      } else if (/center_ring|etchingseal_ring/i.test(mn)) {
        const dir = (mn.charCodeAt(mn.length - 1) & 1) ? 1 : -1;
        spinAngle = timeSec * dir * 0.32;
        S.hasActiveAnim = true;
      }
    }
    gl.uniform1f(vu.uVfxSpin, spinAngle);
    gl.uniform3f(vu.uVfxConveyor, convOn, timeSec, convYOff);
    gl.uniform1i(vu.uIsParticle, typeof isParticle === "number" ? isParticle : (isParticle ? 1 : 0));
    gl.uniform1i(vu.uSheet, 0);
    gl.uniform1i(vu.uSlotCount, slotCount);
    gl.uniform4iv(vu.uSlotMeta, metaBuf);
    gl.uniform4fv(vu.uSlotSt, stBuf);
    gl.uniform4fv(vu.uSlotAnim, animBuf);
    gl.uniform2fv(vu.uSlotCust, custBuf);

    const t = fx.tint || [1, 1, 1, 1];
    // PRESENTATION ONLY: Screen-door dithered transparent hologram cones (e.g. M_robotemoji_844: dissolve[0] > 0, zWrite=false, tint.a=6)
    // should render as a soft translucent holographic scanline layer rather than opaque white bands occluding the cone.
    const isSoftDitherHolo = fx.variant === "dither" && mat.zWrite === false && mat.blend !== "opaque"
      && fx.dissolve && fx.dissolve[0] > 0 && (t[3] ?? 1) > 1.5;
    // PRESENTATION ONLY: Slender glowing vertical data beams on OMV Dijiang conveyor (M_fx_base01_lv001_ship_line_1116/1117)
    // render as translucent glowing strips instead of opaque solid rainbow blocks.
    const isConveyorStrip = Boolean(mat.name && /ship_line_111[67]$/i.test(mat.name));
    if (isSoftDitherHolo) {
      gl.uniform4f(vu.uVfxTint, t[0] * 0.50, t[1] * 0.44, t[2] * 0.16, 0.24);
    } else if (isConveyorStrip) {
      gl.uniform4f(vu.uVfxTint, t[0] * 0.95, t[1] * 0.95, t[2] * 0.95, 0.62);
    } else {
      gl.uniform4f(vu.uVfxTint, t[0], t[1], t[2], t[3]);
    }
    const bt = fx.blendTint || [1, 1, 1, 0, 0];
    gl.uniform4f(vu.uVfxBlendTint, bt[0], bt[1], bt[2], bt[3]);
    gl.uniform4i(vu.uVfxFlags, fx.vertColor ?? 1, fx.masked ?? 0, fx.maskAlphaOnly ?? 0, bt[4] ?? 0);

    if (fx.disturb) {
      const d = fx.disturb;
      gl.uniform4f(vu.uVfxDisturb, d[0], d[1], d[2], d[3]);
      gl.uniform3f(vu.uVfxDisturbCfg, 1, d[4] || 0, d[5] || 0);
    } else {
      gl.uniform3f(vu.uVfxDisturbCfg, 0, 0, 0);
    }
    if (fx.weight) gl.uniform3f(vu.uVfxWeight, fx.weight[0], fx.weight[1], 1);
    else gl.uniform3f(vu.uVfxWeight, 0, 0, 0);

    if (fx.dissolve) {
      const ds = fx.dissolve;
      // S_fx_mubei_log_01 (M_fx_tombston_log_cam03mesh_01) animates its dissolve threshold via Timeline
      // custom channel; in static view (vCustom.z=0) show the full luminous calligraphic glyph above the monolith.
      gl.uniform4f(vu.uVfxDissolve, isTombstoneTopMesh ? -1.0 : ds[0], ds[1], ds[2], 1);
      gl.uniform3f(vu.uVfxDissolveCol, ds[3], ds[4], ds[5]);
    } else {
      gl.uniform4f(vu.uVfxDissolve, -2, 1, 0, 0);
    }

    if (fx.fresnel) {
      const fr = fx.fresnel;
      gl.uniform4f(vu.uVfxFresnel, fr[0], fr[1], fr[2], fr[3]);
      gl.uniform4f(vu.uVfxFresnelCol, fr[4], fr[5], fr[6], fr[7]);
      gl.uniform1i(vu.uVfxFresnelFacing, fr[8] || 0);
    } else {
      gl.uniform4f(vu.uVfxFresnel, 0, 0, 0, 0);
    }

    const sf = fx.soft;
    gl.uniform4f(vu.uVfxSoft, sf ? sf[0] : 0, sf ? sf[1] : 0, fx.ignorePostExp ?? 1, fx.alphaPower ?? 1);
    if (fx.near) {
      gl.uniform4f(vu.uVfxNear, fx.near[0], fx.near[1], fx.near[2], fx.near[3]);
      gl.uniform1i(vu.uVfxHasNear, 1);
    } else {
      gl.uniform1i(vu.uVfxHasNear, 0);
    }
    if (fx.brighten) gl.uniform2f(vu.uVfxBrighten, fx.brighten[0], fx.brighten[1]);
    else gl.uniform2f(vu.uVfxBrighten, 1, 0);
    if (fx.breathing) gl.uniform4f(vu.uVfxBreathing, fx.breathing[0], fx.breathing[1], fx.breathing[2], 1);
    else gl.uniform4f(vu.uVfxBreathing, 0, 1, 1, 0);

    const bmode = mat.portalStencil?.write ? 3 : mat.blend === "opaque" ? 2 : ((isSoftDitherHolo || isConveyorStrip) ? 1 : (fx.blendMode ?? 0));
    gl.uniform1i(vu.uPlanetEffect, planetEffect ? 1 : 0);
    const dottedMonitor = mat.name?.startsWith("M_fx_base01_lv001_ship_monitor_")
      && layers[1]?.role === "mask" && layers[1].rel?.includes("/T_fx_mask_804_M_");
    gl.uniform4i(vu.uVfxMode, bmode, fx.unfogged ?? 1, fx.screenUv ?? 1, dottedMonitor ? 1 : 0);

    const cull = (isParticle === 1 || isTombstoneTopMesh) ? 0 : (mat.cull ?? 2);
    if (cull === 0) gl.disable(gl.CULL_FACE);
    else {
      gl.enable(gl.CULL_FACE);
      gl.frontFace(mirrored ? gl.CW : gl.CCW);
      gl.cullFace(cull === 1 ? gl.FRONT : gl.BACK);
    }
    if (bmode === 2) {
      gl.disable(gl.BLEND);
      gl.depthMask(true);
    } else {
      gl.enable(gl.BLEND);
      gl.depthMask(false);
      if (bmode === 1) gl.blendFuncSeparate(gl.ONE, gl.ONE, gl.ZERO, gl.ONE);
      else gl.blendFuncSeparate(gl.ONE, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE);
    }
    return true;
  }

  function resolveDitherAlphaVfx(mat) {
    if (!mat || mat.look !== "unlit" || mat.family !== "vfxDitherAlpha" || mat.vfx) return mat;
    if (mat._solidVfx) return mat._solidVfx;
    const base = (mat.textures || {}).base;
    const lbc = mat.linearBaseColor || [1, 1, 1, 1];
    const isRedMask = Boolean(base && base.rel && /_(?:M|UI)_p[0-9A-F]{16}\.png$/i.test(base.rel));
    // Solid diffuse dither rocks (e.g. skypyramid stone_dither with zWrite=true, _D texture, alpha=10)
    // must render opaque with depth write and clamped alpha=1, whereas _M/_UI decals stay blended.
    const isOpaqueDither = (mat.blend === "opaque" || (mat.blend === "alphaTest" && mat.zWrite !== false && !isRedMask))
      && (lbc[3] ?? 1) >= 0.9;
    mat._solidVfx = {
      ...mat,
      look: "vfx",
      blend: isOpaqueDither ? "opaque" : "premultiplied",
      queue: isOpaqueDither ? (mat.queue ?? 2450) : Math.max(mat.queue ?? 3005, 3005),
      vfx: {
        layers: base && base.rel
          ? [{ role: "main", rel: base.rel, st: base.st || [1, 1, 0, 0], src: 0, red: isOpaqueDither ? 0 : (isRedMask ? 1 : 0), dist: 0 }]
          : [],
        tint: [lbc[0], lbc[1], lbc[2], isOpaqueDither ? 1 : Math.min(lbc[3] ?? 1, 1.0)],
        blendMode: isOpaqueDither ? 2 : 0,
        vertColor: 1,
        masked: 0,
        // PRESENTATION ONLY: Solid dither rocks (e.g. distant skypyramid debris) participate in scene fog so they blend naturally into atmospheric haze.
        unfogged: isOpaqueDither ? 0 : (mat.unfogged ?? 1),
        ignorePostExp: mat.ignorePostExposure ?? 1,
        screenUv: 1,
      },
    };
    return mat._solidVfx;
  }

  function drawItem(ctx, item) {
    const { gl } = ctx;
    const mesh = S.meshes.get(item.meshIdx);
    const sub = mesh.submeshes[item.submesh] || (mesh.submeshes.length === 1 ? mesh.submeshes[0] : null);
    if (!sub || !sub.count) return 0;
    let mat = S.level.materials[item.matIdx];
    if (mat && mat.look === "unlit" && mat.family === "vfxDitherAlpha" && mat.blend === "alphaTest" && !mat.vfx) {
      mat = resolveDitherAlphaVfx(mat);
    }
    if (mat && (mat.look === "vfx" || mat.look === "refract")) {
      const stencil = mat.portalStencil;
      if (stencil && !ctx.hdr && !gl.getContextAttributes()?.stencil) return 0;
      if (S.mode !== "shaded" && S.mode !== "unlit") return 0;
      if (ctx.hdrActive && ctx.hdr) gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.NONE]);
      gl.useProgram(ctx.vfx.program);
      const ok = mat.refraction ? bindRefraction(ctx, mat.refraction) : bindVfxMaterial(
        ctx, mat, item.mirrored, 0,
        ctx.frameTimeSec || 0, ctx.frameView, ctx.frameProj, ctx.frameW || 1, ctx.frameH || 1,
      );
      if (ok) {
        gl.bindVertexArray(mesh.vao);
        gl.disableVertexAttribArray(7);
        gl.vertexAttrib4f(7, 0, 0, 0, 0);
        if (item.arena) {
          gl.bindBuffer(gl.ARRAY_BUFFER, item.arena.buffer);
          const base = item.offset * 4;
          for (let k = 0; k < 4; k += 1) gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, base + k * 16);
        } else {
          gl.bindBuffer(gl.ARRAY_BUFFER, mesh.instanceBuffer);
          for (let k = 0; k < 4; k += 1) gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, k * 16);
          gl.bufferData(gl.ARRAY_BUFFER, item.data, gl.DYNAMIC_DRAW);
        }
        // The portal sky cards are larger than the opening. Only the
        // invisible aperture writes the stencil, subject to opaque depth.
        if (stencil) {
          gl.enable(gl.STENCIL_TEST);
          gl.stencilMask(stencil.write ? stencil.mask : 0);
          gl.stencilFunc(stencil.write ? gl.ALWAYS : gl.EQUAL, stencil.ref, stencil.mask);
          gl.stencilOp(gl.KEEP, gl.KEEP, stencil.write ? gl.REPLACE : gl.KEEP);
          if (stencil.write) gl.colorMask(false, false, false, false);
          if (stencil.alwaysDepth) gl.disable(gl.DEPTH_TEST);
        }
        gl.drawElementsInstanced(gl.TRIANGLES, sub.count, mesh.indexType, sub.start * mesh.indexBytes, item.count);
        if (stencil) {
          gl.stencilMask(0xff);
          gl.disable(gl.STENCIL_TEST);
          if (stencil.write) gl.colorMask(true, true, true, true);
          if (stencil.alwaysDepth) gl.enable(gl.DEPTH_TEST);
        }
        S.stats.drawn += item.count;
        S.stats.triangles += (sub.count / 3) * item.count;
      }
      gl.useProgram(ctx.program);
      if (ctx.hdrActive && ctx.hdr) gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1]);
      ctx.boundMat = null;
      return ok ? item.count : 0;
    }
    // Material state (≈30 uniforms, 5 textures, cull/blend) is only rebound when
    // the material or winding changes; the draw loops reset ctx.boundMat first
    // and draw nothing else in between.
    // A shared material can alternate between UV1 detail and a UV0 fallback.
    const uvBits = (mesh.uvTiled ? 1 : 0) | (mesh.hasUv1 ? 2 : 0);
    const matKey = (item.matIdx * 4 + uvBits + 1) * (item.mirrored ? -1 : 1);
    // The diagnostic colors additionally depend on the mesh tier or LOD.
    if (ctx.boundMat !== matKey || S.mode === "tier" || S.mode === "lod") {
      bindMaterial(ctx, mat, item, mesh);
      ctx.boundMat = matKey;
    }
    gl.bindVertexArray(mesh.vao);
    if (item.arena) {
      gl.bindBuffer(gl.ARRAY_BUFFER, item.arena.buffer);
      const base = item.offset * 4;
      for (let k = 0; k < 4; k += 1) gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, base + k * 16);
    } else {
      gl.bindBuffer(gl.ARRAY_BUFFER, mesh.instanceBuffer);
      for (let k = 0; k < 4; k += 1) gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, k * 16);
      gl.bufferData(gl.ARRAY_BUFFER, item.data, gl.DYNAMIC_DRAW);
    }
    if (mesh.motion) bindFixtureMotion(ctx, mesh.motion, item.machine);
    const meshMeta = S.level && S.level.meshes && S.level.meshes[item.meshIdx];
    const isConveyorCrate = Boolean(meshMeta && meshMeta.path && meshMeta.path.includes("S_animation_zmdbox+1_001_"));
    const rigidSpin = meshMeta?.rigidSpinZ;
    if (rigidSpin && ctx.u?.uNpcAnim) {
      gl.uniform4f(ctx.u.uNpcAnim, 4, (ctx.frameTimeSec || 0) * rigidSpin, 0, 0);
      S.hasActiveAnim = true;
    } else if (isConveyorCrate && ctx.u?.uNpcAnim) {
      gl.uniform4f(ctx.u.uNpcAnim, 3, ctx.frameTimeSec || 0, 0, 0);
      S.hasActiveAnim = true;
    }
    gl.drawElementsInstanced(gl.TRIANGLES, sub.count, mesh.indexType, sub.start * mesh.indexBytes, item.count);
    if ((isConveyorCrate || rigidSpin) && ctx.u?.uNpcAnim) {
      gl.uniform4f(ctx.u.uNpcAnim, 0, 0, 0, 1.72);
    }
    S.stats.drawn += item.count;
    S.stats.triangles += (sub.count / 3) * item.count;
    return item.count;
  }

  // Terrain heightfield tiles (builder scene3d_terrain.py, after noclip
  // docs/game-data/terrain.md): 65 x 65 u16 samples, rows along +Z,
  // y = baseHeight + (h & 0x7fff) * heightScale / 32768, bit 15 = hole.
  // Built in the viewer frame (X negated like the OBJ meshes); drawn
  // double-sided with the tile's baked linear albedo.
  // Two tiers: the base tier (128 m) everywhere and the 64 m leaf tier (1 m
  // height spacing), whose four children replace a base tile once the camera
  // is within TERRAIN_LEAF_NEAR of it and all of them are loaded. Each tile
  // carries the baked N page (world normal, roughness, occlusion) when the
  // builder published one; close-up material layers are not drawn.
  const TERRAIN_LEAF_NEAR = 384;

  // Baked irradiance volume (scripts/webui/map/scene3d_irradiance.py): gzip of
  // A (u32 R11G11B10F L0) then B (rgba8, per z: R, G, B slabs of ny rows).
  const MAX_COARSE_IV_BYTES = 384 * 1024 * 1024;
  function releaseIrradiance(gl) {
    const bake = S.ivBake;
    if (bake?.textures) {
      gl.deleteTexture(bake.textures.a);
      gl.deleteTexture(bake.textures.b);
    }
    S.ivBake = null;
    S.irradiance = null;
    ivFineRelease(gl);
  }

  function syncIrradiance(names) {
    const base = S.level?.irradiance;
    if (!base || !S.gl) return;
    // Only use a complete, unambiguous state bake. Partial patches never
    // overwrite base cells. A new token also invalidates queued uploads on A→B→A.
    const matches = (base.variants || []).filter((v) => v.states.length && v.states.every((n) => names.includes(n)));
    const info = matches.length === 1 ? matches[0] : base;
    if (S.ivBake?.info === info) return;
    releaseIrradiance(S.gl.gl);
    const bake = S.ivBake = { info };
    const levelId = S.levelId;
    deferLoad(280, () => {
      if (S.ivBake !== bake) return;
      ivFineInit(levelId, info);
      S.dirty = true;
    });
    deferLoad(750, () => {
      if (S.ivBake === bake) loadIrradiance(levelId, bake);
    });
  }

  async function loadIrradiance(levelId, bake) {
    const { info } = bake;
    try {
      if (S.levelId !== levelId || !S.gl) return;
      const [nx, ny, nz] = info.dims;
      const count = nx * ny * nz;
      const rawBytes = count * 16;
      const max3D = S.gl.gl.getParameter(S.gl.gl.MAX_3D_TEXTURE_SIZE) || 2048;
      if (nx > max3D || 3 * ny > max3D || nz > max3D || rawBytes > MAX_COARSE_IV_BYTES) {
        console.info(
          `scene3d irradiance: skipping coarse IV ${nx}x${ny}x${nz} (${Math.round(rawBytes / 1048576)} MB > ${Math.round(MAX_COARSE_IV_BYTES / 1048576)} MB budget); using fine IV clipmap + sky SH`,
        );
        return;
      }
      const res = await fetch(`${DATA_ROOT}/${levelId}/${info.file}?v=${SCENE_DATA_VER}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const buf = await new Response(res.body.pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
      if (S.ivBake !== bake || !S.gl) return;
      const { gl } = S.gl;
      if (buf.byteLength !== rawBytes) throw new Error(`size ${buf.byteLength}`);
      // Storage first, then z slabs of about 2 MB per queued upload job, so
      // the volume does not reach the GPU process as one large upload.
      const a = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_3D, a);
      gl.texStorage3D(gl.TEXTURE_3D, 1, gl.R11F_G11F_B10F, nx, ny, nz);
      ivParams(gl);
      const b = gl.createTexture();
      bake.textures = { a, b };
      gl.bindTexture(gl.TEXTURE_3D, b);
      gl.texStorage3D(gl.TEXTURE_3D, 1, gl.RGBA8, nx, 3 * ny, nz);
      ivParams(gl);
      gl.bindTexture(gl.TEXTURE_3D, null);
      const plane = nx * ny;
      const slab = Math.max(1, Math.floor((2 << 20) / (plane * 16)));
      const generation = S.generation;
      for (let z0 = 0; z0 < nz; z0 += slab) {
        const dz = Math.min(slab, nz - z0);
        scheduleUpload(() => {
          if (S.ivBake !== bake || S.generation !== generation || !S.gl) return;
          const ts = performance.now();
          const g = S.gl.gl;
          g.bindTexture(g.TEXTURE_3D, a);
          g.texSubImage3D(g.TEXTURE_3D, 0, 0, 0, z0, nx, ny, dz, g.RGB, g.UNSIGNED_INT_10F_11F_11F_REV,
            new Uint32Array(buf, z0 * plane * 4, dz * plane));
          g.bindTexture(g.TEXTURE_3D, b);
          g.texSubImage3D(g.TEXTURE_3D, 0, 0, 0, z0, nx, 3 * ny, dz, g.RGBA, g.UNSIGNED_BYTE,
            new Uint8Array(buf, count * 4 + z0 * plane * 12, dz * plane * 12));
          g.bindTexture(g.TEXTURE_3D, null);
          stallNote("irradianceSlab", ts);
          if (z0 + dz >= nz) {
            S.irradiance = { a, b, min: info.min, dims: info.dims, spacing: info.spacing };
            S.dirty = true;
          }
        });
      }
    } catch (err) {
      console.warn("scene3d irradiance", err);
    }
  }
  function ivParams(gl) {
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    for (const w of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T, gl.TEXTURE_WRAP_R]) {
      gl.texParameteri(gl.TEXTURE_3D, w, gl.CLAMP_TO_EDGE);
    }
  }
  // Finer IV levels (scene3d_irradiance.py fine cells): one clipmap texture
  // pair per level covering IV_CLIP cells around the camera, refilled when the
  // camera crosses a cell; cells stream in and missing ones stay zero (absent).
  const IV_CLIP = { 1: [4, 2, 4], 0: [2, 1, 2] };
  function ivFineInit(levelId, info) {
    S.ivFine = (info.fine || []).map((row) => ({
      row, levelId, cells: IV_CLIP[row.ivLevel] || [2, 1, 2],
      have: new Set(row.cells.map((k) => k.join("_"))),
      cache: new Map(), origin: null, gen: 0, a: null, b: null,
    }));
  }
  function ivFineFetch(L, key) {
    let pr = L.cache.get(key);
    if (!pr) {
      const url = `${DATA_ROOT}/${L.levelId}/${L.row.dir}/${L.row.ivLevel}_${key}.bin.gz?v=${SCENE_DATA_VER}`;
      pr = fetch(url).then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return new Response(res.body.pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
      });
      L.cache.set(key, pr);
    }
    return pr;
  }
  function ivFineUpdate() {
    if (!S.ivFine || !S.gl) return;
    const { gl } = S.gl;
    const p = [-S.camera.pos[0], S.camera.pos[1], S.camera.pos[2]];
    for (const L of S.ivFine) {
      const cs = L.row.cellSize;
      const n = L.row.probesPerCell;
      const unit = Math.round(cs / 32);
      const origin = L.cells.map((c, i) => (c % 2 === 0
        ? Math.round(p[i] / cs) - c / 2 : Math.floor(p[i] / cs) - (c - 1) / 2));
      if (L.origin && origin.every((v, i) => v === L.origin[i])) continue;
      L.origin = origin;
      const gen = ++L.gen;
      L.loaded = 0;
      const [cx, cy, cz] = L.cells;
      const W = n * cx, H = n * cy, D = n * cz;
      if (!L.a) { L.a = gl.createTexture(); L.b = gl.createTexture(); }
      gl.bindTexture(gl.TEXTURE_3D, L.a);
      gl.texImage3D(gl.TEXTURE_3D, 0, gl.R11F_G11F_B10F, W, H, D, 0, gl.RGB,
        gl.UNSIGNED_INT_10F_11F_11F_REV, null);
      ivParams(gl);
      gl.bindTexture(gl.TEXTURE_3D, L.b);
      gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGBA8, W, 3 * H, D, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
      ivParams(gl);
      gl.bindTexture(gl.TEXTURE_3D, null);
      L.min = origin.map((v) => v * cs);
      L.dims = [W, H, D];
      const want = new Set();
      for (let z = 0; z < cz; z++) for (let y = 0; y < cy; y++) for (let x = 0; x < cx; x++) {
        const key = [(origin[0] + x) * unit, (origin[1] + y) * unit, (origin[2] + z) * unit].join("_");
        if (!L.have.has(key)) continue;
        want.add(key);
        ivFineFetch(L, key).then((buf) => {
          if (L.gen !== gen || !S.gl || S.ivFine !== ivFineOwner(L)) return;
          const vol = n * n * n;
          if (buf.byteLength !== vol * 16) throw new Error(`size ${buf.byteLength}`);
          const g2 = S.gl.gl;
          g2.bindTexture(g2.TEXTURE_3D, L.a);
          g2.texSubImage3D(g2.TEXTURE_3D, 0, x * n, y * n, z * n, n, n, n, g2.RGB,
            g2.UNSIGNED_INT_10F_11F_11F_REV, new Uint32Array(buf, 0, vol));
          g2.bindTexture(g2.TEXTURE_3D, L.b);
          for (let c = 0; c < 3; c++) {
            g2.texSubImage3D(g2.TEXTURE_3D, 0, x * n, c * H + y * n, z * n, n, n, n, g2.RGBA,
              g2.UNSIGNED_BYTE, new Uint8Array(buf, vol * 4 * (1 + c), vol * 4));
          }
          g2.bindTexture(g2.TEXTURE_3D, null);
          L.loaded = (L.loaded || 0) + 1;
          S.dirty = true;
        }).catch((err) => console.warn("scene3d fine irradiance", key, err));
      }
      for (const key of [...L.cache.keys()]) if (!want.has(key)) L.cache.delete(key);
      S.dirty = true;
    }
  }
  function ivFineOwner(L) {
    return S.ivFine && S.ivFine.includes(L) ? S.ivFine : null;
  }
  function ivFineRelease(gl) {
    for (const L of S.ivFine || []) {
      if (L.a) { gl.deleteTexture(L.a); gl.deleteTexture(L.b); }
    }
    S.ivFine = null;
  }
  function ivFineBind(gl, u) {
    const byLevel = new Map((S.ivFine || []).map((L) => [L.row.ivLevel, L]));
    const slots = [[1, 8, "uIvF1"], [0, 10, "uIvF0"]];
    for (const [lvl, unit, name] of slots) {
      const L = byLevel.get(lvl);
      const on = L && L.a && L.min;
      gl.uniform1i(u[`${name}A`], unit);
      gl.uniform1i(u[`${name}B`], unit + 1);
      gl.activeTexture(gl.TEXTURE0 + unit);
      gl.bindTexture(gl.TEXTURE_3D, on ? L.a : S.ivDummyA);
      gl.activeTexture(gl.TEXTURE0 + unit + 1);
      gl.bindTexture(gl.TEXTURE_3D, on ? L.b : S.ivDummyB);
      if (on) {
        gl.uniform4f(u[`${name}Min`], L.min[0], L.min[1], L.min[2], 1);
        gl.uniform4f(u[`${name}Dims`], L.dims[0], L.dims[1], L.dims[2], L.row.spacing);
      } else {
        gl.uniform4f(u[`${name}Min`], 0, 0, 0, 0);
        gl.uniform4f(u[`${name}Dims`], 1, 1, 1, 1);
      }
    }
    gl.activeTexture(gl.TEXTURE0);
  }
  function ivDummies(gl) {
    if (S.ivDummyA) return;
    S.ivDummyA = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_3D, S.ivDummyA);
    gl.texImage3D(gl.TEXTURE_3D, 0, gl.R11F_G11F_B10F, 1, 1, 1, 0, gl.RGB,
      gl.UNSIGNED_INT_10F_11F_11F_REV, new Uint32Array(1));
    ivParams(gl);
    S.ivDummyB = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_3D, S.ivDummyB);
    gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGBA8, 1, 3, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE,
      new Uint8Array(12).fill(128));
    ivParams(gl);
    gl.bindTexture(gl.TEXTURE_3D, null);
  }
  function loadTerrain(levelId, info) {
    S.terrainInfo = { levelId, info };
    S.terrainLastStream = 0;
    const leafByParent = new Map();
    for (const row of (info.leaf && info.leaf.tiles) || []) {
      const key = `${row.x >> 1}_${row.z >> 1}`;
      if (!leafByParent.has(key)) leafByParent.set(key, []);
      leafByParent.get(key).push(row);
    }
    for (const row of info.tiles) {
      const tile = terrainTile(levelId, info, row, info.tileSize);
      tile.state = "unloaded";
      tile.centre = [-(row.min[0] + info.tileSize / 2), row.min[1] + info.tileSize / 2];
      tile.leafRows = leafByParent.get(`${row.x}_${row.z}`) || null;
      tile.children = null;
      S.terrain.push(tile);
    }
    streamTerrain(true);
  }

  function streamTerrain(force = false) {
    if (!S.terrain || !S.terrain.length || !S.terrainInfo) return;
    const now = performance.now();
    if (!force && now - (S.terrainLastStream || 0) < 220) return;
    S.terrainLastStream = now;
    const cam = S.camera;
    const cx = cam ? cam.pos[0] : 0;
    const cz = cam ? cam.pos[2] : 0;
    const { fwd } = cameraBasis(cam || { yaw: 0, pitch: 0 });
    const near = [];
    const mid = [];
    const far = [];
    for (let i = 0; i < S.terrain.length; i += 1) {
      const tile = S.terrain[i];
      if (tile.state !== "unloaded") continue;
      const dx = tile.centre[0] - cx;
      const dz = tile.centre[1] - cz;
      const dist = Math.hypot(dx, dz);
      const inFront = dx * fwd[0] + dz * fwd[2] >= -tile.tileSize;
      const score = dist - (inFront ? 140 : 0);
      if (dist <= 560) near.push({ tile, dist, score });
      else if (dist <= 1300) mid.push({ tile, dist, score });
      else far.push({ tile, dist, score });
    }
    if (near.length) {
      near.sort((a, b) => a.score - b.score);
      for (let i = 0; i < near.length; i += 1) {
        const it = near[i];
        queueTerrainTile(it.tile, 4 + Math.min(20, Math.floor(it.dist / 32)));
      }
    }
    if (mid.length && S.queue.length < 48) {
      mid.sort((a, b) => a.score - b.score);
      const limit = Math.min(mid.length, 16);
      for (let i = 0; i < limit; i += 1) queueTerrainTile(mid[i].tile, 46);
    }
    if (far.length && S.queue.length < 18) {
      far.sort((a, b) => a.score - b.score);
      const limit = Math.min(far.length, 10);
      for (let i = 0; i < limit; i += 1) queueTerrainTile(far[i].tile, 78);
    }
  }

  // Close-up terrain layers (builder scene3d_terrain._layers): raw BC7 mip
  // chains uploaded as two texture arrays through EXT_texture_compression_bptc;
  // without the extension the baked pages stay as they are.
  const TERRAIN_LAYER_MAX = 24;
  function loadTerrainLayers(levelId, L) {
    const ctx = S.gl;
    const ext = ctx && ctx.gl.getExtension("EXT_texture_compression_bptc");
    if (!ext || !L.params || L.params.length > TERRAIN_LAYER_MAX) {
      S.terrainLayers = { state: "missing" };
      return;
    }
    const generation = S.generation;
    const pack = { A: new Float32Array(TERRAIN_LAYER_MAX * 4), B: new Float32Array(TERRAIN_LAYER_MAX * 4),
      C: new Float32Array(TERRAIN_LAYER_MAX * 4), D: new Float32Array(TERRAIN_LAYER_MAX * 4),
      E: new Float32Array(TERRAIN_LAYER_MAX * 4) };
    L.params.forEach((p, i) => {
      const slot = L.textures.indexOf(p.texture);
      const occ = p.occlusion || [1, 0];
      pack.A.set([p.tiling, p.offset[0], p.offset[1], Math.max(slot, 0)], i * 4);
      pack.B.set([...p.diffuseScale, p.blendBorder], i * 4);
      pack.C.set([p.height[0], p.height[1], p.roughness[1], p.roughness[0]], i * 4);
      pack.D.set([occ[0], occ[1], 0, 0], i * 4);
      pack.E.set([...p.mean, p.normalScale], i * 4);
    });
    const state = { state: "pending", pack, cellMetres: L.cellMetres || 8, d: null, n: null };
    S.terrainLayers = state;
    const root = `${DATA_ROOT}/${encodeURIComponent(levelId)}/terrain/${L.dir}`;
    const fetchGz = (url) => new Promise((resolve, reject) => {
      enqueueJob(null, async () => {
        if (generation !== S.generation || S.terrainLayers !== state) { reject(new Error("stale")); return; }
        try {
          const res = await fetch(url);
          if (!res.ok) throw new Error(`HTTP ${res.status}`);
          const buf = await new Response(res.body.pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
          resolve(buf);
        } catch (err) {
          reject(err);
        }
      }, 72);
    });
    // Storage is allocated at once; each layer's mips are uploaded by its own
    // queued job (scheduleUpload), so the ~36 MB of BC7 data reaches the GPU
    // over several frames instead of one long GPU-process stall.
    const jobs = [];
    const upload = (kind, format, buffers) => {
      const { gl } = S.gl;
      const tex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D_ARRAY, tex);
      gl.texStorage3D(gl.TEXTURE_2D_ARRAY, L.mips, format, L.size, L.size, buffers.length);
      buffers.forEach((buf, layer) => {
        const bytes = new Uint8Array(buf);
        let at = 0;
        for (let m = 0; m < L.mips; m++) {
          const w = Math.max(1, L.size >> m);
          at += Math.ceil(w / 4) * Math.ceil(w / 4) * 16;
        }
        if (at !== bytes.length) throw new Error(`${kind}_${L.textures[layer]}: ${bytes.length} bytes, expected ${at}`);
        jobs.push(() => {
          if (generation !== S.generation || !S.gl || S.terrainLayers !== state) return;
          const tl = performance.now();
          const g = S.gl.gl;
          g.bindTexture(g.TEXTURE_2D_ARRAY, tex);
          let off = 0;
          for (let m = 0; m < L.mips; m++) {
            const w = Math.max(1, L.size >> m);
            const len = Math.ceil(w / 4) * Math.ceil(w / 4) * 16;
            g.compressedTexSubImage3D(g.TEXTURE_2D_ARRAY, m, 0, 0, layer, w, w, 1, format, bytes.subarray(off, off + len));
            off += len;
          }
          g.bindTexture(g.TEXTURE_2D_ARRAY, null);
          stallNote("terrainLayer", tl);
        });
      });
      gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
      gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_S, gl.REPEAT);
      gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_T, gl.REPEAT);
      const aniso = gl.getExtension("EXT_texture_filter_anisotropic");
      if (aniso) gl.texParameterf(gl.TEXTURE_2D_ARRAY, aniso.TEXTURE_MAX_ANISOTROPY_EXT, 8);
      gl.bindTexture(gl.TEXTURE_2D_ARRAY, null);
      return tex;
    };
    Promise.all(["D", "N"].map((kind) => Promise.all(L.textures.map((t) => fetchGz(`${root}/${kind}_${t}.bin.gz`)))))
      .then(([dBufs, nBufs]) => {
        if (generation !== S.generation || !S.gl || S.terrainLayers !== state) return;
        state.d = upload("D", ext.COMPRESSED_SRGB_ALPHA_BPTC_UNORM_EXT, dBufs);
        state.n = upload("N", ext.COMPRESSED_RGBA_BPTC_UNORM_EXT, nBufs);
        jobs.push(() => {
          if (S.terrainLayers !== state) return;
          state.state = "ready";
          S.dirty = true;
        });
        for (const job of jobs) scheduleUpload(job);
      })
      .catch((err) => {
        state.state = "missing";
        console.warn("scene3d terrain layers", err);
      });
  }
  function bindTerrainDetail(ctx, tile) {
    const { gl, u } = ctx;
    const L = S.terrainLayers;
    const row = tile.row;
    if (!L || L.state !== "ready" || !row.detail || !row.cells || !tile.detailTex) {
      gl.uniform1i(u.uDetail, 0);
      return;
    }
    const c = requestTexture(tile.detailTex.control, false);
    const t = requestTexture(tile.detailTex.tint, true);
    if (c.state !== "ready" || t.state !== "ready") {
      gl.uniform1i(u.uDetail, 0);
      return;
    }
    if (!tile.cellArray) tile.cellArray = new Uint32Array(row.cells);
    gl.activeTexture(gl.TEXTURE12);
    gl.bindTexture(gl.TEXTURE_2D_ARRAY, L.d);
    gl.activeTexture(gl.TEXTURE13);
    gl.bindTexture(gl.TEXTURE_2D_ARRAY, L.n);
    gl.activeTexture(gl.TEXTURE14);
    gl.bindTexture(gl.TEXTURE_2D, c.tex);
    gl.activeTexture(gl.TEXTURE15);
    gl.bindTexture(gl.TEXTURE_2D, t.tex);
    if (S.cloudShadow && S.cloudShadow.rel) {
      const csEntry = requestTexture(S.cloudShadow.rel, false, true);
      const shCfg = S.shadowCfg;
      if (csEntry && csEntry.state === "ready") {
        gl.activeTexture(gl.TEXTURE3);
        gl.bindTexture(gl.TEXTURE_2D, csEntry.tex);
        gl.uniform1i(u.uEmissive, 3);
        gl.uniform4f(u.uShadowCfg, shCfg ? (shCfg.strength ?? 1) : 1, shCfg ? (shCfg.override ?? 0) : 0, shCfg ? (shCfg.attenuation ?? 0) : 0, 2);
      } else {
        gl.uniform4f(u.uShadowCfg, shCfg ? (shCfg.strength ?? 1) : 1, shCfg ? (shCfg.override ?? 0) : 0, shCfg ? (shCfg.attenuation ?? 0) : 0, 0);
      }
    }
    gl.activeTexture(gl.TEXTURE0);
    if (tile.cliffArray) gl.uniform4uiv(u.uCliffIdx, tile.cliffArray);
    gl.uniform1i(u.uHasCliff, tile.cliffArray ? 1 : 0);
    gl.uniform4uiv(u.uCells, tile.cellArray);
    gl.uniform4f(u.uTileMin, row.min[0], row.min[1], tile.tileSize, L.cellMetres);
    gl.uniform4fv(u.uLayerA, L.pack.A);
    gl.uniform4fv(u.uLayerB, L.pack.B);
    gl.uniform4fv(u.uLayerC, L.pack.C);
    gl.uniform4fv(u.uLayerD, L.pack.D);
    gl.uniform4fv(u.uLayerE, L.pack.E);
    gl.uniform1i(u.uDetail, 1);
  }

  function terrainTile(levelId, info, row, tileSize) {
    const root = `${DATA_ROOT}/${encodeURIComponent(levelId)}/terrain/${row.key}`;
    const textures = { base: { rel: `${root}.png` } };
    if (row.normal) textures.normal = { rel: `${root}_n.png` };
    return {
      state: "pending",
      row,
      tileSize,
      info,
      detailTex: row.detail ? { control: `${root}_s.png`, tint: `${root}_t.png` } : null,
      material: { look: "lit", layout: row.normal ? 3 : 0, blend: "opaque", cull: 0, tier: "conditional",
        textures, linearBase: true },
    };
  }

  function queueTerrainTile(tile, priority = 15) {
    if (tile.state === "pending" || tile.state === "ready" || tile.state === "missing") return;
    tile.state = "pending";
    const generation = S.generation;
    const { row, info, tileSize } = tile;
    const levelId = S.terrainInfo.levelId;
    const n = info.samples;
    const step = tileSize / (n - 1);
    const invTwoStep = 1 / (2 * step);
    const invN1 = 1 / (n - 1);
    const scale = info.heightScale / 32768;
    const prio = normPriority(priority);
    enqueueJob(tile, async () => {
      const response = await fetchWithTimeout(`${DATA_ROOT}/${encodeURIComponent(levelId)}/terrain/${row.key}.json`, 20000);
      if (!response.ok) { tile.state = "missing"; throw new Error(row.key); }
      const doc = await response.json();
      const raw = atob(doc.heights);
      if (generation !== S.generation || !S.gl) return;
      if (doc.cliff) {
        // _C cliff index: 32 x 32 layer ordinals, packed 4 per u32 for uCliffIdx.
        const c = atob(doc.cliff);
        const words = new Uint32Array(256);
        for (let i = 0; i < 1024 && i < c.length; i += 1) words[i >> 2] |= c.charCodeAt(i) << (8 * (i & 3));
        tile.cliffArray = words;
      }
      const nn = n * n;
      const h = new Uint16Array(nn);
      let yMin = Infinity;
      let yMax = -Infinity;
      const baseH = info.baseHeight;
      for (let i = 0; i < nn; i += 1) {
        const hv = raw.charCodeAt(2 * i) | (raw.charCodeAt(2 * i + 1) << 8);
        h[i] = hv;
        const yv = baseH + (hv & 0x7fff) * scale;
        if (yv < yMin) yMin = yv;
        if (yv > yMax) yMax = yv;
      }
      tile.heights = h;
      tile.yMid = Number.isFinite(yMin) ? (yMin + yMax) * 0.5 : baseH;
      tile.boundR = Math.hypot(tileSize * 0.72, Number.isFinite(yMin) ? (yMax - yMin) * 0.5 + 4 : 64);
      S.terrainHeightVer = (S.terrainHeightVer || 0) + 1;
      const pos = new Float32Array(nn * 3);
      const nrm = new Float32Array(nn * 3);
      const uv = new Float32Array(nn * 2);
      const minX = row.min[0];
      const minZ = row.min[1];
      const n1 = n - 1;
      for (let j = 0; j < n; j += 1) {
        const jRow = j * n;
        const jPrev = (j > 0 ? j - 1 : 0) * n;
        const jNext = (j < n1 ? j + 1 : n1) * n;
        const wz = minZ + j * step;
        const vCoord = 1 - j * invN1;
        for (let i = 0; i < n; i += 1) {
          const k = jRow + i;
          const k3 = k * 3;
          const k2 = k * 2;
          const iPrev = i > 0 ? i - 1 : 0;
          const iNext = i < n1 ? i + 1 : n1;
          const yC = baseH + (h[k] & 0x7fff) * scale;
          const yL = baseH + (h[jRow + iPrev] & 0x7fff) * scale;
          const yR = baseH + (h[jRow + iNext] & 0x7fff) * scale;
          const yD = baseH + (h[jPrev + i] & 0x7fff) * scale;
          const yU = baseH + (h[jNext + i] & 0x7fff) * scale;
          pos[k3] = -(minX + i * step);
          pos[k3 + 1] = yC;
          pos[k3 + 2] = wz;
          const dx = (yR - yL) * invTwoStep;
          const dz = (yU - yD) * invTwoStep;
          const invLen = 1 / Math.hypot(dx, 1, dz);
          nrm[k3] = dx * invLen;
          nrm[k3 + 1] = invLen;
          nrm[k3 + 2] = -dz * invLen;
          uv[k2] = i * invN1;
          uv[k2 + 1] = vCoord;
        }
      }
      const maxIdx = n1 * n1 * 6;
      const idxBuf = new Uint16Array(maxIdx);
      const holeBit = info.holeBit;
      let idxCount = 0;
      for (let j = 0; j < n1; j += 1) {
        const jRow = j * n;
        for (let i = 0; i < n1; i += 1) {
          const a = jRow + i, b = a + 1, c = a + n, d = c + 1;
          if ((h[a] | h[b] | h[c] | h[d]) & holeBit) continue;
          idxBuf[idxCount++] = a;
          idxBuf[idxCount++] = c;
          idxBuf[idxCount++] = b;
          idxBuf[idxCount++] = b;
          idxBuf[idxCount++] = c;
          idxBuf[idxCount++] = d;
        }
      }
      const indicesView = idxCount === maxIdx ? idxBuf : idxBuf.subarray(0, idxCount);
      scheduleUpload(() => {
        if (generation !== S.generation || !S.gl) return;
        const { gl } = S.gl;
        const vao = gl.createVertexArray();
        gl.bindVertexArray(vao);
        const buffers = [];
        const attrib = (loc, data, size) => {
          const buffer = gl.createBuffer();
          gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
          gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
          gl.enableVertexAttribArray(loc);
          gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 0, 0);
          buffers.push(buffer);
        };
        attrib(0, pos, 3);
        attrib(1, nrm, 3);
        attrib(2, uv, 2);
        const ibo = gl.createBuffer();
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, indicesView, gl.STATIC_DRAW);
        buffers.push(ibo);
        const inst = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, inst);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]), gl.STATIC_DRAW);
        for (let k = 0; k < 4; k += 1) {
          gl.enableVertexAttribArray(3 + k);
          gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, k * 16);
          gl.vertexAttribDivisor(3 + k, 1);
        }
        buffers.push(inst);
        gl.bindVertexArray(null);
        Object.assign(tile, { state: "ready", vao, buffers, count: idxCount });
        S.dirty = true;
      }, prio <= 24);
    }, prio);
  }

  // Pick base tiles or their leaf children around the camera (called per frame).
  function terrainDrawList() {
    const out = [];
    const cam = S.camera;
    for (const tile of S.terrain) {
      let useLeaf = false;
      if (tile.leafRows && cam) {
        const half = tile.tileSize / 2;
        const dx = Math.max(Math.abs(cam.pos[0] - tile.centre[0]) - half, 0);
        const dz = Math.max(Math.abs(cam.pos[2] - tile.centre[1]) - half, 0);
        const leafDist = Math.hypot(dx, dz);
        if (leafDist < TERRAIN_LEAF_NEAR) {
          if (!tile.children) {
            const { levelId, info } = S.terrainInfo;
            tile.children = tile.leafRows.map((row) => {
              const child = terrainTile(levelId, info, row, info.leaf.tileSize);
              child.state = "unloaded";
              child.centre = [-(row.min[0] + info.leaf.tileSize / 2), row.min[1] + info.leaf.tileSize / 2];
              return child;
            });
            const leafPrio = 26 + Math.min(20, Math.floor(leafDist / 24));
            for (const child of tile.children) queueTerrainTile(child, leafPrio);
          }
          useLeaf = tile.children.every((c) => c.state === "ready" || c.state === "missing");
        }
      }
      if (useLeaf) out.push(...tile.children);
      else out.push(tile);
    }
    return out;
  }

  function drawTerrain(ctx, list) {
    const { gl } = ctx;
    const planes = !list ? S.planes : null;
    gl.enable(gl.POLYGON_OFFSET_FILL);
    gl.polygonOffset(1.5, 2.0);
    for (const tile of list || terrainDrawList()) {
      if (tile.state !== "ready" || !tile.count) continue;
      if (planes && tile.centre && tile.boundR) {
        const tx = tile.centre[0], ty = tile.yMid ?? 0, tz = tile.centre[1], tr = tile.boundR;
        let inside = true;
        for (let pi = 0; pi < planes.length; pi += 1) {
          const p = planes[pi];
          if (p[0] * tx + p[1] * ty + p[2] * tz + p[3] < -tr) { inside = false; break; }
        }
        if (!inside) continue;
      }
      bindMaterial(ctx, tile.material, { meshIdx: -1, lod: 0, mirrored: false });
      bindTerrainDetail(ctx, tile);
      gl.bindVertexArray(tile.vao);
      gl.drawElementsInstanced(gl.TRIANGLES, tile.count, gl.UNSIGNED_SHORT, 0, 1);
      S.stats.triangles += tile.count / 3;
    }
    gl.disable(gl.POLYGON_OFFSET_FILL);
    ctx.gl.uniform1i(ctx.u.uDetail, 0);
    ctx.boundMat = null;
  }

  // Water surfaces (builder _water_surfaces, InitChunkData component 30 after
  // noclip docs/game-data/water.md). Meshes come from the entity's mesh
  // binding; plane.fbx (row.plane) has no exported mesh; its entity bounds equal
  // scale x 0.05, i.e. the same 0.1 m quad as s_waterquad, built here.
  function waterMaterial(row) {
    const cfg = (S.level.waterConfigs || {})[row.config] || {};
    const tint = cfg.absorptionTint2 || [0.3, 0.45, 0.45];
    return { look: "water", blend: "alphaBlend", cull: 0, zWrite: false, tier: "conditional", baseColor: [...tint, 1],
      specular: cfg.specular, envLightIntensity: cfg.envLightIntensity, cfg };
  }

  function waterPlane(gl) {
    if (S.waterPlane) return S.waterPlane;
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const buffers = [];
    const attrib = (loc, data, size) => {
      const buffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
      gl.enableVertexAttribArray(loc);
      gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 0, 0);
      buffers.push(buffer);
    };
    attrib(0, new Float32Array([-0.05, 0, -0.05, 0.05, 0, -0.05, 0.05, 0, 0.05, -0.05, 0, 0.05]), 3);
    attrib(1, new Float32Array([0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0]), 3);
    attrib(2, new Float32Array([0, 0, 1, 0, 1, 1, 0, 1]), 2);
    const ibo = gl.createBuffer();
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array([0, 1, 2, 0, 2, 3]), gl.STATIC_DRAW);
    buffers.push(ibo);
    const instanceBuffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, instanceBuffer);
    for (let i = 0; i < 4; i += 1) {
      gl.enableVertexAttribArray(3 + i);
      gl.vertexAttribPointer(3 + i, 4, gl.FLOAT, false, 64, i * 16);
      gl.vertexAttribDivisor(3 + i, 1);
    }
    buffers.push(instanceBuffer);
    gl.bindVertexArray(null);
    S.waterPlane = { vao, buffers, instanceBuffer, indexType: gl.UNSIGNED_SHORT, indexBytes: 2,
      submeshes: [{ start: 0, count: 6 }], state: "ready" };
    return S.waterPlane;
  }

  // Global flow map (unit 0) and caustic map (unit 4) for the water branch.
  function bindWaterFlow(ctx, cfg) {
    const { gl, u } = ctx;
    const g = (S.level && S.level.waterGlobal) || {};
    const flow = g.flowMap ? requestTexture(g.flowMap, false) : null;
    const caus = g.causticMap ? requestTexture(g.causticMap, true) : null;
    const wave = g.waveNormal ? requestTexture(g.waveNormal, false) : null;
    const hasWave = wave && wave.state === "ready";
    if (hasWave) {
      gl.activeTexture(gl.TEXTURE2);
      gl.bindTexture(gl.TEXTURE_2D, wave.tex);
      gl.activeTexture(gl.TEXTURE0);
    }
    gl.uniform4f(u.uWaterF, cfg.normalTilling || 0.05, cfg.normalScale || 0, cfg.largeWaveNormalTilling || 0.03, cfg.largeWaveNormalScale || 0);
    gl.uniform4f(u.uWaterG, cfg.flowFullCycle || 0.5, cfg.flowFullCycleLarge || 0.5, cfg.distanceFade || 100, cfg.distanceNormalMinStrength || 0);
    gl.uniform4f(u.uWaterH, hasWave ? 1 : 0, cfg.largeWaveInvDir || 0, cfg.roughness || 0, cfg.foamRoughness || 1);
    const hasFlow = flow && flow.state === "ready";
    const hasCaus = caus && caus.state === "ready";
    if (hasFlow) {
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, flow.tex);
    }
    if (hasCaus) {
      gl.activeTexture(gl.TEXTURE4);
      gl.bindTexture(gl.TEXTURE_2D, caus.tex);
      gl.activeTexture(gl.TEXTURE0);
    }
    const c = g.center || [0, 0];
    const fd = cfg.flowDirectionVector2 || [0.5, 0.5];
    const fc = cfg.foamColorG || [1, 1, 1];
    gl.uniform4f(u.uWaterA, cfg.useFlowMap || 0, hasFlow ? 1 : 0, g.mapSize || 1, hasCaus ? 1 : 0);
    gl.uniform4f(u.uWaterB, c[0], c[1], cfg.foamOpacity || 0, cfg.foamShapeOffset || 0);
    gl.uniform4f(u.uWaterC, cfg.causticTilling || 0, cfg.causticOpacity || 0, cfg.causticDistort || 0, cfg.foamFadeDistance || 100);
    gl.uniform3f(u.uWaterD, fc[0], fc[1], fc[2]);
    gl.uniform2f(u.uWaterE, fd[0], fd[1]);
  }

  function drawWater(ctx) {
    const { gl } = ctx;
    const rows = (S.level && S.level.water) || [];
    if (!rows.length || S.mode === "normals") return;
    for (const row of rows) {
      const mesh = row.plane ? waterPlane(gl) : row.mesh >= 0 ? requestMesh(row.mesh) : null;
      if (!mesh || mesh.state !== "ready") continue;
      if (row.b && S.planes) {
        // AABB centre + half extents against the frustum planes.
        const b = row.b;
        let inside = true;
        for (const p of S.planes) {
          const r = Math.abs(p[0]) * b[3] + Math.abs(p[1]) * b[4] + Math.abs(p[2]) * b[5];
          if (p[0] * b[0] + p[1] * b[1] + p[2] * b[2] + p[3] < -r) { inside = false; break; }
        }
        if (!inside) continue;
      }
      if (!row.material) row.material = waterMaterial(row);
      bindMaterial(ctx, row.material, { meshIdx: row.plane ? -1 : row.mesh, lod: 0, mirrored: false });
      bindWaterFlow(ctx, row.material.cfg || {});
      gl.bindVertexArray(mesh.vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, mesh.instanceBuffer);
      // mesh VAOs may point at an instance arena; restore the own buffer
      for (let k = 0; k < 4; k += 1) gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, k * 16);
      if (!row.data) row.data = new Float32Array(row.m);
      gl.bufferData(gl.ARRAY_BUFFER, row.data, gl.DYNAMIC_DRAW);
      for (const sub of mesh.submeshes) {
        if (!sub.count) continue;
        gl.drawElementsInstanced(gl.TRIANGLES, sub.count, mesh.indexType, sub.start * mesh.indexBytes, 1);
        S.stats.triangles += sub.count / 3;
      }
    }
  }

  function frame() {
    if (!S.running) return;
    requestAnimationFrame(frame);
    const ctx = S.gl;
    if (!ctx || !S.level) return;
    const now = performance.now();
    const meterDt = S.lastMeterAt ? Math.min((now - S.lastMeterAt) / 1000, 0.1) : 0.016;
    S.lastMeterAt = now;
    step();
    if (S.levelId === SHIP_LEVEL && S.shipMap) drawShipMap();
    streamChunks();
    streamTerrain();
    evaluateDynamicControls();
    evaluateEnvironmentVolume();
    runUploads();
    const aeActive = pollAutoExposureReadback(ctx, meterDt);
    const pboInFlight = Boolean(ctx.hdr && ctx.hdr.pbos && ctx.hdr.pbos.some((s) => s.sync));
    const ti = performance.now();
    ivFineUpdate();
    stallNote("ivFine", ti);
    const canvas = S.canvas;
    const dpr = Math.min(window.devicePixelRatio || 1, 2) * S.resScale;
    const w = Math.max(1, Math.floor(canvas.clientWidth * dpr));
    const h = Math.max(1, Math.floor(canvas.clientHeight * dpr));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    // Redraw when view, phase, blended env, mode, or auto-exposure changed, or when streaming finishes.
    const cam = S.camera;
    const signature = `${cam.pos.join(",")}|${cam.yaw}|${cam.pitch}|${cam.fovDeg || ""}|${cam.quat ? cam.quat.join(",") : ""}|${S.mode}|${S.envPhase || ""}|${S.envBlendSig || ""}|${w}x${h}`;
    const viewChanged = signature !== S.lastSignature;
    const anyReadyChunk = [...S.chunks.values()].some((c) => c.state === "ready");
    const dirtyWait = anyReadyChunk ? 260 : 60;
    const animActive = Boolean(S.hasActiveAnim && now - (S.lastDraw || 0) >= 32);
    if (!viewChanged && !aeActive && !pboInFlight && !animActive && !((S.dirty || S.shadowPending) && now - (S.lastDraw || 0) > dirtyWait)) return;
    const tr = performance.now();
    render(signature, now, w, h);
    stallNote("render", tr);
    const rms = performance.now() - tr;
    if (rms > 30) {
      const log = S.perf.slowRenders || (S.perf.slowRenders = []);
      if (log.length < 40) log.push([Math.round(rms), Math.round(S.perf.selectMs || 0), Math.round(S.perf.shadowMs || 0), S.perf.calls || 0, S.perf.newTex || 0, S.meshes.size]);
    }
    S.perf.newTex = 0;
  }

  const MAX_SHADER_LOCAL_LIGHTS = 20;

  function loadLevelLights(levelId) {
    const generation = S.generation;
    fetch(`${DATA_ROOT}/${encodeURIComponent(levelId)}/lights.json?v=${SCENE_DATA_VER}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((doc) => {
        if (!doc || generation !== S.generation || S.levelId !== levelId || !S.level) return;
        S.localLights = Array.isArray(doc.lights) ? doc.lights : [];
        const casters = Array.isArray(doc.shadowCasters) ? doc.shadowCasters : [];
        for (const inst of casters) {
          prepareInstance(inst);
          for (const row of inst.rows) row.hidden = false;
        }
        S.shadowCasters = casters;
        S.dirty = true;
        S.shadowPending = true;
      })
      .catch(() => {});
  }

  function compareLayers(a, b) {
    return (a.order - b.order) || (a.queue - b.queue);
  }

  function groupParticleLayers(emitters, materials) {
    const groups = new Map();
    emitters.forEach((em, index) => {
      const order = em.sortingOrder || 0;
      const queue = materials[em.mat]?.queue || 3000;
      const key = `${order}:${queue}`;
      if (!groups.has(key)) groups.set(key, { order, queue, emitters: [] });
      // Preserve the source index as the deterministic simulation seed.
      groups.get(key).emitters.push({ em, index });
    });
    return Array.from(groups.values()).sort(compareLayers);
  }

  function loadLevelParticles(levelId) {
    const generation = S.generation;
    const url = `${DATA_ROOT}/${encodeURIComponent(levelId)}/particles.json?v=${SCENE_DATA_VER}`;
    enqueueJob(null, async () => {
      if (generation !== S.generation || S.levelId !== levelId || !S.level) return;
      const { data: doc } = await loadJsonWorker(url);
      if (!doc || generation !== S.generation || S.levelId !== levelId || !S.level) return;
      S.particleLayers = groupParticleLayers(Array.isArray(doc.emitters) ? doc.emitters : [], S.level.materials);
      S.dirty = true;
    }, 68);
  }

  function ensureParticleQuad(gl) {
    if (S.particleQuad) return S.particleQuad;
    const verts = new Float32Array([
      -0.5, -0.5, 0, 0, 0, 1, 0, 0,
       0.5, -0.5, 0, 0, 0, 1, 1, 0,
       0.5,  0.5, 0, 0, 0, 1, 1, 1,
      -0.5,  0.5, 0, 0, 0, 1, 0, 1,
    ]);
    const idx = new Uint16Array([0, 1, 2, 0, 2, 3]);
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const vbo = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.bufferData(gl.ARRAY_BUFFER, verts, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 32, 0);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 32, 12);
    gl.enableVertexAttribArray(2);
    gl.vertexAttribPointer(2, 2, gl.FLOAT, false, 32, 24);
    const ibo = gl.createBuffer();
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, idx, gl.STATIC_DRAW);
    const instBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, instBuf);
    for (let k = 0; k < 4; k += 1) {
      gl.enableVertexAttribArray(3 + k);
      gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, k * 16);
      gl.vertexAttribDivisor(3 + k, 1);
    }
    const custBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, custBuf);
    gl.enableVertexAttribArray(7);
    gl.vertexAttribPointer(7, 4, gl.FLOAT, false, 16, 0);
    gl.vertexAttribDivisor(7, 1);
    const sheetBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, sheetBuf);
    gl.enableVertexAttribArray(8);
    gl.vertexAttribPointer(8, 4, gl.FLOAT, false, 16, 0);
    gl.vertexAttribDivisor(8, 1);
    gl.bindVertexArray(null);
    S.particleQuad = {
      vao,
      buffers: [vbo, ibo, instBuf, custBuf, sheetBuf],
      instBuf,
      custBuf,
      sheetBuf,
      matData: new Float32Array(256 * 16),
      custData: new Float32Array(256 * 4),
      sheetData: new Float32Array(256 * 4),
    };
    return S.particleQuad;
  }

  function hash01(seed) {
    let x = (seed | 0) + 0x9e3779b9;
    x = Math.imul(x ^ (x >>> 16), 0x85ebca6b);
    x = Math.imul(x ^ (x >>> 13), 0xc2b2ae35);
    return ((x ^ (x >>> 16)) >>> 0) * 2.3283064365386963e-10;
  }

  function evalLut5Pair(pair, u, r01) {
    const lo = pair[0], hi = pair[1];
    const f = Math.min(3.9999, Math.max(0.0, u * 4.0));
    const i = f | 0;
    const t = f - i;
    const vLo = lo[i] + (lo[i + 1] - lo[i]) * t;
    const vHi = hi[i] + (hi[i + 1] - hi[i]) * t;
    return vLo + (vHi - vLo) * r01;
  }

  function evalGradLut5Pair(pair, u, r01, out) {
    const lo = pair[0], hi = pair[1];
    const f = Math.min(3.9999, Math.max(0.0, u * 4.0));
    const i = f | 0;
    const t = f - i;
    const a0 = lo[i], a1 = lo[i + 1];
    const b0 = hi[i], b1 = hi[i + 1];
    for (let c = 0; c < 4; c += 1) {
      const vl = a0[c] + (a1[c] - a0[c]) * t;
      const vh = b0[c] + (b1[c] - b0[c]) * t;
      out[c] = vl + (vh - vl) * r01;
    }
  }

  function eulerRadToMat3(rx, ry, rz, out) {
    const cx = Math.cos(rx), sx = Math.sin(rx);
    const cy = Math.cos(ry), sy = Math.sin(ry);
    const cz = Math.cos(rz), sz = Math.sin(rz);
    // Unity Z -> X -> Y rotation order: Ry * Rx * Rz (column-major 3x3)
    out[0] = cy * cz + sy * sx * sz;
    out[1] = cx * sz;
    out[2] = -sy * cz + cy * sx * sz;
    out[3] = -cy * sz + sy * sx * cz;
    out[4] = cx * cz;
    out[5] = sy * sz + cy * sx * cz;
    out[6] = sy * cx;
    out[7] = -sx;
    out[8] = cy * cx;
  }

  function mulMat3(a, b, out) {
    for (let col = 0; col < 3; col += 1) {
      const b0 = b[col * 3], b1 = b[col * 3 + 1], b2 = b[col * 3 + 2];
      out[col * 3] = a[0] * b0 + a[3] * b1 + a[6] * b2;
      out[col * 3 + 1] = a[1] * b0 + a[4] * b1 + a[7] * b2;
      out[col * 3 + 2] = a[2] * b0 + a[5] * b1 + a[8] * b2;
    }
  }

  // Integrate each constant-velocity segment to the current normalized age.
  // A step key changes velocity immediately, while position stays continuous.
  function steppedTravel(keys, age, life) {
    if (!keys?.length) return 0;
    let offset = 0;
    for (let i = 0; i < keys.length; ++i) {
      const end = keys[i + 1]?.[0] ?? 1;
      offset += (Math.min(age, end) - (i ? keys[i][0] : 0)) * keys[i][1];
      if (age <= end) break;
    }
    return offset * life;
  }

  function drawSceneParticles(ctx, emitters, timeSec, view, proj, w, h) {
    if (S.mode !== "shaded" && S.mode !== "unlit") return false;
    const { gl } = ctx;
    const dynFlags = S.dynControlsActive;
    const eye = S.camera.pos;
    const { right: camR, up: camU, fwd: camF } = cameraBasis(S.camera);
    const fovRad = activeFovRad(S.camera);
    const tanHalfFov = Math.tan(fovRad * 0.5);
    const aspect = Math.max(0.25, w / Math.max(h, 1));
    const planes = S.planes;
    const materials = S.level.materials || [];
    const quad = ensureParticleQuad(gl);
    const colTmp = [1, 1, 1, 1];
    const m3a = new Float32Array(9);
    const m3b = new Float32Array(9);
    const camU3 = new Float32Array(9);
    const shR = new Float32Array(9);
    let anyActive = false;
    let inVfxProg = false;

    const enterVfx = () => {
      if (!inVfxProg) {
        if (ctx.hdrActive && ctx.hdr) gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.NONE]);
        gl.useProgram(ctx.vfx.program);
        inVfxProg = true;
      }
    };
    const enterLit = () => {
      if (inVfxProg) {
        gl.useProgram(ctx.program);
        if (ctx.hdrActive && ctx.hdr) gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1]);
        ctx.boundMat = null;
        inVfxProg = false;
      }
    };

    for (const { em, index: emIdx } of emitters) {
      if (em.dc !== undefined && em.dc >= 0 && dynFlags && !dynFlags[em.dc]) continue;
      let mat = materials[em.mat];
      if (!mat || mat.look === "hidden" || mat.tier === "unresolved") continue;
      if (mat.look === "unlit" && mat.family === "vfxDitherAlpha" && !mat.vfx) {
        mat = resolveDitherAlphaVfx(mat);
      }
      const isVfxMat = mat.look === "vfx";
      if (!isVfxMat && em.rm !== 4) continue;

      const uM = em.uMat;
      const ewx = -uM[9], ewy = uM[10], ewz = uM[11];
      const es = em.es || [1, 1, 1];
      const ss = em.ss || [1, 1, 1];
      const sh = em.shape || {};
      const maxEs = Math.max(Math.abs(es[0]), Math.abs(es[1]), Math.abs(es[2]), 1.0);
      const shS0 = (sh.scale ? sh.scale[0] : 1) * ss[0];
      const shS1 = (sh.scale ? sh.scale[1] : 1) * ss[1];
      const shS2 = (sh.scale ? sh.scale[2] : 1) * ss[2];
      const shExt = sh.on
        ? Math.max((sh.r || 1) * Math.max(Math.abs(shS0), Math.abs(shS1), Math.abs(shS2)), Math.hypot(shS0, shS1, shS2) * 0.6) * maxEs
        : 2.0;
      const maxLife = Math.max(em.life[0], em.life[1], 0.1);
      const maxSpd = Math.max(Math.abs(em.speed[0]), Math.abs(em.speed[1]), 0) * maxEs;
      // Planet sheets are hundreds of metres wide, even with a point emitter.
      const planet = S.levelId === SHIP_LEVEL && em.n?.startsWith("P_fxmap_base01_lv001_planetcorrode_");
      const extent = planet ? maxEs * Math.max(...em.size.flat()) * Math.hypot(...(em.meshSizes?.[0] || [1, 1])) / 2 : 0;
      const emRad = shExt + maxSpd * maxLife + extent + 10.0;

      const cdx = ewx - eye[0], cdy = ewy - eye[1], cdz = ewz - eye[2];
      const distSq = cdx * cdx + cdy * cdy + cdz * cdz;
      // FBDynamicSceneEffect rows carry their own streaming distance; ParticleSystems inside
      // FBDynamicSceneModel prefabs (e.g. the sky pyramid's orbiting rocks) stream with their model.
      const cullDist = em.dis > 5 ? Math.max(em.dis * 1.4, 240) : (em.fx ? (emRad > 75 ? 4800 : 400) : 6000);
      const limitR = (planet ? 6000 : cullDist) + emRad;
      if (distSq > limitR * limitR) continue;
      if (planes) {
        let inside = true;
        for (const p of planes) {
          if (p[0] * ewx + p[1] * ewy + p[2] * ewz + p[3] < -emRad) { inside = false; break; }
        }
        if (!inside) continue;
      }

      let meshObj = null;
      if (em.rm === 4) {
        if (!em.meshes || !em.meshes.length) continue;
        meshObj = requestMesh(em.meshes[0]);
        for (let mi = 1; mi < em.meshes.length; mi += 1) requestMesh(em.meshes[mi]);
        if (!meshObj || meshObj.state !== "ready") {
          anyActive = true;
          continue;
        }
      }

      const bursts = em.bursts || [];
      let burstTotal = 0;
      for (let bi = 0; bi < bursts.length; bi += 1) burstTotal += (bursts[bi][1] || 0) * (bursts[bi][2] || 1);
      const avgLife = (em.life[0] + em.life[1]) * 0.5;
      const rateTotal = Math.ceil((em.rate || 0) * avgLife);
      const totalSlots = Math.min(em.maxP || 64, 160, Math.max(burstTotal + rateTotal, 1));
      if (totalSlots <= 0) continue;

      if (quad.matData.length < totalSlots * 16) {
        quad.matData = new Float32Array(totalSlots * 16);
        quad.custData = new Float32Array(totalSlots * 4);
        quad.sheetData = new Float32Array(totalSlots * 4);
      }
      const matBuf = quad.matData;
      const custBuf = quad.custData;
      const sheetBuf = quad.sheetData;
      const hasShRot = Boolean(sh.rot && (sh.rot[0] !== 0 || sh.rot[1] !== 0 || sh.rot[2] !== 0));
      if (hasShRot) {
        const d2r = Math.PI / 180;
        eulerRadToMat3(sh.rot[0] * d2r, sh.rot[1] * d2r, sh.rot[2] * d2r, shR);
      }

      const ring = em.ring || 0;
      const simTime = timeSec * (em.simulationSpeed ?? 1);
      // UVModule sheets (`_Sub` textures) apply to quads and meshes alike, alongside CustomDataModule streams.
      const hasFlipbook = Boolean(em.uvSheet && (em.uvSheet[0] > 1 || em.uvSheet[1] > 1));
      const hasCustom = Boolean(em.custom1 && em.custom1.length);
      const pMode = em.rm === 4 ? 2 : 1;
      const pivot = em.pivot || [0, 0, 0];
      const mSize0 = (em.meshSizes && em.meshSizes[0]) || [1, 1, 1];
      let liveCount = 0;

      for (let i = 0; i < totalSlots; i += 1) {
        const seedBase = (emIdx * 4099 + i * 131) | 0;
        const rLife = hash01(seedBase + 1);
        const life = Math.max(0.05, em.life[0] + (em.life[1] - em.life[0]) * rLife);
        let ageSec = 0;
        let uAge = 0;
        if (ring === 2 && !em.loop && burstTotal === 1 && !rateTotal) {
          // LoopUntilReplaced keeps the particle alive between emissions.
          // Cycle the lifetime curves, integrating rotation without a seam.
          ageSec = Math.max(0, simTime - bursts[0][0]);
          uAge = (ageSec % life) / life;
        } else if (ring && em.loop && em.maxP === 1 && burstTotal === 1 && !rateTotal && em.dur > 0) {
          // A single-slot burst replaces its predecessor every cycle even
          // when lifetime exceeds duration (e.g. the planet's polar sheets).
          ageSec = ((simTime - bursts[0][0]) % em.dur + em.dur) % em.dur;
          uAge = Math.min(1, ageSec / life);
        } else if (ring === 1 && !em.loop) {
          const born = i < burstTotal ? bursts[0][0] : (i - burstTotal) / Math.max(em.rate, 1e-5);
          if (simTime < born) continue;
          ageSec = Math.min(life, simTime - born);
          uAge = ageSec / life;
        } else {
          const isBurstSlot = i < burstTotal;
          const cycleDur = em.loop
            ? Math.max(life, em.dur || life, 0.2)
            : Math.max(em.dur || 2.0, life + 0.35);
          const birthOff = isBurstSlot
            ? (bursts[0] ? bursts[0][0] : 0) + hash01(seedBase + 2) * 0.08
            : ((i - burstTotal + hash01(seedBase + 2) * 0.85) / Math.max(1, totalSlots - burstTotal)) * cycleDur;
          const cycT = (((simTime - birthOff) % cycleDur) + cycleDur) % cycleDur;
          if (cycT >= life) continue;
          ageSec = cycT;
          uAge = cycT / life;
        }

        // Initial shape position & emission direction in Unity local space
        let px = 0, py = 0, pz = 0;
        let dx = 0, dy = 0, dz = 1;
        if (sh.on) {
          const stype = sh.type || 0;
          const rA = hash01(seedBase + 3), rB = hash01(seedBase + 4), rC = hash01(seedBase + 5);
          const arcRad = ((sh.arc ?? 360) * Math.PI) / 180;
          const th = Math.min(1, Math.max(0, sh.th ?? 1));
          const rad = sh.r ?? 1;
          if (stype === 5 || stype === 15 || stype === 16) {
            // Box
            px = (rA - 0.5) * shS0;
            py = (rB - 0.5) * shS1;
            pz = (rC - 0.5) * shS2;
            dx = 0; dy = 0; dz = 1;
          } else if (stype === 0 || stype === 2) {
            // Sphere / Hemisphere
            const phi = rA * arcRad;
            let cosT = stype === 2 ? rB : (rB * 2 - 1);
            const sinT = Math.sqrt(Math.max(0, 1 - cosT * cosT));
            dx = Math.cos(phi) * sinT;
            dy = Math.sin(phi) * sinT;
            dz = cosT;
            if (stype === 2 && dz < 0) dz = -dz;
            const rr = rad * Math.cbrt(1 - th + th * rC);
            px = dx * rr * shS0;
            py = dy * rr * shS1;
            pz = dz * rr * shS2;
          } else if (stype === 10 || stype === 17) {
            // Circle / Donut
            const phi = rA * arcRad;
            const cPhi = Math.cos(phi), sPhi = Math.sin(phi);
            const rr = stype === 17 ? rad + (rC - 0.5) * 2 * (sh.dr || 0.2) : rad * Math.sqrt(1 - th + th * rC);
            px = cPhi * rr * shS0;
            py = sPhi * rr * shS1;
            pz = stype === 17 ? Math.sin(rB * Math.PI * 2) * (sh.dr || 0.2) * shS2 : 0;
            dx = cPhi; dy = sPhi; dz = 0;
          } else {
            // Cone (4) / ConeVolume (8) / fallback
            const phi = rA * arcRad;
            const cPhi = Math.cos(phi), sPhi = Math.sin(phi);
            const diskR = Math.sqrt(1 - th + th * rB);
            const tanA = Math.tan(((sh.ang ?? 25) * Math.PI) / 180);
            const zFrac = stype === 8 ? rC : 0;
            const curR = rad * diskR + zFrac * tanA * shS2;
            px = cPhi * curR * shS0;
            py = sPhi * curR * shS1;
            pz = zFrac * shS2;
            dx = cPhi * diskR * tanA;
            dy = sPhi * diskR * tanA;
            dz = 1;
            const dl = Math.hypot(dx, dy, dz) || 1;
            dx /= dl; dy /= dl; dz /= dl;
          }
          if (sh.randDir > 0) {
            const rp = hash01(seedBase + 6) * Math.PI * 2;
            const rz = hash01(seedBase + 7) * 2 - 1;
            const rs = Math.sqrt(Math.max(0, 1 - rz * rz));
            dx = dx + (Math.cos(rp) * rs - dx) * sh.randDir;
            dy = dy + (Math.sin(rp) * rs - dy) * sh.randDir;
            dz = dz + (rz - dz) * sh.randDir;
            const dl = Math.hypot(dx, dy, dz) || 1;
            dx /= dl; dy /= dl; dz /= dl;
          }
          if (hasShRot) {
            const rpx = shR[0] * px + shR[3] * py + shR[6] * pz;
            const rpy = shR[1] * px + shR[4] * py + shR[7] * pz;
            const rpz = shR[2] * px + shR[5] * py + shR[8] * pz;
            px = rpx; py = rpy; pz = rpz;
            const rdx = shR[0] * dx + shR[3] * dy + shR[6] * dz;
            const rdy = shR[1] * dx + shR[4] * dy + shR[7] * dz;
            const rdz = shR[2] * dx + shR[5] * dy + shR[8] * dz;
            dx = rdx; dy = rdy; dz = rdz;
          }
          if (sh.pos) {
            px += sh.pos[0]; py += sh.pos[1]; pz += sh.pos[2];
          }
        }

        // Closed-form motion in Unity space -> Viewer space (-X, Y, Z)
        const spd = em.speed[0] + (em.speed[1] - em.speed[0]) * hash01(seedBase + 8);
        const grav = em.grav[0] + (em.grav[1] - em.grav[0]) * hash01(seedBase + 9);
        const velOL = em.velOL;
        const spdMod = velOL ? (velOL.spdMod ?? 1.0) : 1.0;
        const moveAge = ring === 1 && spd === 0 && grav === 0 && !velOL ? 0.0 : ageSec * spdMod;

        let lvx = dx * spd;
        let lvy = dy * spd;
        let lvz = dz * spd;
        let wvx = 0, wvy = 0, wvz = 0;
        if (velOL && velOL.v) {
          const vv = velOL.v;
          const rvx = hash01(seedBase + 10), rvy = hash01(seedBase + 11), rvz = hash01(seedBase + 12);
          const steps = velOL.steps;
          // The position calculation below multiplies by elapsed time, so
          // supply average velocity for stepped axes only.
          const ox = steps?.[0]?.length ? steppedTravel(steps[0], uAge, 1) / Math.max(uAge, 1e-6) : vv[0] + (vv[1] - vv[0]) * rvx;
          const oy = steps?.[1]?.length ? steppedTravel(steps[1], uAge, 1) / Math.max(uAge, 1e-6) : vv[2] + (vv[3] - vv[2]) * rvy;
          const oz = steps?.[2]?.length ? steppedTravel(steps[2], uAge, 1) / Math.max(uAge, 1e-6) : vv[4] + (vv[5] - vv[4]) * rvz;
          if (!velOL.world && velOL.orbitalZ) {
            const [lo, hi] = velOL.orbitalZ;
            const angle = (lo + (hi - lo) * hash01(seedBase + 30)) * moveAge;
            const cos = Math.cos(angle), sin = Math.sin(angle);
            const x = px * cos - py * sin;
            py = px * sin + py * cos;
            px = x;
          }
          if (velOL.world) { wvx += ox; wvy += oy; wvz += oz; }
          else { lvx += ox; lvy += oy; lvz += oz; }
        }
        const lx = px + lvx * moveAge;
        const ly = py + lvy * moveAge;
        const lz = pz + lvz * moveAge;

        const ux = uM[0] * lx + uM[3] * ly + uM[6] * lz + uM[9] + wvx * moveAge;
        const uy = uM[1] * lx + uM[4] * ly + uM[7] * lz + uM[10] + wvy * moveAge - 0.5 * 9.81 * grav * moveAge * moveAge;
        const uz = uM[2] * lx + uM[5] * ly + uM[8] * lz + uM[11] + wvz * moveAge;
        const vux = (uM[0] * lvx + uM[3] * lvy + uM[6] * lvz + wvx) * spdMod;
        const vuy = (uM[1] * lvx + uM[4] * lvy + uM[7] * lvz + wvy - 9.81 * grav * moveAge) * spdMod;
        const vuz = (uM[2] * lvx + uM[5] * lvy + uM[8] * lvz + wvz) * spdMod;

        const wx = -ux, wy = uy, wz = uz;
        const vwx = -vux, vwy = vuy, vwz = vuz;

        // Color = startColor * colOL(uAge)
        const rCol = hash01(seedBase + 13);
        const sc0 = em.startColor[0], sc1 = em.startColor[1];
        let cr = sc0[0] + (sc1[0] - sc0[0]) * rCol;
        let cg = sc0[1] + (sc1[1] - sc0[1]) * rCol;
        let cb = sc0[2] + (sc1[2] - sc0[2]) * rCol;
        let ca = sc0[3] + (sc1[3] - sc0[3]) * rCol;
        if (em.colOL) {
          evalGradLut5Pair(em.colOL, uAge, hash01(seedBase + 14), colTmp);
          cr *= colTmp[0]; cg *= colTmp[1]; cb *= colTmp[2]; ca *= colTmp[3];
        }
        if (isVfxMat && ca <= 0.002) continue;

        // Size = startSize * sizeOL(uAge)
        const rSz = hash01(seedBase + 15);
        let sx = 1, sy = 1, sz = 1;
        if (em.size3D) {
          sx = em.size[0][0] + (em.size[0][1] - em.size[0][0]) * rSz;
          sy = em.size[1][0] + (em.size[1][1] - em.size[1][0]) * hash01(seedBase + 16);
          sz = em.size[2][0] + (em.size[2][1] - em.size[2][0]) * hash01(seedBase + 17);
        } else {
          sx = sy = sz = em.size[0] + (em.size[1] - em.size[0]) * rSz;
        }
        if (em.sizeOL3D) {
          sx *= evalLut5Pair(em.sizeOL3D[0], uAge, rSz);
          sy *= evalLut5Pair(em.sizeOL3D[1], uAge, rSz);
          sz *= evalLut5Pair(em.sizeOL3D[2], uAge, rSz);
        } else if (em.sizeOL) {
          const sm = evalLut5Pair(em.sizeOL, uAge, rSz);
          sx *= sm; sy *= sm; sz *= sm;
        }
        if (Math.max(Math.abs(sx), Math.abs(sy), Math.abs(sz)) <= 1e-4) continue;

        // Rotation = startRot + rotOL * ageSec
        let rx = 0, ry = 0, rz = 0;
        const rRot = hash01(seedBase + 18);
        if (em.rot3D) {
          rx = em.rot[0][0] + (em.rot[0][1] - em.rot[0][0]) * rRot;
          ry = em.rot[1][0] + (em.rot[1][1] - em.rot[1][0]) * hash01(seedBase + 19);
          rz = em.rot[2][0] + (em.rot[2][1] - em.rot[2][0]) * hash01(seedBase + 20);
        } else {
          rz = em.rot[0] + (em.rot[1] - em.rot[0]) * rRot;
        }
        if (em.rotOL) {
          const ol = em.rotOL;
          rx += (ol[0] + (ol[1] - ol[0]) * rRot) * ageSec;
          ry += (ol[2] + (ol[3] - ol[2]) * hash01(seedBase + 21)) * ageSec;
          rz += (ol[4] + (ol[5] - ol[4]) * hash01(seedBase + 22)) * ageSec;
        }

        const o = liveCount * 16;
        if (em.rm === 4) {
          // 3D Mesh particle: build Unity matrix R * S + T, then mirror S * M_u * S into OBJ Viewer space
          const isShipLineBox = Boolean(em.n && /ship_line_06:box0[12]/i.test(em.n));
          if (isShipLineBox) { rx = 0; ry = 0; rz = 0; }
          eulerRadToMat3(rx, ry, rz, m3a);
          if (em.align === 2 && em.uRot) {
            // Local: particle rotation relative to the emitter Transform
            mulMat3(em.uRot, m3a, m3b);
          } else if (em.align === 0 || em.align === 3) {
            // View / Facing: mesh axes follow the camera (Unity space = viewer space with X negated)
            camU3[0] = -camR[0]; camU3[1] = camR[1]; camU3[2] = camR[2];
            camU3[3] = -camU[0]; camU3[4] = camU[1]; camU3[5] = camU[2];
            camU3[6] = -camF[0]; camU3[7] = camF[1]; camU3[8] = camF[2];
            mulMat3(camU3, m3a, m3b);
          } else {
            m3b.set(m3a);
          }
          let msx = sx * es[0], msy = sy * es[1], msz = sz * es[2];
          // PRESENTATION ONLY, not evidence: the beam reshape and eye blink below are hand-tuned
          // visual approximations, not recovered effect parameters.
          // OMV Dijiang conveyor data beams: slender vertical glowing light strips rather than chunky cubes
          if (isShipLineBox) {
            msx *= 0.24;
            msy *= 0.24;
            msz *= 3.2;
          }
          // Warning robot glowing oval eyes: match fuller in-game oval proportion + periodic subtle blink
          if (em.n && em.n.includes("eye_normal_blink")) {
            msx *= 1.48;
            const bCycle = (timeSec + ((em.uMat ? Math.abs(em.uMat[9] * 0.37) : 0) % 3.5)) % 4.4;
            if (bCycle > 4.24) {
              const uB = (bCycle - 4.24) / 0.16;
              msy *= 1.0 - 0.92 * Math.sin(uB * Math.PI);
            }
            S.hasActiveAnim = true;
          }
          const pvx = pivot[0] * msx * mSize0[0];
          const pvy = pivot[1] * msy * mSize0[1];
          const pvz = pivot[2] * msz * mSize0[2];
          const tux = ux + m3b[0] * pvx + m3b[3] * pvy + m3b[6] * pvz;
          const tuy = uy + m3b[1] * pvx + m3b[4] * pvy + m3b[7] * pvz;
          const tuz = uz + m3b[2] * pvx + m3b[5] * pvy + m3b[8] * pvz;
          // Mirrored S * M_u * S: negate [1], [2], [4], [8], [12]
          matBuf[o] = m3b[0] * msx;
          matBuf[o + 1] = -m3b[1] * msx;
          matBuf[o + 2] = -m3b[2] * msx;
          matBuf[o + 3] = isVfxMat ? cr : 0;
          matBuf[o + 4] = -m3b[3] * msy;
          matBuf[o + 5] = m3b[4] * msy;
          matBuf[o + 6] = m3b[5] * msy;
          matBuf[o + 7] = isVfxMat ? cg : 0;
          matBuf[o + 8] = -m3b[6] * msz;
          matBuf[o + 9] = m3b[7] * msz;
          matBuf[o + 10] = m3b[8] * msz;
          matBuf[o + 11] = isVfxMat ? cb : 0;
          matBuf[o + 12] = -tux;
          matBuf[o + 13] = tuy;
          matBuf[o + 14] = tuz;
          matBuf[o + 15] = isVfxMat ? ca : 1;
        } else {
          // Quad particle (0: billboard, 1: stretched, 2: horizontal, 3: vertical)
          let qsx = sx * es[0], qsy = sy * es[1];
          const viewDepth = (wx - eye[0]) * camF[0] + (wy - eye[1]) * camF[1] + (wz - eye[2]) * camF[2];
          if (viewDepth <= 0.25) continue;
          const vpWidthM = 2.0 * tanHalfFov * aspect * viewDepth;
          const bigSide = Math.max(Math.abs(qsx), Math.abs(qsy));
          if (em.maxSz > 0 && bigSide > em.maxSz * vpWidthM) {
            const kMax = (em.maxSz * vpWidthM) / bigSide;
            qsx *= kMax; qsy *= kMax;
          }
          if (em.minSz > 0 && bigSide < em.minSz * vpWidthM) {
            const kMin = (em.minSz * vpWidthM) / Math.max(bigSide, 1e-5);
            qsx *= kMin; qsy *= kMin;
          }

          let c0x = 1, c0y = 0, c0z = 0;
          let c1x = 0, c1y = 1, c1z = 0;
          let c2x = -camF[0], c2y = -camF[1], c2z = -camF[2];
          if (em.rm === 1) {
            const vMag = Math.hypot(vwx, vwy, vwz);
            if (vMag > 1e-3) {
              const uxV = vwx / vMag, uyV = vwy / vMag, uzV = vwz / vMag;
              // Sideways = normalize(toCam x vel)
              let rxV = c2y * uzV - c2z * uyV;
              let ryV = c2z * uxV - c2x * uzV;
              let rzV = c2x * uyV - c2y * uxV;
              const rLen = Math.hypot(rxV, ryV, rzV);
              if (rLen > 1e-4) {
                rxV /= rLen; ryV /= rLen; rzV /= rLen;
                const stretchLen = qsy * (em.lenScale ?? 2.0) + vMag * (em.velScale ?? 0.0);
                c0x = -uxV * stretchLen; c0y = -uyV * stretchLen; c0z = -uzV * stretchLen;
                c1x = rxV * qsx; c1y = ryV * qsx; c1z = rzV * qsx;
              } else {
                c0x = camR[0] * qsx; c0y = camR[1] * qsx; c0z = camR[2] * qsx;
                c1x = camU[0] * qsy; c1y = camU[1] * qsy; c1z = camU[2] * qsy;
              }
            } else {
              c0x = camR[0] * qsx; c0y = camR[1] * qsx; c0z = camR[2] * qsx;
              c1x = camU[0] * qsy; c1y = camU[1] * qsy; c1z = camU[2] * qsy;
            }
          } else if (em.rm === 2) {
            // Horizontal quad in XZ plane
            const czR = Math.cos(rz), szR = Math.sin(rz);
            c0x = czR * qsx; c0y = 0; c0z = -szR * qsx;
            c1x = szR * qsy; c1y = 0; c1z = czR * qsy;
            c2x = 0; c2y = 1; c2z = 0;
          } else if (em.rm === 3) {
            // Vertical billboard locked to world Y
            let hx = eye[0] - wx, hz = eye[2] - wz;
            const hl = Math.hypot(hx, hz) || 1;
            hx /= hl; hz /= hl;
            c0x = hz * qsx; c0y = 0; c0z = -hx * qsx;
            c1x = 0; c1y = qsy; c1z = 0;
            c2x = hx; c2y = 0; c2z = hz;
          } else if (em.align === 2 && em.uRot) {
            // Local billboards rotate with the emitter. Reflect the Unity
            // basis in X once, since this quad is generated in the viewer.
            eulerRadToMat3(rx, ry, -rz, m3a);
            mulMat3(em.uRot, m3a, m3b);
            c0x = -m3b[0] * qsx; c0y = m3b[1] * qsx; c0z = m3b[2] * qsx;
            c1x = -m3b[3] * qsy; c1y = m3b[4] * qsy; c1z = m3b[5] * qsy;
            c2x = m3b[6]; c2y = -m3b[7]; c2z = -m3b[8];
          } else {
            // Standard camera-facing billboard; clockwise Z rotation on front face
            const czR = Math.cos(-rz), szR = Math.sin(-rz);
            c0x = (camR[0] * czR + camU[0] * szR) * qsx;
            c0y = (camR[1] * czR + camU[1] * szR) * qsx;
            c0z = (camR[2] * czR + camU[2] * szR) * qsx;
            c1x = (-camR[0] * szR + camU[0] * czR) * qsy;
            c1y = (-camR[1] * szR + camU[1] * czR) * qsy;
            c1z = (-camR[2] * szR + camU[2] * czR) * qsy;
          }
          matBuf[o] = c0x; matBuf[o + 1] = c0y; matBuf[o + 2] = c0z; matBuf[o + 3] = cr;
          matBuf[o + 4] = c1x; matBuf[o + 5] = c1y; matBuf[o + 6] = c1z; matBuf[o + 7] = cg;
          matBuf[o + 8] = c2x; matBuf[o + 9] = c2y; matBuf[o + 10] = c2z; matBuf[o + 11] = cb;
          matBuf[o + 12] = wx + c0x * pivot[0] + c1x * pivot[1];
          matBuf[o + 13] = wy + c0y * pivot[0] + c1y * pivot[1];
          matBuf[o + 14] = wz + c0z * pivot[0] + c1z * pivot[1];
          matBuf[o + 15] = ca;
        }

        const co = liveCount * 4;
        if (hasFlipbook) {
          const [tx, ty, cycles] = em.uvSheet;
          const invX = 1 / tx, invY = 1 / ty;
          // whole-sheet animation (frameOverTime linear, `cycles` loops per lifetime)
          const totalFrames = tx * ty;
          const progress = em.frameOL ? evalLut5Pair(em.frameOL, uAge, hash01(seedBase + 29)) : uAge;
          const frameIdx = Math.min(totalFrames - 1, Math.floor(((progress * cycles) % 1.0) * totalFrames));
          const colIdx = frameIdx % tx;
          const rowTop = Math.floor(frameIdx / tx);
          sheetBuf[co] = invX;
          sheetBuf[co + 1] = invY;
          sheetBuf[co + 2] = colIdx * invX;
          sheetBuf[co + 3] = (ty - 1 - rowTop) * invY;
        } else {
          sheetBuf[co] = 1; sheetBuf[co + 1] = 1; sheetBuf[co + 2] = 0; sheetBuf[co + 3] = 0;
        }
        if (hasCustom) {
          const c1 = em.custom1;
          for (let ci = 0; ci < 4; ci += 1) {
            custBuf[co + ci] = ci < c1.length ? evalLut5Pair(c1[ci], uAge, hash01(seedBase + 25 + ci)) : 0;
          }
        } else {
          custBuf[co] = 0; custBuf[co + 1] = 0; custBuf[co + 2] = 0; custBuf[co + 3] = 0;
        }

        liveCount += 1;
      }

      if (!liveCount) continue;
      anyActive = true;

      if (isVfxMat) {
        enterVfx();
        const ok = bindVfxMaterial(ctx, mat, false, pMode, timeSec, view, proj, w, h);
        if (!ok) continue;
        gl.uniform1i(ctx.vfx.u.uSheet, hasFlipbook ? 1 : 0);
        if (em.rm === 4 && meshObj) {
          // Spread particles across all ready variant meshes (e.g. 4 distinct rock shard OBJs on skypyramid)
          const readyMeshes = [meshObj];
          if (em.meshes && em.meshes.length > 1) {
            for (let mi = 1; mi < em.meshes.length; mi += 1) {
              const mo = requestMesh(em.meshes[mi]);
              if (mo && mo.state === "ready") readyMeshes.push(mo);
            }
          }
          const mCount = readyMeshes.length;
          const perParticle = hasFlipbook || hasCustom;
          for (let vIdx = 0; vIdx < mCount; vIdx += 1) {
            const curMesh = readyMeshes[vIdx];
            const startI = Math.floor((vIdx * liveCount) / mCount);
            const endI = Math.floor(((vIdx + 1) * liveCount) / mCount);
            const sliceN = endI - startI;
            if (sliceN <= 0) continue;
            gl.bindVertexArray(curMesh.vao);
            gl.disableVertexAttribArray(7);
            gl.disableVertexAttribArray(8);
            gl.bindBuffer(gl.ARRAY_BUFFER, curMesh.instanceBuffer);
            for (let k = 0; k < 4; k += 1) gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, k * 16);
            gl.bufferData(gl.ARRAY_BUFFER, matBuf.subarray(startI * 16, endI * 16), gl.DYNAMIC_DRAW);
            const batches = perParticle ? sliceN : 1;
            for (let pi = 0; pi < batches; pi += 1) {
              const co = (startI + pi) * 4;
              gl.vertexAttrib4f(7, custBuf[co], custBuf[co + 1], custBuf[co + 2], custBuf[co + 3]);
              gl.vertexAttrib4f(8, sheetBuf[co], sheetBuf[co + 1], sheetBuf[co + 2], sheetBuf[co + 3]);
              if (perParticle) {
                for (let k = 0; k < 4; k += 1) gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, pi * 64 + k * 16);
              }
              const n = perParticle ? 1 : sliceN;
              for (const sub of curMesh.submeshes) {
                if (!sub.count) continue;
                gl.drawElementsInstanced(gl.TRIANGLES, sub.count, curMesh.indexType, sub.start * curMesh.indexBytes, n);
                S.stats.drawn += n;
                S.stats.triangles += (sub.count / 3) * n;
              }
            }
          }
          gl.vertexAttrib4f(8, 1, 1, 0, 0);
        } else {
          gl.bindVertexArray(quad.vao);
          gl.bindBuffer(gl.ARRAY_BUFFER, quad.instBuf);
          gl.bufferData(gl.ARRAY_BUFFER, matBuf.subarray(0, liveCount * 16), gl.DYNAMIC_DRAW);
          gl.bindBuffer(gl.ARRAY_BUFFER, quad.custBuf);
          gl.bufferData(gl.ARRAY_BUFFER, custBuf.subarray(0, liveCount * 4), gl.DYNAMIC_DRAW);
          gl.bindBuffer(gl.ARRAY_BUFFER, quad.sheetBuf);
          gl.bufferData(gl.ARRAY_BUFFER, sheetBuf.subarray(0, liveCount * 4), gl.DYNAMIC_DRAW);
          gl.drawElementsInstanced(gl.TRIANGLES, 6, gl.UNSIGNED_SHORT, 0, liveCount);
          S.stats.drawn += liveCount;
          S.stats.triangles += 2 * liveCount;
        }
      } else if (em.rm === 4 && meshObj) {
        // Non-VFX mesh particles: preserve alphaTest clipping when authored; only solid opaque rocks drop clip.
        enterLit();
        const solidMat = mat.blend === "opaque"
          ? (mat._solidParticle || (mat._solidParticle = { ...mat, blend: "opaque", clip: undefined }))
          : mat;
        bindMaterial(ctx, solidMat, { meshIdx: em.meshes[0], lod: 0, mirrored: false }, meshObj);
        gl.bindVertexArray(meshObj.vao);
        gl.bindBuffer(gl.ARRAY_BUFFER, meshObj.instanceBuffer);
        for (let k = 0; k < 4; k += 1) gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, k * 16);
        gl.bufferData(gl.ARRAY_BUFFER, matBuf.subarray(0, liveCount * 16), gl.DYNAMIC_DRAW);
        for (const sub of meshObj.submeshes) {
          if (!sub.count) continue;
          gl.drawElementsInstanced(gl.TRIANGLES, sub.count, meshObj.indexType, sub.start * meshObj.indexBytes, liveCount);
          S.stats.drawn += liveCount;
          S.stats.triangles += (sub.count / 3) * liveCount;
        }
      }
    }

    if (inVfxProg) {
      gl.useProgram(ctx.program);
      if (ctx.hdrActive && ctx.hdr) gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1]);
      ctx.boundMat = null;
    }
    return anyActive;
  }

  function bindActiveLocalLights(ctx, planes) {
    const { gl, u } = ctx;
    const lights = S.localLights;
    if (!lights || !lights.length || S.mode !== "shaded") {
      gl.uniform1i(u.uLightCount, 0);
      return;
    }
    const eye = S.camera.pos;
    const dynFlags = S.dynControlsActive;
    const hasLevelStates = Boolean(S.level && S.level.sceneStates && S.level.sceneStates.length);
    const activeStates = hasLevelStates ? S.streamWindow?.activeSet : null;
    const candidates = S.lightCandScratch || (S.lightCandScratch = []);
    candidates.length = 0;

    for (let i = 0; i < lights.length; i += 1) {
      const l = lights[i];
      if (l.dc !== undefined && l.dc >= 0 && dynFlags && !dynFlags[l.dc]) continue;
      if (l.st && l.st.length && activeStates && !l.st.some((s) => activeStates.has(Number(s)))) continue;
      const p = l.p;
      const dx = p[0] - eye[0], dy = p[1] - eye[1], dz = p[2] - eye[2];
      const distSq = dx * dx + dy * dy + dz * dz;
      let fade = 1.0;
      if (l.df) {
        const falloff2 = l.df[0] * l.df[0];
        const culling2 = l.df[1] * l.df[1];
        if (distSq >= culling2) continue;
        if (distSq > falloff2 && culling2 > falloff2) {
          fade = (culling2 - distSq) / (culling2 - falloff2);
        }
      }
      const r = l.r;
      let sx = p[0], sy = p[1], sz = p[2], sr = r + (l.tl || 0) * 0.5;
      if (l.k === 0 && l.ang) {
        const cosHalf = Math.cos((l.ang[0] * Math.PI) / 360);
        if (cosHalf > 0.5) {
          const half = r * 0.5;
          sx = p[0] + l.d[0] * half;
          sy = p[1] + l.d[1] * half;
          sz = p[2] + l.d[2] * half;
          sr = r * Math.sqrt(1.25 - cosHalf);
        }
      }
      if (planes) {
        let inside = true;
        for (const pl of planes) {
          if (pl[0] * sx + pl[1] * sy + pl[2] * sz + pl[3] < -sr) { inside = false; break; }
        }
        if (!inside) continue;
      }
      const dist = Math.sqrt(distSq);
      const score = Math.max(0, dist - r * 0.35) / Math.max(r, 0.5) - (l.pr || 0) * 0.02;
      candidates.push({ l, fade, score, distSq });
    }

    if (!candidates.length) {
      gl.uniform1i(u.uLightCount, 0);
      return;
    }
    candidates.sort((a, b) => a.score - b.score || a.distSq - b.distSq);
    const count = Math.min(candidates.length, MAX_SHADER_LOCAL_LIGHTS);
    const scratch = S.lightUniformScratch || (S.lightUniformScratch = {
      pos: new Float32Array(MAX_SHADER_LOCAL_LIGHTS * 4),
      col: new Float32Array(MAX_SHADER_LOCAL_LIGHTS * 4),
      dir: new Float32Array(MAX_SHADER_LOCAL_LIGHTS * 4),
      prm: new Float32Array(MAX_SHADER_LOCAL_LIGHTS * 4),
      ext: new Float32Array(MAX_SHADER_LOCAL_LIGHTS * 4),
      bx0: new Float32Array(MAX_SHADER_LOCAL_LIGHTS * 4),
      bx1: new Float32Array(MAX_SHADER_LOCAL_LIGHTS * 4),
      bx2: new Float32Array(MAX_SHADER_LOCAL_LIGHTS * 4),
    });
    for (let i = 0; i < count; i += 1) {
      const { l, fade } = candidates[i];
      const o = i * 4;
      const spot = l.k === 0;
      const outer = spot && l.ang ? l.ang[0] : 0;
      const inner = spot && l.ang ? Math.min(l.ang[1], outer) : 0;
      const cosOuter = spot ? Math.cos((outer * Math.PI) / 360) : 0;
      const cosInner = spot ? Math.cos((inner * Math.PI) / 360) : 1;
      scratch.pos[o] = l.p[0];
      scratch.pos[o + 1] = l.p[1];
      scratch.pos[o + 2] = l.p[2];
      scratch.pos[o + 3] = 1 / Math.max(l.r, 1e-3);
      scratch.col[o] = l.c[0] * fade;
      scratch.col[o + 1] = l.c[1] * fade;
      scratch.col[o + 2] = l.c[2] * fade;
      scratch.col[o + 3] = spot ? 0 : 1;
      scratch.dir[o] = l.d[0];
      scratch.dir[o + 1] = l.d[1];
      scratch.dir[o + 2] = l.d[2];
      scratch.dir[o + 3] = cosOuter;
      scratch.prm[o] = 1 / Math.max(cosInner - cosOuter, 1e-4);
      scratch.prm[o + 1] = spot ? 0 : (l.tl || 0);
      scratch.prm[o + 2] = l.e ?? -1;
      scratch.prm[o + 3] = l.sr || 0;
      scratch.ext[o] = l.sp ?? 1;
      scratch.ext[o + 1] = l.vs ?? 1;
      const bx = l.bx;
      scratch.ext[o + 2] = bx ? (bx.t ?? 0) : 0;
      scratch.ext[o + 3] = bx ? 1 : 0;
      if (bx && bx.m && bx.m.length === 12) {
        scratch.bx0.set(bx.m.slice(0, 4), o);
        scratch.bx1.set(bx.m.slice(4, 8), o);
        scratch.bx2.set(bx.m.slice(8, 12), o);
      }
    }
    gl.uniform1i(u.uLightCount, count);
    gl.uniform4fv(u.uLightPos, scratch.pos, 0, count * 4);
    gl.uniform4fv(u.uLightCol, scratch.col, 0, count * 4);
    gl.uniform4fv(u.uLightDir, scratch.dir, 0, count * 4);
    gl.uniform4fv(u.uLightPrm, scratch.prm, 0, count * 4);
    gl.uniform4fv(u.uLightExt, scratch.ext, 0, count * 4);
    gl.uniform4fv(u.uLightBox0, scratch.bx0, 0, count * 4);
    gl.uniform4fv(u.uLightBox1, scratch.bx1, 0, count * 4);
    gl.uniform4fv(u.uLightBox2, scratch.bx2, 0, count * 4);
  }

  function render(signature, now, w, h) {
    const ctx = S.gl;
    const { gl, program, u } = ctx;
    const cam = S.camera;
    perfBegin(ctx);
    S.lastDraw = now;
    S.lastSignature = signature;
    if (S.dirty) S.contentGen = (S.contentGen || 0) + 1;
    S.dirty = false;
    S.shadowPending = false;
    const proj = perspective(activeFovRad(cam), w / h, 0.5, 12000);
    const view = viewMatrix(cam);
    const viewProj = multiply(proj, view);
    ctx.frameTimeSec = now * 0.001;
    ctx.frameView = view;
    ctx.frameProj = proj;
    ctx.frameW = w;
    ctx.frameH = h;
    const tSel = performance.now();
    S.selection = mainSelection(viewProj);
    S.hasActiveAnim = S.selection.hasAnim;
    S.perf.selectMs = performance.now() - tSel;
    stallNote("select", tSel);

    const shCfg = S.shadowCfg;
    const csmDisabled = Boolean(shCfg && (shCfg.override ?? 0) >= 0.995);
    S.stats.drawn = 0;
    S.stats.triangles = 0;
    const shadowsOn = Boolean(ctx.shadow) && S.mode === "shaded" && !csmDisabled;
    let layers = null;
    if (shadowsOn) {
      gl.useProgram(program);
      layers = shadowLayers(cam);
      const tSh = performance.now();
      renderShadows(ctx, layers);
      S.perf.shadowMs = performance.now() - tSh;
    }

    const hdr = ensureHdrTargets(ctx, w, h);
    ctx.hdrActive = Boolean(hdr) && S.mode === "shaded";
    ctx.opaqueDepthReady = false;
    const targetFbo = hdr ? hdr.fbo : null;
    gl.bindFramebuffer(gl.FRAMEBUFFER, targetFbo);
    gl.viewport(0, 0, w, h);
    gl.depthMask(true);
    if (hdr) {
      gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1]);
      gl.clearBufferfv(gl.COLOR, 0, [0, 0, 0, 1]);
      gl.clearBufferfv(gl.COLOR, 1, [0, 0, 0, 0]);
      gl.clear(gl.DEPTH_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);
      gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.NONE]);
    } else {
      gl.clearColor(0, 0, 0, 1);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);
    }
    // Sky
    // Mirrored scene batches can leave clockwise face culling active between frames.
    gl.disable(gl.CULL_FACE);
    gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.BLEND);
    gl.depthMask(false);
    gl.useProgram(ctx.sky.program);
    setEnvironment(ctx, ctx.sky.u);
    bindSkyCelestial(ctx);
    gl.uniform1f(ctx.sky.u.uRayPixelAngle, 2 / (Math.abs(proj[5]) * h));
    gl.uniformMatrix4fv(ctx.sky.u.uInvViewProj, false, invert(viewProj));
    gl.bindVertexArray(ctx.skyVao);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    if (hdr) gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1]);
    // Scene
    gl.enable(gl.DEPTH_TEST);
    gl.depthMask(true);
    gl.useProgram(program);
    setEnvironment(ctx, u);
    gl.uniformMatrix4fv(u.uProj, false, proj);
    gl.uniformMatrix4fv(u.uView, false, view);
    gl.uniform3f(u.uSceneDepthCfg, 0, proj[10], proj[14]);
    gl.uniform4f(u.uShadowCfg, shCfg ? (shCfg.strength ?? 1) : 1, shCfg ? (shCfg.override ?? 0) : 0, shCfg ? (shCfg.attenuation ?? 0) : 0, 0);
    const cs = S.cloudShadow;
    if (cs) {
      gl.uniform4f(u.uCloudShA, cs.center[0], cs.center[1], cs.center[2], cs.scale);
      gl.uniform4f(u.uCloudShB, cs.start, cs.end, cs.farScale, cs.alpha);
      gl.uniform3f(u.uCloudShProj, cs.projection[0], cs.projection[1], cs.projection[2]);
    } else {
      gl.uniform4f(u.uCloudShB, 100, 500, 1, 0);
    }
    bindActiveLocalLights(ctx, S.planes);
    if (S.sunIlluminance) {
      gl.uniform3f(u.uSunIlluminance, S.sunIlluminance[0], S.sunIlluminance[1], S.sunIlluminance[2]);
    } else {
      const e = SUN_LUX * PRE_EXPOSURE;
      gl.uniform3f(u.uSunIlluminance, SUN_COLOR[0] * e, SUN_COLOR[1] * e, SUN_COLOR[2] * e);
    }
    const lit = S.lighting;
    const shRaw = lit ? lit.skyAmbientSH : DEFAULT_SKY_SH;
    const kd = lit ? lit.indirectDiffuse : 1;
    gl.uniform3f(u.uSkyL0, ...[0, 9, 18].map((o) => shRaw[o] * kd));
    gl.uniform3f(u.uSkyL1, ...[0, 9, 18].map((o) => shRaw[o + 1] * kd));
    gl.uniform4fv(u.uSh, packShaderSh(shRaw, kd));
    gl.uniform4f(u.uIndirect, kd, lit ? lit.indirectSpecular : 1, S.sunSpecular ?? 1, 0);
    const rain = S.rain;
    if (rain) {
      gl.uniform4f(u.uWetA, rain.wetness, rain.basePorosity, rain.porosityFactor, rain.range);
      gl.uniform4f(u.uWetB, rain.farFactor, rain.farWetness, rain.baseWetness, rain.verticalWetness);
    } else {
      gl.uniform4f(u.uWetA, 0, 0, 0, 0);
    }
    // noclip derive.ts ivDefaultSh = shaderShL1(ivDefaultSH, skyDirectIntensity * kd): [u3, u1, u2, u0]
    const ivSh = lit && lit.ivDefaultSH ? lit.ivDefaultSH : shRaw;
    const ivK = (lit && lit.skyDirectIntensity != null ? lit.skyDirectIntensity : 1) * kd;
    const ivDef = S.ivDefScratch || (S.ivDefScratch = new Float32Array(12));
    for (let c = 0; c < 3; c += 1) {
      const o = c * 9;
      ivDef[c * 4] = ivSh[o + 3] * ivK;
      ivDef[c * 4 + 1] = ivSh[o + 1] * ivK;
      ivDef[c * 4 + 2] = ivSh[o + 2] * ivK;
      ivDef[c * 4 + 3] = ivSh[o] * ivK;
    }
    gl.uniform4fv(u.uIvDef, ivDef);
    ivDummies(gl);
    const iv = S.irradiance;
    updateTerrainHeightTex(gl, u);
    gl.uniform1i(u.uIvA, 6);
    gl.uniform1i(u.uIvB, 7);
    gl.activeTexture(gl.TEXTURE6);
    gl.bindTexture(gl.TEXTURE_3D, iv ? iv.a : S.ivDummyA);
    gl.activeTexture(gl.TEXTURE7);
    gl.bindTexture(gl.TEXTURE_3D, iv ? iv.b : S.ivDummyB);
    gl.activeTexture(gl.TEXTURE0);
    ivFineBind(gl, u);
    if (iv) {
      gl.uniform4f(u.uIvMin, iv.min[0], iv.min[1], iv.min[2], 1);
      gl.uniform4f(u.uIvDims, iv.dims[0], iv.dims[1], iv.dims[2], iv.spacing);
    } else {
      gl.uniform4f(u.uIvMin, 0, 0, 0, 0);
      gl.uniform4f(u.uIvDims, 1, 1, 1, 1);
    }
    gl.uniform1i(u.uMode, { shaded: 0, tier: 1, normals: 2, unlit: 3, lod: 4 }[S.mode] ?? 0);
    gl.uniform1i(u.uShadowPass, 0);
    gl.uniform1i(u.uShadowMap, 5);
    if (shadowsOn && layers) {
      gl.uniformMatrix4fv(u.uShadowMat0, false, layers[0].m);
      gl.uniformMatrix4fv(u.uShadowMat1, false, layers[1].m);
      gl.uniform4f(u.uShadowInfo, 1, layers[0].texel, layers[1].texel, SHADOW_FAR * 0.8);
      gl.activeTexture(gl.TEXTURE5);
      gl.bindTexture(gl.TEXTURE_2D, ctx.shadow.tex);
    } else {
      gl.uniform4f(u.uShadowInfo, 0, 0, 0, 0);
      if (ctx.shadow) {
        gl.activeTexture(gl.TEXTURE5);
        gl.bindTexture(gl.TEXTURE_2D, ctx.shadow.tex);
      }
    }
    gl.activeTexture(gl.TEXTURE0);
    ctx.boundMat = null;
    for (const batch of S.selection.opaque) drawItem(ctx, batch);
    drawTerrain(ctx);
    drawProps(ctx);
    drawNpcs(ctx);
    if (S.levelId === SHIP_LEVEL) updateCrewEvidence();
    if (hdr && S.mode === "shaded" && runOpaqueScreenSpacePass(ctx, hdr, view, proj, w, h)) {
      ctx.opaqueDepthReady = true;
      gl.useProgram(program);
      gl.uniform3f(u.uSceneDepthCfg, 1, proj[10], proj[14]);
    }
    drawWater(ctx);
    ctx.boundMat = null;
    // Merge sorted layers without rebuilding or resorting either list
    // every frame. For ties keep the existing mesh-before-particles order.
    const refractors = [];
    const blended = S.selection.blended;
    const particleLayers = S.particleLayers || [];
    let mi = 0, pi = 0;
    while (mi < blended.length || pi < particleLayers.length) {
      if (pi < particleLayers.length && (mi === blended.length || compareLayers(particleLayers[pi], blended[mi]) < 0)) {
        const active = drawSceneParticles(ctx, particleLayers[pi++].emitters, ctx.frameTimeSec, view, proj, w, h);
        S.hasActiveAnim ||= active;
        ctx.boundMat = null;
      } else {
        const item = blended[mi++];
        if (S.level.materials[item.matIdx]?.refraction) refractors.push(item);
        else drawItem(ctx, item);
      }
    }
    if (ctx.hdrActive && refractors.length) {
      // SSR has finished sampling this texture. Reuse level zero for a
      // feedback-free snapshot including translucent mesh and particle FX.
      gl.bindFramebuffer(gl.READ_FRAMEBUFFER, hdr.fbo);
      gl.readBuffer(gl.COLOR_ATTACHMENT0);
      gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, hdr.opaqueColorFbo);
      gl.blitFramebuffer(0, 0, w, h, 0, 0, w, h, gl.COLOR_BUFFER_BIT, gl.NEAREST);
      gl.bindFramebuffer(gl.FRAMEBUFFER, hdr.fbo);
      for (const item of refractors) drawItem(ctx, item);
    }
    ctx.opaqueDepthReady = false;
    gl.bindVertexArray(null);
    gl.depthMask(true);
    gl.disable(gl.BLEND);
    if (hdr) {
      runPostPipeline(ctx, hdr, viewProj, w, h);
    }
    drawStoryOverlay(ctx, viewProj, hdr ? hdr.depthTex : null);
    drawLaserBeams(ctx, viewProj, hdr ? hdr.depthTex : null);
    ctx.hdrActive = false;
    S.stats.hlod = S.selection.hlod;
    perfEnd(ctx);
    updateHud();
    updateShipFixtures(viewProj);
    update3dPins(viewProj);
  }

  const NPC_DATA_ROOT = "data/map_recovery/npc3d";
  const NPC_DATA_VER = "20261213-npc27";

  function sampleMount(out, offset, frames, cycle) {
    const f = cycle * (frames.length - 1);
    const j = Math.floor(f), a = frames[j], b = frames[j + 1] || a;
    for (let k = 0; k < 16; ++k) out[offset + k] = a[k] + (b[k] - a[k]) * (f - j);
  }

  function npcHeadAxes(out, world, yUp, pose, offset) {
    // The pose maps upright bind vertices to character space. Convert back
    // to the OBJ frame before applying placement, as in the skinning VS.
    // Unity renderer X is opposite the mesh's reflected X. Omit translation.
    for (let col = 0; col < 3; ++col) {
      const j = offset + 4 * col;
      const x = pose[j], y = yUp ? pose[j+1] : -pose[j+2], z = yUp ? pose[j+2] : pose[j+1];
      for (let i = 0; i < 3; ++i) {
        out[3*col+i] = (col === 0 ? -1 : 1) * (world[i]*x + world[4+i]*y + world[8+i]*z);
      }
    }
    return out;
  }
  const MAX_ACTIVE_NPCS = 64;
  const NPC_CULL_DIST = 145;

  // Camera-centred terrain heightfield for _TERRAIN_BLEND (viewer frame, one
  // texel per TERRAIN_HT_CELL metres), rebuilt when the camera crosses a
  // TERRAIN_HT_SNAP cell or terrain heights stream in. Each loaded heightfield
  // tile writes the texels it covers (leaf tiles over their base tile), with
  // the same bilinear read as sampleTerrainOnlyY.
  function updateTerrainHeightTex(gl, u) {
    let t = S.terrainHt;
    if (!t || t.gl !== gl) {
      const units = gl.getParameter(gl.MAX_COMBINED_TEXTURE_IMAGE_UNITS) || 0;
      const vsUnits = gl.getParameter(gl.MAX_VERTEX_TEXTURE_IMAGE_UNITS) || 0;
      const ok = units > TERRAIN_HT_UNIT && vsUnits > 0;
      let tex = null;
      if (ok) {
        tex = gl.createTexture();
        gl.activeTexture(gl.TEXTURE0 + TERRAIN_HT_UNIT);
        gl.bindTexture(gl.TEXTURE_2D, tex);
        gl.texStorage2D(gl.TEXTURE_2D, 1, gl.R32F, TERRAIN_HT_N, TERRAIN_HT_N);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        gl.activeTexture(gl.TEXTURE0);
      }
      t = S.terrainHt = { gl, ok, tex, key: "", valid: false, minX: 0, minZ: 0, data: new Float32Array(TERRAIN_HT_N * TERRAIN_HT_N) };
    }
    if (!t.ok) {
      gl.uniform4f(u.uTerrainHtRect, 0, 0, 1, 0);
      return;
    }
    const ver = S.terrainHeightVer || 0;
    const cam = S.camera.pos;
    const cx = Math.round(cam[0] / TERRAIN_HT_SNAP) * TERRAIN_HT_SNAP;
    const cz = Math.round(cam[2] / TERRAIN_HT_SNAP) * TERRAIN_HT_SNAP;
    const key = `${S.levelId}|${ver}|${cx}|${cz}`;
    if (ver > 0 && t.key !== key) {
      t.key = key;
      const N = TERRAIN_HT_N, cell = TERRAIN_HT_CELL;
      const minX = cx - (N * cell) / 2, minZ = cz - (N * cell) / 2;
      const data = t.data;
      data.fill(-1e4);
      let any = false;
      const writeTile = (tile) => {
        const x0 = tile.row.min[0], z0 = tile.row.min[1], sz = tile.tileSize;
        const n = tile.info.samples;
        // Unity x = -viewer x: texels whose centre lies in [x0, x0 + sz].
        const iLo = Math.max(0, Math.ceil((-(x0 + sz) - minX) / cell - 0.5));
        const iHi = Math.min(N - 1, Math.floor((-x0 - minX) / cell - 0.5));
        const jLo = Math.max(0, Math.ceil((z0 - minZ) / cell - 0.5));
        const jHi = Math.min(N - 1, Math.floor((z0 + sz - minZ) / cell - 0.5));
        if (iLo > iHi || jLo > jHi) return;
        const scale = tile.info.heightScale / 32768;
        const base = tile.info.baseHeight;
        const hs = tile.heights;
        for (let j = jLo; j <= jHi; j += 1) {
          const uz = minZ + (j + 0.5) * cell;
          const fz = Math.min(n - 1, Math.max(0, ((uz - z0) / sz) * (n - 1)));
          const j0 = Math.floor(fz), j1 = Math.min(n - 1, j0 + 1), tz = fz - j0;
          for (let i = iLo; i <= iHi; i += 1) {
            const ux = -(minX + (i + 0.5) * cell);
            const fx = Math.min(n - 1, Math.max(0, ((ux - x0) / sz) * (n - 1)));
            const i0 = Math.floor(fx), i1 = Math.min(n - 1, i0 + 1), tx = fx - i0;
            const y0 = (hs[j0 * n + i0] & 0x7fff) * (1 - tx) + (hs[j0 * n + i1] & 0x7fff) * tx;
            const y1 = (hs[j1 * n + i0] & 0x7fff) * (1 - tx) + (hs[j1 * n + i1] & 0x7fff) * tx;
            data[j * N + i] = base + (y0 * (1 - tz) + y1 * tz) * scale;
          }
        }
        any = true;
      };
      if (S.terrainInfo && S.terrain.length) {
        for (const baseTile of S.terrain) {
          if (baseTile.heights) writeTile(baseTile);
          if (baseTile.children) for (const c of baseTile.children) if (c.heights) writeTile(c);
        }
      }
      t.valid = any;
      t.minX = minX;
      t.minZ = minZ;
      gl.activeTexture(gl.TEXTURE0 + TERRAIN_HT_UNIT);
      gl.bindTexture(gl.TEXTURE_2D, t.tex);
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, N, N, gl.RED, gl.FLOAT, data);
    }
    gl.activeTexture(gl.TEXTURE0 + TERRAIN_HT_UNIT);
    gl.bindTexture(gl.TEXTURE_2D, t.tex);
    gl.activeTexture(gl.TEXTURE0);
    gl.uniform4f(u.uTerrainHtRect, t.minX, t.minZ, 1 / TERRAIN_HT_CELL, t.valid ? 1 : 0);
  }

  function sampleTerrainOnlyY(wx, wz) {
    const ux = -wx;
    const uz = wz;
    if (S.terrainInfo && S.terrain.length) {
      for (const baseTile of S.terrain) {
        const candidates = baseTile.children && baseTile.children.some((c) => c.heights) ? baseTile.children : [baseTile];
        for (const tile of candidates) {
          if (!tile.heights) continue;
          const x0 = tile.row.min[0];
          const z0 = tile.row.min[1];
          const sz = tile.tileSize;
          if (ux < x0 || ux > x0 + sz || uz < z0 || uz > z0 + sz) continue;
          const n = tile.info.samples;
          const fx = Math.min(n - 1, Math.max(0, ((ux - x0) / sz) * (n - 1)));
          const fz = Math.min(n - 1, Math.max(0, ((uz - z0) / sz) * (n - 1)));
          const i0 = Math.floor(fx), j0 = Math.floor(fz);
          const i1 = Math.min(n - 1, i0 + 1), j1 = Math.min(n - 1, j0 + 1);
          const tx = fx - i0, tz = fz - j0;
          const scale = tile.info.heightScale / 32768;
          const hAt = (i, j) => tile.info.baseHeight + (tile.heights[j * n + i] & 0x7fff) * scale;
          const y0 = hAt(i0, j0) * (1 - tx) + hAt(i1, j0) * tx;
          const y1 = hAt(i0, j1) * (1 - tx) + hAt(i1, j1) * tx;
          return y0 * (1 - tz) + y1 * tz;
        }
      }
    }
    return NaN;
  }

  function levelTerrainTint() {
    if (S.terrainTint && S.terrainTintLevel === S.levelId) return S.terrainTint;
    S.terrainTintLevel = S.levelId;
    const t = S.level && S.level.terrain;
    const params = t && t.layers && Array.isArray(t.layers.params) ? t.layers.params : null;
    if (!params || !params.length) {
      S.terrainTint = [0.42, 0.43, 0.45, 0.85];
      return S.terrainTint;
    }
    const counts = new Float64Array(params.length);
    const tiles = (t.leaf && Array.isArray(t.leaf.tiles) && t.leaf.tiles.length ? t.leaf.tiles : t.tiles) || [];
    for (const row of tiles) {
      const cells = row.cells;
      if (!Array.isArray(cells)) continue;
      for (let i = 0; i < cells.length; i += 1) {
        const ord0 = cells[i] & 0xff;
        if (ord0 < counts.length) counts[ord0] += 1;
      }
    }
    let best = 0;
    for (let i = 1; i < counts.length; i += 1) {
      if (counts[i] > counts[best]) best = i;
    }
    const p = params[best] || params[0];
    const mean = p.mean || [0.5, 0.5, 0.5];
    const ds = p.diffuseScale || [1, 1, 1];
    const rgh = p.roughness ? Math.min(1, Math.max(0.1, (p.roughness[0] || 0.8) * 0.65 + (p.roughness[1] || 0))) : 0.85;
    S.terrainTint = [
      Math.min(1, mean[0] * ds[0]),
      Math.min(1, mean[1] * ds[1]),
      Math.min(1, mean[2] * ds[2]),
      rgh,
    ];
    return S.terrainTint;
  }

  // Sample ground Y in viewer frame (wx = -unityX, wz = unityZ) from loaded terrain heightfields or resident chunks.
  function sampleGroundY(wx, wz) {
    const ux = -wx;
    const uz = wz;
    if (S.terrainInfo && S.terrain.length) {
      for (const baseTile of S.terrain) {
        const candidates = baseTile.children || [baseTile];
        for (const tile of candidates) {
          if (!tile.heights) continue;
          const x0 = tile.row.min[0];
          const z0 = tile.row.min[1];
          const sz = tile.tileSize;
          if (ux < x0 || ux > x0 + sz || uz < z0 || uz > z0 + sz) continue;
          const n = tile.info.samples;
          const fx = Math.min(n - 1, Math.max(0, ((ux - x0) / sz) * (n - 1)));
          const fz = Math.min(n - 1, Math.max(0, ((uz - z0) / sz) * (n - 1)));
          const i0 = Math.floor(fx), j0 = Math.floor(fz);
          const i1 = Math.min(n - 1, i0 + 1), j1 = Math.min(n - 1, j0 + 1);
          const tx = fx - i0, tz = fz - j0;
          const scale = tile.info.heightScale / 32768;
          const hAt = (i, j) => tile.info.baseHeight + (tile.heights[j * n + i] & 0x7fff) * scale;
          const y0 = hAt(i0, j0) * (1 - tx) + hAt(i1, j0) * tx;
          const y1 = hAt(i0, j1) * (1 - tx) + hAt(i1, j1) * tx;
          return y0 * (1 - tz) + y1 * tz;
        }
      }
    }
    if (S.level && S.level.chunks) {
      const size = S.level.chunkSize || 128;
      const cx = Math.floor(-wx / size);
      const cz = Math.floor(wz / size);
      const hit = S.level.chunks.find((c) => c.x === cx && c.z === cz && c.bounds);
      // On non-terrain indoor/ship levels, chunk bounds[0][1] is the bottom of the exterior hull
      // or skybox (-23.8m on base01_lv001, -1533m on dungeons), never the walkable deck floor.
      if (!S.terrain || !S.terrain.length) {
        const nominalY = S.levelId === SHIP_LEVEL ? (wz < -65 ? 5.93 : wz < -38 ? 2.34 : 1.015) : 0;
        let bestSlabY = null;
        let bestSlabDist = Infinity;
        for (const chunk of S.level.chunks) {
          if (!chunk?.batches) continue;
          if (chunk.x !== null && chunk.z !== null && (Math.abs(chunk.x - cx) > 1 || Math.abs(chunk.z - cz) > 1)) continue;
          for (const b of chunk.batches) {
            const bb = b?.bounds;
            if (!bb || !bb[0] || !bb[1]) continue;
            // Batch bounds are in Unity world space (X = -wx, Z = wz)
            const ux = -wx;
            if (ux < bb[0][0] - 0.35 || ux > bb[1][0] + 0.35 || wz < bb[0][2] - 0.35 || wz > bb[1][2] + 0.35) continue;
            const minY = bb[0][1], maxY = bb[1][1];
            const thick = maxY - minY;
            if (thick > 2.2 || maxY < -1.5 || maxY > 30) continue;
            const dY = Math.abs(maxY - nominalY);
            if (dY < bestSlabDist) {
              bestSlabDist = dY;
              bestSlabY = maxY;
            }
          }
        }
        if (bestSlabY !== null && bestSlabDist <= 6.0) return bestSlabY;
        if (S.levelId === SHIP_LEVEL) return nominalY;
        if (hit && hit.bounds[0][1] >= -1.5 && hit.bounds[0][1] <= 500) return hit.bounds[0][1];
        return 0;
      }
      if (hit) return hit.bounds[0][1];
    }
    return S.levelId === SHIP_LEVEL ? 1.015 : (S.fogBase || 0);
  }

  function ensureNpcCatalog() {
    if (S.npcCatalog) return Promise.resolve(S.npcCatalog);
    if (S.npcCatalogPromise) return S.npcCatalogPromise;
    S.npcCatalogPromise = fetch(`${NPC_DATA_ROOT}/index.json?v=${NPC_DATA_VER}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((doc) => {
        S.npcCatalog = doc || { levels: {}, meshes: [], materials: [], templates: {} };
        S.dirty = true;
        return S.npcCatalog;
      })
      .catch(() => {
        S.npcCatalog = { levels: {}, meshes: [], materials: [], templates: {} };
        return S.npcCatalog;
      });
    return S.npcCatalogPromise;
  }

  function ensureNpcLevel(mapLevelId) {
    if (!mapLevelId) return null;
    let rec = S.npcLevels.get(mapLevelId);
    if (rec) return rec.state === "ready" ? rec : null;
    rec = { state: "pending", npcs: [] };
    S.npcLevels.set(mapLevelId, rec);
    ensureNpcCatalog().then((cat) => {
      if (!cat?.levels?.[mapLevelId]) {
        rec.state = "empty";
        return;
      }
      fetch(`${NPC_DATA_ROOT}/${encodeURIComponent(mapLevelId)}.json?v=${NPC_DATA_VER}`)
        .then((r) => (r.ok ? r.json() : null))
        .then((doc) => {
          rec.npcs = doc?.schema === "endfield.webui.map-npc3d.v2" ? doc.npcs : [];
          for (const n of rec.npcs) n.matData = new Float32Array(n.m);
          rec.state = "ready";
          rec.groups = [...new Set(rec.npcs.map((n) => n.crewGroup).filter(Boolean))].sort();
          rec.crewByMission = doc?.crewByMission || {};
          rec.dialogStages = doc?.dialogStages || {};
          if (mapLevelId === (S.mapLevelId || S.levelId)) syncNpcSelect();
          S.lastSignature = "";
          S.dirty = true;
        })
        .catch(() => { rec.state = "empty"; });
    });
    return null;
  }

  function npcPawnMesh(gl) {
    if (S.npcPawn) return S.npcPawn;
    const verts = [];
    const idx = [];
    const segs = 12;
    const rings = [
      [0.0, 0.16],
      [0.12, 0.24],
      [1.18, 0.22],
      [1.36, 0.10],
      [1.46, 0.18],
      [1.64, 0.18],
      [1.76, 0.06],
    ];
    for (let r = 0; r < rings.length; r += 1) {
      const [y, rad] = rings[r];
      for (let s = 0; s <= segs; s += 1) {
        const a = (s / segs) * Math.PI * 2;
        const nx = Math.cos(a), nz = Math.sin(a);
        // Stored in FBX local space (+Z up, -Y forward) so the exact same NPC matrix places it upright!
        verts.push(nx * rad, -nz * rad, y, nx, -nz, 0.15, s / segs, r / (rings.length - 1));
      }
    }
    const stride = segs + 1;
    for (let r = 0; r < rings.length - 1; r += 1) {
      for (let s = 0; s < segs; s += 1) {
        const a = r * stride + s, b = a + 1, c = a + stride, d = c + 1;
        idx.push(a, c, b, b, c, d);
      }
    }
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const buffers = [];
    const vbo = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(verts), gl.STATIC_DRAW);
    for (const [loc, size, offset] of [[0, 3, 0], [1, 3, 12], [2, 2, 24]]) {
      gl.enableVertexAttribArray(loc);
      gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 32, offset);
    }
    buffers.push(vbo);
    const ibo = gl.createBuffer();
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(idx), gl.STATIC_DRAW);
    buffers.push(ibo);
    const instanceBuffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, instanceBuffer);
    for (let k = 0; k < 4; k += 1) {
      gl.enableVertexAttribArray(3 + k);
      gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, k * 16);
      gl.vertexAttribDivisor(3 + k, 1);
    }
    buffers.push(instanceBuffer);
    gl.bindVertexArray(null);
    S.npcPawn = {
      vao,
      buffers,
      instanceBuffer,
      indexType: gl.UNSIGNED_SHORT,
      indexBytes: 2,
      submeshes: [{ start: 0, count: idx.length }],
      materialMission: { look: "lit", layout: 0, blend: "opaque", tier: "conditional", baseColor: [0.16, 0.72, 0.48, 1], RoughnessMin: 0.42, RoughnessMax: 0.65, Metallic: 0.1 },
      materialAmbient: { look: "lit", layout: 0, blend: "opaque", tier: "conditional", baseColor: [0.46, 0.64, 0.78, 1], RoughnessMin: 0.52, RoughnessMax: 0.75, Metallic: 0.05 },
    };
    return S.npcPawn;
  }

  function npcLayout(npcs, missionScope, phase, overlay, stages) {
    // Free roam keeps a mission-bound proxy when its extension rows also give
    // it a mission-independent dialogue (for example Akuiduo's default chat).
    // Mission sub data only marks where a placement starts loading, so it
    // neither adds nor removes free-roam placements.
    const npcFreeRoamDefault = (npc) => (npc.dialogs || []).some((d) => d.id && !d.missionId);
    const named = missionScope.size > 0;
    const quest = phase || overlay?.activeQuestId;
    const step = overlay?.stepKey;
    const byEntity = new Map();
    for (const npc of npcs) {
      const missions = npc.missions || [];
      // A reviewed room preview only selects its own unscoped registry row.
      // Do not attach another encounter's dialogue to this stand-in.
      if (named && !phase && !missions.length && npc.proxyId && npc.proxyId === overlay?.speakerPreview?.proxyId) {
        byEntity.set(npc.entityId || npc.id, { npc, rank: 8 });
        continue;
      }
      // Sub LevelData membership scopes placements that have no extension row.
      const scoped = npc.subDataMissions?.length ? [...missions, ...npc.subDataMissions] : missions;
      if (named ? !scoped.some((id) => missionScope.has(id)) : (missions.length && !npcFreeRoamDefault(npc))) continue;
      const phases = npc.missionPhases?.filter((p) => missionScope.has(p.missionId));
      const atQuest = quest && phases?.some((p) => p.questId === quest);
      if (phase && !atQuest) continue;
      const dialogs = (npc.dialogs || []).filter((d) => !d.missionId || missionScope.has(d.missionId));
      const atStep = step && dialogs.find((d) => d.id === step);
      // A story trigger in the proxy's own LevelScript plays this step.
      const scriptStep = Boolean(step && !atStep && npc.scriptScenes?.includes(step));
      if (quest && phases?.length && !atQuest && !atStep && !scriptStep) continue;
      const rank = (atStep || scriptStep ? 4 : 0) + (atQuest ? 2 : 0) + (dialogs.length ? 1 : 0);
      const key = npc.entityId || npc.id;
      // Resolve alternate placements before camera culling so turning the camera
      // cannot move a character to a different Story stop.
      if (byEntity.get(key)?.rank >= rank) continue;
      const questDialog = atQuest && dialogs.find((d) => phases.some((p) =>
        p.questId === quest && p.sceneKeys?.includes(d.id)));
      const dialog = atStep || questDialog || dialogs.find((d) => d.convHref) || dialogs[0];
      byEntity.set(key, { npc, rank, dialog });
    }
    // The DialogTree stages the current step's actors itself. Its private
    // actors replace that character's proxy placement for this step only,
    // except where a reviewed speakerPreview camera frames an unscoped proxy.
    const stage = step && !overlay?.speakerPreview && stages?.[step];
    if (stage) {
      stage.forEach((actor, i) => {
        if (!actor.matData) actor.matData = new Float32Array(actor.m);
        for (const [key, row] of byEntity) {
          if (row.npc.npcId === actor.npcId || row.npc.template === actor.template) byEntity.delete(key);
        }
        const npc = { ...actor, id: `dlgstage:${step}:${i}`, entityId: `dlgstage:${step}:${i}`, missions: [], stageStep: step };
        byEntity.set(npc.entityId, { npc, rank: 16, dialog: { id: step } });
      });
    }
    return [...byEntity.values()].sort((a, b) => b.rank - a.rank);
  }

  function activeCrewGroup(level, mission, override) {
    const captured = `${SHIP_LEVEL}_normal_003`;
    const groups = level.groups || [];
    return [override, level.crewByMission?.[mission], captured].find((id) => groups.includes(id)) || groups[0] || "";
  }

  function shipOccupants(npcs, group) {
    // Cabin attract points do not identify an occupant. Keep only authored
    // placements and never assign a gesture from a neighbour's orientation.
    return npcs.filter((n) => n.ambient ? n.crewGroup === group : (n.pos[1] >= 0.8 && n.pos[1] < 10));
  }

  function npcTalkChoices(npc, dialog, missionScope) {
    const choices = dialog?.convHref ? [dialog] : [];
    for (const talk of npc.envTalkBindings || []) {
      if (!talk.convHref || (talk.missionId && !missionScope.has(talk.missionId))) continue;
      if (!choices.some((row) => row.convHref === talk.convHref)) choices.push(talk);
    }
    return choices;
  }

  function npcLodSize(tpl, meshes, clip, squared) {
    if (tpl.minDrawSize == null) {
      tpl.minDrawSize = Math.min(...tpl.draws.map((draw) => draw[5]));
    }
    let minimum = tpl.minDrawSize;
    if (/_(?:sit\d*|sorryfinger|point2|fistangry)_loop$/i.test(clip || "")) {
      // Rigid hands lose the lap clearance, fingertip contact or gesture.
      // Keep the coarsest band that still has authored finger weights.
      if (tpl.minFingerSize == null) {
        const fingerBands = tpl.draws.filter(([idx]) =>
          meshes[idx]?.armGroups?.some((group) => group >= 7 && group <= 36));
        tpl.minFingerSize = fingerBands.length ? Math.min(...fingerBands.map((draw) => draw[5])) : minimum;
      }
      minimum = tpl.minFingerSize;
    }
    return squared <= minimum ? minimum + 1e-6 : squared;
  }

  function drawNpcs(ctx) {
    S.npcVisible = [];
    S.shipOccupants = null;
    S.crewInView = [];
    S.stats.npcs = 0;
    const aboard = S.levelId === SHIP_LEVEL;
    if (S.npcMode === "off" || S.mode === "normals") return;
    const map = window.WebUI?.mapRecovery;
    const mapLvl = S.mapLevelId || map?.currentLevelId?.() || S.levelId;
    if (map?.currentLevelId && map.currentLevelId() !== mapLvl) return;
    const level = ensureNpcLevel(mapLvl);
    if (!level?.npcs.length || !S.npcCatalog) return;
    const activeMission = map?.currentMissionId?.() ?? S.missionId ?? "";
    const inMission = Boolean(activeMission && activeMission !== "__world__");
    const missionScope = inMission ? map?.currentMissionScope?.() || new Set([activeMission]) : new Set();
    if (inMission && !missionScope.size) return;
    const phase = inMission ? map?.currentNpcPhase?.() : "";
    const overlay = inMission ? activeStoryOverlayForScene() : null;
    if (aboard) {
      const group = activeCrewGroup(level, activeMission, S.npcGroupOverrides.get(mapLvl));
      if (group !== S.crewGroup) {
        S.crewGroup = group;
        syncNpcSelect();
      }
    }
    const beacon = aboard && S.propLevels.get(SHIP_LEVEL)?.props.find((p) => p.detailId === "int_campfire_v2_smaller");
    const layoutKey = [aboard && S.crewGroup, !!beacon, activeMission, ...missionScope, phase, overlay?.activeQuestId, overlay?.stepKey].join("|");
    if (level.layoutKey !== layoutKey) {
      level.layout = inMission || !aboard ? npcLayout(level.npcs, missionScope, phase, overlay, level.dialogStages) : [];
      if (aboard) {
        // Keep Story placements and dialogue authoritative. The additional
        // deck preview can only supply unscoped occupants.
        const seen = new Set(level.layout.map(({ npc }) => npc.entityId || npc.id));
        for (const row of npcLayout(shipOccupants(level.npcs, S.crewGroup), new Set(), "", null)) {
          const { npc: n } = row;
          if (seen.has(n.entityId || n.id) || (inMission && !n.ambient)) continue;
          if (beacon && n.ambient && Math.hypot(n.pos[0] - beacon.pos[0], n.pos[2] - beacon.pos[2]) < 1.5) continue;
          if (Math.abs(n.pos[0]) < 33 && Math.abs(n.pos[2]) < 33 && (n.pos[1] < 0.9 || n.pos[1] > 2)) continue;
          level.layout.push(inMission ? { npc: n } : row);
        }
      }
      level.layoutKey = layoutKey;
    }
    if (aboard) S.shipOccupants = level.layout;
    const eye = S.camera.pos;
    const tanHalf = Math.tan(activeFovRad(S.camera) / 2);
    const bias = S.lodBias || 1;

    const candidates = [];
    for (const { npc: n, dialog } of level.layout) {
      const wx = -n.pos[0];
      const wy = n.pos[1] || sampleGroundY(wx, n.pos[2]);
      const wz = n.pos[2];
      const dx = wx - eye[0], dy = (wy + 0.9) - eye[1], dz = wz - eye[2];
      const distSq = dx * dx + dy * dy + dz * dz;
      const maxDist = inMission ? NPC_CULL_DIST * 1.35 : NPC_CULL_DIST;
      if (distSq > maxDist * maxDist) continue;
      if (S.planes) {
        let inside = true;
        for (const p of S.planes) {
          if (p[0] * wx + p[1] * (wy + 0.9) + p[2] * wz + p[3] < -1.5) { inside = false; break; }
        }
        if (!inside) continue;
      }
      // Shared spawn points can hold several alternative actors, even in free roam.
      if (candidates.some((p) => Math.abs(wy - p.wy) < 0.6
          && (wx - p.wx) ** 2 + (wz - p.wz) ** 2 < 0.4 ** 2)) continue;
      candidates.push({ npc: n, wx, wy, wz, distSq, dialog });
    }
    if (!candidates.length) return;
    candidates.sort((a, b) => a.distSq - b.distSq);
    const chosen = candidates.slice(0, MAX_ACTIVE_NPCS);
    const { gl } = ctx;
    const templates = S.npcCatalog.templates || {};
    const materials = S.npcCatalog.materials || [];
    if (ctx.u) {
      gl.uniform2f(ctx.u.uViewport, ctx.frameW || gl.drawingBufferWidth || 1, ctx.frameH || gl.drawingBufferHeight || 1);
      gl.uniform1i(ctx.u.uOutlinePass, 0);
    }

    const shownClusters = new Set();
    for (const item of chosen) {
      const { npc, wy, distSq, dialog } = item;
      const dist = Math.max(Math.sqrt(distSq), 0.25);
      const rel = (1.8 * bias) / (dist * tanHalf);
      const squared = rel * rel;
      // Ensure Y translation tracks sampled terrain if source Y was 0 on a non-zero floor
      if (npc.pos[1] === 0 && Math.abs(wy) > 0.25) {
        npc.matData[13] = wy;
      }
      const tpl = npc.template ? templates[npc.template] : null;
      const hasRealNpcDraws = Boolean(tpl && tpl.draws && tpl.draws.length);
      let talkHeight = 2;
      if (hasRealNpcDraws) {
        const animTime = ctx.frameTimeSec || 0;
        let phaseHash = 0;
        const idStr = String(npc.id || "");
        for (let ci = 0; ci < idStr.length; ci += 1) phaseHash = ((phaseHash * 31) + idStr.charCodeAt(ci)) | 0;
        const phase = ((phaseHash >>> 0) % 6283) * 0.001;
        const tplName = String(npc.template || "").toLowerCase();
        const isHumanoid = !tplName.includes("animal") && !tplName.includes("monster") && !tplName.includes("robot") && !tplName.includes("drone");
        const npcH = tplName.includes("kids") || tplName.includes("kidm") || tplName.includes("kidf")
          ? 1.08
          : tplName.includes("boy") || tplName.includes("girl")
            ? 1.60
            : tplName.includes("lady")
              ? 1.68
              : 1.75;
        const animMode = !isHumanoid ? 0 : (tpl.yUp ? 2 : 1);
        const motion = npc.montage?.palette && S.npcCatalog.idle?.[npc.montage.palette];
        const idle = motion || S.npcCatalog.idle?.[tpl.idle];
        const standIn = aboard && npc.ambient && !motion;
        const mount = motion && !tpl.yUp && S.npcCatalog.mounts?.[npc.montage.source];
        const head = motion && tpl.headTracks?.[npc.montage.source];
        // Anchor the label to the starting pose so seated speakers keep it
        // overhead without making the text bob during the idle loop.
        if (npc.envTalkBindings?.length && isHumanoid) {
          const first = head?.[0];
          talkHeight = (first ? first[5] * npcH + first[13] : npcH) + 0.2;
        }
        const spine = motion && tpl.spineTracks?.[npc.montage.source];
        const cycle = idle && !standIn ? ((animTime + phase) % idle.duration) / idle.duration : 0;
        if (aboard && npc.ambient) S.crewInView.push({ npc, playing: !!motion, mount, head: !!head, spine: !!spine });
        gl.uniform1i(ctx.u.uArmIdle, idle ? 1 : 0);
        if (idle) {
          gl.vertexAttrib4f(11, 0, 0, 0, 0);
          gl.vertexAttrib4f(12, 0, 0, 0, 0);
          const f = cycle * (idle.frames.length - 1);
          const idx = Math.floor(f), frac = f - idx;
          const a = idle.frames[idx], b = idle.frames[idx + 1] || a;
          const MAX_ARM_SLOTS = 96;
          const pose = ctx.armPalette || (ctx.armPalette = new Float32Array(MAX_ARM_SLOTS * 16));
          for (let s = 0; s < MAX_ARM_SLOTS; ++s) pose.set(IDENTITY, s * 16);
          const nFloats = Math.min(a.length, pose.length);
          for (let k = 0; k < nFloats; ++k) pose[k] = a[k] + (b[k] - a[k]) * frac;
          if (idle.body) gl.uniformMatrix4fv(ctx.u.uNpcBody, false, pose, 42 * 16, 16);
          else gl.uniformMatrix4fv(ctx.u.uNpcBody, false, IDENTITY);
          // Slot 43 temporarily holds the body. Fill both upper-body slots
          // every draw, even when switching from a seated rig to a static one.
          if (spine) sampleMount(pose, 43 * 16, spine, cycle);
          else if (idle.body) pose.copyWithin(43 * 16, 42 * 16, 43 * 16);
          else pose.set(IDENTITY, 43 * 16);
          if (head) sampleMount(pose, 42 * 16, head, cycle);
          else pose.copyWithin(42 * 16, 43 * 16, 44 * 16);
          gl.uniformMatrix4fv(ctx.u.uArms, false, pose);
        }
        const axes = ctx.npcAxes || (ctx.npcAxes = new Float32Array(9));
        gl.uniformMatrix3fv(ctx.u.uNpcRenderer, false, npcHeadAxes(axes, npc.matData, tpl.yUp,
          idle ? ctx.armPalette : IDENTITY, idle ? 42 * 16 : 0));
        const effSq = npcLodSize(tpl, S.npcCatalog.meshes, motion && npc.montage.clip, squared);
        if (tpl.hasBrowStencil == null) {
          tpl.hasBrowStencil = tpl.draws.some((d) => {
            const m = materials[d[2]];
            return Boolean(m && (m.eyeBrowStencil || m.drawUnderBrow !== undefined || m.hairUnderBrowChild !== undefined));
          });
        }
        const useBrowStencil = S.mode === "shaded" && tpl.hasBrowStencil;
        if (useBrowStencil) {
          gl.enable(gl.STENCIL_TEST);
          gl.stencilMask(16);
        }
        // Mounted items share the body clock, with a separate baked sample rate.
        // Their rigid vertices have no weights so uNpcBody supplies the whole pose.
        const drawCount = tpl.draws.length + (mount ? mount.draws.length : 0);
        for (let i = 0; i < drawCount; ++i) {
          const item = i - tpl.draws.length;
          const [meshIdx, submesh, matIdx, lod, maxSq, minSq] = item < 0 ? tpl.draws[i] : mount.draws[item];
          if (!(effSq > minSq && (maxSq < 0 || effSq <= maxSq))) continue;
          const mesh = requestNpcMesh(meshIdx);
          if (!mesh || mesh.state !== "ready") continue;
          const sub = mesh.submeshes[submesh] || mesh.submeshes[0];
          if (!sub || !sub.count) continue;
          if (item >= 0) {
            const pose = ctx.mountPose || (ctx.mountPose = new Float32Array(16));
            sampleMount(pose, 0, mount.frames, cycle);
            gl.uniformMatrix4fv(ctx.u.uNpcBody, false, pose);
          }
          const mat = materials[matIdx] || { look: "lit", layout: 0, tier: "conditional", baseColor: [0.85, 0.84, 0.82, 1] };
          bindMaterial(ctx, mat, { meshIdx: -2, lod, mirrored: false });
          if (useBrowStencil) {
            if (mat.eyeBrowStencil) {
              gl.depthFunc(gl.LEQUAL);
              gl.stencilMask(16);
              gl.stencilFunc(gl.ALWAYS, 16, 16);
              gl.stencilOp(gl.KEEP, gl.KEEP, gl.REPLACE);
            } else if (mat.drawUnderBrow !== undefined) {
              gl.depthFunc(gl.LEQUAL);
              gl.stencilMask(0);
              gl.stencilFunc(gl.NOTEQUAL, 16, 16);
              gl.stencilOp(gl.KEEP, gl.KEEP, gl.KEEP);
            } else if (mat.hairUnderBrowChild !== undefined) {
              gl.depthFunc(gl.LESS);
              gl.stencilMask(0);
              gl.stencilFunc(gl.EQUAL, 16, 16);
              gl.stencilOp(gl.KEEP, gl.KEEP, gl.KEEP);
            } else if (mat.blend === "alphaBlend") {
              gl.depthFunc(gl.LEQUAL);
              gl.stencilMask(0);
              gl.stencilFunc(gl.ALWAYS, 0, 16);
              gl.stencilOp(gl.KEEP, gl.KEEP, gl.KEEP);
            } else {
              gl.depthFunc(gl.LEQUAL);
              gl.stencilMask(16);
              gl.stencilFunc(gl.ALWAYS, 0, 16);
              gl.stencilOp(gl.KEEP, gl.KEEP, gl.REPLACE);
            }
          }
          if (ctx.u.uNpcAnim) gl.uniform4f(ctx.u.uNpcAnim, animMode, standIn ? -1 : animTime, phase, npcH);
          gl.bindVertexArray(mesh.vao);
          gl.bindBuffer(gl.ARRAY_BUFFER, mesh.instanceBuffer);
          for (let k = 0; k < 4; k += 1) gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, k * 16);
          gl.bufferData(gl.ARRAY_BUFFER, npc.matData, gl.DYNAMIC_DRAW);
          gl.drawElementsInstanced(gl.TRIANGLES, sub.count, mesh.indexType, sub.start * mesh.indexBytes, 1);
          S.stats.drawn += 1;
          S.stats.triangles += sub.count / 3;
        }
        if (useBrowStencil) {
          gl.depthFunc(gl.LEQUAL);
        }
        if (S.mode === "shaded" && dist < 36) {
          gl.uniform1i(ctx.u.uOutlinePass, 1);
          gl.depthFunc(gl.LESS);
          for (let i = 0; i < tpl.draws.length; ++i) {
            const [meshIdx, submesh, matIdx, lod, maxSq, minSq] = tpl.draws[i];
            if (!(effSq > minSq && (maxSq < 0 || effSq <= maxSq))) continue;
            const mat = materials[matIdx];
            const ol = mat && mat.outline && mat.cull === 2 ? mat.outline : null;
            if (!ol) continue;
            let hasMask = 0;
            let omEntry = null;
            if (ol[4] && mat.textures?.outlineMask?.rel) {
              omEntry = requestTexture(mat.textures.outlineMask.rel, false, true);
              if (!omEntry || omEntry.state !== "ready") continue;
              hasMask = 1;
            }
            const mesh = requestNpcMesh(meshIdx);
            if (!mesh || mesh.state !== "ready") continue;
            const sub = mesh.submeshes[submesh] || mesh.submeshes[0];
            if (!sub || !sub.count) continue;
            bindMaterial(ctx, mat, { meshIdx: -2, lod, mirrored: false });
            gl.disable(gl.BLEND);
            gl.depthMask(true);
            gl.depthFunc(gl.LESS);
            gl.enable(gl.CULL_FACE);
            gl.cullFace(gl.FRONT);
            gl.frontFace(gl.CCW);
            if (useBrowStencil) {
              gl.stencilMask(0);
              gl.stencilFunc(mat.drawUnderBrow !== undefined ? gl.NOTEQUAL : gl.ALWAYS, 16, 16);
              gl.stencilOp(gl.KEEP, gl.KEEP, gl.KEEP);
            }
            if (hasMask && omEntry) {
              gl.activeTexture(gl.TEXTURE1);
              gl.bindTexture(gl.TEXTURE_2D, omEntry.tex);
              gl.activeTexture(gl.TEXTURE0);
            }
            gl.uniform4f(ctx.u.uOutlineParams, ol[0], ol[1], hasMask, ol[5]);
            gl.uniform2f(ctx.u.uOutlineColor, ol[2], ol[3]);
            if (ctx.u.uNpcAnim) gl.uniform4f(ctx.u.uNpcAnim, animMode, standIn ? -1 : animTime, phase, npcH);
            gl.bindVertexArray(mesh.vao);
            gl.bindBuffer(gl.ARRAY_BUFFER, mesh.instanceBuffer);
            for (let k = 0; k < 4; k += 1) gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, k * 16);
            gl.bufferData(gl.ARRAY_BUFFER, npc.matData, gl.DYNAMIC_DRAW);
            gl.drawElementsInstanced(gl.TRIANGLES, sub.count, mesh.indexType, sub.start * mesh.indexBytes, 1);
            S.stats.drawn += 1;
            S.stats.triangles += sub.count / 3;
          }
          gl.uniform1i(ctx.u.uOutlinePass, 0);
          gl.cullFace(gl.BACK);
          gl.depthFunc(gl.LEQUAL);
        }
        if (useBrowStencil) {
          gl.stencilMask(0xff);
          gl.disable(gl.STENCIL_TEST);
          gl.depthFunc(gl.LEQUAL);
        }
        if (ctx.u.uNpcAnim) gl.uniform4f(ctx.u.uNpcAnim, 0, 0, 0, 1.72);
        if (idle) gl.uniform1i(ctx.u.uArmIdle, 0);
      } else {
        const pawn = npcPawnMesh(gl);
        bindMaterial(ctx, inMission ? pawn.materialMission : pawn.materialAmbient, { meshIdx: -3, lod: 0, mirrored: false });
        gl.bindVertexArray(pawn.vao);
        gl.bindBuffer(gl.ARRAY_BUFFER, pawn.instanceBuffer);
        for (let k = 0; k < 4; k += 1) gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, k * 16);
        gl.bufferData(gl.ARRAY_BUFFER, npc.matData, gl.DYNAMIC_DRAW);
        gl.drawElementsInstanced(gl.TRIANGLES, pawn.submeshes[0].count, pawn.indexType, 0, 1);
        S.stats.drawn += 1;
        S.stats.triangles += pawn.submeshes[0].count / 3;
      }
      S.stats.npcs += 1;
      if (dist < 78 && (dialog || (dist < 10 && npc.envTalkBindings?.length))) {
        // The nearest visible member carries one group link. A slot number
        // alone does not establish which mesh speaks a particular line.
        const choices = npcTalkChoices(npc, dialog, missionScope);
        const primary = choices[0] || dialog;
        if (!primary) continue;
        const ambient = !dialog?.convHref && !!primary.convHref;
        if (ambient && primary.clusterId) {
          if (shownClusters.has(primary.clusterId)) continue;
          shownClusters.add(primary.clusterId);
        }
        const label = isZh() ? (npc.name?.zh || npc.npcId) : (npc.name?.en || npc.name?.zh || npc.npcId);
        const prompt = isZh()
          ? (npc.interactPrompt?.zh || "")
          : (npc.interactPrompt?.en || npc.interactPrompt?.zh || "");
        S.npcVisible.push({
          id: `npctag:${npc.id}`,
          nodeId: npc.markerId || npc.id,
          type: inMission ? "npc_mission" : "npc",
          badge: primary.convHref ? "💬" : "👤",
          title: ambient ? (isZh() ? "环境对话" : "Ambient talk") : label,
          interactPrompt: ambient ? "" : prompt,
          preview: primary.id,
          ambientTalk: ambient,
          talkY: ambient ? wy + talkHeight : undefined,
          npcTalks: npc.envTalkBindings?.length ? choices : null,
          convHref: primary.convHref || "",
          x: npc.pos[0],
          y: wy + 0.35,
          groundY: wy,
          z: npc.pos[2],
          missionId: activeMission,
        });
      }
    }
    if (S.stats.npcs > 0) S.hasActiveAnim = true;
    gl.disable(gl.BLEND);
    gl.depthMask(true);
    ctx.boundMat = null;
  }

  // ---------------------------------------------------------------- 3D World Objects, Items, Chests, Ores, Plants, Devices & Enemies
  const PROP_DATA_ROOT = "data/map_recovery/prop3d";
  const PROP_DATA_VER = "20261212-ship16";

  function bindFixtureMotion({ gl, u, frameTimeSec }, motion, machine) {
    const running = !machine || !S.shipDisabled.has(machine.key);
    const t = running ? frameTimeSec % motion.duration : 0;
    const sample = (keys) => {
      for (let i = 1; i < keys.length; i++) {
        const [end, b] = keys[i];
        if (t > end) continue;
        const [start, a] = keys[i - 1];
        return end > start ? a + (b - a) * Math.max(0, (t - start) / (end - start)) : b;
      }
      return keys[keys.length - 1][1];
    };
    const [a, b] = motion.tracks;
    const offset = sample(a.offset);
    if (a.angle) {
      gl.uniform4f(u.uPartA, 0, offset, 0, sample(a.angle));
      gl.uniform4f(u.uPartB, 0, sample(b.offset), 0, sample(b.angle));
    } else {
      // The gripper inherits carriage translation along the horizontal rail.
      gl.uniform4f(u.uPartA, offset, 0, 0, 0);
      gl.uniform4f(u.uPartB, offset, sample(b.offset), 0, 0);
    }
    if (running) S.hasActiveAnim = true;
  }
  const MAX_PROP_PINS = 34;

  function mulPropMat4Into(out, a, b) {
    for (let col = 0; col < 4; col += 1) {
      const b0 = b[col * 4], b1 = b[col * 4 + 1], b2 = b[col * 4 + 2], b3 = b[col * 4 + 3];
      out[col * 4] = a[0] * b0 + a[4] * b1 + a[8] * b2 + a[12] * b3;
      out[col * 4 + 1] = a[1] * b0 + a[5] * b1 + a[9] * b2 + a[13] * b3;
      out[col * 4 + 2] = a[2] * b0 + a[6] * b1 + a[10] * b2 + a[14] * b3;
      out[col * 4 + 3] = a[3] * b0 + a[7] * b1 + a[11] * b2 + a[15] * b3;
    }
    return out;
  }

  function ensurePropCatalog() {
    if (S.propCatalog) return Promise.resolve(S.propCatalog);
    if (S.propCatalogPromise) return S.propCatalogPromise;
    S.propCatalogPromise = fetch(`${PROP_DATA_ROOT}/index.json?v=${PROP_DATA_VER}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((doc) => {
        S.propCatalog = doc || { levels: {}, meshes: [], materials: [], templates: {} };
        S.lastSignature = "";
        S.dirty = true;
        return S.propCatalog;
      })
      .catch(() => {
        S.propCatalog = { levels: {}, meshes: [], materials: [], templates: {} };
        return S.propCatalog;
      });
    return S.propCatalogPromise;
  }

  function ensurePropLevel(mapLevelId) {
    if (!mapLevelId) return null;
    let rec = S.propLevels.get(mapLevelId);
    if (rec) return rec.state === "ready" ? rec : null;
    rec = { state: "pending", props: [], ropes: [], ziplines: [], boundaries: null };
    S.propLevels.set(mapLevelId, rec);
    ensurePropCatalog().then((cat) => {
      if (!cat?.levels?.[mapLevelId]) {
        rec.state = "empty";
        return;
      }
      fetch(`${PROP_DATA_ROOT}/${encodeURIComponent(mapLevelId)}.json?v=${PROP_DATA_VER}`)
        .then((r) => (r.ok ? r.json() : null))
        .then((doc) => {
          rec.props = (doc && doc.props) || [];
          rec.ropes = (doc && doc.ropes) || [];
          rec.ziplines = (doc && doc.ziplines) || [];
          rec.boundaries = (doc && doc.boundaries) || null;
          for (const p of rec.props) p.matData = new Float32Array(p.m);
          rec.state = "ready";
          if (S.lineGeo) S.lineGeo.sig = "";
          S.lastSignature = "";
          S.dirty = true;
        })
        .catch(() => { rec.state = "empty"; });
    });
    return null;
  }

  function buildProceduralVao(gl, verts, idx) {
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const buffers = [];
    const vbo = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(verts), gl.STATIC_DRAW);
    for (const [loc, size, offset] of [[0, 3, 0], [1, 3, 12], [2, 2, 24]]) {
      gl.enableVertexAttribArray(loc);
      gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 32, offset);
    }
    buffers.push(vbo);
    const ibo = gl.createBuffer();
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(idx), gl.STATIC_DRAW);
    buffers.push(ibo);
    const instanceBuffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, instanceBuffer);
    for (let k = 0; k < 4; k += 1) {
      gl.enableVertexAttribArray(3 + k);
      gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, k * 16);
      gl.vertexAttribDivisor(3 + k, 1);
    }
    buffers.push(instanceBuffer);
    gl.bindVertexArray(null);
    return { vao, buffers, instanceBuffer, indexType: gl.UNSIGNED_SHORT, indexBytes: 2, count: idx.length };
  }

  function ensurePropShapes(gl) {
    if (S.propShapes) return S.propShapes;
    const makeBox = (hx, y0, y1, hz, bevelTop = 0) => {
      const v = [], idx = [];
      const pushQuad = (p0, p1, p2, p3, nx, ny, nz) => {
        const b = v.length / 8;
        v.push(...p0, nx, ny, nz, 0, 0, ...p1, nx, ny, nz, 1, 0, ...p2, nx, ny, nz, 1, 1, ...p3, nx, ny, nz, 0, 1);
        idx.push(b, b + 1, b + 2, b, b + 2, b + 3);
      };
      const tx = hx - bevelTop, tz = hz - bevelTop;
      pushQuad([-hx, y0, hz], [hx, y0, hz], [tx, y1, tz], [-tx, y1, tz], 0, 0.2, 1);
      pushQuad([hx, y0, -hz], [-hx, y0, -hz], [-tx, y1, -tz], [tx, y1, -tz], 0, 0.2, -1);
      pushQuad([hx, y0, hz], [hx, y0, -hz], [tx, y1, -tz], [tx, y1, tz], 1, 0.2, 0);
      pushQuad([-hx, y0, -hz], [-hx, y0, hz], [-tx, y1, tz], [-tx, y1, -tz], -1, 0.2, 0);
      pushQuad([-tx, y1, tz], [tx, y1, tz], [tx, y1, -tz], [-tx, y1, -tz], 0, 1, 0);
      return buildProceduralVao(gl, v, idx);
    };
    const makeOcta = (rad, y0, yMid, yTop) => {
      const v = [], idx = [];
      const pushTri = (a, b, c) => {
        const ux = b[0] - a[0], uy = b[1] - a[1], uz = b[2] - a[2];
        const wx = c[0] - a[0], wy = c[1] - a[1], wz = c[2] - a[2];
        let nx = uy * wz - uz * wy, ny = uz * wx - ux * wz, nz = ux * wy - uy * wx;
        const len = Math.hypot(nx, ny, nz) || 1;
        nx /= len; ny /= len; nz /= len;
        const base = v.length / 8;
        v.push(...a, nx, ny, nz, 0.5, 1, ...b, nx, ny, nz, 0, 0, ...c, nx, ny, nz, 1, 0);
        idx.push(base, base + 1, base + 2);
      };
      const ring = [[rad, yMid, 0], [0, yMid, rad], [-rad, yMid, 0], [0, yMid, -rad]];
      const top = [0, yTop, 0], bot = [0, y0, 0];
      for (let i = 0; i < 4; i += 1) {
        const p0 = ring[i], p1 = ring[(i + 1) % 4];
        pushTri(top, p1, p0);
        pushTri(bot, p0, p1);
      }
      return buildProceduralVao(gl, v, idx);
    };
    const chest = makeBox(0.56, 0.0, 0.72, 0.40, 0.06);
    const crate = makeBox(0.50, 0.0, 0.92, 0.50, 0.0);
    const crystal = makeOcta(0.42, 0.35, 0.95, 1.55);
    const ore = makeOcta(0.68, -0.05, 0.58, 1.38);
    const plant = makeOcta(0.46, 0.0, 0.42, 0.95);
    const pylon = makeBox(0.24, 0.0, 2.35, 0.24, 0.08);
    const pad = makeBox(0.85, 0.0, 0.22, 0.85, 0.08);
    const doc = makeBox(0.32, 0.2, 1.25, 0.14, 0.02);
    const device = makeBox(0.42, 0.0, 1.32, 0.42, 0.08);
    const enemy = makeOcta(0.55, 0.1, 1.0, 1.85);
    S.propShapes = { chest, crate, crystal, ore, plant, pylon, pad, doc, device, enemy };
    return S.propShapes;
  }

  function propBadgeEmoji(cat, subKind) {
    if (cat === "chest_item") return subKind === "chest" ? "🎁" : "✦";
    if (cat === "resource") return "⛏";
    if (cat === "enemy") return "⚔";
    if (cat === "lore") return "📄";
    return "⚙";
  }

  function drawProps(ctx) {
    S.visibleBeacon = null;
    S.propVisible = [];
    S.propRopes = [];
    S.propZiplines = [];
    S.propBoundaries = null;
    S.stats.props = 0;
    const mapLvl = S.mapLevelId || window.WebUI?.mapRecovery?.currentLevelId?.() || S.levelId;
    const propMode = S.propMode;
    const rec = ensurePropLevel(mapLvl);
    if (rec) {
      S.propBoundaries = rec.boundaries || null;
    }
    if (propMode === "off" || S.mode === "normals") return;
    if (!rec || !S.propCatalog) return;
    if (propMode === "all" || propMode === "device") {
      S.propRopes = rec.ropes || [];
      S.propZiplines = rec.ziplines || [];
    }
    const props = rec.props;
    if (!props || !props.length) return;

    const eye = S.camera.pos;
    const tanHalf = Math.tan(activeFovRad(S.camera) / 2);
    const bias = S.lodBias || 1;
    const templates = S.propCatalog.templates || {};
    const materials = S.propCatalog.materials || [];
    const { gl } = ctx;
    const shapes = ensurePropShapes(gl);

    const meshBatches = new Map();
    const shapeBatches = new Map();
    const pinCandidates = [];

    const propMeshes = S.propCatalog.meshes || [];
    const propTime = ctx.frameTimeSec || 0;
    const activeMission = S.missionId || window.WebUI?.mapRecovery?.currentMissionId?.() || "";
    const missionScope = window.WebUI?.mapRecovery?.currentMissionScope?.() || (activeMission ? new Set([activeMission]) : new Set());
    const isWorldFreeRoam = activeMission === "__world__";
    const isNamedMission = Boolean(activeMission && !isWorldFreeRoam);
    const kindVis = window.WebUI?.mapRecovery?.isKindVisible;
    const storyKindOn = !kindVis || kindVis("story");
    const narrativeKindOn = !kindVis || kindVis("narrative");

    for (const p of props) {
      const cat = p.cat;
      // When the scene has the actual renderer hierarchy, it replaces
      // the flattened, untextured prop catalog fallback.
      if (S.level.meetingModels?.includes(p.detailId)) continue;
      // The cabin frame is streamed with the room. Omit the closed leaf.
      if (S.levelId === SHIP_LEVEL && (p.detailId === "int_base01_autodoor" || p.detailId?.endsWith("_door"))) {
        const [x, y, z] = p.pos;
        const sideways = Math.abs(p.m[8]) > 0.7;
        const door = shipFixture("door", [-x, y + 1.7, z, sideways ? 0.2 : 1.55, 1.7, sideways ? 1.55 : 0.2]);
        if (!S.shipDisabled.has(door.key)) continue;
      }
      if (propMode === "loot" && cat !== "chest_item" && cat !== "resource") continue;
      if (propMode === "device" && cat !== "device_travel" && cat !== "lore") continue;
      if (propMode === "enemy" && cat !== "enemy") continue;
      // Strict mission isolation for mission-scoped props/dialogues: never mix other missions' props
      const pMissions = p.missions || [];
      if (pMissions.length) {
        if (isNamedMission) {
          if (!pMissions.some((m) => missionScope.has(m))) continue;
        } else {
          continue;
        }
      }
      if (p.hasStory && !storyKindOn && !narrativeKindOn) continue;

      const tpl = templates[p.tpl];
      if (!tpl) continue;

      const wx = -p.pos[0];
      const wy = p.pos[1] !== 0 ? p.pos[1] : sampleGroundY(wx, p.pos[2]);
      const wz = p.pos[2];
      const maxDist = Math.max((cat === "resource" && tpl.shape === "plant") ? 155 : 235, (tpl.size || 1.2) * 4.5);
      const dx = wx - eye[0], dy = (wy + 0.8) - eye[1], dz = wz - eye[2];
      const distSq = dx * dx + dy * dy + dz * dz;
      if (distSq > maxDist * maxDist) continue;

      const rad = Math.max(tpl.size || 1.2, 1.0);
      if (S.planes) {
        let inside = true;
        for (const pl of S.planes) {
          if (pl[0] * wx + pl[1] * (wy + rad * 0.4) + pl[2] * wz + pl[3] < -rad * 1.4) { inside = false; break; }
        }
        if (!inside) continue;
      }

      if (p.pos[1] === 0 && Math.abs(wy) > 0.25) {
        p.matData[13] = wy;
      }

      const dist = Math.max(Math.sqrt(distSq), 0.25);
      const rel = ((tpl.size || 1.4) * bias) / (dist * tanHalf);
      const squared = rel * rel;

      const hasRealDraws = Boolean(tpl.draws && tpl.draws.length);
      if (hasRealDraws) {
        // Clamp screen-size metric to coarsest LOD while within maxDist so real props
        // (zipline pylons, tombstones, chests, turrets) never pop into procedural neon boxes,
        // and wait cleanly while .obj meshes stream in instead of flashing blue/purple blocks.
        let minBand = Infinity;
        for (let di = 0; di < tpl.draws.length; di += 1) {
          const ms = tpl.draws[di][5];
          if (ms < minBand) minBand = ms;
        }
        const effSq = squared <= minBand ? minBand + 1e-6 : squared;
        let usingRings = null;
        if (tpl.usingRings && S.levelId === SHIP_LEVEL) {
          const target = shipFixture("beacon", [wx, wy + 1.25, wz, 0.9, 1.25, 0.9]);
          S.visibleBeacon = target;
          if (S.shipDisabled.has(target.key)) {
            // Keep both standby bands until the replacement pair is ready.
            let ready = true;
            for (const [mat] of Object.values(tpl.usingRings)) {
              const rel = materials[mat]?.textures?.base?.rel;
              if (!rel || requestTexture(rel, true, true)?.state !== "ready") ready = false;
            }
            if (ready) usingRings = tpl.usingRings;
          }
        }
        for (let di = 0; di < tpl.draws.length; di += 1) {
          const d = tpl.draws[di];
          const [meshIdx, submesh, defaultMat, lod, maxSq, minSq, defaultTransform] = d;
          if (!(effSq > minSq && (maxSq < 0 || effSq <= maxSq))) continue;
          const ring = usingRings?.[di];
          const matIdx = ring ? ring[0] : defaultMat;
          const localM16 = ring ? ring[1] : defaultTransform;
          const mInfo = materials[matIdx];
          if (mInfo && mInfo.look === "hidden") continue;
          const isBand = ring || mInfo?.name === "M_fx_campfire_116" || mInfo?.name === "M_fx_campfire_115";
          if (isBand && !ring) {
            const rel = mInfo?.textures?.base?.rel;
            if (!rel || requestTexture(rel, true, true)?.state !== "ready") continue;
          }
          const mesh = requestPropMesh(meshIdx);
          if (mesh && mesh.state === "ready") {
            const bkey = `${meshIdx}:${submesh}:${matIdx}`;
            let b = meshBatches.get(bkey);
            if (!b) {
              b = { mesh, meshIdx, submesh, matIdx, lod, matrices: [] };
              meshBatches.set(bkey, b);
            }
            let baseMat = p.matData;
            if (!isBand && Array.isArray(localM16) && localM16.length === 16) {
              if (!p.partMats) p.partMats = new Map();
              let entry = p.partMats.get(di);
              if (!entry || entry.wy !== p.matData[13]) {
                const buf = entry ? entry.buf : new Float32Array(16);
                mulPropMat4Into(buf, p.matData, localM16);
                entry = { wy: p.matData[13], buf };
                p.partMats.set(di, entry);
              }
              baseMat = entry.buf;
            }
            // Live motion for animated interactive props:
            // - TP Point (`int_campfire_postmodel_v2.prefab` / `A_campfire_working`):
            //   Separate from the stone and text, the two holographic VFX rings
            //   rotate horizontally around world Y at `-360 deg / 40s` (`-0.15708 rad/s`).
            // - PRESENTATION ONLY: Hovering drones gently bob and sway.
            if (isBand && Array.isArray(localM16) && localM16.length === 16) {
              const ang = -propTime * (Math.PI * 2.0 / 40.0);
              const cs = Math.cos(ang), sn = Math.sin(ang);
              // Rotate in prop-local XZ plane around vertical Y axis BEFORE applying localM16 (which carries Rx(-90) + T(0,1.22,0)):
              // M = p.matData * R_y(ang) * localM16
              if (!p.animMats) p.animMats = new Map();
              let abuf = p.animMats.get(di);
              if (!abuf) { abuf = new Float32Array(16); p.animMats.set(di, abuf); }
              const pm = p.matData;
              const r0 = pm[0] * cs - pm[8] * sn, r1 = pm[1] * cs - pm[9] * sn, r2 = pm[2] * cs - pm[10] * sn;
              const r8 = pm[0] * sn + pm[8] * cs, r9 = pm[1] * sn + pm[9] * cs, r10 = pm[2] * sn + pm[10] * cs;
              for (let c = 0; c < 4; c += 1) {
                const lx = localM16[c * 4], ly = localM16[c * 4 + 1], lz = localM16[c * 4 + 2], lw = localM16[c * 4 + 3];
                abuf[c * 4] = r0 * lx + pm[4] * ly + r8 * lz + pm[12] * lw;
                abuf[c * 4 + 1] = r1 * lx + pm[5] * ly + r9 * lz + pm[13] * lw;
                abuf[c * 4 + 2] = r2 * lx + pm[6] * ly + r10 * lz + pm[14] * lw;
                abuf[c * 4 + 3] = lw;
              }
              b.matrices.push(abuf);
              S.hasActiveAnim = true;
            } else if (p.tpl && p.tpl.includes("drone")) {
              const phase = (wx * 0.31 + wz * 0.17);
              const ang = Math.sin(propTime * 0.8 + phase) * 0.18;
              const bobY = Math.sin(propTime * 2.2 + phase) * 0.08;
              const cs = Math.cos(ang), sn = Math.sin(ang);
              if (!p.animMats) p.animMats = new Map();
              let abuf = p.animMats.get(di);
              if (!abuf) { abuf = new Float32Array(16); p.animMats.set(di, abuf); }
              abuf[0] = baseMat[0] * cs + baseMat[8] * sn;
              abuf[1] = baseMat[1] * cs + baseMat[9] * sn;
              abuf[2] = baseMat[2] * cs + baseMat[10] * sn;
              abuf[3] = baseMat[3];
              abuf[4] = baseMat[4];
              abuf[5] = baseMat[5];
              abuf[6] = baseMat[6];
              abuf[7] = baseMat[7];
              abuf[8] = -baseMat[0] * sn + baseMat[8] * cs;
              abuf[9] = -baseMat[1] * sn + baseMat[9] * cs;
              abuf[10] = -baseMat[2] * sn + baseMat[10] * cs;
              abuf[11] = baseMat[11];
              abuf[12] = baseMat[12];
              abuf[13] = baseMat[13] + bobY;
              abuf[14] = baseMat[14];
              abuf[15] = baseMat[15];
              b.matrices.push(abuf);
              S.hasActiveAnim = true;
            } else {
              b.matrices.push(baseMat);
            }
          }
        }
      } else if (cat === "chest_item" && tpl.shape === "crystal") {
        // Only floating collectible pickups (Aurylene / protocol cards / coins) without a bound mesh
        // use the subtle glowing crystal octahedron; never draw fake neon blue/purple/orange boxes.
        const tint = tpl.tint || [0.95, 0.82, 0.36, 1];
        const skey = `crystal:${tint.join(",")}`;
        let sb = shapeBatches.get(skey);
        if (!sb) {
          sb = {
            geo: shapes.crystal,
            mat: {
              look: "lit",
              layout: 0,
              blend: "opaque",
              tier: "structuralOnly",
              baseColor: tint,
              RoughnessMin: 0.18,
              RoughnessMax: 0.35,
              Metallic: 0.35,
              emission: "mask",
              emissiveColor: [tint[0] * 0.55, tint[1] * 0.45, tint[2] * 0.2],
            },
            matrices: [],
          };
          shapeBatches.set(skey, sb);
        }
        sb.matrices.push(p.matData);
      }

      S.stats.props += 1;
      if (!p.hasStory && dist < 82) {
        // Prioritize chests, collectibles with icons, devices, and ores over generic grass tufts
        const prio = (p.subKind === "chest" ? 0 : p.icon ? 1 : cat === "chest_item" ? 2 : cat === "device_travel" ? 3 : cat === "enemy" ? 4 : 5);
        pinCandidates.push({ p, wy, distSq, prio, hOff: Math.min(2.4, Math.max(1.15, (tpl.size || 1.2) * 0.85)) });
      }
    }

    // Upload all batched prop & shape matrices into one GPU arena and issue instanced draws
    let totalFloats = 0;
    for (const b of meshBatches.values()) totalFloats += b.matrices.length * 16;
    for (const sb of shapeBatches.values()) totalFloats += sb.matrices.length * 16;
    if (totalFloats > 0) {
      const arena = instanceArena("props", totalFloats);
      const data = arena.data;
      let offset = 0;
      for (const b of meshBatches.values()) {
        b.offset = offset;
        for (const m of b.matrices) { data.set(m, offset); offset += 16; }
        b.count = b.matrices.length;
      }
      for (const sb of shapeBatches.values()) {
        sb.offset = offset;
        for (const m of sb.matrices) { data.set(m, offset); offset += 16; }
        sb.count = sb.matrices.length;
      }
      uploadArena(arena, offset);
      ctx.boundMat = null;

      const orderedMeshBatches = [...meshBatches.values()].sort((a, b) => {
        const ma = materials[a.matIdx] || {};
        const mb = materials[b.matIdx] || {};
        const ba = ma.blend && !["opaque", "alphaTest"].includes(ma.blend) ? 1 : 0;
        const bb = mb.blend && !["opaque", "alphaTest"].includes(mb.blend) ? 1 : 0;
        return (ba - bb) || ((ma.queue || 2000) - (mb.queue || 2000)) || (a.matIdx - b.matIdx);
      });

      for (const b of orderedMeshBatches) {
        const sub = b.mesh.submeshes[b.submesh] || b.mesh.submeshes[0];
        if (!sub || !sub.count) continue;
        const mat = materials[b.matIdx] || { look: "lit", layout: 0, tier: "conditional", baseColor: [0.85, 0.84, 0.82, 1] };
        bindMaterial(ctx, mat, { meshIdx: -4, lod: b.lod, mirrored: false });
        if (b.mesh.motion) bindFixtureMotion(ctx, b.mesh.motion);
        gl.bindVertexArray(b.mesh.vao);
        gl.bindBuffer(gl.ARRAY_BUFFER, arena.buffer);
        const base = b.offset * 4;
        for (let k = 0; k < 4; k += 1) gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, base + k * 16);
        gl.drawElementsInstanced(gl.TRIANGLES, sub.count, b.mesh.indexType, sub.start * b.mesh.indexBytes, b.count);
        S.stats.drawn += b.count;
        S.stats.triangles += (sub.count / 3) * b.count;
      }

      for (const sb of shapeBatches.values()) {
        bindMaterial(ctx, sb.mat, { meshIdx: -5, lod: 0, mirrored: false });
        gl.bindVertexArray(sb.geo.vao);
        gl.bindBuffer(gl.ARRAY_BUFFER, arena.buffer);
        const base = sb.offset * 4;
        for (let k = 0; k < 4; k += 1) gl.vertexAttribPointer(3 + k, 4, gl.FLOAT, false, 64, base + k * 16);
        gl.drawElementsInstanced(gl.TRIANGLES, sb.geo.count, sb.geo.indexType, 0, sb.count);
        S.stats.drawn += sb.count;
        S.stats.triangles += (sb.geo.count / 3) * sb.count;
      }
      gl.disable(gl.BLEND);
      gl.depthMask(true);
      ctx.boundMat = null;
    }

    if (pinCandidates.length) {
      pinCandidates.sort((a, b) => (a.prio - b.prio) || (a.distSq - b.distSq));
      for (const item of pinCandidates.slice(0, MAX_PROP_PINS)) {
        const { p, wy, hOff } = item;
        const title = isZh() ? (p.name?.zh || p.detailId) : (p.name?.en || p.name?.zh || p.detailId);
        const prompt = isZh()
          ? (p.interactPrompt?.zh || "")
          : (p.interactPrompt?.en || p.interactPrompt?.zh || "");
        S.propVisible.push({
          id: `proptag:${p.id}`,
          nodeId: p.id,
          type: `prop prop-${p.cat}`,
          badge: propBadgeEmoji(p.cat, p.subKind),
          iconHref: p.icon || "",
          title,
          interactPrompt: prompt,
          preview: p.detailId,
          x: p.pos[0],
          y: wy + hOff - 1.4,
          groundY: wy,
          z: p.pos[2],
          missionId: "",
        });
      }
    }
  }

  function ensureLineProg(ctx) {
    if (ctx.lineProg) return ctx.lineProg;
    const { gl } = ctx;
    const vs = gl.createShader(gl.VERTEX_SHADER);
    gl.shaderSource(vs, `#version 300 es
      layout(location=0) in vec3 aPos;
      layout(location=1) in vec4 aCol;
      uniform mat4 uViewProj;
      out vec4 vCol;
      void main() { vCol = aCol; gl_Position = uViewProj * vec4(aPos, 1.0); }`);
    gl.compileShader(vs);
    const fs = gl.createShader(gl.FRAGMENT_SHADER);
    gl.shaderSource(fs, `#version 300 es
      precision highp float;
      uniform sampler2D uSceneDepth;
      uniform int uUseSceneDepth;
      in vec4 vCol;
      out vec4 oCol;
      void main() {
        if (uUseSceneDepth == 1) {
          float sd = texelFetch(uSceneDepth, ivec2(gl_FragCoord.xy), 0).r;
          if (gl_FragCoord.z > sd + 0.00015) discard;
        }
        oCol = vCol;
      }`);
    gl.compileShader(fs);
    const prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    ctx.lineProg = {
      program: prog,
      uViewProj: gl.getUniformLocation(prog, "uViewProj"),
      uSceneDepth: gl.getUniformLocation(prog, "uSceneDepth"),
      uUseSceneDepth: gl.getUniformLocation(prog, "uUseSceneDepth"),
    };
    return ctx.lineProg;
  }

  function buildStoryOverlayVertices(overlay) {
    const out = [];
    const pushSeg = (ax, ay, az, bx, by, bz, c) => {
      out.push(ax, ay, az, c[0], c[1], c[2], c[3], bx, by, bz, c[0], c[1], c[2], c[3]);
    };

    // 0a. Cliff Climbing Ropes (`int_rope_port*` top winch -> bottom pad)
    if (S.propRopes && S.propRopes.length) {
      const ropeCol = [0.88, 0.74, 0.44, 0.90];
      for (const r of S.propRopes) {
        const ax = -r.a[0], az = r.a[2];
        const ay0 = r.a[1] !== 0 ? r.a[1] : sampleGroundY(ax, az);
        const bx = -r.b[0], bz = r.b[2];
        const by0 = r.b[1] !== 0 ? r.b[1] : sampleGroundY(bx, bz);
        if (ay0 >= by0) {
          pushSeg(ax, ay0 + 0.82, az, bx, by0 + 0.18, bz, ropeCol);
        } else {
          pushSeg(bx, by0 + 0.82, bz, ax, ay0 + 0.18, az, ropeCol);
        }
      }
    }

    // 0b. Zipline Pylon Cables (`travel_pole` world pulley `pa -> pb` transformed by exact 4x4 matrix,
    //     handling upside-down ceiling pylons like `script:8700040013:40005` and tilted pylons)
    if (S.propZiplines && S.propZiplines.length) {
      const zipCol = [0.32, 0.88, 0.98, 0.94];
      const strutCol = [0.24, 0.72, 0.90, 0.62];
      for (const z of S.propZiplines) {
        const hasPa = Array.isArray(z.pa) && z.pa.length >= 3;
        const hasPb = Array.isArray(z.pb) && z.pb.length >= 3;
        const baseAx = -z.a[0], baseAz = z.a[2];
        const baseAy = z.a[1] !== 0 ? z.a[1] : sampleGroundY(baseAx, baseAz);
        const baseBx = -z.b[0], baseBz = z.b[2];
        const baseBy = z.b[1] !== 0 ? z.b[1] : sampleGroundY(baseBx, baseBz);

        const ax = hasPa ? -z.pa[0] : baseAx;
        const az = hasPa ? z.pa[2] : baseAz;
        const ay = hasPa ? (z.a[1] !== 0 ? z.pa[1] : baseAy + z.pa[1]) : (baseAy + 6.05);
        const bx = hasPb ? -z.pb[0] : baseBx;
        const bz = hasPb ? z.pb[2] : baseBz;
        const by = hasPb ? (z.b[1] !== 0 ? z.pb[1] : baseBy + z.pb[1]) : (baseBy + 6.05);

        // Subtle anchor-to-pulley indicator for inverted/tilted pylons so pulley attachment is unmistakable
        if (typeof z.upA === "number" && z.upA < 0) pushSeg(baseAx, baseAy, baseAz, ax, ay, az, strutCol);
        if (typeof z.upB === "number" && z.upB < 0) pushSeg(baseBx, baseBy, baseBz, bx, by, bz, strutCol);

        const segs = 8;
        const sag = Math.min(0.65, Math.max(0.18, Math.hypot(bx - ax, bz - az) * 0.008));
        let px = ax, py = ay, pz = az;
        for (let s = 1; s <= segs; s += 1) {
          const t = s / segs;
          const nx = ax + (bx - ax) * t;
          const ny = ay + (by - ay) * t - 4 * sag * t * (1 - t);
          const nz = az + (bz - az) * t;
          pushSeg(px, py, pz, nx, ny, nz, zipCol);
          px = nx; py = ny; pz = nz;
        }
      }
    }

    // 0c. Map Boundaries & Out-of-Bounds Illegal Area Fences (`LevelData.airWalls` + `worldBounds`)
    if (S.showBounds) {
      const airWalls = S.propBoundaries?.airWalls || [];
      for (const aw of airWalls) {
        const pts = aw.pts || [];
        if (pts.length < 2) continue;
        const isPerm = aw.defaultOn !== false;
        const mainCol = isPerm ? [1.0, 0.30, 0.24, 0.92] : [1.0, 0.68, 0.18, 0.84];
        const barCol = isPerm ? [1.0, 0.38, 0.28, 0.56] : [1.0, 0.72, 0.24, 0.48];
        const rawY0 = Number.isFinite(aw.vy?.[0]) ? aw.vy[0] : (Number.isFinite(aw.y?.[0]) ? aw.y[0] : 0);
        const rawY1 = Number.isFinite(aw.vy?.[1]) ? aw.vy[1] : (Number.isFinite(aw.y?.[1]) ? aw.y[1] : rawY0 + 8);
        const y0 = rawY0;
        const y1 = Math.min(y0 + 11.0, Math.max(y0 + 3.6, rawY1));
        const yMid = y0 + (y1 - y0) * 0.5;
        for (let i = 0; i < pts.length - 1; i += 1) {
          const ax = -pts[i][0], az = pts[i][1];
          const bx = -pts[i + 1][0], bz = pts[i + 1][1];
          const segLen = Math.hypot(bx - ax, bz - az);
          if (segLen < 0.25) continue;
          pushSeg(ax, y0, az, bx, y0, bz, mainCol);
          pushSeg(ax, yMid, az, bx, yMid, bz, barCol);
          pushSeg(ax, y1, az, bx, y1, bz, mainCol);
          const panels = Math.max(1, Math.min(48, Math.ceil(segLen / 7.5)));
          for (let k = 0; k <= panels; k += 1) {
            const t = k / panels;
            const vx = ax + (bx - ax) * t;
            const vz = az + (bz - az) * t;
            pushSeg(vx, y0, vz, vx, y1, vz, k === 0 || k === panels ? mainCol : barCol);
            if (k < panels) {
              const tNext = (k + 1) / panels;
              const nx = ax + (bx - ax) * tNext;
              const nz = az + (bz - az) * tNext;
              pushSeg(vx, y0, vz, nx, y1, nz, barCol);
            }
          }
        }
      }

      const wb = S.propBoundaries?.worldBounds || S.levelMap?.[S.mapLevelId]?.worldBounds || overlay?.worldBounds;
      if (wb && Number.isFinite(wb.minX) && Number.isFinite(wb.maxX) && Number.isFinite(wb.minZ) && Number.isFinite(wb.maxZ)) {
        const perimCol = [0.98, 0.22, 0.48, 0.88];
        const postCol = [0.98, 0.28, 0.54, 0.55];
        const corners = [
          [-wb.minX, wb.minZ],
          [-wb.maxX, wb.minZ],
          [-wb.maxX, wb.maxZ],
          [-wb.minX, wb.maxZ],
        ];
        for (let ci = 0; ci < 4; ci += 1) {
          const [c0x, c0z] = corners[ci];
          const [c1x, c1z] = corners[(ci + 1) % 4];
          const edgeLen = Math.hypot(c1x - c0x, c1z - c0z);
          const steps = Math.max(4, Math.min(80, Math.ceil(edgeLen / 28)));
          let prevX = c0x, prevZ = c0z, prevY = sampleGroundY(c0x, c0z);
          for (let s = 1; s <= steps; s += 1) {
            const t = s / steps;
            const curX = c0x + (c1x - c0x) * t;
            const curZ = c0z + (c1z - c0z) * t;
            const curY = sampleGroundY(curX, curZ);
            pushSeg(prevX, prevY + 0.5, prevZ, curX, curY + 0.5, curZ, perimCol);
            pushSeg(prevX, prevY + 14.0, prevZ, curX, curY + 14.0, curZ, perimCol);
            if (s % 2 === 0 || s === steps) {
              pushSeg(curX, curY, curZ, curX, curY + 14.0, curZ, postCol);
            }
            prevX = curX; prevZ = curZ; prevY = curY;
          }
        }
      }
    }

    if (!overlay || S.routeMode === "off") return new Float32Array(out);
    const pushDirectedLine = (ax, ay, az, bx, by, bz, lineCol, chevCol, chevStep = 10) => {
      const dx = bx - ax, dy = by - ay, dz = bz - az;
      const len = Math.hypot(dx, dy, dz);
      if (len < 0.5) return;
      pushSeg(ax, ay, az, bx, by, bz, lineCol);
      if (!chevCol) return;
      const ux = dx / len, uy = dy / len, uz = dz / len;
      const rx = -uz, rz = ux;
      const step = Math.max(chevStep, len / 6);
      for (let d = step * 0.5; d < len - 1.5; d += step) {
        const px = ax + ux * d, py = ay + uy * d + 0.05, pz = az + uz * d;
        const cx = px - ux * 1.05, cy = py - uy * 1.05, cz = pz - uz * 1.05;
        pushSeg(px, py, pz, cx + rx * 0.62, cy, cz + rz * 0.62, chevCol);
        pushSeg(px, py, pz, cx - rx * 0.62, cy, cz - rz * 0.62, chevCol);
      }
    };

    // 1. Authored Quest Objective Route (`MissionRuntimeAsset.questDic[*].prevQuestIdList`)
    //    Drawn in crisp Teal/Cyan so the 100%-exact game objective path is visually distinct from Story triggers!
    const qEdges = overlay.questEdges || [];
    const hasQuestRoute = qEdges.length > 0;
    const questLineCol = [0.18, 0.84, 0.74, 0.86];
    const questChevCol = [0.55, 0.96, 0.88, 0.9];
    for (const qe of qEdges) {
      const ax = -qe.ax, az = qe.az;
      const ay = (qe.ay !== null && Number.isFinite(qe.ay) ? qe.ay : sampleGroundY(ax, az)) + 0.28;
      const bx = -qe.bx, bz = qe.bz;
      const by = (qe.by !== null && Number.isFinite(qe.by) ? qe.by : sampleGroundY(bx, bz)) + 0.28;
      pushDirectedLine(ax, ay, az, bx, by, bz, questLineCol, questChevCol, 14);
    }

    const stops = overlay.stops || [];
    const pts = stops.map((st) => {
      const wx = -st.x;
      const wz = st.z;
      const wy = (st.y !== null && Number.isFinite(st.y) ? st.y : sampleGroundY(wx, wz)) + 0.42;
      return { ...st, wx, wy, wz };
    });

    // 2. Story Trigger Progression Segments (Orange line + Yellow directional chevrons)
    //    In `focus` mode (default), draw source-backed Story transitions AND the active stop's
    //    immediate `prev -> current -> next` segments (or local <= 95 m steps when a dungeon has no Quest DAG),
    //    preventing speculative whole-map zig-zag clutter!
    if (S.routeMode !== "quest") {
      const activeIdx = pts.findIndex((p) => p.selected || p.progState === "current");
      const edgeMap = overlay.flowEdgeMap || {};
      for (let i = 0; i < pts.length - 1; i += 1) {
        const a = pts[i], b = pts[i + 1];
        const dx = b.wx - a.wx, dy = b.wy - a.wy, dz = b.wz - a.wz;
        const len = Math.hypot(dx, dy, dz);
        if (len < 0.5) continue;
        const ev = edgeMap[`${a.id}|${b.id}`] || "presentation_order";
        const isImmediateActive = activeIdx >= 0 && (i === activeIdx || i === activeIdx - 1);
        if (S.routeMode === "focus") {
          const allowFocus = isImmediateActive || ev === "source" || (!hasQuestRoute && len <= 95);
          if (!allowFocus) continue;
        }
        const isPast = a.progState === "past" && b.progState === "past" && !isImmediateActive;
        const pathCol = isImmediateActive
          ? [1.0, 0.56, 0.16, 0.96]
          : isPast
            ? [0.85, 0.42, 0.18, 0.36]
            : [0.96, 0.45, 0.16, 0.78];
        const arrowCol = isImmediateActive
          ? [1.0, 0.9, 0.32, 0.98]
          : isPast
            ? null
            : [1.0, 0.82, 0.3, 0.82];
        pushDirectedLine(a.wx, a.wy, a.wz, b.wx, b.wy, b.wz, pathCol, arrowCol, 9);
      }
    }

    // 3. 3D Trigger Volumes (box / sphere / ring) + Yellow vertical active beacon
    //    In `focus` mode (`任务+当前步`), only draw the full 3D trigger wireframe box/sphere for the
    //    ACTIVE step (`active`), keeping other mission stops as subtle ground rings without purple box clutter.
    for (const st of pts) {
      const active = !!(st.selected || st.progState === "current");
      if (S.routeMode === "quest" && !active) continue;
      const isPast = st.progState === "past" && !active;
      const col = active
        ? [1.0, 0.88, 0.24, 0.98]
        : st.bestTier === "exact"
          ? [0.94, 0.38, 0.14, isPast ? 0.26 : 0.52]
          : [0.86, 0.62, 0.28, isPast ? 0.22 : 0.42];
      if (active) {
        pushSeg(st.wx, st.wy - 0.35, st.wz, st.wx, st.wy + 9.0, st.wz, [1.0, 0.9, 0.35, 0.94]);
      }
      const sh = (active || S.routeMode === "all") ? st.triggerShape : null;
      if (sh && sh.type === "box" && Number(sh.size?.x) > 0 && Number(sh.size?.z) > 0 && Number(sh.size.x) <= 70 && Number(sh.size.z) <= 70) {
        const cx = -(Number(sh.position?.x ?? st.x));
        const cz = Number(sh.position?.z ?? st.z);
        const cy = Number.isFinite(Number(sh.position?.y)) ? Number(sh.position.y) : st.wy;
        const hx = Number(sh.size.x) / 2;
        const hy = Math.max(1.2, Math.min(8.0, Number(sh.size.y || 3.0) / 2));
        const hz = Number(sh.size.z) / 2;
        const yaw = -(Number(sh.rotation?.y || 0) * Math.PI) / 180;
        const c = Math.cos(yaw), s = Math.sin(yaw);
        const corner = (lx, ly, lz) => [cx + lx * c + lz * s, cy + ly, cz - lx * s + lz * c];
        const b0 = corner(-hx, -hy, -hz), b1 = corner(hx, -hy, -hz), b2 = corner(hx, -hy, hz), b3 = corner(-hx, -hy, hz);
        const t0 = corner(-hx, hy, -hz), t1 = corner(hx, hy, -hz), t2 = corner(hx, hy, hz), t3 = corner(-hx, hy, hz);
        for (const [p, q] of [[b0, b1], [b1, b2], [b2, b3], [b3, b0], [t0, t1], [t1, t2], [t2, t3], [t3, t0], [b0, t0], [b1, t1], [b2, t2], [b3, t3]]) {
          pushSeg(p[0], p[1], p[2], q[0], q[1], q[2], col);
        }
      } else if (sh && sh.type === "sphere" && Number(sh.radius) > 0 && Number(sh.radius) <= 35) {
        const cx = -(Number(sh.position?.x ?? st.x));
        const cz = Number(sh.position?.z ?? st.z);
        const cy = Number.isFinite(Number(sh.position?.y)) ? Number(sh.position.y) : st.wy;
        const rad = Math.min(35, Number(sh.radius));
        const segs = 24;
        for (const yOff of [0, Math.min(2.2, rad * 0.4)]) {
          for (let s = 0; s < segs; s += 1) {
            const a0 = (s / segs) * Math.PI * 2, a1 = ((s + 1) / segs) * Math.PI * 2;
            pushSeg(cx + Math.cos(a0) * rad, cy + yOff, cz + Math.sin(a0) * rad, cx + Math.cos(a1) * rad, cy + yOff, cz + Math.sin(a1) * rad, col);
          }
        }
      } else {
        // Subtle ring at stop anchor
        const rad = active ? 2.4 : 1.35;
        const segs = 16;
        for (let s = 0; s < segs; s += 1) {
          const a0 = (s / segs) * Math.PI * 2, a1 = ((s + 1) / segs) * Math.PI * 2;
          pushSeg(st.wx + Math.cos(a0) * rad, st.wy, st.wz + Math.sin(a0) * rad, st.wx + Math.cos(a1) * rad, st.wy, st.wz + Math.sin(a1) * rad, col);
        }
      }
    }
    return new Float32Array(out);
  }

  function drawStoryOverlay(ctx, viewProj, sceneDepthTex = null) {
    const hasCables = Boolean((S.propRopes && S.propRopes.length) || (S.propZiplines && S.propZiplines.length));
    const hasBoundsGeom = Boolean(S.showBounds && (S.propBoundaries || S.levelMap?.[S.mapLevelId]?.worldBounds));
    const overlay = (S.showPins && S.routeMode !== "off")
      ? activeStoryOverlayForScene()
      : null;
    const hasStoryGeom = Boolean(overlay && ((overlay.stops || []).length || (overlay.questEdges || []).length));
    if (!hasStoryGeom && !hasCables && !hasBoundsGeom) return;
    const { gl } = ctx;
    const sig = `${overlay?.levelId || S.mapLevelId || S.levelId}|${overlay?.missionId || ""}|${S.routeMode}|${S.showBounds ? 1 : 0}|${S.propBoundaries?.airWalls?.length || 0}|${S.propRopes?.length || 0}|${S.propZiplines?.length || 0}|${overlay?.stepIndex ?? -1}|${(overlay?.stops || []).length}|${(overlay?.questEdges || []).length}|${overlay?.stops?.find((s) => s.selected)?.id || ""}|${S.terrain.filter((t) => t.heights).length}`;
    if (!S.lineGeo) {
      const vao = gl.createVertexArray();
      const vbo = gl.createBuffer();
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 28, 0);
      gl.enableVertexAttribArray(1);
      gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 28, 12);
      gl.bindVertexArray(null);
      S.lineGeo = { vao, vbo, count: 0, sig: "" };
    }
    if (S.lineGeo.sig !== sig) {
      const data = buildStoryOverlayVertices(overlay);
      gl.bindBuffer(gl.ARRAY_BUFFER, S.lineGeo.vbo);
      gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW);
      S.lineGeo.count = data.length / 7;
      S.lineGeo.sig = sig;
    }
    if (!S.lineGeo.count) return;
    const lp = ensureLineProg(ctx);
    gl.useProgram(lp.program);
    gl.uniformMatrix4fv(lp.uViewProj, false, viewProj);
    if (sceneDepthTex) {
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, sceneDepthTex);
      gl.uniform1i(lp.uSceneDepth, 0);
      gl.uniform1i(lp.uUseSceneDepth, 1);
      gl.disable(gl.DEPTH_TEST);
    } else {
      gl.uniform1i(lp.uUseSceneDepth, 0);
      gl.enable(gl.DEPTH_TEST);
    }
    gl.depthMask(false);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.bindVertexArray(S.lineGeo.vao);
    gl.drawArrays(gl.LINES, 0, S.lineGeo.count);
    gl.bindVertexArray(null);
    gl.depthMask(true);
    gl.disable(gl.BLEND);
  }

  function buildLaserBeamVertices() {
    const props = S.propLevel?.props || [];
    if (!props.length || S.propMode === "off") return new Float32Array(0);
    const lasers = props.filter((p) => p && p.subKind === "laser" && Array.isArray(p.m) && p.m.length === 16);
    if (!lasers.length) return new Float32Array(0);
    const out = [];
    const pushSeg = (ax, ay, az, bx, by, bz, r, g, b, a) => {
      out.push(ax, ay, az, r, g, b, a, bx, by, bz, r, g, b, a);
    };
    const templates = S.propCatalog?.templates || {};
    for (const p of lasers) {
      const m = p.m;
      const ox = m[12], oy = m[13], oz = m[14];
      let dx = m[8], dy = m[9], dz = m[10];
      const dlen = Math.hypot(dx, dy, dz) || 1;
      dx /= dlen; dy /= dlen; dz /= dlen;
      const tpl = templates[p.tpl] || {};
      const isTower = Number(tpl.size || 0) > 3.0;
      const yOffsets = isTower ? [1.2, 2.5, 3.8] : [0.0];
      // PRESENTATION ONLY: Build perpendicular basis for volumetric beam bundle
      let ux = 0, uy = 1, uz = 0;
      if (Math.abs(dy) > 0.9) { ux = 1; uy = 0; uz = 0; }
      let rx = dy * uz - dz * uy, ry = dz * ux - dx * uz, rz = dx * uy - dy * ux;
      const rl = Math.hypot(rx, ry, rz) || 1;
      rx /= rl; ry /= rl; rz /= rl;
      const bx = ry * dz - rz * dy, by = rz * dx - rx * dz, bz = rx * dy - ry * dx;
      const boxes = collectObstacleBoxes(ox + dx * 10, oy + (isTower ? 2.5 : 0), oz + dz * 10, 26);
      for (const yOff of yOffsets) {
        const sx = ox, sy = oy + yOff, sz = oz;
        let len = 22.0;
        for (let i = 0; i < boxes.length; i += 1) {
          const box = boxes[i];
          if (pointInBox(sx, sy, sz, box, 0.2)) continue;
          const hit = rayBoxSlab(sx, sy, sz, dx, dy, dz, box, 0.05);
          if (hit && hit[0] > 0.35 && hit[0] < len) len = hit[0];
        }
        const ex = sx + dx * len, ey = sy + dy * len, ez = sz + dz * len;
        // White-hot inner core
        pushSeg(sx, sy, sz, ex, ey, ez, 1.0, 0.92, 0.94, 0.95);
        // Glowing crimson-red outer halo (4 offset strands)
        const off = 0.045;
        for (const [sa, sb] of [[off, 0], [-off, 0], [0, off], [0, -off]]) {
          const px = rx * sa + bx * sb, py = ry * sa + by * sb, pz = rz * sa + bz * sb;
          pushSeg(sx + px, sy + py, sz + pz, ex + px, ey + py, ez + pz, 1.0, 0.14, 0.22, 0.65);
        }
        // Impact flare cross at endpoint
        const f = 0.18;
        pushSeg(ex - rx * f, ey - ry * f, ez - rz * f, ex + rx * f, ey + ry * f, ez + rz * f, 1.0, 0.45, 0.35, 0.85);
        pushSeg(ex - bx * f, ey - by * f, ez - bz * f, ex + bx * f, ey + by * f, ez + bz * f, 1.0, 0.45, 0.35, 0.85);
      }
    }
    return new Float32Array(out);
  }

  function drawLaserBeams(ctx, viewProj, sceneDepthTex = null) {
    if (S.propMode === "off" || !S.propLevel?.props?.length) return;
    const { gl } = ctx;
    const readyChunks = [...S.chunks.values()].filter((c) => c.state === "ready").length;
    const sig = `${S.mapLevelId || S.levelId}|${S.propLevel.props.length}|${readyChunks}|${S.lastDynSig}`;
    if (!S.laserGeo) {
      const vao = gl.createVertexArray();
      const vbo = gl.createBuffer();
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 28, 0);
      gl.enableVertexAttribArray(1);
      gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 28, 12);
      gl.bindVertexArray(null);
      S.laserGeo = { vao, vbo, count: 0, sig: "" };
    }
    if (S.laserGeo.sig !== sig) {
      const data = buildLaserBeamVertices();
      gl.bindBuffer(gl.ARRAY_BUFFER, S.laserGeo.vbo);
      gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW);
      S.laserGeo.count = data.length / 7;
      S.laserGeo.sig = sig;
    }
    if (!S.laserGeo.count) return;
    const lp = ensureLineProg(ctx);
    gl.useProgram(lp.program);
    gl.uniformMatrix4fv(lp.uViewProj, false, viewProj);
    if (sceneDepthTex) {
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, sceneDepthTex);
      gl.uniform1i(lp.uSceneDepth, 0);
      gl.uniform1i(lp.uUseSceneDepth, 1);
      gl.disable(gl.DEPTH_TEST);
    } else {
      gl.uniform1i(lp.uUseSceneDepth, 0);
      gl.enable(gl.DEPTH_TEST);
    }
    gl.depthMask(false);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
    gl.bindVertexArray(S.laserGeo.vao);
    gl.drawArrays(gl.LINES, 0, S.laserGeo.count);
    gl.bindVertexArray(null);
    gl.depthMask(true);
    gl.disable(gl.BLEND);
  }

  function scaledFlightDuration(toPos, baseDur = 540) {
    const rawSpd = window.WebUI?.mapRecovery?.getFlySpeed?.() ?? "1";
    const mul = Number(rawSpd);
    if (String(rawSpd) === "0" || mul === 0) return 0;
    const dist = Math.hypot(
      toPos[0] - S.camera.pos[0],
      toPos[1] - S.camera.pos[1],
      toPos[2] - S.camera.pos[2],
    );
    const distAdjusted = Math.min(1350, Math.max(240, baseDur + dist * 1.8));
    return Math.max(70, Math.round(distAdjusted / Math.max(0.25, mul || 1)));
  }

  function flyCameraTo(toPos, toYaw, toPitch, baseDur = 520, extra = null) {
    const dur = scaledFlightDuration(toPos, baseDur);
    const toFovDeg = Number.isFinite(Number(extra?.toFovDeg)) ? Number(extra.toFovDeg) : null;
    const toQuat = Array.isArray(extra?.toQuat) && extra.toQuat.length === 4 ? extra.toQuat.slice() : null;
    if (dur <= 0) {
      S.camera.pos = [...toPos];
      S.camera.yaw = toYaw;
      S.camera.pitch = Math.max(-1.45, Math.min(1.45, toPitch));
      S.camera.fovDeg = toFovDeg;
      S.camera.quat = toQuat;
      S.flight = null;
      S.lastSignature = "";
      S.dirty = true;
      return;
    }
    let dyaw = ((toYaw - S.camera.yaw + Math.PI * 3) % (Math.PI * 2)) - Math.PI;
    if (!Number.isFinite(dyaw)) dyaw = 0;
    const fromFovDeg = Number.isFinite(Number(S.camera.fovDeg)) ? Number(S.camera.fovDeg) : 60;
    S.camera.quat = null;
    S.flight = {
      t0: performance.now(),
      dur,
      fromPos: [...S.camera.pos],
      toPos: [...toPos],
      fromYaw: S.camera.yaw,
      toYaw: S.camera.yaw + dyaw,
      fromPitch: S.camera.pitch,
      toPitch: Math.max(-1.45, Math.min(1.45, toPitch)),
      fromFovDeg,
      toFovDeg,
      toQuat,
    };
    S.lastSignature = "";
    S.dirty = true;
  }

  function collectObstacleBoxes(tx, ty, tz, maxRadius) {
    const boxes = [];
    const dynFlags = S.dynControlsActive;
    for (const st of S.chunks.values()) {
      if (!st || st.state !== "ready" || !st.instances) continue;
      for (const inst of st.instances) {
        if (!inst || !inst.b) continue;
        if (inst.h !== undefined) continue; // skip coarse HLOD cluster proxy boxes
        if (inst.dc >= 0 && dynFlags && !dynFlags[inst.dc]) continue;
        const b = inst.b;
        const hx = b[3], hy = b[4], hz = b[5];
        if (hx <= 0.25 && hy <= 0.25 && hz <= 0.25) continue;
        if (Math.max(hx, hy, hz) > 220) continue; // skip whole-scene sky/horizon shells
        // Skip thin floor slabs well below target eye level
        if (b[1] + hy < ty - 0.35) continue;
        const dx = Math.abs(b[0] - tx) - hx;
        const dy = Math.abs(b[1] - ty) - hy;
        const dz = Math.abs(b[2] - tz) - hz;
        if (dx > maxRadius || dy > maxRadius || dz > maxRadius) continue;
        // Only collide with instances that have at least one solid opaque/alphaTest draw
        const hasSolid = inst.rows && inst.rows.some((r) => !r.hidden && !r.blended);
        if (!hasSolid) continue;
        boxes.push(b);
      }
    }
    return boxes;
  }

  function rayBoxSlab(ox, oy, oz, dx, dy, dz, b, pad = 0) {
    const minX = b[0] - b[3] - pad, maxX = b[0] + b[3] + pad;
    const minY = b[1] - b[4] - pad, maxY = b[1] + b[4] + pad;
    const minZ = b[2] - b[5] - pad, maxZ = b[2] + b[5] + pad;
    let tmin = -1e9, tmax = 1e9;
    if (Math.abs(dx) < 1e-7) {
      if (ox < minX || ox > maxX) return null;
    } else {
      let t1 = (minX - ox) / dx, t2 = (maxX - ox) / dx;
      if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; }
      tmin = Math.max(tmin, t1); tmax = Math.min(tmax, t2);
      if (tmin > tmax) return null;
    }
    if (Math.abs(dy) < 1e-7) {
      if (oy < minY || oy > maxY) return null;
    } else {
      let t1 = (minY - oy) / dy, t2 = (maxY - oy) / dy;
      if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; }
      tmin = Math.max(tmin, t1); tmax = Math.min(tmax, t2);
      if (tmin > tmax) return null;
    }
    if (Math.abs(dz) < 1e-7) {
      if (oz < minZ || oz > maxZ) return null;
    } else {
      let t1 = (minZ - oz) / dz, t2 = (maxZ - oz) / dz;
      if (t1 > t2) { const tmp = t1; t1 = t2; t2 = tmp; }
      tmin = Math.max(tmin, t1); tmax = Math.min(tmax, t2);
      if (tmin > tmax) return null;
    }
    if (tmax < 0) return null;
    return [tmin, tmax];
  }

  function pointInBox(px, py, pz, b, pad = 0) {
    return Math.abs(px - b[0]) <= b[3] + pad
      && Math.abs(py - b[1]) <= b[4] + pad
      && Math.abs(pz - b[2]) <= b[5] + pad;
  }

  function findClearCameraPose(target, prefDirXZ, desiredDist, desiredHeight, opts = {}) {
    const [tx, ty, tz] = target;
    const minDist = Number.isFinite(opts.minDist) ? opts.minDist : 3.2;
    const wallMargin = 0.85;
    let bx = -prefDirXZ[0], bz = -prefDirXZ[1]; // direction from target toward camera
    const blen = Math.hypot(bx, bz);
    if (blen > 1e-5) { bx /= blen; bz /= blen; }
    else { bx = 0; bz = 1; }

    const boxes = collectObstacleBoxes(tx, ty, tz, desiredDist + 16);
    const probeRay = (dirX, dirY, dirZ, reqDist) => {
      let clearDist = reqDist;
      let blocked = false;
      // 1. Terrain heightfield clearance along the ray
      const steps = 6;
      for (let s = 1; s <= steps; s += 1) {
        const t = (reqDist * s) / steps;
        const px = tx + dirX * t;
        const py = ty + dirY * t;
        const pz = tz + dirZ * t;
        const gy = sampleGroundY(px, pz);
        const minClearY = s === steps ? gy + 1.15 : gy + 0.35;
        if (Number.isFinite(gy) && py < minClearY) {
          clearDist = Math.min(clearDist, Math.max(minDist, t - 1.2));
          blocked = true;
          break;
        }
      }
      // 2. Solid opaque AABB obstacles along sightline and at camera position
      for (let i = 0; i < boxes.length; i += 1) {
        const b = boxes[i];
        const targetInside = pointInBox(tx, ty, tz, b, 0.15);
        const hit = rayBoxSlab(tx, ty, tz, dirX, dirY, dirZ, b, 0.35);
        if (!hit) continue;
        const [tEnter, tExit] = hit;
        if (!targetInside) {
          if (tEnter > 0.4 && tEnter < clearDist) {
            clearDist = Math.max(minDist, tEnter - wallMargin);
            blocked = true;
          }
        } else {
          // Enclosing room/corridor shell: keep camera inside the room's ceiling/walls
          if (b[3] < 85 && b[5] < 85 && b[4] < 26 && b[1] + b[4] > ty + 1.6) {
            if (tExit > minDist + wallMargin && tExit < clearDist) {
              clearDist = Math.max(minDist, tExit - wallMargin);
              blocked = true;
            }
          }
        }
      }
      const cx = tx + dirX * clearDist;
      const cy = ty + dirY * clearDist;
      const cz = tz + dirZ * clearDist;
      let insideWall = false;
      for (let i = 0; i < boxes.length; i += 1) {
        const b = boxes[i];
        if (!pointInBox(tx, ty, tz, b, 0.15) && pointInBox(cx, cy, cz, b, 0.45)) {
          insideWall = true;
          break;
        }
      }
      return { clearDist, blocked, insideWall, pos: [cx, cy, cz] };
    };

    const azOffsets = [0, 28, -28, 58, -58, 92, -92, 130, -130, 175];
    const heightCands = [desiredHeight];
    if (desiredHeight > 2.4) heightCands.push(Math.max(1.4, Math.min(2.2, desiredHeight * 0.42)));
    heightCands.push(desiredHeight + Math.min(6.0, desiredDist * 0.35));

    let best = null;
    for (let hi = 0; hi < heightCands.length; hi += 1) {
      const h = heightCands[hi];
      for (let ai = 0; ai < azOffsets.length; ai += 1) {
        const rad = (azOffsets[ai] * Math.PI) / 180;
        const cs = Math.cos(rad), sn = Math.sin(rad);
        const rx = bx * cs - bz * sn;
        const rz = bx * sn + bz * cs;
        const totalLen = Math.hypot(rx * desiredDist, h, rz * desiredDist) || 1;
        const dirX = (rx * desiredDist) / totalLen;
        const dirY = h / totalLen;
        const dirZ = (rz * desiredDist) / totalLen;
        const res = probeRay(dirX, dirY, dirZ, totalLen);
        const angPenalty = Math.abs(azOffsets[ai]) / 180;
        const hPenalty = hi * 0.25;
        const distFrac = Math.min(1, res.clearDist / Math.max(minDist, totalLen));
        const score = (res.insideWall ? -50 : 0)
          + (!res.blocked ? 10 : 0)
          + distFrac * 6
          - angPenalty * 1.4
          - hPenalty;
        if (!best || score > best.score) {
          best = { score, ...res };
        }
        // Fast path: preferred angle & height is completely unobstructed
        if (hi === 0 && ai === 0 && !res.blocked && !res.insideWall) break;
      }
      if (best && !best.blocked && !best.insideWall && hi === 0) break;
    }

    const camPos = best ? best.pos.slice() : [tx + bx * desiredDist, ty + desiredHeight, tz + bz * desiredDist];
    const gy = sampleGroundY(camPos[0], camPos[2]);
    if (Number.isFinite(gy) && camPos[1] < gy + 1.15) camPos[1] = gy + 1.15;
    const lookDx = tx - camPos[0];
    const lookDy = ty - camPos[1];
    const lookDz = tz - camPos[2];
    const horiz = Math.max(0.01, Math.hypot(lookDx, lookDz));
    const toYaw = Math.atan2(lookDx, -lookDz);
    const toPitch = Math.max(-1.35, Math.min(1.25, Math.atan2(lookDy, horiz)));
    return { camPos, toYaw, toPitch };
  }

  function clearShipBookmark() {
    if (!S.shipBookmark) return;
    S.shipBookmark = null;
    S.shipClue = 0;
    const url = new URL(location.href);
    url.searchParams.delete("ship");
    url.searchParams.delete("clue");
    history.replaceState(history.state, "", url);
    renderShipControls();
    S.dirty = true;
  }

  function centerCameraOnPoint(target, opts = {}) {
    clearShipBookmark();
    if (S.dimension !== "3d" || !Array.isArray(target) || target.length < 3) return;
    const [tx, ty, tz] = target.map(Number);
    if (!Number.isFinite(tx) || !Number.isFinite(ty) || !Number.isFinite(tz)) return;
    const { fwd } = cameraBasis(S.camera);
    const flen = Math.hypot(fwd[0], fwd[1], fwd[2]) || 1;
    const fx = fwd[0] / flen;
    const fy = fwd[1] / flen;
    const fz = fwd[2] / flen;
    const minDist = Number.isFinite(opts.minDist) ? opts.minDist : 4.5;
    const maxDist = Number.isFinite(opts.maxDist) ? opts.maxDist : 85.0;
    const defaultDist = Number.isFinite(opts.defaultDist) ? opts.defaultDist : 18.0;
    const curDepth = (tx - S.camera.pos[0]) * fx + (ty - S.camera.pos[1]) * fy + (tz - S.camera.pos[2]) * fz;
    const desiredDist = (curDepth >= minDist && curDepth <= maxDist) ? curDepth : defaultDist;
    const desiredHeight = Math.max(1.5, Math.min(desiredDist * 0.65, Math.max(1.8, -fy * desiredDist)));
    const { camPos, toYaw, toPitch } = findClearCameraPose(
      [tx, ty, tz],
      [fx, fz],
      desiredDist,
      desiredHeight,
      { minDist },
    );
    if (opts.instant) {
      S.camera.pos = camPos;
      S.camera.yaw = toYaw;
      S.camera.pitch = toPitch;
      S.camera.quat = null;
      S.flight = null;
      S.lastSignature = "";
      S.dirty = true;
    } else {
      flyCameraTo(camPos, toYaw, toPitch, opts.baseDur || 440);
    }
  }

  function centerOnTarget(stepTarget) {
    if (S.dimension !== "3d" || !stepTarget?.position) return;
    const tx = -Number(stepTarget.position.x);
    const tz = Number(stepTarget.position.z);
    const rawY = Number(stepTarget.position.y);
    const baseY = Number.isFinite(rawY) && rawY !== 0 ? rawY : sampleGroundY(tx, tz);
    const isClose = Boolean(stepTarget.closeUp);
    centerCameraOnPoint([tx, baseY + (isClose ? 1.0 : 1.4), tz], {
      minDist: isClose ? 3.8 : 6.0,
      maxDist: isClose ? 65.0 : 95.0,
      defaultDist: isClose ? 12.0 : 22.0,
      instant: Boolean(stepTarget.instant),
    });
  }

  function syncFlySpeed(val) {
    const sel = S.host && S.host.querySelector(".ms3d-fly-speed");
    if (sel && val !== undefined && sel.value !== String(val)) {
      sel.value = String(val);
    }
  }

  function syncCamSpeedSelect() {
    const sel = S.host && S.host.querySelector(".ms3d-cam-speed");
    if (!sel) return;
    const rounded = Math.round(S.camera.speed);
    const exact = CAM_SPEED_PRESETS.find((p) => Math.abs(p - rounded) <= 1);
    let customOpt = sel.querySelector("option[data-custom-speed]");
    if (exact) {
      if (customOpt) customOpt.remove();
      sel.value = String(exact);
    } else {
      if (!customOpt) {
        customOpt = el("option", { "data-custom-speed": "1" });
        sel.prepend(customOpt);
      }
      customOpt.value = String(rounded);
      customOpt.textContent = isZh() ? `漫游 ${rounded}m/s` : `Fly ${rounded}m/s`;
      sel.value = String(rounded);
    }
  }

  function focusDirectorCam(cam, instant = false) {
    if (S.dimension !== "3d" || !cam) return;
    const shots = Array.isArray(cam.shots) && cam.shots.length > 1 ? cam.shots : null;
    const targetShot = shots ? shots[S.directorShotIdx % shots.length] : cam;
    if (!targetShot || !Array.isArray(targetShot.pos) || targetShot.pos.length < 3) return;
    clearShipBookmark();
    const toPos = [-Number(targetShot.pos[0]), Number(targetShot.pos[1]), Number(targetShot.pos[2])];
    const toYaw = Number.isFinite(Number(targetShot.yaw)) ? Number(targetShot.yaw) : 0;
    const toPitch = Number.isFinite(Number(targetShot.pitch)) ? Number(targetShot.pitch) : 0;
    const toFovDeg = Number.isFinite(Number(targetShot.fov)) ? Number(targetShot.fov) : null;
    const toQuat = Array.isArray(targetShot.quat) && targetShot.quat.length === 4 ? targetShot.quat : null;
    if (instant) {
      S.camera.pos = toPos;
      S.camera.yaw = toYaw;
      S.camera.pitch = toPitch;
      S.camera.fovDeg = toFovDeg;
      S.camera.quat = toQuat ? toQuat.slice() : null;
      S.flight = null;
      S.lastSignature = "";
      S.dirty = true;
    } else {
      flyCameraTo(toPos, toYaw, toPitch, 480, { toFovDeg, toQuat });
    }
  }

  function dynKindLabel(kind) {
    if (isZh()) {
      return {
        script: "脚本机关",
        seq: "演出初始态",
        mission: "任务门控",
        var: "变量门控",
        erosion: "侵蚀核心",
        sludge: "淤泥核心",
        settlement: "据点阶段",
        factoryRegion: "工业区",
        poi: "地标设施",
        state: "状态层",
      }[kind] || kind;
    }
    return {
      script: "Script",
      seq: "Pre-Sequence",
      mission: "Mission",
      var: "Variable",
      erosion: "Blight",
      sludge: "Sludge",
      settlement: "Settlement",
      factoryRegion: "Factory",
      poi: "POI",
      state: "State",
    }[kind] || kind;
  }

  function stateName(name) {
    const badge = window.WebUI?.mapStoryFlow?.formatStateBadge?.(name) || name;
    return badge.replaceAll("_", " ");
  }

  // Display authored comparisons, never a claim about a live save's progress.
  function stateConditionText(c) {
    if (!c) return "";
    if (c.kind === "combined") {
      const join = c.logic === "or" ? (isZh() ? " 或 " : " or ") : (isZh() ? " 且 " : " and ");
      const expr = (c.subs || []).map(stateConditionText).join(join);
      return c.reverse ? (isZh() ? `非 (${expr})` : `not (${expr})`) : `(${expr})`;
    }
    const key = c.questId || c.missionId || (c.varName && [c.mapId, c.varName].filter(Boolean).join("."));
    if (!key) return c.kind || "";
    const op = ["=", "≠", ">", "≥", "<", "≤"][c.op] || "?";
    const target = c.questId || c.missionId
      ? ({ 2: isZh() ? "进行中" : "in progress", 3: isZh() ? "已完成" : "completed" }[c.target] ?? c.target)
      : c.target;
    return `${key} ${op} ${target}`;
  }

  function sceneSummary() {
    const names = (list) => list.map(stateName).join(" + ") || (isZh() ? "基础层" : "Base");
    const change = S.stateTransition;
    const label = change ? `${names(change.from)} → ${names(change.to)}` : names(S.activeStateNames);
    let shown = 0;
    for (const i of S.changedControls) if (S.dynControlsActive?.[i]) shown += 1;
    return { label, delta: S.changedControls.size ? `+${shown} / −${S.changedControls.size - shown}` : "" };
  }

  function syncDynControlsUi() {
    if (!S.host) return;
    const btn = S.host.querySelector(".ms3d-dyn-btn");
    const controls = (S.level && S.level.dynamicControls) || [];
    if (btn) {
      btn.hidden = !controls.length && !S.level?.sceneStates?.length;
      btn.setAttribute("aria-expanded", String(S.dynDrawerOpen));
      if (!btn.hidden) {
        const flags = S.dynControlsActive;
        let onCnt = 0;
        if (flags && flags.length === controls.length) {
          for (let i = 0; i < flags.length; i += 1) if (flags[i]) onCnt += 1;
        }
        const ovSuffix = S.dynOverrides.size ? "*" : "";
        const { label, delta } = sceneSummary();
        const count = controls.length ? `${onCnt}/${controls.length}` : "";
        btn.textContent = `${isZh() ? "场景变化" : "Scene changes"} ${delta || count}${ovSuffix}`;
        btn.title = `${label} · ${isZh() ? "查看条件与变化的机关" : "Inspect conditions and changed objects"}`;
        btn.classList.toggle("has-changes", Boolean(delta));
        btn.classList.toggle("is-on", S.dynDrawerOpen || S.dynMode !== "auto" || S.dynOverrides.size > 0);
      }
    }
    renderDynControlsDrawer();
  }

  function focusDynamicControl(entry) {
    const [x, y, z] = entry.ctrl.pos.map(Number);
    S.dynDrawerOpen = false;
    S.dynFocus = entry;
    syncDynControlsUi();
    centerCameraOnPoint([-x, y + 1.5, z], {
      minDist: 8, maxDist: 160, defaultDist: 28, baseDur: 480,
    });
    S.lastSignature = "";
  }

  function renderDynControlsDrawer() {
    const drawer = S.host && S.host.querySelector(".ms3d-dyn-drawer");
    if (!drawer) return;
    const controls = (S.level && S.level.dynamicControls) || [];
    const states = S.level?.sceneStates || [];
    if (!S.dynDrawerOpen || (!controls.length && !states.length)) {
      drawer.hidden = true;
      return;
    }
    drawer.hidden = false;
    const flags = S.dynControlsActive;
    const q = String(S.dynSearch || "").trim().toLowerCase();
    const matched = [];
    for (let i = 0; i < controls.length; i += 1) {
      if (S.changedOnly && !S.changedControls.has(i)) continue;
      const c = controls[i];
      if (q) {
        const hay = [c.id, c.label, c.uid, c.kind, dynKindLabel(c.kind),
          ...(c.gates || []).flatMap((g) => (g.conditions || []).map((v) => v.id)),
          ...(c.states || []).map((id) => states.find((s) => s.index === id)?.name)].join(" ").toLowerCase();
        if (!hay.includes(q)) continue;
      }
      matched.push({ idx: i, ctrl: c, active: flags ? Boolean(flags[i]) : Boolean(c.defaultOn) });
    }

    const modeButtons = [
      ["auto", isZh() ? "随剧情 (自动)" : "Story Auto"],
      ["init", isZh() ? "初始态" : "Initial"],
      ["all", isZh() ? "全部显现" : "Show All"],
    ].map(([m, txt]) =>
      el("button", {
        type: "button",
        class: `ms3d-dyn-mode-btn${S.dynMode === m ? " is-active" : ""}`,
        text: txt,
        onclick: () => {
          S.dynMode = m;
          S.lastDynSig = "";
          evaluateDynamicControls();
        },
      }),
    );
    if (S.dynOverrides.size > 0) {
      modeButtons.push(
        el("button", {
          type: "button",
          class: "ms3d-dyn-mode-btn is-reset",
          text: isZh() ? `清除手动 (${S.dynOverrides.size})` : `Reset (${S.dynOverrides.size})`,
          onclick: () => {
            S.dynOverrides.clear();
            S.lastDynSig = "";
            evaluateDynamicControls();
          },
        }),
      );
    }

    const searchInput = el("input", {
      type: "search",
      class: "ms3d-dyn-search",
      placeholder: isZh() ? "搜索 UID / 模型名 / 机关类型…" : "Filter UID / model / kind…",
      value: S.dynSearch || "",
      oninput: (ev) => {
        S.dynSearch = ev.target.value || "";
        renderDynControlsDrawer();
      },
    });

    // Group mutually exclusive controls (linked by `exclusiveWith` or `replaces`) into unified stage cards
    const byId = new Map();
    for (let i = 0; i < controls.length; i += 1) byId.set(controls[i].id, i);
    const exclAdj = new Map();
    const linkExcl = (a, b) => {
      if (a === b || !byId.has(a) || !byId.has(b)) return;
      if (!exclAdj.has(a)) exclAdj.set(a, new Set());
      if (!exclAdj.has(b)) exclAdj.set(b, new Set());
      exclAdj.get(a).add(b);
      exclAdj.get(b).add(a);
    };
    for (const c of controls) {
      if (c.replaces) linkExcl(c.id, c.replaces);
      if (c.exclusiveWith && c.exclusiveWith.length) {
        for (const otherId of c.exclusiveWith) linkExcl(c.id, otherId);
      }
    }
    const visited = new Set();
    const displayEntries = [];
    for (const entry of matched) {
      const cid = entry.ctrl.id;
      if (visited.has(cid)) continue;
      if (!exclAdj.has(cid)) {
        visited.add(cid);
        displayEntries.push({ type: "single", entry });
        continue;
      }
      // BFS connected component of mutually exclusive controls
      const compIds = [];
      const queue = [cid];
      visited.add(cid);
      while (queue.length) {
        const cur = queue.shift();
        compIds.push(cur);
        for (const nb of exclAdj.get(cur) || []) {
          if (!visited.has(nb)) {
            visited.add(nb);
            queue.push(nb);
          }
        }
      }
      compIds.sort((a, b) => (byId.get(a) ?? 0) - (byId.get(b) ?? 0));
      const members = compIds.map((id) => {
        const idx = byId.get(id);
        const ctrl = controls[idx];
        return { idx, ctrl, active: flags ? Boolean(flags[idx]) : Boolean(ctrl.defaultOn) };
      });
      if (members.length >= 2) {
        displayEntries.push({ type: "group", members });
      } else {
        displayEntries.push({ type: "single", entry: members[0] });
      }
    }

    const commonPrefixOf = (labels) => {
      if (!labels.length) return "";
      let pfx = labels[0];
      for (let i = 1; i < labels.length; i += 1) {
        while (pfx && !labels[i].startsWith(pfx)) pfx = pfx.slice(0, -1);
      }
      return pfx.replace(/[\s·\-_:/(（]+$/, "").trim();
    };
    const shortStageLabel = (label, prefix, idx) => {
      let rest = prefix && label.startsWith(prefix) ? label.slice(prefix.length) : label;
      rest = rest.replace(/^[\s·\-_:/()（）]+/, "").replace(/[)）]+$/, "").trim();
      return rest || (isZh() ? `阶段 ${idx + 1}` : `Stage ${idx + 1}`);
    };

    const listItems = displayEntries.slice(0, S.dynLimit || 120).map((item) => {
      if (item.type === "group") {
        const members = item.members;
        const labels = members.map((m) => m.ctrl.label || m.ctrl.id);
        const sharedTitle = commonPrefixOf(labels) || labels[0];
        const anyActive = members.some((m) => m.active);
        const anyOv = members.some((m) => S.dynOverrides.has(m.ctrl.id));
        const activeMember = members.find((m) => m.active) || members[0];
        const selectStage = (chosenId) => {
          for (const m of members) {
            const val = m.ctrl.id === chosenId ? 1 : 0;
            S.dynOverrides.set(m.ctrl.id, val);
            if (m.ctrl.pairedWith && m.ctrl.pairedWith.length) {
              for (const sibId of m.ctrl.pairedWith) S.dynOverrides.set(sibId, val);
            }
          }
          S.lastDynSig = "";
          evaluateDynamicControls();
        };
        const resetGroup = () => {
          for (const m of members) {
            S.dynOverrides.delete(m.ctrl.id);
            if (m.ctrl.pairedWith && m.ctrl.pairedWith.length) {
              for (const sibId of m.ctrl.pairedWith) S.dynOverrides.delete(sibId);
            }
          }
          S.lastDynSig = "";
          evaluateDynamicControls();
        };
        const segBtns = [
          el("button", {
            type: "button",
            class: `ms3d-dyn-seg-btn${!anyActive ? " is-off-on" : ""}${anyOv && !anyActive ? " is-overridden" : ""}`,
            text: isZh() ? "关闭" : "Off",
            onclick: () => selectStage(""),
          }),
          ...members.map((m, mi) => {
            const hasOv = S.dynOverrides.has(m.ctrl.id);
            const stageTxt = shortStageLabel(m.ctrl.label || m.ctrl.id, sharedTitle, mi);
            return el("button", {
              type: "button",
              class: `ms3d-dyn-seg-btn${m.active ? " is-on" : ""}${hasOv ? " is-overridden" : ""}`,
              text: `${stageTxt}${hasOv ? "*" : ""}`,
              title: `${m.ctrl.label || m.ctrl.id} (${dynKindLabel(m.ctrl.kind)} · ×${m.ctrl.count || 1})`,
              onclick: () => selectStage(m.ctrl.id),
            });
          }),
        ];
        const target = activeMember.ctrl.pos ? activeMember : members.find((m) => m.ctrl.pos);
        const flyPos = target?.ctrl.pos;
        const actions = [];
        if (anyOv) {
          actions.push(el("button", {
            type: "button",
            class: "ms3d-dyn-fly",
            text: isZh() ? "自动" : "Auto",
            title: isZh() ? "恢复随剧情自动切换" : "Reset group to Story Auto",
            onclick: resetGroup,
          }));
        }
        if (flyPos) {
          actions.push(el("button", {
            type: "button",
            class: "ms3d-dyn-fly",
            text: isZh() ? "定位" : "Fly",
            title: `X ${flyPos[0]} · Y ${flyPos[1]} · Z ${flyPos[2]}`,
            onclick: () => focusDynamicControl(target),
          }));
        }
        const changes = members.filter((m) => S.changedControls.has(m.idx)).map((m) =>
          (m.active ? "+ " : "− ") + shortStageLabel(m.ctrl.label || m.ctrl.id, sharedTitle, members.indexOf(m)));
        return el("div", { class: `ms3d-dyn-group${anyActive ? " is-active" : ""}${changes.length ? " is-changed" : ""}` }, [
          el("div", { class: "ms3d-dyn-group-head" }, [
            el("div", { class: "ms3d-dyn-group-title" }, [
              el("span", { class: "ms3d-dyn-name", text: sharedTitle }),
              el("span", {
                class: "ms3d-dyn-group-badge",
                text: isZh() ? `互斥 · ${members.length} 态` : `Exclusive · ${members.length}`,
              }),
            ]),
            el("div", { class: "ms3d-dyn-group-actions" }, actions),
          ]),
          ...(changes.length ? [el("div", { class: "ms3d-dyn-condition", text: changes.join(" · ") })] : []),
          el("div", { class: "ms3d-dyn-seg" }, segBtns),
        ]);
      }

      const { ctrl, active } = item.entry;
      const hasOv = S.dynOverrides.has(ctrl.id);
      const applyLinkedOverride = (c, nextVal) => {
        S.dynOverrides.set(c.id, nextVal);
        if (c.pairedWith && c.pairedWith.length) {
          for (const sibId of c.pairedWith) S.dynOverrides.set(sibId, nextVal);
        }
      };
      const clearLinkedOverride = (c) => {
        S.dynOverrides.delete(c.id);
        if (c.pairedWith && c.pairedWith.length) {
          for (const sibId of c.pairedWith) S.dynOverrides.delete(sibId);
        }
      };
      const toggleBtn = el("button", {
        type: "button",
        class: `ms3d-dyn-pill${active ? " is-on" : ""}${hasOv ? " is-overridden" : ""}`,
        text: active ? (hasOv ? "ON*" : "ON") : (hasOv ? "OFF*" : "OFF"),
        title: isZh() ? "点击手动切换状态（再次点击恢复随剧情）" : "Toggle state override",
        onclick: () => {
          if (hasOv) {
            clearLinkedOverride(ctrl);
          } else {
            applyLinkedOverride(ctrl, active ? 0 : 1);
          }
          S.lastDynSig = "";
          evaluateDynamicControls();
        },
      });
      const flyBtn = ctrl.pos
        ? el("button", {
            type: "button",
            class: "ms3d-dyn-fly",
            text: isZh() ? "定位" : "Fly",
            title: `X ${ctrl.pos[0]} · Y ${ctrl.pos[1]} · Z ${ctrl.pos[2]}`,
            onclick: () => focusDynamicControl(item.entry),
          })
        : null;
      const changed = S.changedControls.has(item.entry.idx);
      const layers = (ctrl.states || []).map((id) => states.find((s) => s.index === id))
        .filter(Boolean).map((s) => stateName(s.name));
      return el("div", { class: `ms3d-dyn-row${active ? " is-active" : ""}${changed ? " is-changed" : ""}` }, [
        toggleBtn,
        el("div", { class: "ms3d-dyn-meta" }, [
          el("div", { class: "ms3d-dyn-name", text: ctrl.label || ctrl.id }),
          el("div", {
            class: "ms3d-dyn-sub",
            text: [changed ? (active ? (isZh() ? "已显示" : "Shown") : (isZh() ? "已隐藏" : "Hidden")) : "",
              ...layers, dynKindLabel(ctrl.kind), ctrl.uid, `×${ctrl.count || 1}`].filter(Boolean).join(" · "),
          }),
        ]),
        ...(flyBtn ? [flyBtn] : []),
      ]);
    });

    if (listItems.length < displayEntries.length) {
      listItems.push(el("button", { type: "button", class: "ms3d-dyn-mode-btn",
        text: isZh() ? "加载更多" : "Show more",
        onclick: () => { S.dynLimit = (S.dynLimit || 120) + 120; renderDynControlsDrawer(); },
      }));
    }
    if (!listItems.length && controls.length) {
      listItems.push(el("div", { class: "ms3d-dyn-sub", text: isZh() ? "无匹配项" : "No matching controls" }));
    }
    const { label, delta } = sceneSummary();
    const summary = el("div", { class: "ms3d-dyn-summary" });
    if (states.length) {
      const picker = S.host.querySelector(".ms3d-state");
      const switcher = picker.cloneNode(true);
      switcher.className = "ms3d-layer-switch";
      switcher.value = picker.value;
      switcher.addEventListener("change", () => {
        picker.value = switcher.value;
        picker.dispatchEvent(new Event("change"));
        drawer.querySelector(".ms3d-layer-switch")?.focus({ preventScroll: true });
      });
      summary.append(switcher);
      if (S.stateTransition) summary.append(el("strong", { text: label }));
      for (const st of states) {
        if (!S.activeStateNames.includes(st.name) || !st.condition) continue;
        summary.append(el("div", { class: "ms3d-dyn-condition", text:
          `${stateName(st.name)} · ${stateConditionText(st.condition)}` }));
      }
    }
    if (delta) {
      summary.append(el("button", {
        type: "button", class: "ms3d-dyn-mode-btn ms3d-changed-only",
        "aria-pressed": String(S.changedOnly),
        text: `${isZh() ? "仅看变化" : "Changed only"}  ${delta}`,
        onclick: () => { S.changedOnly = !S.changedOnly; renderDynControlsDrawer(); },
      }));
    }
    const prevList = drawer.querySelector(".ms3d-dyn-list");
    const prevScroll = prevList ? prevList.scrollTop : 0;
    const prevPageScroll = window.scrollY;
    const prevFocus = document.activeElement === drawer.querySelector(".ms3d-dyn-search");
    const caret = prevFocus ? drawer.querySelector(".ms3d-dyn-search").selectionStart : null;
    const listEl = el("div", { class: "ms3d-dyn-list" }, listItems);
    drawer.replaceChildren(
      el("div", { class: "ms3d-dyn-head" }, [
        el("strong", { text: isZh() ? `动态场景与途中变化 (${matched.length}/${controls.length})` : `Dynamic Scene Controls (${matched.length}/${controls.length})` }),
        el("button", {
          type: "button",
          class: "ms3d-dyn-close",
          text: "✕",
          onclick: () => {
            S.dynDrawerOpen = false;
            syncDynControlsUi();
          },
        }),
      ]),
      ...(summary.childElementCount ? [summary] : []),
      ...(controls.length ? [el("div", { class: "ms3d-dyn-modes" }, modeButtons)] : []),
      ...(controls.length > 8 ? [searchInput] : []),
      listEl,
    );
    listEl.scrollTop = drawer.dataset.filter === `${q}|${S.changedOnly}` ? prevScroll : 0;
    drawer.dataset.filter = `${q}|${S.changedOnly}`;
    if (prevFocus && controls.length > 8) {
      searchInput.focus({ preventScroll: true });
      if (caret !== null) searchInput.setSelectionRange(caret, caret);
    }
    if (window.scrollY !== prevPageScroll) window.scrollTo(window.scrollX, prevPageScroll);
  }

  function activeStoryOverlayForScene() {
    const overlay = window.WebUI?.mapRecovery?.active3dStoryOverlay?.() || null;
    if (!overlay) return null;
    if (S.mapLevelId && overlay.levelId && overlay.levelId !== S.mapLevelId) return null;
    if (S.levelId && overlay.levelId) {
      const ovScene = resolveSceneId(overlay.levelId);
      if (ovScene && ovScene !== S.levelId) return null;
    }
    return overlay;
  }

  function updateTourHud() {
    const bar = S.host && (S._tourBarEl || (S._tourBarEl = S.host.querySelector(".ms3d-tour-bar")));
    if (!bar) return;
    const overlay = activeStoryOverlayForScene();
    const dcam = overlay && overlay.directorCam;
    const sig = !overlay || !overlay.totalSteps
      ? "hidden"
      : `${overlay.missionId}|${overlay.stepSummary || ""}|${overlay.totalSteps}|${overlay.tourPlaying ? 1 : 0}|${overlay.flySpeed ?? ""}|${overlay.postActiveDecor ? S.stepDecorPhase : ""}|${dcam ? `${dcam.seqId}:${S.directorShotIdx}` : ""}|${isZh() ? "zh" : "en"}`;
    if (sig === S.lastTourHudSig) return;
    S.lastTourHudSig = sig;
    if (!overlay || !overlay.totalSteps) {
      bar.hidden = true;
      return;
    }
    bar.hidden = false;
    const lbl = bar.querySelector(".ms3d-tour-label");
    if (lbl) lbl.textContent = overlay.stepSummary || `${overlay.missionId} (${overlay.totalSteps})`;
    const camBtn = bar.querySelector("[data-ms3d-tour='cam']");
    if (camBtn) {
      const dcam = overlay.directorCam;
      camBtn.hidden = !dcam;
      if (dcam) {
        const shotCnt = Array.isArray(dcam.shots) && dcam.shots.length > 1 ? dcam.shots.length : 0;
        const shotSuffix = shotCnt ? ` ${(S.directorShotIdx % shotCnt) + 1}/${shotCnt}` : "";
        camBtn.textContent = isZh()
          ? `🎥 ${dcam.label ? dcam.label.slice(0, 10) : "演出机位"}${shotSuffix}`
          : `🎥 ${dcam.label ? dcam.label.slice(0, 14) : "Director Cam"}${shotSuffix}`;
        camBtn.title = `${dcam.seqId} · FOV ${dcam.fov || 60}° · (${dcam.pos.join(", ")})`;
        camBtn._camData = dcam;
      }
    }
    const phaseBtn = bar.querySelector("[data-ms3d-tour='phase']");
    if (phaseBtn) {
      const hasPrePost = Boolean(overlay.postActiveDecor);
      phaseBtn.hidden = !hasPrePost;
      if (hasPrePost) {
        const isPost = S.stepDecorPhase === "post";
        phaseBtn.classList.toggle("is-on", isPost);
        phaseBtn.textContent = isZh()
          ? (isPost ? "切回变化前" : "预览变化后")
          : (isPost ? "Show before" : "Show after");
        phaseBtn.title = isZh()
          ? "点击切换当前过场步骤的场景动作前/动作后状态（如雕像坍塌前与坍塌成桥后）"
          : "Toggle pre-event vs post-event scene state on this cutscene step";
      }
    }
    const playBtn = bar.querySelector("[data-ms3d-tour='tour']");
    if (playBtn) {
      playBtn.classList.toggle("is-on", !!overlay.tourPlaying);
      playBtn.textContent = overlay.tourPlaying ? (isZh() ? "⏸ 暂停" : "⏸ Pause") : (isZh() ? "▶ 巡礼" : "▶ Replay");
    }
    const flySel = bar.querySelector(".ms3d-fly-speed");
    if (flySel && overlay.flySpeed !== undefined && flySel.value !== String(overlay.flySpeed)) {
      flySel.value = String(overlay.flySpeed);
    }
  }

  // Bounds use viewer axes. Shared static and interactive leaves at the same
  // opening must follow one switch, even when their chunks arrive separately.
  function shipFixture(kind, bounds) {
    const [x, y, z] = bounds;
    for (const target of S.shipFixtures.values()) {
      const b = target.bounds;
      if (kind === target.kind && Math.hypot(x - b[0], y - b[1], z - b[2]) < 1.5) return target;
    }
    const key = [kind, x, y, z].join(":");
    const target = { kind, key, bounds };
    S.shipFixtures.set(key, target);
    return target;
  }

  function machineState(inst) {
    if (!inst.controller) {
      for (const target of S.shipFixtures.values()) {
        const b = target.bounds;
        if (target.kind === "factory" && Math.abs(b[0] - inst.b[0]) <= b[3] + 0.5
            && Math.abs(b[2] - inst.b[2]) <= b[5] + 0.5) {
          inst.controller = target;
          break;
        }
      }
    }
    return S.shipDisabled.has(inst.controller?.key) ? "VFX_Shutdown" : "VFX_Working";
  }

  function toggleShipFixture(target) {
    if (S.shipDisabled.has(target.key)) S.shipDisabled.delete(target.key);
    else S.shipDisabled.add(target.key);
    if (S.gl?.shadow) S.gl.shadow.keys = [];
    S.shadowPending = true;
    S.lastSignature = "";
    S.dirty = true;
    S.canvas?.focus();
  }

  function fixtureHit(bounds, dir) {
    let near = 0, far = Infinity;
    for (let i = 0; i < 3; i++) {
      const delta = bounds[i] - S.camera.pos[i], extent = bounds[i + 3];
      if (Math.abs(dir[i]) < 1e-6) {
        if (Math.abs(delta) > extent) return Infinity;
        continue;
      }
      const a = (delta - extent) / dir[i], b = (delta + extent) / dir[i];
      near = Math.max(near, Math.min(a, b));
      far = Math.min(far, Math.max(a, b));
    }
    return near <= far ? near : Infinity;
  }

  function pickShipFixture(x, y) {
    const { fwd, up, right } = cameraBasis(S.camera);
    const { clientWidth: w, clientHeight: h } = S.canvas;
    const k = Math.tan(activeFovRad() / 2) / h;
    const dir = fwd.map((v, i) => v + ((2*x - w)*right[i] + (h - 2*y)*up[i]) * k);
    let nearest = Infinity, hit = null;
    for (const target of S.shipFixtures.values()) {
      if (!target.button || target.button.hidden) continue;
      const distance = fixtureHit(target.bounds, dir);
      // An open doorway is empty. Its jamb button remains available but
      // must not intercept a click aimed at equipment beyond the threshold.
      if (target.kind === "door" && !S.shipDisabled.has(target.key)) continue;
      if (distance < nearest) { nearest = distance; hit = target; }
    }
    return hit;
  }

  function updateShipFixtures(vp) {
    if (S.levelId !== SHIP_LEVEL || !S.canvas) return;
    const eye = S.camera.pos, zh = isZh();
    const bar = S.host.querySelector(".ms3d-bar");
    const top = bar.offsetTop + bar.offsetHeight + 20;
    const right = bar.offsetLeft + bar.offsetWidth + 65;
    const occupied = [];
    for (const target of S.shipFixtures.values()) {
      const door = target.kind === "door", off = S.shipDisabled.has(target.key);
      const [x, y, z] = target.bounds;
      const dir = [x - eye[0], y - eye[1], z - eye[2]];
      // Keep the same DOM focus while a keyboard user tracks a moving button.
      const hide = () => { if (target.button) target.button.hidden = true; };
      if (target.kind === "beacon" && target !== S.visibleBeacon) { hide(); continue; }
      if (Math.hypot(...dir) > (door ? 8 : 13) || Math.abs(dir[1]) > 4) { hide(); continue; }
      if (!door && [...S.shipFixtures.values()].some((t) => t.kind === "door"
          && S.shipDisabled.has(t.key) && fixtureHit(t.bounds, dir) < 1)) { hide(); continue; }
      const project = (i) => vp[i]*x + vp[4+i]*y + vp[8+i]*z + vp[12+i];
      const w = project(3);
      if (w < 0.25) { hide(); continue; }
      const nx = project(0) / w, ny = project(1) / w;
      if (Math.abs(nx) > 1 || Math.abs(ny) > 1) { hide(); continue; }
      if (!target.button) {
        target.button = el("button", { type: "button", class: "ms3d-fixture",
          onclick: () => toggleShipFixture(target) });
        S.host.append(target.button);
      }
      const btn = target.button;
      const label = target.kind === "beacon"
        ? (zh ? (off ? "切换为已授权" : "切换为已激活") : (off ? "Show authorized" : "Show activated"))
        : door
        ? (zh ? (off ? "开启舱门" : "关闭舱门") : (off ? "Open door" : "Close door"))
        : (zh ? (off ? "停工中 · 开工" : "施工中 · 停工") : (off ? "Halted · Start" : "Working · Halt"));
      if (btn.textContent !== label) btn.textContent = label;
      btn.classList.toggle("is-off", off);
      btn.hidden = false;
      const sx = (nx + 1) * S.canvas.clientWidth / 2;
      const floor = sx < right ? top : 66;
      let sy = Math.max(floor, (1 - ny) * S.canvas.clientHeight / 2 + (door ? 23 : -24));
      for (const [px, py] of occupied) {
        if (Math.abs(px - sx) < 124 && Math.abs(py - sy) < 38) sy = py + 40;
      }
      occupied.push([sx, sy]);
      btn.style.left = `clamp(70px, ${sx.toFixed(1)}px, 100% - 70px)`;
      btn.style.top = `min(${sy.toFixed(1)}px, 100% - 42px)`;
    }
  }

  function update3dPins(viewProj) {
    updateTourHud();
    const layer = S.host && (S._pinsLayerEl || (S._pinsLayerEl = S.host.querySelector(".ms3d-pins")));
    if (!layer || !S.canvas) return;
    if (!S.showPins) {
      layer.hidden = true;
      return;
    }
    const basePins = window.WebUI?.mapRecovery?.active3dPins?.(S.mapLevelId || S.levelId) || [];
    const pins = [...basePins, ...(S.npcVisible || []), ...(S.propVisible || [])];
    // Keep co-located quest labels above the head at portrait distances.
    const closeActors = (S.npcVisible || []).filter((n) =>
      Math.hypot(S.camera.pos[0] + n.x, S.camera.pos[2] - n.z) < 4);
    if (S.dynFocus) {
      const { ctrl, idx } = S.dynFocus;
      const [x, y, z] = ctrl.pos.map(Number);
      const on = S.dynControlsActive?.[idx];
      pins.push({ id: "dynamic-focus", type: "dynamic", x, y, z,
        badge: on ? (isZh() ? "显示" : "Shown") : (isZh() ? "隐藏" : "Hidden"),
        title: ctrl.label || ctrl.id });
    }
    if (!pins.length) {
      layer.hidden = true;
      return;
    }
    layer.hidden = false;
    const cw = S.canvas.clientWidth || 1;
    const ch = S.canvas.clientHeight || 1;
    const eye = S.camera.pos;
    const seen = new Set();
    for (const pin of pins) {
      seen.add(pin.id);
      let node = S.pinEls.get(pin.id);
      if (!node) {
        node = el("button", { type: "button", class: "ms3d-pin" }, [
          el("span", { class: "ms3d-pin-badge" }),
          el("span", { class: "ms3d-pin-label" }),
          el("span", { class: "ms3d-pin-prompt", hidden: "" }),
        ]);
        node.addEventListener("click", (ev) => {
          ev.stopPropagation();
          const cur = node._pinData;
          if (!cur) return;
          if (cur.type === "dynamic") {
            S.dynFocus = null;
            S.lastSignature = "";
            return;
          }
          const handled = window.WebUI?.mapRecovery?.selectNodeFrom3d?.(cur.nodeId || cur.id, {
            convHref: cur.convHref || "",
            convPath: cur.convPath || "",
            npcTalks: cur.npcTalks,
            mergedItems: cur.mergedItems,
          });
          const useInspector = handled && (cur.npc || cur.type?.startsWith("npc") || /:npc:/.test(cur.nodeId || cur.id));
          if (useInspector) {
            // Keep an existing close-up instead of flying away from the speaker.
            if (cur.ambientTalk || Math.hypot(S.camera.pos[0] + cur.x, S.camera.pos[2] - cur.z) < 4) return;
          }
          if (focusPreviewSpeaker(cur.nodeId || cur.id)) return;
          const wx = -cur.x;
          const wy = Number.isFinite(cur.groundY)
            ? cur.groundY
            : (cur.y !== null && Number.isFinite(cur.y) ? cur.y : sampleGroundY(wx, cur.z));
          const isCloseObj = cur.type?.startsWith("prop") || cur.type?.startsWith("npc");
          centerCameraOnPoint([wx, wy + (isCloseObj ? 1.0 : 1.45), cur.z], {
            minDist: isCloseObj ? 3.5 : 5.5,
            maxDist: isCloseObj ? 65.0 : 95.0,
            defaultDist: isCloseObj ? 12.0 : 22.0,
            baseDur: 440,
          });
        });
        layer.append(node);
        S.pinEls.set(pin.id, node);
      }
      node._pinData = pin;
      if (pin.type === "dynamic") node.title = isZh() ? "点击关闭定位" : "Click to dismiss marker";
      const badgeEl = node.querySelector(".ms3d-pin-badge");
      if (pin.iconHref) {
        if (badgeEl.dataset.iconHref !== pin.iconHref) {
          badgeEl.dataset.iconHref = pin.iconHref;
          badgeEl.replaceChildren(el("img", { src: pin.iconHref, alt: "", class: "ms3d-pin-icon" }));
        }
      } else {
        if (badgeEl.dataset.iconHref) badgeEl.dataset.iconHref = "";
        badgeEl.textContent = pin.badge;
      }
      const pinLabel = node.querySelector(".ms3d-pin-label");
      const excerptHref = pin.ambientTalk && Math.hypot(eye[0] + pin.x, eye[2] - pin.z) < 5 ? pin.convHref : "";
      if (node._excerptHref !== excerptHref) {
        node._excerptHref = excerptHref;
        node._excerpt = "";
        if (excerptHref) window.WebUI?.mapRecovery?.ambientExcerpt?.(excerptHref).then((text) => {
          if (node._excerptHref !== excerptHref || !text) return;
          node._excerpt = text;
          pinLabel.textContent = text;
        });
      }
      const labelText = node._excerpt || pin.title;
      if (pinLabel.textContent !== labelText) pinLabel.textContent = labelText;
      const promptEl = node.querySelector(".ms3d-pin-prompt");
      if (promptEl) {
        const ptxt = pin.interactPrompt || "";
        promptEl.textContent = ptxt ? `[F] ${ptxt}` : "";
        promptEl.hidden = !ptxt;
      }

      // Unity (x, y, z) -> viewer (-x, y, z)
      const wx = -pin.x;
      const baseY = pin.y !== null && Number.isFinite(pin.y) ? pin.y : sampleGroundY(wx, pin.z);
      const speaker = closeActors.find((n) => n !== pin && Math.hypot(n.x - pin.x, n.z - pin.z) < 0.75
        && Math.abs(n.groundY - baseY) < 1);
      const wy = pin.talkY ?? (speaker ? speaker.groundY + 2.2 : baseY + 1.65);
      const wz = pin.z;
      const clipX = viewProj[0] * wx + viewProj[4] * wy + viewProj[8] * wz + viewProj[12];
      const clipY = viewProj[1] * wx + viewProj[5] * wy + viewProj[9] * wz + viewProj[13];
      const clipW = viewProj[3] * wx + viewProj[7] * wy + viewProj[11] * wz + viewProj[15];
      if (clipW <= 0.1) {
        node.hidden = true;
        continue;
      }
      const ndcX = clipX / clipW;
      const ndcY = clipY / clipW;
      if (ndcX < -1.12 || ndcX > 1.12 || ndcY < -1.12 || ndcY > 1.12) {
        node.hidden = true;
        continue;
      }
      const dist = Math.hypot(wx - eye[0], wy - eye[1], wz - eye[2]);
      const lodClass = dist < 95 ? "is-near" : dist < 260 ? "is-mid" : "is-far";
      const isSel = Boolean(pin.selected);
      node.className = `ms3d-pin type-${pin.type} ${lodClass}${isSel ? " is-selected" : ""}${pin.ambientTalk ? " is-envtalk" : ""}`;
      node.hidden = false;
      const sx = (ndcX * 0.5 + 0.5) * cw;
      const sy = (-ndcY * 0.5 + 0.5) * ch;
      node.style.transform = `translate(${sx.toFixed(1)}px, ${sy.toFixed(1)}px) translate(-50%, -100%)`;
    }
    for (const [id, elem] of S.pinEls.entries()) {
      if (!seen.has(id)) {
        elem.remove();
        S.pinEls.delete(id);
      }
    }
  }

  let lastStep = 0;
  function step() {
    const now = performance.now();
    const dt = lastStep ? Math.min((now - lastStep) / 1000, 0.1) : 0;
    lastStep = now;
    if (S.keys.size) {
      S.flight = null;
      S.camera.quat = null;
      S.camera.fovDeg = null;
    }
    if (S.flight) {
      const u = Math.min(1, (now - S.flight.t0) / S.flight.dur);
      const e = u < 0.5 ? 4 * u * u * u : 1 - ((-2 * u + 2) ** 3) / 2;
      for (let i = 0; i < 3; i += 1) {
        S.camera.pos[i] = S.flight.fromPos[i] + (S.flight.toPos[i] - S.flight.fromPos[i]) * e;
      }
      if (!S.flight.preserveView) {
        S.camera.yaw = S.flight.fromYaw + (S.flight.toYaw - S.flight.fromYaw) * e;
        S.camera.pitch = S.flight.fromPitch + (S.flight.toPitch - S.flight.fromPitch) * e;
        if (S.flight.toFovDeg !== null && S.flight.toFovDeg !== undefined) {
          S.camera.fovDeg = S.flight.fromFovDeg + (S.flight.toFovDeg - S.flight.fromFovDeg) * e;
        } else {
          S.camera.fovDeg = null;
        }
      }
      if (u >= 1) {
        if (!S.flight.preserveView) {
          S.camera.quat = S.flight.toQuat ? S.flight.toQuat.slice() : null;
        }
        S.flight = null;
      }
      return;
    }
    if (!S.keys.size) return;
    const { fwd, right } = cameraBasis(S.camera);
    const speed = S.camera.speed * (S.keys.has("shift") ? 4 : 1) * dt;
    const move = (v, s) => { for (let i = 0; i < 3; i += 1) S.camera.pos[i] += v[i] * s; };
    if (S.keys.has("w")) move(fwd, speed);
    if (S.keys.has("s")) move(fwd, -speed);
    if (S.keys.has("d")) move(right, speed);
    if (S.keys.has("a")) move(right, -speed);
    if (S.keys.has("e")) S.camera.pos[1] += speed;
    if (S.keys.has("q")) S.camera.pos[1] -= speed;
  }

  // ---------------------------------------------------------------- UI
  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (key === "text") node.textContent = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value);
    }
    for (const child of children) node.append(child);
    return node;
  }

  function pendingCount() {
    let pending = 0;
    for (const mesh of S.meshes.values()) if (mesh.state === "pending") pending += 1;
    return pending + S.queue.length;
  }

  function updateHud() {
    const hud = S.host && S.host.querySelector(".ms3d-stats");
    if (!hud || !S.level) return;
    let ready = 0;
    for (const mesh of S.meshes.values()) if (mesh.state === "ready") ready += 1;
    const baseChunksReady = [...S.chunks.values()].filter((c) => !c.mapKey?.startsWith("st:") && c.state === "ready").length;
    const shownStates = window.WebUI?.mapStoryFlow?.primaryVisibleStateNames?.(S.activeStateNames) || S.activeStateNames || [];
    const stateHud = shownStates.length
      ? ` · state ${shownStates.map((n) => window.WebUI?.mapStoryFlow?.formatStateBadge?.(n) || n).join("+")}`
      : "";
    const envHud = S.envPhase ? ` · env ${shortPhaseName(S.envPhase)}` : "";
    const p = S.camera.pos;
    const pending = pendingCount();
    // Positions are shown in Unity world coordinates (X un-mirrored).
    hud.textContent = `cells ${baseChunksReady}/${S.level.chunks.length}${stateHud}${envHud} · meshes ${ready}`
      + ` · draws ${S.stats.drawn} · HLOD ${S.stats.hlod}${S.stats.props ? ` · props ${S.stats.props}` : ""}${S.stats.npcs ? ` · NPC ${S.stats.npcs}` : ""} · tris ${Math.round(S.stats.triangles / 1000)}k`
      + (document.body.classList.contains("show-debug")
        ? ` · hdr ${S.gl && S.gl.hdr ? "on" : "off"} · exp ${S.exposure.toFixed(2)} · cpu ${S.perf.cpuMs.toFixed(1)} ms · calls ${S.perf.calls}`
          + (S.perf.gpuMs !== null ? ` · gpu ${S.perf.gpuMs.toFixed(1)} ms` : "")
        : "")
      + ` · pos ${(-p[0]).toFixed(0)}, ${p[1].toFixed(0)}, ${p[2].toFixed(0)}`
      + (pending ? ` · loading ${pending}` : "");

    // Live loading progress HUD bar
    const loadHud = S._loadHudEl || (S._loadHudEl = S.host.querySelector(".ms3d-load-hud"));
    if (loadHud) {
      if (pending > 0 || S.uploads.length > 0) {
        let texReady = 0, texTotal = 0;
        for (const t of S.textures.values()) {
          texTotal += 1;
          if (t.state === "ready" || t.state === "error") texReady += 1;
        }
        const meshTotal = S.meshes.size;
        const chTotal = Math.max(baseChunksReady, S.chunks.size);
        const doneSum = baseChunksReady + ready + texReady;
        const totalSum = Math.max(1, chTotal + meshTotal + texTotal + pending);
        const pct = Math.min(99, Math.max(2, Math.round((doneSum / totalSum) * 100)));
        loadHud.hidden = false;
        const txtEl = loadHud.querySelector(".ms3d-load-text");
        const fillEl = loadHud.querySelector(".ms3d-load-fill");
        if (txtEl) {
          txtEl.textContent = isZh()
            ? `加载中 ${pct}% · 区块 ${baseChunksReady}/${chTotal} · 网格 ${ready}/${meshTotal} · 贴图 ${texReady}/${texTotal}`
            : `Loading ${pct}% · Cells ${baseChunksReady}/${chTotal} · Meshes ${ready}/${meshTotal} · Tex ${texReady}/${texTotal}`;
        }
        if (fillEl) fillEl.style.width = `${pct}%`;
      } else {
        loadHud.hidden = true;
      }
    }
  }

  function updateCrewEvidence() {
    const panel = S.host?.querySelector(".ms3d-evidence");
    if (!panel?.classList.contains("is-open") || panel.classList.contains("is-error") || !S.level) return;
    const zh = isZh();
    const lines = (S.crewInView || []).map(({ npc, playing, mount, head, spine }) => {
      const name = npc.montage?.clip || (zh ? "未关联" : "unresolved");
      const mode = playing ? (zh ? "动作预览" : "retargeted") : (zh ? "静态参考" : "static");
      const rows = [npc.proxyId, `  ${npc.defaultMontage ?? "—"} → ${name} (${mode})`];
      if (head) rows.push(zh ? "  头部 · 烘焙挂点轨迹" : "  Head · baked mount track");
      if (spine) rows.push(zh ? "  上胸椎 · 烘焙挂点轨迹" : "  Spine2 · baked mount track");
      if (mount) rows.push(`  ${zh ? "挂点" : "Mount"} ${mount.point} · ${mount.prefab} · ${mount.track}`);
      return rows.join("\n");
    });
    const summary = lines.length ? [
      zh ? "环境 NPC · 配置的默认动作（实际播放未确认）" : "Ambient NPCs · Authored defaults (live playback unverified)",
      S.crewGroup, ...lines, "",
    ].join("\n") : "";
    if (panel.crewSummary === summary) return;
    panel.crewSummary = summary;
    panel.textContent = summary + evidenceText(S.level);
  }

  function evidenceText(level) {
    const stats = level.stats || {};
    const ev = level.evidence || {};
    const parts = Object.entries(ev).map(([key, value]) => `${key}: ${typeof value === "string" ? value : JSON.stringify(value)}`);
    const counts = Object.entries(stats).map(([key, value]) => `${key} ${typeof value === "object" ? JSON.stringify(value) : value}`);
    return [...parts, ...counts].join("\n");
  }

  function legendItems() {
    if (S.mode === "lod") {
      return [...LOD_COLORS.map((c, i) => [`LOD${i}`, c]), ["HLOD", HLOD_COLOR]];
    }
    return Object.entries(TIER_COLORS);
  }

  function renderLegend() {
    const legend = S.host && S.host.querySelector(".ms3d-legend");
    if (!legend) return;
    legend.hidden = S.mode !== "tier" && S.mode !== "lod";
    legend.replaceChildren(...legendItems().map(([label, c]) => el("span", {
      style: `--tier: rgb(${c.map((v) => Math.round(v * 255)).join(",")})`,
      text: label,
    })));
  }

  function deferLoad(delayMs, fn) {
    const generation = S.generation;
    if (!S.deferredTimers) S.deferredTimers = [];
    const id = setTimeout(() => {
      if (generation !== S.generation || !S.gl) return;
      fn();
    }, delayMs);
    S.deferredTimers.push(id);
  }

  function resetGpu() {
    S.generation += 1;
    if (S.deferredTimers) {
      for (const id of S.deferredTimers) clearTimeout(id);
      S.deferredTimers.length = 0;
    }
    for (const rec of S.chunks.values()) {
      rec.cancelled = true;
      if (rec.ctrl) { try { rec.ctrl.abort(); } catch { /* ignore */ } }
    }
    if (S.foliage && S.foliage.cells) {
      for (const cell of S.foliage.cells.values()) {
        cell.cancelled = true;
        if (cell.ctrl) { try { cell.ctrl.abort(); } catch { /* ignore */ } }
      }
    }
    S.exposureMetered = null;
    S.exposureSnap = true;
    S.envBlendSig = "";
    if (S.gl) {
      releaseHdrTargets(S.gl);
      const { gl } = S.gl;
      for (const mesh of S.meshes.values()) {
        if (mesh.vao) gl.deleteVertexArray(mesh.vao);
        for (const buffer of mesh.buffers || []) gl.deleteBuffer(buffer);
      }
      for (const tex of S.textures.values()) if (tex.tex) gl.deleteTexture(tex.tex);
      for (const a of Object.values(S.arenas || {})) if (a.buffer) gl.deleteBuffer(a.buffer);
    S.arenas = null;
    releaseIrradiance(gl);
    if (S.ivDummyA) { gl.deleteTexture(S.ivDummyA); gl.deleteTexture(S.ivDummyB); }
    S.ivDummyA = S.ivDummyB = null;
      for (const tile of S.terrain) {
        for (const t of [tile, ...(tile.children || [])]) {
          if (t.vao) gl.deleteVertexArray(t.vao);
          for (const buffer of t.buffers || []) gl.deleteBuffer(buffer);
        }
      }
    }
    S.terrain = [];
    S.terrainInfo = null;
    if (S.terrainLayers && S.gl) {
      const { gl, dummyArr } = S.gl;
      if (dummyArr) {
        gl.activeTexture(gl.TEXTURE12);
        gl.bindTexture(gl.TEXTURE_2D_ARRAY, dummyArr);
        gl.activeTexture(gl.TEXTURE13);
        gl.bindTexture(gl.TEXTURE_2D_ARRAY, dummyArr);
        gl.activeTexture(gl.TEXTURE0);
      }
      if (S.terrainLayers.d) gl.deleteTexture(S.terrainLayers.d);
      if (S.terrainLayers.n) gl.deleteTexture(S.terrainLayers.n);
    }
    S.terrainLayers = null;
    S.foliage = null;
    if (S.waterPlane && S.gl) {
      S.gl.gl.deleteVertexArray(S.waterPlane.vao);
      for (const buffer of S.waterPlane.buffers) S.gl.gl.deleteBuffer(buffer);
    }
    S.waterPlane = null;
    if (S.npcPawn && S.gl) {
      S.gl.gl.deleteVertexArray(S.npcPawn.vao);
      for (const buffer of S.npcPawn.buffers) S.gl.gl.deleteBuffer(buffer);
    }
    S.npcPawn = null;
    if (S.propShapes && S.gl) {
      for (const sh of Object.values(S.propShapes)) {
        if (sh.vao) S.gl.gl.deleteVertexArray(sh.vao);
        for (const buffer of sh.buffers || []) S.gl.gl.deleteBuffer(buffer);
      }
    }
    S.propShapes = null;
    if (S.lineGeo && S.gl) {
      S.gl.gl.deleteVertexArray(S.lineGeo.vao);
      S.gl.gl.deleteBuffer(S.lineGeo.vbo);
    }
    S.lineGeo = null;
    if (S.laserGeo && S.gl) {
      S.gl.gl.deleteVertexArray(S.laserGeo.vao);
      S.gl.gl.deleteBuffer(S.laserGeo.vbo);
    }
    S.laserGeo = null;
    if (S.particleQuad && S.gl) {
      S.gl.gl.deleteVertexArray(S.particleQuad.vao);
      for (const b of S.particleQuad.buffers || []) S.gl.gl.deleteBuffer(b);
    }
    S.particleQuad = null;
    S.particleLayers = null;
    S.meshes.clear();
    S.batchKeys = null;
    S.batchSlots = null;
    S.localLights = null;
    S.shadowCasters = null;
    S.textures.clear();
    S.chunks.clear();
    for (const target of S.shipFixtures.values()) target.button?.remove();
    S.shipFixtures.clear();
    S.streamWindow = null;
    S.dynFocus = null;
    S.envProbe = null;
    S.lastDynLayer = null;
    S.stateEnv = "";
    S.activeStateNames = [];
    S.stateTransition = null;
    S.changedControls.clear();
    S.changedOnly = false;
    S.queue.length = 0;
    if (S.uploads) S.uploads.length = 0;
    S.selection = null;
    S.dirty = true;
  }

  // The level index (3.4 MB for dung02, mostly the meshes and materials
  // tables) is fetched and parsed in a one-off worker; the large arrays come
  // back in slices of INDEX_SLICE rows, one message each, so no single
  // main-thread task deserialises the whole table.
  const INDEX_SLICE = 1500;
  const INDEX_SPLIT = ["meshes", "materials"];

  function fetchLevelIndex(url) {
    let worker = null;
    let blobUrl = null;
    try {
      const source = `self.onmessage = async (event) => {
  const { url, slice, split } = event.data;
  try {
    const response = await fetch(url);
    if (!response.ok) { self.postMessage({ kind: "error", status: response.status }); return; }
    const level = JSON.parse(await response.text());
    const parts = {};
    for (const key of split) { parts[key] = Array.isArray(level[key]) ? level[key] : []; level[key] = []; }
    self.postMessage({ kind: "head", level, sizes: split.map((k) => parts[k].length) });
    for (const key of split) {
      const rows = parts[key];
      for (let i = 0; i < rows.length; i += slice) self.postMessage({ kind: "rows", key, rows: rows.slice(i, i + slice) });
    }
    self.postMessage({ kind: "done" });
  } catch (error) {
    self.postMessage({ kind: "error", status: 0, error: String(error) });
  }
};`;
      blobUrl = URL.createObjectURL(new Blob([source], { type: "text/javascript" }));
      worker = new Worker(blobUrl);
    } catch (error) {
      if (blobUrl) URL.revokeObjectURL(blobUrl);
      worker = null;
    }
    if (!worker) {
      return fetch(url).then((r) => {
        if (!r.ok) throw new Error(`scene3d index HTTP ${r.status}`);
        return r.json();
      });
    }
    return new Promise((resolve, reject) => {
      let level = null;
      const finish = (fn, value) => {
        worker.terminate();
        URL.revokeObjectURL(blobUrl);
        fn(value);
      };
      worker.onmessage = (event) => {
        const t0 = performance.now();
        const msg = event.data;
        if (msg.kind === "head") {
          level = msg.level;
          for (const key of INDEX_SPLIT) level[key] = [];
        } else if (msg.kind === "rows") {
          const target = level[msg.key];
          for (const row of msg.rows) target.push(row);
        } else if (msg.kind === "done") {
          finish(resolve, level);
        } else {
          finish(reject, new Error(`scene3d index HTTP ${msg.status} ${msg.error || ""}`));
        }
        stallNote("levelIndex", t0);
      };
      worker.onerror = (event) => finish(reject, new Error(`scene3d index worker ${event.message || ""}`));
      worker.postMessage({ url: new URL(url, window.location.href).href, slice: INDEX_SLICE, split: INDEX_SPLIT });
    });
  }

  function pickDefaultEnvPhase(env, mapLevelId, sceneId) {
    const phases = (env && env.phases) || [];
    if (!phases.length) return "";
    const targetLvl = String(mapLevelId || sceneId || "").toLowerCase();
    const exactPrefix = targetLvl ? `env_${targetLvl}_` : "";
    let bestName = env.default || phases[0].name;
    let bestScore = -999;
    for (const ph of phases) {
      const low = String(ph.name || "").toLowerCase();
      let sc = 0;
      if (exactPrefix && low.startsWith(exactPrefix)) sc += 50;
      const suffix = exactPrefix && low.startsWith(exactPrefix) ? low.slice(exactPrefix.length) : low.replace(/^env_[^_]+_[^_]+_/, "");
      if (suffix === "art_01" || suffix === "art" || suffix === "global" || suffix === "art_global" || suffix === "default") {
        sc += 40;
      } else if (suffix.startsWith("art_01") || suffix.startsWith("global")) {
        sc += 18;
      }
      if (/(kaipian|mubeiqian|taqian|boss|cave|indoor|overcast|guodu|qiehuan|cutscene|end\d|dark|night)/.test(suffix)) {
        sc -= 25;
      }
      if (sc > bestScore) {
        bestScore = sc;
        bestName = ph.name;
      }
    }
    return bestName;
  }

  async function selectLevel(levelId) {
    resetGpu();
    S.levelId = levelId;
    S.shipBookmark = null;
    renderShipControls();
    S.level = null;
    const level = await fetchLevelIndex(`${DATA_ROOT}/${encodeURIComponent(levelId)}/index.json?v=${SCENE_DATA_VER}`);
    if (S.levelId !== levelId) return;
    S.level = level;
    const streamed = level.chunks.filter((c) => c.x !== null && c.x !== undefined && c.bounds);
    // Height fog starts at the lower quartile of the streamed cells' floors:
    // a viewer stand-in for the level's HGEnvironmentVolume fog height.
    const floors = streamed.map((c) => c.bounds[0][1]).sort((a, b) => a - b);
    S.fogBase = floors.length ? floors[Math.floor(floors.length / 4)] : 0;
    // Pick the active mapLevelId's base global environment phase rather than raw alphabetical first.
    const env = level.environment;
    S.envManual = false;
    S.stateMode = "auto";
    S.dynMode = "auto";
    S.dynOverrides.clear();
    S.dynLimit = 120;
    S.dynSearch = "";
    S.dynControlsActive = null;
    S.lastDynSig = "";
    applyPhase(pickDefaultEnvPhase(env, S.mapLevelId, levelId));
    fillEnvSelect();
    // Start above the densest streamed chunk, else the global chunk centre.
    // Compute initial camera pose BEFORE streaming terrain & chunks so nearest
    // cells and tiles around the camera load first.
    const pick = streamed.sort((a, b) => b.draws - a.draws)[0] || level.chunks[0];
    if (pick && pick.bounds) {
      const [lo, hi] = pick.bounds;
      const centre = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2];
      const radius = Math.min(200, Math.max(20, Math.hypot(hi[0] - lo[0], hi[2] - lo[2]) / 2));
      S.camera.pos = [centre[0], centre[1] + radius * 0.6, centre[2] + radius];
      S.camera.yaw = 0;
      S.camera.pitch = -0.45;
    }
    streamChunks();
    evaluateDynamicControls();
    evaluateEnvironmentVolume();
    const info = S.host.querySelector(".ms3d-evidence");
    if (info) {
      info.classList.remove("is-error");
      info.crewSummary = "";
      info.textContent = evidenceText(level);
    }
    // Immediate first-frame essentials: nearest chunks + nearest terrain tiles.
    if (level.terrain) loadTerrain(levelId, level.terrain);
    // Stagger secondary heavy systems so they never starve first-frame chunks/meshes/terrain.
    if (level.lights) deferLoad(80, () => loadLevelLights(levelId));
    if (level.foliage) deferLoad(150, () => loadFoliageIndex(levelId));
    if (level.terrain && level.terrain.layers) deferLoad(420, () => loadTerrainLayers(levelId, level.terrain.layers));
    if (level.particles) deferLoad(550, () => loadLevelParticles(levelId));
  }

  function bindInput(canvas) {
    let drag = null, press = null;
    canvas.addEventListener("pointerdown", (event) => {
      drag = { x: event.clientX, y: event.clientY };
      press = event.button === 0 && S.levelId === SHIP_LEVEL ? drag : null;
      canvas.setPointerCapture(event.pointerId);
      canvas.focus();
    });
    canvas.addEventListener("pointermove", (event) => {
      if (!drag) return;
      if (press && Math.hypot(event.clientX - press.x, event.clientY - press.y) > 4) press = null;
      S.flight = null;
      S.camera.quat = null;
      S.camera.fovDeg = null;
      S.camera.yaw += (event.clientX - drag.x) * 0.004;
      S.camera.pitch = Math.max(-1.55, Math.min(1.55, S.camera.pitch - (event.clientY - drag.y) * 0.004));
      drag = { x: event.clientX, y: event.clientY };
    });
    canvas.addEventListener("pointerup", (event) => {
      if (press && Math.hypot(event.clientX - press.x, event.clientY - press.y) <= 4) {
        const box = canvas.getBoundingClientRect();
        const hit = pickShipFixture(event.clientX - box.left, event.clientY - box.top);
        if (hit) toggleShipFixture(hit);
      }
      drag = press = null;
    });
    canvas.addEventListener("pointercancel", () => { drag = press = null; });
    canvas.addEventListener("wheel", (event) => {
      event.preventDefault();
      S.camera.speed = Math.max(2, Math.min(2000, S.camera.speed * (event.deltaY < 0 ? 1.2 : 1 / 1.2)));
      writeStoredCamSpeed(S.camera.speed);
      syncCamSpeedSelect();
    }, { passive: false });
    canvas.addEventListener("keydown", (event) => {
      const key = event.key.toLowerCase();
      if ("wasdqe".includes(key) || key === "shift") { S.keys.add(key); event.preventDefault(); }
    });
    canvas.addEventListener("keyup", (event) => S.keys.delete(event.key.toLowerCase()));
    canvas.addEventListener("blur", () => S.keys.clear());
  }

  // ---------------------------------------------------------------- 2D / 3D switch
  // The Map page keeps its 2D map as the default. A segmented "2D / 3D" switch
  // in #map-view swaps the 2D app (kept mounted but invisible, so its pan, zoom
  // and filters survive) for this viewer. The `scene3d=<level>` URL parameter
  // is the 3D state, so `?scene3d=<level>#map` deep-links into 3D. Leaving 3D
  // stops the render loop and streaming and releases the WebGL context.
  const TEXT = {
    zh: {
      switchLabel: "地图视图",
      d2Title: "平面地图",
      d3Title: "三维场景（HGRP 材质/大气天空/环境体与光照恢复）",
      experimental: "实验性",
      bar: "3D 场景",
      level: "关卡",
      shading: "着色",
      env: "环境阶段（空间 HGEnvironmentVolume 自动切换或手动指定）",
      res: "渲染分辨率（低于 100% 时更流畅）",
      resShort: "分辨率",
      envDefault: "默认雾（无阶段）",
      modes: { shaded: "着色（HGRP 对齐）", unlit: "反照率", tier: "证据等级", lod: "LOD / HLOD", normals: "法线" },
      help: "🟢 青绿线: 任务目标路线 · 🟠 橙线/框: 剧情推进与触发区 · 🟡 黄箭头/光柱: 方向与当前步 · 拖动转向 · WASD 移动 · Shift 加速 · 滚轮/顶栏调漫游速度",
      noData: "没有三维场景数据；请运行 build_map_scene3d",
      noGl: "浏览器不支持 WebGL2",
    },
    en: {
      switchLabel: "Map view",
      d2Title: "2D map",
      d3Title: "3D scene (HGRP materials, atmosphere/celestial sky & spatial environment volumes)",
      experimental: "Experimental",
      bar: "3D scene",
      level: "Level",
      shading: "Shading",
      env: "Environment phase (spatial HGEnvironmentVolume auto or manual)",
      res: "Render resolution (below 100% is faster)",
      resShort: "Resolution",
      envDefault: "Default fog (no phase)",
      modes: { shaded: "Shaded (HGRP)", unlit: "Albedo", tier: "Evidence tier", lod: "LOD / HLOD", normals: "Normals" },
      help: "🟢 Teal: Quest Route · 🟠 Orange: Story Trigger/Box · 🟡 Yellow: Direction & Active Stop · Drag look · WASD move · Shift boost · Wheel/HUD speed",
      noData: "No scene3d data; run build_map_scene3d",
      noGl: "WebGL2 unavailable",
    },
  };
  const isZh = () => String(window.WEBUI_UI_LOCALE || document.documentElement.lang || "zh").toLowerCase().startsWith("zh");
  const tr = (key) => (isZh() ? TEXT.zh : TEXT.en)[key];

  function urlLevel() {
    return new URLSearchParams(location.search).get("scene3d") || "";
  }

  function shortPhaseName(name) {
    return String(name || "").replace(/^Env_[^_]+_[^_]+_/, "");
  }

  function pointToSegDist2d(px, pz, ax, az, bx, bz) {
    const abx = bx - ax, abz = bz - az;
    const lenSq = abx * abx + abz * abz;
    const t = lenSq > 1e-8 ? Math.min(1, Math.max(0, ((px - ax) * abx + (pz - az) * abz) / lenSq)) : 0;
    return Math.hypot(px - (ax + abx * t), pz - (az + abz * t));
  }

  function volumeInsideDistance(ux, uy, uz, shape) {
    if (!shape) return -1;
    const kind = shape.kind;
    if (kind === "global") return Infinity;
    if (kind === "box") {
      const c = shape.center;
      const m = shape.toBox;
      const h = shape.half;
      const dx = ux - c[0], dy = uy - c[1], dz = uz - c[2];
      const lx = m[0] * dx + m[1] * dy + m[2] * dz;
      const ly = m[3] * dx + m[4] * dy + m[5] * dz;
      const lz = m[6] * dx + m[7] * dy + m[8] * dz;
      return Math.min(h[0] - Math.abs(lx), h[1] - Math.abs(ly), h[2] - Math.abs(lz));
    }
    if (kind === "sphere") {
      const c = shape.center;
      return shape.radius - Math.hypot(ux - c[0], uy - c[1], uz - c[2]);
    }
    if (kind === "cylinder") {
      const c = shape.center;
      const dy = shape.halfY - Math.abs(uy - c[1]);
      if (dy < 0) return dy;
      return Math.min(dy, shape.radius - Math.hypot(ux - c[0], uz - c[2]));
    }
    if (kind === "prism") {
      if (uy < shape.bottom || uy > shape.top) return -1;
      const pts = shape.points || [];
      if (pts.length < 3) return -1;
      let inside = false;
      let minEdge = Infinity;
      for (let i = 0, j = pts.length - 1; i < pts.length; j = i, i += 1) {
        const xi = pts[i][0], zi = pts[i][1];
        const xj = pts[j][0], zj = pts[j][1];
        if ((zi > uz) !== (zj > uz) && ux < ((xj - xi) * (uz - zi)) / (zj - zi + 1e-12) + xi) {
          inside = !inside;
        }
        const ed = pointToSegDist2d(ux, uz, xj, zj, xi, zi);
        if (ed < minEdge) minEdge = ed;
      }
      if (!inside) return -1;
      return Math.min(minEdge, uy - shape.bottom, shape.top - uy);
    }
    return -1;
  }

  function lerpEnvVal(a, b, t) {
    if (b === undefined || b === null) return a;
    if (a === undefined || a === null) return b;
    if (typeof a === "number" && typeof b === "number") return a + (b - a) * t;
    if (Array.isArray(a) && Array.isArray(b) && a.length === b.length && typeof a[0] === "number") {
      const out = new Array(a.length);
      for (let i = 0; i < a.length; i += 1) out[i] = a[i] + (b[i] - a[i]) * t;
      return out;
    }
    return t >= 0.5 ? b : a;
  }

  function blendEnvSection(key, baseSec, nextSec, w) {
    if (!nextSec || w <= 0) return baseSec;
    if (!baseSec || w >= 0.999) return nextSec;
    if (key === "sun") {
      const d = lerpEnvVal(baseSec.dir, nextSec.dir, w);
      const dl = Math.hypot(d[0], d[1], d[2]) || 1;
      const su = lerpEnvVal(baseSec.skySunUnity, nextSec.skySunUnity, w);
      const sul = su ? (Math.hypot(su[0], su[1], su[2]) || 1) : 1;
      return {
        dir: [d[0] / dl, d[1] / dl, d[2] / dl],
        illuminance: lerpEnvVal(baseSec.illuminance, nextSec.illuminance, w),
        specular: lerpEnvVal(baseSec.specular ?? 1, nextSec.specular ?? 1, w),
        skySunUnity: su ? [su[0] / sul, su[1] / sul, su[2] / sul] : undefined,
      };
    }
    if (key === "heightFog") {
      const l0 = baseSec.layers && nextSec.layers ? lerpEnvVal(baseSec.layers[0], nextSec.layers[0], w) : (nextSec.layers ? nextSec.layers[0] : [0, 0, 0]);
      const l1 = baseSec.layers && nextSec.layers ? lerpEnvVal(baseSec.layers[1], nextSec.layers[1], w) : (nextSec.layers ? nextSec.layers[1] : [0, 0, 0]);
      return {
        ...nextSec,
        layers: [l0, l1],
        inscatter: lerpEnvVal(baseSec.inscatter, nextSec.inscatter, w),
        maxOpacity: lerpEnvVal(baseSec.maxOpacity ?? 1, nextSec.maxOpacity ?? 1, w),
        startDistance: lerpEnvVal(baseSec.startDistance ?? 0, nextSec.startDistance ?? 0, w),
        startTransition: lerpEnvVal(baseSec.startTransition ?? 1000, nextSec.startTransition ?? 1000, w),
        cutoffDistance: lerpEnvVal(baseSec.cutoffDistance ?? 1e5, nextSec.cutoffDistance ?? 1e5, w),
        cutoffTransition: lerpEnvVal(baseSec.cutoffTransition ?? 1000, nextSec.cutoffTransition ?? 1000, w),
        directional: lerpEnvVal(baseSec.directional || [0, 0, 0], nextSec.directional || [0, 0, 0], w),
        directionalExponent: lerpEnvVal(baseSec.directionalExponent ?? 4, nextSec.directionalExponent ?? 4, w),
        directionalDirection: lerpEnvVal(baseSec.directionalDirection, nextSec.directionalDirection, w),
        directionalStartDistance: lerpEnvVal(baseSec.directionalStartDistance ?? 0, nextSec.directionalStartDistance ?? 0, w),
      };
    }
    if (key === "lighting" || key === "atmosphereFog" || key === "volumetricFog" || key === "grading" || key === "rain" || key === "lightShaft" || key === "shadow" || key === "cloudShadow") {
      const out = {};
      for (const k of new Set([...Object.keys(baseSec), ...Object.keys(nextSec)])) {
        out[k] = lerpEnvVal(baseSec[k], nextSec[k], w);
      }
      return out;
    }
    if (key === "autoExposure") {
      return {
        mode: w >= 0.5 ? nextSec.mode : baseSec.mode,
        compensation: lerpEnvVal(baseSec.compensation ?? 0, nextSec.compensation ?? 0, w),
        manualEv: lerpEnvVal(baseSec.manualEv ?? 0, nextSec.manualEv ?? 0, w),
        upSpeed: lerpEnvVal(baseSec.upSpeed ?? 3, nextSec.upSpeed ?? 3, w),
        downSpeed: lerpEnvVal(baseSec.downSpeed ?? 1, nextSec.downSpeed ?? 1, w),
        meteringRange: lerpEnvVal(baseSec.meteringRange, nextSec.meteringRange, w),
        binRange: lerpEnvVal(baseSec.binRange, nextSec.binRange, w),
        centerWeighted: w >= 0.5 ? nextSec.centerWeighted : baseSec.centerWeighted,
        percentiles: lerpEnvVal(baseSec.percentiles, nextSec.percentiles, w),
        evLimits: lerpEnvVal(baseSec.evLimits, nextSec.evLimits, w),
      };
    }
    if (key === "sky") {
      const dom = w >= 0.5 ? nextSec : baseSec;
      return {
        ...dom,
        planet: lerpEnvVal(baseSec.planet, nextSec.planet, w),
        rayleigh: lerpEnvVal(baseSec.rayleigh, nextSec.rayleigh, w),
        mieScattering: lerpEnvVal(baseSec.mieScattering, nextSec.mieScattering, w),
        mieExtinction: lerpEnvVal(baseSec.mieExtinction, nextSec.mieExtinction, w),
        ozone: lerpEnvVal(baseSec.ozone, nextSec.ozone, w),
        ozoneTent: lerpEnvVal(baseSec.ozoneTent, nextSec.ozoneTent, w),
        illuminance: lerpEnvVal(baseSec.illuminance, nextSec.illuminance, w),
        distance: lerpEnvVal(baseSec.distance ?? 5000, nextSec.distance ?? 5000, w),
      };
    }
    return w >= 0.5 ? nextSec : baseSec;
  }

  function warmSkyTextures(sky) {
    if (!sky || !S.gl) return;
    if (sky.nebula && sky.nebula.rel) requestTexture(sky.nebula.rel, true, true);
    if (sky.cloud && sky.cloud.rel) requestTexture(sky.cloud.rel, true, true);
    if (sky.stars && sky.stars.densityTex) requestTexture(sky.stars.densityTex, false, true);
    for (const pl of sky.planets || []) {
      if (pl.main) requestTexture(pl.main, true, true);
      if (pl.emissiveTex) requestTexture(pl.emissiveTex, true, true);
      if (pl.ringTex) requestTexture(pl.ringTex, true, true);
    }
    if (sky.rayPlanet && sky.rayPlanet.textures) {
      const t = sky.rayPlanet.textures;
      if (t.base) requestTexture(t.base, true, true);
      if (t.rsm) requestTexture(t.rsm, false, true);
      if (t.clouds) requestTexture(t.clouds, false, true);
      if (t.lut) requestTexture(t.lut, false, true);
    }
  }

  function applyResolvedEnvState(phaseName, sec, blendSig) {
    const phaseChanged = phaseName !== S.envPhase;
    S.envPhase = phaseName || "";
    S.envBlendSig = blendSig || "";
    S.heightFog = sec.heightFog && sec.heightFog.inscatter ? sec.heightFog : null;
    S.atmosphereFog = sec.atmosphereFog || null;
    S.volumetricFog = sec.volumetricFog || null;
    S.lighting = sec.lighting || null;
    S.rain = sec.rain || null;
    if (sec.sun && Array.isArray(sec.sun.dir)) {
      S.sun = sec.sun.dir.slice();
      S.sunIlluminance = Array.isArray(sec.sun.illuminance) ? sec.sun.illuminance : null;
      S.sunSpecular = Number.isFinite(sec.sun.specular) ? sec.sun.specular : 1;
      S.skySunUnity = Array.isArray(sec.sun.skySunUnity) ? sec.sun.skySunUnity : [-S.sun[0], S.sun[1], S.sun[2]];
    } else {
      S.sun = sunDirection();
      S.sunIlluminance = null;
      S.sunSpecular = 1;
      S.skySunUnity = [-S.sun[0], S.sun[1], S.sun[2]];
    }
    S.sky = sec.sky || null;
    S.grading = sec.grading || null;
    S.autoExposure = sec.autoExposure || null;
    S.lightShaft = sec.lightShaft || null;
    S.shadowCfg = sec.shadow || null;
    S.cloudShadow = sec.cloudShadow || null;
    if (!S.autoExposure) {
      S.exposure = 1.0;
      S.targetExposure = 1.0;
    } else if (S.autoExposure.mode === "manual") {
      S.exposure = evalTargetExposure(null, S.autoExposure);
      S.targetExposure = S.exposure;
    }
    if (phaseChanged) {
      warmSkyTextures(S.sky);
      if (S.cloudShadow && S.cloudShadow.rel && S.gl) requestTexture(S.cloudShadow.rel, false, true);
    }
  }

  function evaluateEnvironmentVolume() {
    if (S.envManual || !S.level || !S.level.environment) return;
    const env = S.level.environment;
    const vols = env.volumes || [];
    const ux = -S.camera.pos[0], uy = S.camera.pos[1], uz = S.camera.pos[2];
    // Volume weights depend on position and visibility, never on camera rotation.
    const prev = S.envProbe;
    if (prev && prev.x === ux && prev.y === uy && prev.z === uz &&
        prev.window === S.streamWindow && prev.flags === S.dynControlsActive) return;
    S.envProbe = { x: ux, y: uy, z: uz, window: S.streamWindow, flags: S.dynControlsActive };
    const phasesByName = env._phaseMap || (env._phaseMap = new Map((env.phases || []).map((p) => [p.name, p])));
    const activeStates = S.streamWindow?.activeSet || new Set();

    const hits = [];
    for (let i = 0; i < vols.length; i += 1) {
      const v = vols[i];
      if (Number.isInteger(v.dc) && v.dc >= 0 && S.dynControlsActive && !S.dynControlsActive[v.dc]) {
        continue;
      }
      if (v.sceneStates && v.sceneStates.length && !v.sceneStates.some((s) => activeStates.has(Number(s)))) {
        continue;
      }
      const insideDist = volumeInsideDistance(ux, uy, uz, v.shape);
      if (insideDist < 0) continue;
      let w = 1.0;
      if (v.blendMode === 1 && v.blendDistance > 0 && Number.isFinite(insideDist)) {
        w = Math.min(1.0, Math.max(0.0, insideDist / v.blendDistance));
      }
      if (w <= 0) continue;
      const ph = phasesByName.get(v.phase);
      if (ph) hits.push({ ph, w });
    }

    if (!hits.length) {
      // A state supplies a fallback only. Applying it before a local volume
      // every frame resets exposure and invalidates unchanged lighting.
      const fallbackName = S.stateEnv || pickDefaultEnvPhase(env, S.mapLevelId, S.levelId);
      if (fallbackName !== S.envPhase || S.envBlendSig !== fallbackName) {
        applyPhase(fallbackName);
        S.lastSignature = "";
        S.dirty = true;
      }
      syncEnvAutoOption();
      return;
    }

    const sigParts = hits.map((h) => `${h.ph.name}:${Math.round(h.w * 200)}`);
    const blendSig = sigParts.join("|");
    if (blendSig === S.envBlendSig) {
      syncEnvAutoOption();
      return;
    }

    const allKeys = ["sun", "lighting", "sky", "heightFog", "atmosphereFog", "volumetricFog", "grading", "autoExposure", "lightShaft", "rain", "shadow", "cloudShadow"];
    const sec = {};
    const first = hits[0].ph;
    for (const k of allKeys) sec[k] = first[k] || null;
    let topName = first.name;
    for (let i = 1; i < hits.length; i += 1) {
      const { ph, w } = hits[i];
      const activeKeys = Array.isArray(ph.activeKeys) && ph.activeKeys.length ? ph.activeKeys : allKeys;
      for (const k of activeKeys) {
        if (ph[k] !== undefined) {
          sec[k] = blendEnvSection(k, sec[k], ph[k], w);
        }
      }
      if (w >= 0.25) topName = ph.name;
    }
    applyResolvedEnvState(topName, sec, blendSig);
    S.lastSignature = "";
    S.dirty = true;
    syncEnvAutoOption();
  }

  function syncEnvAutoOption() {
    const select = S.host && S.host.querySelector(".ms3d-env");
    if (!select) return;
    const autoOpt = select.querySelector("option[value='__auto__']");
    if (autoOpt) {
      const cur = shortPhaseName(S.envPhase);
      const nextTxt = isZh()
        ? `环境: 自动 (${cur || "默认"})`
        : `Env: Auto (${cur || "Default"})`;
      if (autoOpt.textContent !== nextTxt) autoOpt.textContent = nextTxt;
      if (!S.envManual && select.value !== "__auto__") select.value = "__auto__";
    }
  }

  function applyPhase(name) {
    const env = S.level && S.level.environment;
    const phase = env && name ? env.phases.find((item) => item.name === name) : null;
    S.exposureSnap = true;
    applyResolvedEnvState(phase ? phase.name : "", phase || {}, phase ? phase.name : "");
    warmSkyTextures(S.sky);
  }

  function fillEnvSelect() {
    const select = S.host && S.host.querySelector(".ms3d-env");
    if (!select) return;
    const env = S.level && S.level.environment;
    const hasAuto = Boolean(env?.volumes?.length || S.level?.sceneStates?.length);
    select.replaceChildren();
    if (hasAuto) {
      const cur = shortPhaseName(S.envPhase);
      select.append(el("option", {
        value: "__auto__",
        text: isZh() ? `环境: 自动 (${cur || "默认"})` : `Env: Auto (${cur || "Default"})`,
      }));
    }
    select.append(el("option", { value: "", text: tr("envDefault") }));
    for (const phase of (env && env.phases) || []) {
      select.append(el("option", { value: phase.name, text: shortPhaseName(phase.name) }));
    }
    select.value = (!S.envManual && hasAuto) ? "__auto__" : (S.envPhase || "");
    select.hidden = !(env && env.phases && env.phases.length);
  }

  function fillStateSelect() {
    const select = S.host && S.host.querySelector(".ms3d-state");
    if (!select) return;
    const states = (S.level && S.level.sceneStates) || [];
    if (!states.length) {
      select.hidden = true;
      return;
    }
    select.hidden = false;
    const activeShown = S.stateMode === "auto"
      ? window.WebUI?.mapStoryFlow?.primaryVisibleStateNames?.(S.activeStateNames) || S.activeStateNames : [];
    const autoSummary = activeShown.length
      ? activeShown.map((n) => window.WebUI?.mapStoryFlow?.formatStateBadge?.(n) || n).join("+")
      : (isZh() ? "基础态" : "Base");
    select.replaceChildren(
      el("option", { value: "auto", text: (isZh() ? "随剧情" : "Follow Story")
        + (S.stateMode === "auto" ? ` (${autoSummary})` : "") }),
      el("option", { value: "base", text: isZh() ? "状态: 仅基础层 (0_0)" : "State: Base 0_0 Only" }),
    );
    for (const st of states) {
      const nice = stateName(st.name);
      const condition = stateConditionText(st.condition);
      select.append(el("option", { value: `state:${st.index}`, text: nice,
        title: [st.name, condition].filter(Boolean).join(" · ") }));
    }
    select.value = [...select.options].some((o) => o.value === S.stateMode) ? S.stateMode : "auto";
  }

  function writeUrl(levelId) {
    const url = new URL(location.href);
    if (levelId !== SHIP_LEVEL) {
      url.searchParams.delete("ship");
      url.searchParams.delete("clue");
    }
    if (levelId) url.searchParams.set("scene3d", levelId);
    else url.searchParams.delete("scene3d");
    const next = url.pathname + url.search + url.hash;
    if (next !== location.pathname + location.search + location.hash) history.replaceState(history.state, "", next);
  }

  function isPlanetView() {
    const key = S.shipBookmark?.[0];
    return key === "planet" || key === "aurora";
  }

  function jumpToShipView(stop, clue = 0) {
    if (!S.level || S.levelId !== SHIP_LEVEL) return;
    if (activeStoryOverlayForScene()?.tourPlaying) window.WebUI?.mapRecovery?.toggleStoryTour?.();
    S.shipBookmark = stop;
    S.shipClue = stop?.[0] === "clues" && CLUE_VIEWS[clue - 1] ? clue : 0;
    S.keys.clear();
    S.flight = null;
    const url = new URL(location.href);
    const [key, , , ...view] = stop;
    const [x, y, z, yaw, pitch, fovDeg = 47] = S.shipClue
      ? [...CLUE_VIEWS[S.shipClue - 1], Math.PI / 2, 0] : view;
    Object.assign(S.camera, { pos: [-x, y, z], yaw, pitch, fovDeg, quat: null });
    url.searchParams.set("ship", key);
    url.searchParams.delete("cam");
    if (S.shipClue) url.searchParams.set("clue", String(S.shipClue));
    else url.searchParams.delete("clue");
    if (url.href !== location.href) history.replaceState(history.state, "", url);
    renderShipControls();
    streamChunks();
    evaluateDynamicControls();
    evaluateEnvironmentVolume();
    S.exposureSnap = true;
    S.lastSignature = "";
    S.dirty = true;
    S.canvas?.focus();
  }

  // The shipped PNG already has the 2D map orientation. Viewer X is mirrored,
  // so screen right is +Unity Z and screen down is +Unity X.
  let shipChart;
  function drawShipMap() {
    const canvas = S.host.querySelector(".ms3d-ship-map");
    const source = window.WebUI.mapRecovery?.levelMinimap?.(SHIP_LEVEL);
    if (!canvas || !source?.src || !source.worldBounds) return;
    if (shipChart?.canvas !== canvas || shipChart.src !== source.src) {
      const image = new Image();
      image.src = `data/map_recovery/${source.src}?v=${SCENE_DATA_VER}`;
      shipChart = { canvas, image, src: source.src, ctx: canvas.getContext("2d") };
    }
    const { image, ctx } = shipChart;
    if (!ctx || !image.naturalWidth) return;
    const x = -S.camera.pos[0], z = S.camera.pos[2];
    const { fwd } = cameraBasis(S.camera);
    const angle = Math.atan2(-fwd[0], fwd[2]);
    const props = S.propLevels.get(SHIP_LEVEL)?.props;
    const occupants = S.shipOccupants;
    if (shipChart.x === x && shipChart.z === z && shipChart.angle === angle
        && shipChart.props === props && shipChart.occupants === occupants) return;
    Object.assign(shipChart, { x, z, angle, props, occupants });
    const { minX, maxX, minZ, maxZ } = source.worldBounds;
    // Keep some of the deck in sight at the exterior viewpoint.
    const scale = Math.min(2.5, 80 / Math.max(1, Math.abs(x) - 36, Math.abs(z - 20) - 82));
    ctx.setTransform(2, 0, 0, 2, 224, 164);
    ctx.clearRect(-112, -82, 224, 192);
    ctx.drawImage(image, (minZ - z) * scale, (minX - x) * scale, (maxZ - minZ) * scale, (maxX - minX) * scale);
    const dot = (u, v) => {
      ctx.beginPath();
      ctx.arc(u, v, 2.6, 0, Math.PI * 2);
      ctx.strokeStyle = "#0c2424";
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.fillStyle = "#59f5c9";
      ctx.fill();
    };
    for (const { npc } of occupants || []) {
      dot((npc.pos[2] - z) * scale, (npc.pos[0] - x) * scale);
    }
    for (const prop of props || []) {
      const raid = prop.detailId === "int_system_week_raid_entry";
      if (!raid && prop.detailId !== "int_campfire_v2_smaller") continue;
      ctx.save();
      ctx.translate((prop.pos[2] - z) * scale, (prop.pos[0] - x) * scale);
      ctx.beginPath();
      if (raid) ctx.arc(0, 0, 4, 0, Math.PI * 2);
      else {
        ctx.rotate(Math.PI / 4);
        ctx.rect(-3.5, -3.5, 7, 7);
      }
      ctx.strokeStyle = "#111820";
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.fillStyle = raid ? "#77e4ff" : "#ffac54";
      ctx.fill();
      ctx.restore();
    }
    ctx.save();
    ctx.rotate(angle);
    const glow = ctx.createRadialGradient(0, 0, 8, 0, 0, 52);
    glow.addColorStop(0, "rgba(255,224,34,.6)");
    glow.addColorStop(1, "rgba(255,224,34,0)");
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.arc(0, 0, 52, -0.6, 0.6);
    ctx.fillStyle = glow;
    ctx.fill();
    ctx.beginPath();
    ctx.moveTo(11, 0);
    ctx.lineTo(-7, -7);
    ctx.lineTo(-4, 0);
    ctx.lineTo(-7, 7);
    ctx.closePath();
    ctx.strokeStyle = "#101318";
    ctx.lineWidth = 3;
    ctx.stroke();
    ctx.fillStyle = "#ffe025";
    ctx.fill();
    ctx.restore();
    ctx.fillStyle = "#121820";
    ctx.fillRect(-112, 82, 224, 28);
    ctx.fillStyle = "#f5f7f9";
    ctx.font = "12px monospace";
    ctx.textAlign = "center";
    const label = `X ${x.toFixed(1)}   Z ${z.toFixed(1)}`;
    ctx.fillText(label, occupants?.length ? -26 : 0, 100);
    if (occupants?.length) {
      ctx.fillText("NPC", 84, 100);
      dot(62, 96);
    }
    canvas.setAttribute("aria-label", label);
  }

  function syncNpcSelect() {
    const select = S.host?.querySelector(".ms3d-npc-mode");
    if (!select) return;
    const id = S.mapLevelId || S.levelId;
    const groups = S.npcLevels.get(id)?.groups || [];
    const override = S.npcGroupOverrides.get(id);
    select.replaceChildren();
    const auto = isZh() ? "NPC · 自动" : "NPC · Auto";
    const suffix = !override && groups.includes(S.crewGroup) ? " " + S.crewGroup.split("_").pop() : "";
    select.append(el("option", { value: "", text: auto + suffix }));
    for (const value of groups) {
      const number = value.slice(value.lastIndexOf("_") + 1);
      const text = isZh() ? `NPC · 布局 ${number}` : `NPC · Layout ${number}`;
      select.append(el("option", { value, text, title: value }));
    }
    select.append(el("option", { value: "off", text: isZh() ? "NPC · 关闭" : "NPC · Off" }));
    select.value = S.npcMode === "off" ? "off" : groups.includes(override) ? override : "";
  }

  function renderShipControls() {
    const zh = isZh();
    S.host.classList.toggle("is-clue-board", S.shipBookmark?.[0] === "clues");
    const aboard = S.levelId === SHIP_LEVEL;
    S.host.querySelector(".ms3d-ship-map").hidden = !aboard || !S.shipMap;
    const controls = S.host.querySelector(".ms3d-ship");
    controls.hidden = !aboard;
    syncNpcSelect();
    if (!aboard) {
      controls.replaceChildren();
      return;
    }
    const stop = el("select", { "aria-label": zh ? "帝江号位置" : "Dijiang viewpoint" });
    stop.append(el("option", { value: "", text: zh ? "前往地点…" : "Go to…" }));
    SHIP_STOPS.forEach((row) => stop.append(el("option", {
      value: row[0], text: row[zh ? 1 : 2],
    })));
    stop.addEventListener("change", () => {
      const view = SHIP_STOPS.find((row) => row[0] === stop.value);
      if (view) jumpToShipView(view, 0);
    });
    controls.replaceChildren(stop);
    controls.append(
      el("button", {
        type: "button", text: zh ? "小地图" : "Map", "aria-pressed": String(S.shipMap),
        onclick: (event) => {
          S.shipMap = !S.shipMap;
          event.currentTarget.setAttribute("aria-pressed", String(S.shipMap));
          S.host.querySelector(".ms3d-ship-map").hidden = !S.shipMap;
          S.canvas?.focus();
        },
      }),
    );
    if (S.shipBookmark?.[0] === "clues") {
      const label = zh ? "线索" : "Clue";
      const clue = el("select", { "aria-label": label, title: label });
      clue.append(el("option", { text: zh ? "线索全览" : "All clues" }));
      CLUE_VIEWS.forEach((_, i) => clue.append(el("option", { text: label + " 0" + (i + 1) })));
      clue.selectedIndex = S.shipClue;
      clue.addEventListener("change", () => jumpToShipView(S.shipBookmark, clue.selectedIndex));
      controls.insertBefore(clue, stop.nextElementSibling);
    }
    if (isPlanetView()) {
      const label = zh ? "行星亮度" : "Planet brightness";
      const brightness = el("select", { "aria-label": label, title: label });
      brightness.append(el("option", { value: "auto", text: zh ? "行星 · 高光压缩" : "Planet · Soft highlights" }));
      for (const pct of [100, 25, 5, 0]) {
        const text = pct ? `${label} ${pct}%` : (zh ? "仅看极光" : "Aurora only");
        brightness.append(el("option", { value: String(pct / 100), text }));
      }
      brightness.value = String(S.planetBrightness);
      brightness.addEventListener("change", () => {
        S.planetBrightness = brightness.value === "auto" ? "auto" : Number(brightness.value);
        S.dirty = true;
        S.canvas?.focus();
      });
      controls.insertBefore(brightness, stop.nextElementSibling);
    }
  }

  function buildHost(mapView) {
    const modeSelect = el("select", { class: "ms3d-mode" });
    for (const value of ["shaded", "unlit", "tier", "lod", "normals"]) modeSelect.append(el("option", { value }));
    modeSelect.addEventListener("change", () => { S.mode = modeSelect.value; renderLegend(); });
    const resSelect = el("select", { class: "ms3d-res" });
    for (const value of RES_SCALES) resSelect.append(el("option", { value: String(value) }));
    resSelect.addEventListener("change", () => setResolutionScale(resSelect.value));
    const lodSelect = el("select", { class: "ms3d-lod" });
    for (const [val, zhTxt, enTxt] of [["0.5", "LOD 0.5× (轻量)", "LOD 0.5× (Fast)"], ["1", "LOD 1.0× (原版)", "LOD 1.0× (Game)"], ["2", "LOD 2.0× (精细)", "LOD 2.0× (High)"]]) {
      lodSelect.append(el("option", { value: val, text: isZh() ? zhTxt : enTxt }));
    }
    lodSelect.value = String(S.lodBias);
    lodSelect.addEventListener("change", () => {
      S.lodBias = Number(lodSelect.value) || 1;
      S.lastSignature = "";
      S.dirty = true;
    });
    const camSpeedSelect = el("select", {
      class: "ms3d-cam-speed",
      "aria-label": isZh() ? "自由漫游飞行速度" : "Free-fly camera speed",
      title: isZh() ? "自由镜头漫游速度（WASD / Q·E，也可滚轮无级调节）" : "Free-fly camera speed (WASD / Q·E, or scroll mouse wheel)",
    });
    for (const [val, zhTxt, enTxt] of [
      [10, "漫游 10m/s (慢)", "Fly 10m/s (Slow)"],
      [25, "漫游 25m/s", "Fly 25m/s"],
      [40, "漫游 40m/s (标准)", "Fly 40m/s (Default)"],
      [80, "漫游 80m/s (快)", "Fly 80m/s (Fast)"],
      [160, "漫游 160m/s (极快)", "Fly 160m/s (Turbo)"],
      [320, "漫游 320m/s (俯瞰)", "Fly 320m/s (Aerial)"],
    ]) {
      camSpeedSelect.append(el("option", { value: String(val), text: isZh() ? zhTxt : enTxt }));
    }
    camSpeedSelect.addEventListener("change", () => {
      const spd = Number(camSpeedSelect.value);
      if (Number.isFinite(spd) && spd >= 2) {
        S.camera.speed = spd;
        writeStoredCamSpeed(spd);
        syncCamSpeedSelect();
      }
    });

    const routeSelect = el("select", {
      class: "ms3d-route-mode",
      "aria-label": isZh() ? "3D 路线显示模式" : "3D route line display mode",
      title: isZh() ? "选择 3D 场景中的任务目标线（青绿）与剧情连线（橙黄）显示范围" : "Choose 3D Quest route (teal) & Story line (orange/yellow) visibility",
    });
    for (const [val, zhTxt, enTxt] of [
      ["focus", "路线: 任务+当前步", "Route: Quest+Focus"],
      ["all", "路线: 全部剧情线", "Route: All Story"],
      ["quest", "路线: 仅任务目标", "Route: Quest Only"],
      ["off", "路线: 隐藏线条", "Route: Off"],
    ]) {
      routeSelect.append(el("option", { value: val, text: isZh() ? zhTxt : enTxt }));
    }
    routeSelect.value = S.routeMode;
    routeSelect.addEventListener("change", () => {
      S.routeMode = routeSelect.value || "focus";
      if (S.lineGeo) S.lineGeo.sig = "";
      S.lastSignature = "";
      S.dirty = true;
    });

    const pinsToggle = el("button", { type: "button", class: "ms3d-pins-btn is-on", text: isZh() ? "标签叠加" : "Labels" });
    pinsToggle.addEventListener("click", () => {
      S.showPins = !S.showPins;
      pinsToggle.classList.toggle("is-on", S.showPins);
      pinsToggle.setAttribute("aria-pressed", String(S.showPins));
      S.lastSignature = "";
      S.dirty = true;
      window.WebUI?.mapRecovery?.syncOverlayUi?.();
    });
    const boundsToggle = el("button", {
      type: "button",
      class: `ms3d-pins-btn ms3d-bounds-btn${S.showBounds ? " is-on" : ""}`,
      title: isZh() ? "显示/隐藏地图边界与空气墙（非法区域）" : "Show/hide map boundaries & out-of-bounds airWalls",
      text: isZh() ? "地图边界" : "Map Bounds",
    });
    boundsToggle.addEventListener("click", () => {
      setShowBounds(!S.showBounds, true);
    });
    const propSelect = el("select", {
      class: "ms3d-props-mode",
      "aria-label": isZh() ? "3D 场景物件与采集物显示" : "3D world objects & items display",
      title: isZh() ? "切换 3D 宝箱、采集物、矿脉、机关、滑索与敌人的模型渲染" : "Toggle 3D rendering of chests, gathering nodes, ores, devices, ziplines, and enemies",
    });
    for (const [val, zhTxt, enTxt] of [
      ["all", "物件: 全部场景物件", "Objects: All Items"],
      ["loot", "物件: 宝箱与采集", "Objects: Chests & Ores"],
      ["device", "物件: 机关与滑索", "Objects: Devices & Ropes"],
      ["enemy", "物件: 敌人首领", "Objects: Enemies"],
      ["off", "物件: 隐藏", "Objects: Off"],
    ]) {
      propSelect.append(el("option", { value: val, text: isZh() ? zhTxt : enTxt }));
    }
    propSelect.value = S.propMode;
    propSelect.addEventListener("change", () => {
      S.propMode = propSelect.value || "all";
      if (S.lineGeo) S.lineGeo.sig = "";
      S.lastSignature = "";
      S.dirty = true;
    });
    const npcSelect = el("select", {
      class: "ms3d-npc-mode", "aria-label": isZh() ? "NPC 显示与布局" : "NPC visibility and layout",
      title: isZh() ? "自动跟随所选剧情，也可指定布局或关闭 NPC。" : "Follow the selected story, choose a layout or hide NPCs.",
    });
    npcSelect.addEventListener("change", () => {
      const id = S.mapLevelId || S.levelId;
      const value = npcSelect.value;
      if (!value) S.npcGroupOverrides.delete(id);
      else if (value !== "off") S.npcGroupOverrides.set(id, value);
      setOverlayState({ npcMode: value === "off" ? "off" : "mission" });
      window.WebUI?.mapRecovery?.syncOverlayUi?.();
    });
    const evToggle = el("button", { type: "button", class: "ms3d-pins-btn", text: isZh() ? "证据" : "Evidence" });
    evToggle.addEventListener("click", () => {
      const pre = S.host && S.host.querySelector(".ms3d-evidence");
      if (!pre) return;
      const open = pre.classList.toggle("is-open");
      if (open && S.levelId === SHIP_LEVEL) updateCrewEvidence();
      evToggle.classList.toggle("is-on", open);
    });
    const stateSelect = el("select", { class: "ms3d-state" });
    stateSelect.hidden = true;
    stateSelect.addEventListener("change", () => {
      S.stateMode = stateSelect.value || "auto";
      streamChunks();
      evaluateDynamicControls();
      if (S.lineGeo) S.lineGeo.sig = "";
      S.lastSignature = "";
      S.dirty = true;
      updateTourHud();
    });
    const envSelect = el("select", { class: "ms3d-env" });
    envSelect.hidden = true;
    envSelect.addEventListener("change", () => {
      if (envSelect.value === "__auto__") {
        S.envManual = false;
        S.envProbe = null;
        evaluateEnvironmentVolume();
      } else {
        S.envManual = true;
        applyPhase(envSelect.value);
      }
      if (S.lineGeo) S.lineGeo.sig = "";
      S.lastSignature = "";
      S.dirty = true;
      updateTourHud();
    });
    const flySpeedSelect = el("select", {
      class: "ms3d-fly-speed",
      "aria-label": isZh() ? "巡礼与点位飞行速度" : "Story fly-over speed",
      title: isZh() ? "调节剧情切换时的镜头飞行速度与自动巡礼间隔" : "Adjust camera fly-over transition & auto-replay speed",
    });
    for (const [val, zhTxt, enTxt] of [
      ["0.5", "0.5× 慢速", "0.5× Slow"],
      ["1", "1× 标准", "1× Normal"],
      ["2", "2× 快速", "2× Fast"],
      ["4", "4× 极速", "4× Turbo"],
      ["0", "⚡ 瞬移", "⚡ Instant"],
    ]) {
      flySpeedSelect.append(el("option", { value: val, text: isZh() ? zhTxt : enTxt }));
    }
    flySpeedSelect.value = window.WebUI?.mapRecovery?.getFlySpeed?.() || "1";
    flySpeedSelect.addEventListener("change", () => {
      window.WebUI?.mapRecovery?.setFlySpeed?.(flySpeedSelect.value);
    });
    const dynToggleBtn = el("button", {
      type: "button",
      class: "ms3d-pins-btn ms3d-dyn-btn",
      "aria-controls": "ms3d-dynamic-controls",
      "aria-live": "polite",
      hidden: "",
      title: isZh() ? "查看并控制途中场景变化、倒塌雕像/桥梁、任务门控与动态机关" : "Inspect and toggle mid-journey scene changes & DynamicStreaming controls",
      text: isZh() ? "机关/动态" : "Dynamic",
    });
    dynToggleBtn.addEventListener("click", () => {
      S.dynDrawerOpen = !S.dynDrawerOpen;
      syncDynControlsUi();
    });
    const directorCamBtn = el("button", {
      type: "button",
      class: "ms3d-tour-btn ms3d-cam-btn",
      "data-ms3d-tour": "cam",
      hidden: "",
      text: isZh() ? "🎥 演出机位" : "🎥 Director Cam",
      onclick: () => {
        const dcam = directorCamBtn._camData;
        if (!dcam) return;
        focusDirectorCam(dcam, false);
        if (Array.isArray(dcam.shots) && dcam.shots.length > 1) {
          S.directorShotIdx = (S.directorShotIdx + 1) % dcam.shots.length;
          updateTourHud();
        }
      },
    });
    const phaseToggleBtn = el("button", {
      type: "button",
      class: "ms3d-tour-btn ms3d-phase-btn",
      "data-ms3d-tour": "phase",
      hidden: "",
      text: isZh() ? "🏛 坍塌前" : "🏛 Before",
      onclick: () => {
        S.stepDecorPhase = S.stepDecorPhase === "post" ? "pre" : "post";
        S.lastDynSig = "";
        evaluateDynamicControls();
        updateTourHud();
      },
    });
    const tourBar = el("div", { class: "ms3d-tour-bar", hidden: "" }, [
      el("button", { type: "button", class: "ms3d-tour-btn", "data-ms3d-tour": "prev", text: "◀", onclick: () => window.WebUI?.mapRecovery?.stepMissionStory?.(-1) }),
      el("span", { class: "ms3d-tour-label" }),
      el("button", { type: "button", class: "ms3d-tour-btn", "data-ms3d-tour": "next", text: "▶", onclick: () => window.WebUI?.mapRecovery?.stepMissionStory?.(1) }),
      directorCamBtn,
      phaseToggleBtn,
      el("button", { type: "button", class: "ms3d-tour-btn", "data-ms3d-tour": "tour", text: isZh() ? "▶ 巡礼" : "▶ Replay", onclick: () => window.WebUI?.mapRecovery?.toggleStoryTour?.() }),
      flySpeedSelect,
    ]);
    S.host = el("div", { class: "ms3d-host" }, [
      el("div", { class: "ms3d-pins", hidden: "" }),
      el("div", { class: "ms3d-dyn-drawer", id: "ms3d-dynamic-controls", hidden: "" }),
      tourBar,
      el("canvas", { class: "ms3d-ship-map", width: 448, height: 384 }),
      el("div", { class: "ms3d-bar" }, [
        el("div", { class: "ms3d-ship", hidden: "" }),
        el("div", { class: "ms3d-settings" }, [
          el("strong", { class: "ms3d-title" }),
          el("span", { class: "ms-exp-badge" }),
          stateSelect,
          npcSelect,
          dynToggleBtn,
          camSpeedSelect,
          routeSelect,
          modeSelect,
          lodSelect,
          resSelect,
          pinsToggle,
          evToggle,
          envSelect,
          el("span", { class: "ms3d-stats" }),
        ]),
        el("div", { class: "ms3d-load-hud", hidden: "" }, [
          el("div", { class: "ms3d-load-text" }),
          el("div", { class: "ms3d-load-track" }, [el("div", { class: "ms3d-load-fill" })]),
        ]),
      ]),
      el("div", { class: "ms3d-help" }),
      el("div", { class: "ms3d-legend" }),
      el("pre", { class: "ms3d-evidence" }),
    ]);
    syncCamSpeedSelect();
    S.host.hidden = true;
    mapView.append(S.host);
  }

  function buildSwitch(mapView) {
    const group = el("div", { class: "ms-dim-switch", role: "group" });
    for (const dim of ["2d", "3d"]) {
      const button = el("button", { type: "button", class: "ms-dim-btn", "data-dim": dim, text: dim.toUpperCase() });
      if (dim === "3d") button.append(el("span", { class: "ms-exp-badge" }));
      button.addEventListener("click", () => setDimension(dim).catch(showError));
      group.append(button);
    }
    mapView.append(group);
    S.switch = group;
  }

  function renderLabels() {
    if (S.switch) {
      S.switch.setAttribute("aria-label", tr("switchLabel"));
      for (const button of S.switch.querySelectorAll(".ms-dim-btn")) {
        const dim = button.dataset.dim;
        button.title = tr(dim === "3d" ? "d3Title" : "d2Title");
        button.setAttribute("aria-pressed", String(S.dimension === dim));
        button.classList.toggle("is-active", S.dimension === dim);
      }
      for (const badge of S.switch.querySelectorAll(".ms-exp-badge")) badge.textContent = tr("experimental");
    }
    if (!S.host) return;
    S.host.querySelector(".ms3d-title").textContent = tr("bar");
    renderShipControls();
    S.host.querySelector(".ms3d-bar .ms-exp-badge").textContent = tr("experimental");
    const modeSelect = S.host.querySelector(".ms3d-mode");
    modeSelect.setAttribute("aria-label", tr("shading"));
    for (const option of modeSelect.options) option.textContent = tr("modes")[option.value];
    modeSelect.value = S.mode;
    S.host.querySelector(".ms3d-env").setAttribute("aria-label", tr("env"));
    const stateSelect = S.host.querySelector(".ms3d-state");
    stateSelect.title = isZh() ? "切换场景状态，或随剧情自动变化" : "Preview a scene layer or follow Story progression";
    stateSelect.setAttribute("aria-label", isZh() ? "场景状态" : "Scene layer");
    fillStateSelect();
    syncDynControlsUi();
    const resSelect = S.host.querySelector(".ms3d-res");
    resSelect.setAttribute("aria-label", tr("res"));
    for (const option of resSelect.options) option.textContent = `${tr("resShort")} ${Math.round(Number(option.value) * 100)}%`;
    resSelect.value = String(S.resScale);
    fillEnvSelect();
    S.host.querySelector(".ms3d-help").textContent = tr("help");
  }

  // A new canvas and context per 3D session; releaseGl gives both back.
  function attachGl() {
    if (S.gl) return true;
    const canvas = el("canvas", { class: "ms3d-canvas", tabindex: "0" });
    S.host.prepend(canvas);
    S.canvas = canvas;
    S.sun = sunDirection();
    try {
      S.gl = createGl(canvas);
    } catch (error) {
      showError(error);
      S.gl = null;
      return false;
    }
    if (!S.gl) { showError(new Error(tr("noGl"))); return false; }
    bindInput(canvas);
    return true;
  }

  function releaseGl() {
    S.shipBookmark = null;
    renderShipControls();
    S.running = false;
    S.keys.clear();
    resetGpu();
    releaseParseWorkers();
    if (S.gl) {
      releaseHdrTargets(S.gl);
      const { gl } = S.gl;
      gl.deleteProgram(S.gl.program);
      gl.deleteProgram(S.gl.sky.program);
      if (S.gl.vfx) gl.deleteProgram(S.gl.vfx.program);
      if (S.gl.post) {
        for (const p of Object.values(S.gl.post)) {
          if (p && p.program) gl.deleteProgram(p.program);
        }
      }
      if (S.gl.lineProg) gl.deleteProgram(S.gl.lineProg.program);
      if (S.gl.refract) gl.deleteProgram(S.gl.refract.program);
      gl.deleteVertexArray(S.gl.skyVao);
      gl.deleteTexture(S.gl.white);
      if (S.gl.dummyArr) gl.deleteTexture(S.gl.dummyArr);
      const lose = gl.getExtension("WEBGL_lose_context");
      if (lose) lose.loseContext();
    }
    S.gl = null;
    if (S.canvas) S.canvas.remove();
    S.canvas = null;
    // The level index is reloaded on the next visit (resetGpu dropped its cells).
    S.level = null;
    S.levelId = "";
    S.lastSignature = "";
  }

  function pageVisible() {
    const mapView = document.getElementById("map-view");
    return Boolean(mapView && !mapView.hidden && !document.hidden);
  }

  function startLoop() {
    if (S.running || !S.gl || S.dimension !== "3d" || !pageVisible()) return;
    S.running = true;
    lastStep = 0;
    S.lastSignature = "";
    requestAnimationFrame(frame);
  }

  async function loadCatalog(force = false) {
    if (S.levels.length && !force) return S.levels;
    const response = await fetch(`${DATA_ROOT}/index.json`, { cache: force ? "no-store" : "default" });
    if (!response.ok) throw new Error(tr("noData"));
    const catalog = await response.json();
    S.levels = (catalog.levels || []).map((row) => (typeof row === "string" ? row : row.level));
    S.levelMap = catalog.levelMap || {};
    return S.levels;
  }

  function resolveSceneId(mapOrSceneId) {
    if (!mapOrSceneId) return "";
    const mapped = S.levelMap?.[mapOrSceneId]?.scene;
    if (mapped && S.levels.includes(mapped)) return mapped;
    if (S.levels.includes(mapOrSceneId)) return mapOrSceneId;
    return "";
  }

  function placeInitialCameraForMap(mapLevelId) {
    const overlay = activeStoryOverlayForScene();
    if (overlay && overlay.stops && overlay.stops.length) {
      if (overlay.speakerPreview && overlay.stepPosition) {
        focusStoryStep({ position: overlay.stepPosition, speakerPreview: overlay.speakerPreview, instant: true });
        return true;
      }
      const selIdx = overlay.stops.findIndex((s) => s.selected);
      const stIdx = selIdx >= 0 ? selIdx : 0;
      const st0 = overlay.stops[stIdx];
      let stPrev = null;
      let stNext = null;
      for (let i = stIdx - 1; i >= 0; i -= 1) {
        const s = overlay.stops[i];
        if (Math.hypot(s.x - st0.x, s.z - st0.z) > 1.5) { stPrev = s; break; }
      }
      for (let i = stIdx + 1; i < overlay.stops.length; i += 1) {
        const s = overlay.stops[i];
        if (Math.hypot(s.x - st0.x, s.z - st0.z) > 1.5) { stNext = s; break; }
      }
      focusStoryStep({
        id: st0.id,
        position: { x: st0.x, y: st0.y, z: st0.z },
        prevPosition: stPrev ? { x: stPrev.x, y: stPrev.y, z: stPrev.z } : null,
        nextPosition: stNext ? { x: stNext.x, y: stNext.y, z: stNext.z } : null,
        triggerShape: st0.triggerShape || null,
        instant: true,
      });
      return true;
    }
    if (S.levelId === SHIP_LEVEL) {
      const [, , , x, y, z, yaw, pitch, fovDeg = 47] = SHIP_STOPS[0];
      Object.assign(S.camera, { pos: [-x, y, z], yaw, pitch, fovDeg, quat: null });
      S.flight = null;
      return true;
    }
    const wb = overlay?.worldBounds || S.levelMap?.[mapLevelId]?.worldBounds;
    if (wb && Number.isFinite(wb.minX) && Number.isFinite(wb.maxX)) {
      const ux = (wb.minX + wb.maxX) / 2;
      const uz = (wb.minZ + wb.maxZ) / 2;
      const wx = -ux;
      const gy = sampleGroundY(wx, uz);
      const span = Math.min(220, Math.max(35, Math.hypot(wb.maxX - wb.minX, wb.maxZ - wb.minZ) * 0.28));
      S.camera.pos = [wx, gy + span * 0.55, uz + span * 0.85];
      S.camera.yaw = 0;
      S.camera.pitch = -0.46;
      S.flight = null;
      S.lastSignature = "";
      S.dirty = true;
      return true;
    }
    return false;
  }

  function focusPreviewSpeaker(stopId) {
    const selected = activeStoryOverlayForScene();
    if (!selected?.speakerPreview || selected.stepStopId !== stopId) return false;
    focusStoryStep({ position: selected.stepPosition, speakerPreview: selected.speakerPreview });
    return true;
  }

  function focusStoryStep(stepTarget) {
    if (S.dimension !== "3d" || !stepTarget?.position) return;
    clearShipBookmark();
    const tx = -Number(stepTarget.position.x);
    const tz = Number(stepTarget.position.z);
    const rawY = Number(stepTarget.position.y);
    const ty = Number.isFinite(rawY) && rawY !== 0 ? rawY : sampleGroundY(tx, tz);

    // A room introduction can be bracketed by two stops in a distant cabin.
    // Stand on its quest point and look into the room at the registry speaker.
    const actor = stepTarget.speakerPreview?.position;
    if (actor) {
      const dx = -actor.x - tx, dz = actor.z - tz;
      const distance = Math.hypot(dx, dz);
      if (distance > 0.5 && distance < 20) {
        const pos = [tx, ty + 1.55, tz];
        const yaw = Math.atan2(dx, -dz);
        const pitch = Math.atan2(actor.y + 1.05 - pos[1], distance);
        if (stepTarget.instant) {
          Object.assign(S.camera, { pos, yaw, pitch, quat: null, fovDeg: null });
          S.flight = null;
          S.dirty = true;
        } else flyCameraTo(pos, yaw, pitch, 540);
        return;
      }
    }

    // Pick a gameplay over-the-shoulder / vantage direction facing smoothly along the mission path
    let dirX = 0, dirZ = -1;
    let hasOut = false, hasIn = false;
    let outX = 0, outZ = 0, inX = 0, inZ = 0;
    if (stepTarget.nextPosition) {
      const nx = -Number(stepTarget.nextPosition.x) - tx;
      const nz = Number(stepTarget.nextPosition.z) - tz;
      const len = Math.hypot(nx, nz);
      if (len > 1.5) { outX = nx / len; outZ = nz / len; hasOut = true; }
    }
    if (stepTarget.prevPosition) {
      const px = tx - (-Number(stepTarget.prevPosition.x));
      const pz = tz - Number(stepTarget.prevPosition.z);
      const len = Math.hypot(px, pz);
      if (len > 1.5) { inX = px / len; inZ = pz / len; hasIn = true; }
    }
    if (hasOut && hasIn) {
      // Blend outgoing (70%) and incoming (30%) so the camera faces toward the next objective without jarring snaps
      const bx = outX * 0.7 + inX * 0.3;
      const bz = outZ * 0.7 + inZ * 0.3;
      const bl = Math.hypot(bx, bz);
      if (bl > 0.15) { dirX = bx / bl; dirZ = bz / bl; }
      else { dirX = outX; dirZ = outZ; }
    } else if (hasOut) {
      dirX = outX; dirZ = outZ;
    } else if (hasIn) {
      dirX = inX; dirZ = inZ;
    } else {
      // Fallback: keep current horizontal viewing direction
      const { fwd } = cameraBasis(S.camera);
      const fl = Math.hypot(fwd[0], fwd[2]);
      if (fl > 0.05) { dirX = fwd[0] / fl; dirZ = fwd[2] / fl; }
    }

    const sh = stepTarget.triggerShape;
    const shapeRad = sh?.type === "sphere"
      ? Number(sh.radius || 0)
      : sh?.type === "box"
        ? Math.hypot(Number(sh.size?.x || 0), Number(sh.size?.z || 0)) * 0.4
        : 0;
    const indoorShip = S.levelId === SHIP_LEVEL;
    const backDist = indoorShip
      ? (stepTarget.closeUp ? 3.1 : Math.min(5.4, Math.max(4.0, shapeRad * 0.3)))
      : (stepTarget.closeUp ? 3.8 : Math.min(28, Math.max(9.5, shapeRad * 0.95)));
    const camHeight = indoorShip
      ? (stepTarget.closeUp ? 1.58 : 1.82)
      : (stepTarget.closeUp ? 1.75 : Math.min(14, Math.max(3.6, backDist * 0.34)));
    const targetH = indoorShip
      ? (stepTarget.closeUp ? 0.95 : 1.25)
      : (stepTarget.closeUp ? 0.65 : 1.35);
    const { camPos, toYaw, toPitch } = findClearCameraPose(
      [tx, ty + targetH, tz],
      [dirX, dirZ],
      backDist,
      camHeight,
      { minDist: indoorShip ? 1.9 : (stepTarget.closeUp ? 2.4 : 4.2) },
    );

    if (stepTarget.instant) {
      S.camera.pos = camPos;
      S.camera.yaw = toYaw;
      S.camera.pitch = toPitch;
      S.camera.quat = null;
      S.camera.fovDeg = null;
      S.flight = null;
      S.lastSignature = "";
      S.dirty = true;
    } else {
      flyCameraTo(camPos, toYaw, toPitch, 540);
    }
  }

  async function syncFromMap({ levelId = "", missionId = "", resetCamera = false } = {}) {
    S.missionId = missionId || "";
    if (levelId) S.mapLevelId = levelId;
    if (S.dimension !== "3d" || !S.gl) return;
    await loadCatalog(false);
    let sceneId = resolveSceneId(S.mapLevelId);
    if (!sceneId && S.mapLevelId) {
      await loadCatalog(true);
      sceneId = resolveSceneId(S.mapLevelId);
    }
    if (sceneId && sceneId !== S.levelId) {
      writeUrl(S.mapLevelId || sceneId);
      await selectLevel(sceneId);
      if (S.dimension !== "3d") return;
      if (!applyUrlOverrides()) placeInitialCameraForMap(S.mapLevelId);
    } else if (resetCamera && S.level) {
      if (!applyUrlOverrides()) placeInitialCameraForMap(S.mapLevelId);
    }
    if (S.level) {
      streamChunks();
      evaluateDynamicControls();
    }
    if (S.lineGeo) S.lineGeo.sig = "";
    S.lastSignature = "";
    S.dirty = true;
    updateTourHud();
  }

  function setShowBounds(flag, notify2d = false) {
    S.showBounds = Boolean(flag);
    const btn = S.host && S.host.querySelector(".ms3d-bounds-btn");
    if (btn) btn.classList.toggle("is-on", S.showBounds);
    if (S.lineGeo) S.lineGeo.sig = "";
    S.lastSignature = "";
    S.dirty = true;
    if (notify2d) window.WebUI?.mapRecovery?.setShowBounds?.(S.showBounds, false);
  }

  function applyUrlOverrides() {
    const sp = new URLSearchParams(location.search);
    if (sp.get("bounds") === "1" || sp.get("bounds") === "true") {
      setShowBounds(true, true);
    }
    const dynRaw = sp.get("dyn");
    if (dynRaw === "all" || dynRaw === "init" || dynRaw === "auto") {
      S.dynMode = dynRaw;
      S.lastDynSig = "";
      evaluateDynamicControls();
    }
    const camRaw = sp.get("cam");
    if (camRaw) {
      const nums = camRaw.split(",").map(Number);
      if (nums.length >= 3 && nums.slice(0, 3).every(Number.isFinite)) {
        S.camera.pos = [-nums[0], nums[1], nums[2]];
        if (Number.isFinite(nums[3])) S.camera.yaw = nums[3];
        if (Number.isFinite(nums[4])) S.camera.pitch = Math.max(-1.55, Math.min(1.55, nums[4]));
        S.camera.fovDeg = Number.isFinite(nums[5]) && nums[5] > 5 ? nums[5] : null;
        S.camera.quat = null;
        S.flight = null;
        S.exposureSnap = true;
        S.lastSignature = "";
        S.dirty = true;
        return true;
      }
    }
    const stop = SHIP_STOPS.find((row) => row[0] === sp.get("ship"));
    if (stop && S.levelId === SHIP_LEVEL) {
      jumpToShipView(stop, Number(sp.get("clue")));
      return true;
    }
    return false;
  }

  async function enter3d(preferredLevel) {
    if (!attachGl()) return;
    await loadCatalog(false);
    if (S.dimension !== "3d") return;
    const mapParam = new URLSearchParams(location.search).get("map") || "";
    const active2d = window.WebUI?.mapRecovery?.currentLevelId?.() || "";
    S.missionId = window.WebUI?.mapRecovery?.currentMissionId?.() || "";
    const candidates = [preferredLevel, active2d, urlLevel(), S.mapLevelId, S.lastLevel, mapParam].filter(Boolean);
    let chosenMap = candidates.find((id) => resolveSceneId(id)) || "";
    if (!chosenMap && candidates.length) {
      await loadCatalog(true);
      chosenMap = candidates.find((id) => resolveSceneId(id)) || "";
    }
    const sceneId = resolveSceneId(chosenMap) || S.levels[0] || "";
    S.mapLevelId = chosenMap || sceneId;
    writeUrl(S.mapLevelId || sceneId);
    const sameMapAsBefore = S.mapLevelId === S.lastMapLevel && sceneId === S.lastLevel;
    const savedCam = sameMapAsBefore ? JSON.parse(JSON.stringify(S.camera)) : null;
    if (sceneId && sceneId !== S.levelId) await selectLevel(sceneId);
    if (S.dimension !== "3d") return;
    if (!applyUrlOverrides()) {
      if (savedCam) S.camera = savedCam;
      else placeInitialCameraForMap(S.mapLevelId);
    }
    S.lastLevel = sceneId;
    S.lastMapLevel = S.mapLevelId;
    startLoop();
    if (S.canvas) S.canvas.focus();
  }

  async function setDimension(dim, preferredLevel) {
    const mapView = document.getElementById("map-view");
    if (!mapView) return;
    if (!S.host) { buildHost(mapView); buildSwitch(mapView); }
    S.dimension = dim === "3d" ? "3d" : "2d";
    mapView.classList.toggle("is-3d", S.dimension === "3d");
    S.host.hidden = S.dimension !== "3d";
    renderLabels();
    renderLegend();
    if (S.dimension === "3d") {
      await enter3d(preferredLevel);
    } else {
      if (S.levelId) S.lastLevel = S.levelId;
      releaseGl();
      writeUrl(null);
    }
  }

  async function open(preferredLevel) {
    await setDimension("3d", preferredLevel);
  }

  function close() {
    return setDimension("2d");
  }

  function showError(error) {
    const info = S.host && S.host.querySelector(".ms3d-evidence");
    if (info) {
      info.classList.add("is-error");
      info.textContent = `Error: ${error && error.message ? error.message : error}`;
    }
  }

  function install() {
    const mapView = document.getElementById("map-view");
    if (!mapView || S.switch) return;
    S.dimension = "2d";
    buildHost(mapView);
    buildSwitch(mapView);
    renderLabels();
    window.addEventListener("webui:ui-locale-changed", renderLabels);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && S.dynDrawerOpen) {
        S.dynDrawerOpen = false;
        syncDynControlsUi();
      }
    });
    // Leaving the Map page (or hiding the tab) pauses the 3D loop; returning
    // resumes it. 2D never runs it.
    const resume = () => {
      if (pageVisible()) startLoop();
      else { S.running = false; S.keys.clear(); }
    };
    new MutationObserver(resume).observe(mapView, { attributes: true, attributeFilter: ["hidden"] });
    document.addEventListener("visibilitychange", resume);
    if (urlLevel()) setDimension("3d", urlLevel()).catch(showError);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", install);
  else install();

  window.WebUI = window.WebUI || {};
  // `setView` and `status` let a headless screenshot driver pin the camera
  // (Unity world position, X un-mirrored like the HUD) and wait for loading.
  function setView(view) {
    if (view.pos) S.camera.pos = [-view.pos[0], view.pos[1], view.pos[2]];
    if (Number.isFinite(view.yaw)) S.camera.yaw = view.yaw;
    if (Number.isFinite(view.pitch)) S.camera.pitch = view.pitch;
    S.camera.fovDeg = Number.isFinite(view.fov) ? view.fov : null;
    S.camera.quat = Array.isArray(view.quat) && view.quat.length === 4 ? view.quat.slice() : null;
    if (view.mode) { S.mode = view.mode; renderLegend(); }
    S.exposureSnap = true;
    S.lastSignature = "";
  }
  function status() {
    const chunks = [...S.chunks.values()];
    const meshes = [...S.meshes.values()];
    const textures = [...S.textures.values()];
    return {
      level: S.levelId,
      mapLevel: S.mapLevelId,
      envPhase: S.envPhase,
      exposure: +S.exposure.toFixed(4),
      targetExposure: +S.targetExposure.toFixed(4),
      hdrActive: Boolean(S.gl && S.gl.hdr),
      shipView: S.shipBookmark?.[0] || null,
      irradianceBake: S.ivBake?.info.file || null,
      camera: {
        pos: [-S.camera.pos[0], S.camera.pos[1], S.camera.pos[2]],
        yaw: S.camera.yaw,
        pitch: S.camera.pitch,
        fovDeg: S.camera.fovDeg,
        hasQuat: Boolean(S.camera.quat),
      },
      npcsDrawn: S.stats.npcs || 0,
      npcLayout: (S.npcLevels.get(S.mapLevelId || S.levelId)?.layout || []).map((row) => row.npc.id),
      parseWorkers: S.parseWorkers ? S.parseWorkers.workers.length : 0,
      parseMainMs: S.perf.parseMainMs || 0,
      stalls: S.perf.stalls || {},
      slowRenders: S.perf.slowRenders || [],
      uploadsPending: S.uploads ? S.uploads.length : 0,
      queue: S.queue.length,
      fetches: S.fetches,
      chunksPending: chunks.filter((c) => c.state === "pending").length,
      foliageCellsReady: S.foliage ? [...S.foliage.cells.values()].filter((c) => c.state === "ready").length : 0,
      foliageCellsPending: S.foliage ? [...S.foliage.cells.values()].filter((c) => c.state === "pending").length : 0,
      meshesPending: meshes.filter((m) => m.state === "pending").length,
      texturesPending: textures.filter((t) => t.state === "pending").length,
      dirty: S.dirty,
      drawn: S.stats.drawn,
      triangles: S.stats.triangles,
      hlod: S.stats.hlod,
      terrainLayers: S.terrainLayers ? S.terrainLayers.state : null,
      terrainDetail: (S.terrain || []).reduce((n, t) => n + (t.children || []).filter((c) => c.state === "ready" && c.row.detail).length, 0),
      ivFine: (S.ivFine || []).map((L) => ({ level: L.row.ivLevel, origin: L.origin, wanted: L.cache.size, loaded: L.loaded || 0 })),
    };
  }

  function getNodeMeta(nodeId) {
    if (!nodeId) return null;
    if (S.props && S.props.length) {
      const p = S.props.find((row) => row.id === nodeId);
      if (p) return { name: p.name || null, interactPrompt: p.interactPrompt || null };
    }
    if (S.npcs && S.npcs.length) {
      const n = S.npcs.find((row) => row.markerId === nodeId || row.id === nodeId);
      if (n) return { name: n.name || null, interactPrompt: n.interactPrompt || null };
    }
    return null;
  }

  function getOverlayState() {
    return {
      showPins: Boolean(S.showPins),
      showBounds: Boolean(S.showBounds),
      npcMode: S.npcMode || "mission",
      propMode: S.propMode || "all",
      is3d: S.dimension === "3d",
    };
  }

  function setOverlayState(patch = {}) {
    if (!patch || typeof patch !== "object") return getOverlayState();
    if ("showPins" in patch) {
      S.showPins = Boolean(patch.showPins);
      const btn = S.host?.querySelector(".ms3d-pins-btn:not(.ms3d-bounds-btn, .ms3d-dyn-btn)");
      if (btn) {
        btn.classList.toggle("is-on", S.showPins);
        btn.setAttribute("aria-pressed", String(S.showPins));
      }
    }
    if ("showBounds" in patch) {
      setShowBounds(Boolean(patch.showBounds), false);
    }
    if ("npcMode" in patch && patch.npcMode) {
      S.npcMode = patch.npcMode === "off" ? "off" : "mission";
      syncNpcSelect();
    }
    if ("propMode" in patch && patch.propMode) {
      S.propMode = String(patch.propMode);
    }
    S.lastSignature = "";
    S.dirty = true;
    return getOverlayState();
  }

  window.WebUI.mapScene3d = {
    open,
    close,
    setDimension,
    setView,
    setShowBounds,
    getOverlayState,
    setOverlayState,
    status,
    bench,
    setResolutionScale,
    syncFromMap,
    centerOnTarget,
    focusStoryStep,
    focusPreviewSpeaker,
    focusDirectorCam,
    syncFlySpeed,
    getNodeMeta,
    _parseObj: parseObj,
  };
})();
