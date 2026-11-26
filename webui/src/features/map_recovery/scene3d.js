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
//   (MattePainting) or `hidden` (volumetric light beams, VFX, water, which this
//   viewer does not draw rather than draw as opaque surfaces).
// * Lit shading reads the HGRP Lit texture layouts (docs/game-data/materials.md):
//   layout 0 = DXT5nm normal + MRO map, layouts 1/2 = RG normal with roughness
//   in B and occlusion in A, metallic from base alpha (1) or `_Metallic` (2).
// * Lighting uses noclip's default environment profile
//   (packages/viewer/src/environment/default-profile.ts): a 60000 lux sun at
//   pitch/yaw 38/35 pre-exposed at EV100 13, the profile's sky SH as ambient,
//   base-2 exponential height fog (FOG_UNIT 0.1, environment/derive.ts), and
//   the ACES "modified" tonemap of render/post/tonemap.wgsl.
//
// Evidence: matrix and hash framing are exact, the draw-ref column roles are
// structuralOnly; each mesh/material carries its own resolution tier. Shader
// names, families, LOD bands and HLOD tiers are conditional (see the level
// index `evidence`). HLOD clusters swap by the level's decoded HLOD links
// with the viewer's cell streaming standing in for the game's; local
// reflection probes are absent.
(function () {
  "use strict";

  const DATA_ROOT = "data/map_recovery/scene3d";
  const LOAD_RADIUS_CHUNKS = 2; // 5x5 cells of 128 m
  const UNLOAD_RADIUS_CHUNKS = 3;
  const MAX_FETCHES = 8;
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

  const S = {
    host: null,
    gl: null,
    canvas: null,
    levels: [],
    level: null,
    levelId: "",
    chunks: new Map(), // key -> {row, state, instances}
    meshes: new Map(), // meshIdx -> {state, ...}
    textures: new Map(), // rel|srgb -> {tex, state}
    terrain: [], // heightfield tiles {state, vao, buffers, count, material}
    dirty: true,
    selection: null,
    fetches: 0,
    queue: [],
    camera: { pos: [0, 50, 0], yaw: 0, pitch: -0.3, speed: 40 },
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
    stats: { drawn: 0, triangles: 0, hlod: 0 },
    // frame cost readout (debug toggle): CPU ms of the last redraw, GL draw calls,
    // GPU ms from EXT_disjoint_timer_query_webgl2 when the browser exposes it
    perf: { cpuMs: 0, calls: 0, gpuMs: null, query: null, selectMs: 0, shadowMs: 0 },
    // drawing-buffer scale relative to CSS pixels x devicePixelRatio (HUD select)
    resScale: readResScale(),
  };

  // ---------------------------------------------------------------- math
  function perspective(fovy, aspect, near, far) {
    const f = 1 / Math.tan(fovy / 2);
    const nf = 1 / (near - far);
    return [f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0];
  }
  function cameraBasis(cam) {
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
  uniform vec3 uFogColor;
  uniform vec3 uFogLayer0; // density, falloff (base 2), start height
  uniform vec3 uFogLayer1;
  uniform vec4 uFogRange; // start distance, cutoff distance, opacity floor, -
  uniform vec3 uSun;
  vec3 acesModified(vec3 c) {
    // noclip render/post/tonemap.wgsl aces_modified, from linear sRGB.
    const mat3 SRGB_TO_AP0 = mat3(0.439701, 0.0897923, 0.017544, 0.382978, 0.813423, 0.111544, 0.177335, 0.0967616, 0.870704);
    const mat3 AP0_TO_AP1 = mat3(1.4514393, -0.07655377, 0.00831615, -0.23651075, 1.1762297, -0.00603245, -0.21492857, -0.09967592, 0.9977163);
    const mat3 AP1_TO_SRGB = mat3(1.7050515, -0.13025714, -0.02400327, -0.6217907, 1.1408029, -0.12896878, -0.08325868, -0.01054819, 1.1529716);
    const vec3 AP1_LUM = vec3(0.272229, 0.674082, 0.0536895);
    vec3 x = AP0_TO_AP1 * (SRGB_TO_AP0 * max(c, vec3(0.0)));
    vec3 fit = x * (x * 2.785085 + 0.107772) / (x * (x * 2.936045 + 0.887122) + 0.806889);
    vec3 y = clamp(fit, 0.0, 1.0);
    y = mix(vec3(dot(y, AP1_LUM)), y, 0.93);
    return clamp(AP1_TO_SRGB * y, 0.0, 1.0);
  }
  vec3 toSrgb(vec3 c) {
    return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c));
  }
  float fogLayerDensity(vec3 layer, float baseY, float deltaY) {
    // noclip render/sky/fog.wgsl fog_layer_density (Unreal's base-2 line integral).
    float x = max(-127.0, layer.y * deltaY);
    float integral = abs(x) > 5.96e-8 ? (1.0 - exp2(-x)) / x : 0.693147182 - 0.240226507 * x;
    return layer.x * exp2(-max(-127.0, layer.y * (baseY - layer.z))) * integral;
  }
  float fogTransmittance(vec3 eye, vec3 p) {
    // noclip fog_over height-fog step: two layers, max-opacity floor and the
    // start/cutoff distance ramps (transitions 0.001 -> hard steps).
    vec3 d = p - eye;
    float len = length(d);
    float density = fogLayerDensity(uFogLayer0, eye.y, d.y) + fogLayerDensity(uFogLayer1, eye.y, d.y);
    float t = max(clamp(exp2(-density * len), 0.0, 1.0), uFogRange.z);
    float beforeStart = clamp((uFogRange.x - len) * 1000.0, 0.0, 1.0);
    float pastCutoff = clamp((len - uFogRange.y) * 1000.0, 0.0, 1.0);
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
  uniform vec3 uVfSky; // ambient SH constant term * sky scattering intensity / PI
  uniform vec3 uVfEmissive; // per metre
  float vfDensity(float y) {
    // noclip volumetric-fog.wgsl fog_density: the height-fog layers at a point.
    return uFogLayer0.x * exp2(-max(-127.0, uFogLayer0.y * (y - uFogLayer0.z))) +
      uFogLayer1.x * exp2(-max(-127.0, uFogLayer1.y * (y - uFogLayer1.z)));
  }
  vec4 volumetricFog(vec3 eye, vec3 dir, float dist) {
    // noclip cs_froxels integrated along one ray instead of a froxel grid:
    // sigma = 0.5 * density * extinction scale, source = albedo * sigma *
    // (sun * HG phase + sky) + emission, front to back with the near fade-in.
    // Froxel shadowing, local lights, flow noise and history are omitted.
    float far = min(dist, uVfRange.y);
    if (uVfRange.y <= 0.0 || far <= uVfRange.x) return vec4(0.0, 0.0, 0.0, 1.0);
    float g = uVfRange.w;
    float hgBase = 1.0 + g * g - 2.0 * g * dot(dir, uSun);
    float phase = (1.0 - g * g) / max(4.0 * 3.14159265 * hgBase * sqrt(hgBase), 1e-4);
    vec3 light = uVfSun * phase + uVfSky;
    // Light is constant along the ray (no froxel shadowing), so the march has
    // a closed form: optical depth is the exponential height-fog line integral
    // (fogLayerDensity) and in-scatter is albedo * light * (1 - T); emission
    // adds E * len * (1 - T) / tau. The near fade-in (about a metre past the
    // range start) is folded into a start offset of half its length.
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
  vec3 applyFog(vec3 c, vec3 eye, vec3 p) {
    // noclip render/sky/fog.wgsl fog_over: atmosphere fog, then the two-layer
    // height fog over the part of the ray past the volumetric range, then the
    // volumetric medium in front of it.
    vec3 d = p - eye;
    float dist = length(d);
    vec3 dir = d / max(dist, 1e-4);
    if (uAtmoG > -1.5) {
      float below = -p.y * uAtmoMie.w;
      float a = max(0.01, below + eye.y * uAtmoMie.w);
      float depth = max(0.0, dist * uAtmoRayleigh.w - uAtmoExtinction.w) * ((1.0 - exp(-a)) / a) *
        exp(below + uAtmoAmbient.w);
      vec3 atmo = exp(-uAtmoExtinction.rgb * depth);
      float mu = dot(dir, uSun);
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
    float t = max(clamp(exp2(-density * rest), 0.0, 1.0), uFogRange.z);
    float beforeStart = clamp((uFogRange.x - dist) * 1000.0, 0.0, 1.0);
    float pastCutoff = clamp((dist - uFogRange.y) * 1000.0, 0.0, 1.0);
    t = clamp(t + beforeStart + pastCutoff, 0.0, 1.0);
    c = c * t + uFogColor * (1.0 - t);
    vec4 vf = volumetricFog(eye, dir, dist);
    return c * vf.a + vf.rgb;
  }
  vec3 skyColor(vec3 dir) {
    // Viewer approximation of a clear sky: horizon = fog inscatter colour.
    float up = clamp(dir.y, -1.0, 1.0);
    vec3 zenith = vec3(0.10, 0.22, 0.48);
    vec3 sky = mix(uFogColor, zenith, pow(max(up, 0.0), 0.55));
    sky = mix(sky, uFogColor * 0.55, clamp(-up * 4.0, 0.0, 1.0));
    float sun = max(dot(dir, uSun), 0.0);
    sky += vec3(1.0, 0.9, 0.75) * (pow(sun, 900.0) * 40.0 + pow(sun, 12.0) * 0.35);
    return sky;
  }`;

  const VS = `#version 300 es
  layout(location=0) in vec3 aPos;
  layout(location=1) in vec3 aNormal;
  layout(location=2) in vec2 aUv;
  layout(location=3) in vec4 aM0;
  layout(location=4) in vec4 aM1;
  layout(location=5) in vec4 aM2;
  layout(location=6) in vec4 aM3;
  uniform mat4 uView;
  uniform mat4 uProj;
  out vec3 vWorld;
  out vec3 vNormal;
  out vec2 vUv;
  out float vDepth;
  out float vBelow;
  void main() {
    mat4 m = mat4(aM0, aM1, aM2, aM3);
    vec4 w = m * vec4(aPos, 1.0);
    vWorld = w.xyz;
    // Height below the object origin in units of its Y scale (mist top fade).
    vBelow = (aM3.y - w.y) / max(length(aM1.xyz), 1e-6);
    vNormal = mat3(m) * aNormal;
    vUv = aUv;
    vec4 v = uView * w;
    vDepth = -v.z;
    gl_Position = uProj * v;
  }`;

  const FS = `#version 300 es
  precision highp float;
  in vec3 vWorld;
  in vec3 vNormal;
  in vec2 vUv;
  in float vDepth;
  in float vBelow;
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
  uniform int uHas; // 1 base, 2 mro, 4 normal, 8 emissive, 16 parallax pattern
  uniform int uLook; // 0 lit, 1 mist, 2 unlit, 3 water
  uniform int uLayout;
  uniform int uBlend; // 0 opaque, 1 alpha test, 2 alpha, 3 premultiplied, 4 additive
  uniform vec4 uBaseColor; // linear
  uniform vec3 uEmissiveColor; // HDR linear, pre-exposed
  uniform ivec2 uEmission; // source (0 none, 1 map, 2 mask), mask channel
  uniform float uAlbedoAffect;
  uniform vec3 uParallaxBright; // HDR linear, x _ParallaxIntensity
  uniform vec3 uParallaxDark;
  uniform vec4 uParallaxParams; // tilling, fresnel power, mean pulse, mask channel (-1 = off)
  uniform vec4 uST;
  uniform float uBrighter;
  uniform float uTintCover;
  uniform float uMetallic;
  uniform vec2 uRoughness;
  uniform float uOcclusion; // _OcclusionStrength: map occlusion = mix(1, map, strength)
  uniform float uNormalScale;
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
  uniform int uMode; // 0 shaded, 1 tier, 2 normals, 3 albedo, 4 lod
  uniform vec3 uTierColor;
  uniform vec3 uEye;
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
  out vec4 outColor;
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
  vec3 ambientIrradiance(vec3 world, vec3 nView) {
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
    for (int i = 0; i < 3; i++) {
      vec4 dd = uIvDef[i];
      vec4 comb = sh[i] + vec4(dd.x * fallback, dd.y * fallback + dd.w * band * 0.5,
                               dd.z * fallback, dd.w * fallback + dd.y * band * 0.375);
      c[i] = max(dot(comb.xyz, n) + comb.w, 0.0);
    }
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
  // 1 lit, 0 in shadow; normal offset by 1.5 texels against acne.
  float sunShadow(vec3 gn) {
    if (uShadowInfo.x < 0.5 || uMode != 0) return 1.0;
    float near = shadowLayer(uShadowMat0, vWorld + gn * uShadowInfo.y * 1.5, 0.0);
    if (near >= 0.0) return near;
    float far = shadowLayer(uShadowMat1, vWorld + gn * uShadowInfo.z * 1.5, 1.0);
    if (far < 0.0) return 1.0;
    float d = length(vWorld - uEye);
    return mix(far, 1.0, smoothstep(uShadowInfo.w, uShadowInfo.w * 1.25, d));
  }
  void main() {
    vec2 uv = vUv * uST.xy + uST.zw;
    vec4 base = vec4(1.0);
    if ((uHas & 1) != 0) base = texture(uBase, uv);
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
      wc = applyFog(wc, uEye, vWorld);
      outColor = vec4(toSrgb(acesModified(wc)), max(mix(0.82, 1.0, fres), clamp(foam, 0.0, 1.0)));
      return;
    }
    if (uLook == 1) {
      // Mist card after noclip effect.wgsl fs_mist_card: the main texture's
      // red broken up by the noise texture (_NoiseTex on unit 4), the wind
      // gust from the same noise, the sun lighting of lit cards and the
      // Fresnel term; then distance/near fades, top fade
      // saturate(below * contrast + offset) and * _BaseAlphaIntensity. The
      // wind is frozen at time 0 (the viewer draws on demand) and the soft
      // blend against the scene depth is not drawn.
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
      if (uMistCard.x > 0.5) {
        vec2 wuv = vUv * uMistWind.xy + vec2(-uMistWind.z, uMistWind.w) * (uMistLight.z * uMistCard.w);
        float gust = hasNoise ? texture(uParallaxMap, wuv).x : 1.0;
        float windy = (1.0 - uMistCard.y) + clamp(mix(-uMistCard.z, uMistCard.z + 1.0, gust), 0.0, 1.0) * uMistCard.y;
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
      float t = fogTransmittance(uEye, vWorld);
      // No HDR target here: the card colour is tonemapped as a surface and
      // then weighted by alpha, instead of tonemapping colour * alpha alone
      // (which saturated HDR _BaseColor such as [12, 0, 1.2] to full pink).
      outColor = vec4(toSrgb(acesModified(max(mc, vec3(0.0)) * t)) * a, uBlend == 4 ? 0.0 : a);
      return;
    }
    vec4 nmTex = vec4(0.5, 0.5, 1.0, 1.0);
    if ((uHas & 4) != 0) nmTex = texture(uNormalMap, uv);
    // Close-up terrain detail: world-space derivatives taken here, in uniform
    // control flow, so the triplanar layer reads below can use textureGrad.
    vec3 uw = vec3(-vWorld.x, vWorld.y, vWorld.z);
    vec3 uwdx = dFdx(uw), uwdy = dFdy(uw);
    float clipValue = uClipChannel == 1 ? nmTex.a : base.a;
    if (uBlend == 1 && clipValue < uClip) discard;
    if (uShadowPass == 1) { outColor = vec4(0.0); return; }
    vec3 n = normalize(vNormal);
    if (!gl_FrontFacing) n = -n;
    if (uLayout == 3 && (uHas & 4) != 0 && uMode != 1) {
      // Terrain N page (noclip terrain.md): r/g = world normal x/z * 2 - 1 in
      // the Unity frame; the viewer frame negates X.
      vec2 xz = nmTex.rg * 2.0 - 1.0;
      n = normalize(vec3(-xz.x, sqrt(max(1.0 - dot(xz, xz), 0.0)), xz.y));
    }
    float dFade = 0.0, dRough = 1.0, dAo = 1.0, dWet = 0.0;
    vec3 dAlbedo = vec3(0.0);
    if (uDetail == 1 && uMode != 1 && uMode != 4) {
      dFade = 1.0 - smoothstep(96.0, 144.0, length(vWorld - uEye));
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
        vec4 tint = texture(uTint, cuv);
        int ci = int(cellF.y) * 8 + int(cellF.x);
        uint packedOrd = uCells[ci / 4][ci % 4];
        vec4 w4 = vec4(control.rgb, clamp(1.0 - control.r - control.g - control.b, 0.0, 1.0));
        // Cliff projection: the _S weights and cell ordinals are top-down 8 m /
        // 0.5 m data that streak down steep faces, so there the blend collapses
        // onto the one layer the _C cliff index names per 2 m texel (always one
        // of the cell's four; native weighting unproven, conditional).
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
        vec2 nxy = vec2(0.0);
        float rgh = 0.0, occ = 0.0;
        for (int i = 0; i < 4; i++) {
          int o = int((packedOrd >> uint(8 * i)) & 255u);
          dAlbedo += bl[i] * dif[i].rgb * uLayerB[o].rgb;
          mean += bl[i] * uLayerE[o].rgb;
          nxy += bl[i] * (nrm[i].xy * 2.0 - 1.0) * uLayerE[o].w;
          rgh += bl[i] * (nrm[i].z * uLayerC[o].w + uLayerC[o].z);
          occ += bl[i] * nrm[i].w;  // occlusion remap is [1, 0] for every dung02 layer
        }
        float t2 = tint.a * tint.a;
        dAlbedo = max(dAlbedo + t2 * t2 * (tint.rgb - mean), vec3(0.0));
        dRough = rgh;
        dAo = occ;
        float dh = dot(hts, bl);
        vec3 tg = cross(nb, vec3(0.0, 0.0, 1.0));
        tg = dot(tg, tg) > 1e-6 ? normalize(tg) : vec3(1.0, 0.0, 0.0);
        vec3 bt = cross(tg, nb);
        vec3 dn = normalize(tg * nxy.x + bt * nxy.y + nb * sqrt(max(1.0 - dot(nxy, nxy), 0.0)));
        vec3 un = normalize(mix(nb, dn, dFade));
        float ground = mix(0.5, dh, dFade);
        dWet = clamp((control.a - ground) / 0.46, 0.0, 1.0);
        un = normalize(mix(un, vec3(0.0, 1.0, 0.0), dWet * 0.98));
        n = vec3(-un.x, un.y, un.z);
      }
    } else if ((uHas & 4) != 0 && uMode != 1) {
      vec3 dp1 = dFdx(vWorld), dp2 = dFdy(vWorld);
      vec2 du1 = dFdx(uv), du2 = dFdy(uv);
      vec3 t = dp1 * du2.y - dp2 * du1.y;
      vec3 b = dp2 * du1.x - dp1 * du2.x;
      float len = max(length(t), length(b));
      if (len > 1e-8) {
        vec2 nm = uLayout == 0 ? vec2(nmTex.r * nmTex.a, nmTex.g) : nmTex.rg;
        nm = nm * 2.0 - 1.0;
        nm = mix(nm, vec2(0.0), step(abs(nm), vec2(0.012)));
        nm *= uNormalScale;
        float nz = sqrt(max(0.0, 1.0 - dot(nm, nm)));
        n = normalize(normalize(t) * nm.x + normalize(b) * nm.y + n * nz);
      }
    }
    if (uMode == 2) { outColor = vec4(n * 0.5 + 0.5, 1.0); return; }
    if (uMode == 1 || uMode == 4) {
      float l = 0.55 + 0.45 * max(dot(n, uSun), 0.0);
      outColor = vec4(uTierColor * l, 1.0);
      return;
    }
    // HGRP Lit albedo: mix(saturate(base · _BaseColor · brighter), _BaseColor, tintCover).
    vec3 albedo = mix(clamp(base.rgb * uBaseColor.rgb * uBrighter, 0.0, 1.0), uBaseColor.rgb, uTintCover);
    if (dFade > 0.0) albedo = mix(albedo, dAlbedo, dFade) * mix(1.0, 0.65, dWet);
    float alpha = uBlend >= 2 ? base.a * uBaseColor.a : 1.0;
    // Emission strength: the emissive map's R, or the mask channel remapped
    // (noclip mesh.wgsl map_channel); tinted by albedo unless _AlbedoAffectEmissive = 1.
    float strength = 0.0;
    if (uEmission.x == 1 && (uHas & 8) != 0) strength = texture(uEmissive, uv).r;
    if (uEmission.x == 2) {
      float c = base.a;
      if (uLayout != 0) c = uEmission.y >= 3 ? nmTex.a : (uEmission.y == 2 ? nmTex.b : base.a);
      else if (uEmission.y >= 3) c = (uHas & 2) != 0 ? texture(uMro, uv).a : 0.0;
      strength = clamp((c - 0.05) / 0.9, 0.0, 1.0);
    }
    vec3 emissive = uEmissiveColor * strength * mix(albedo, vec3(1.0), uAlbedoAffect);
    // _PARALLAX_MAP originium glow after noclip mesh.wgsl parallax_glow:
    // mix(dark, bright, pattern.g) * mask^2 * (N.V)^fresnel * pulse. The
    // noise raymarch is skipped (pattern read at the surface) and the pulse is
    // held at its time average.
    if (uParallaxParams.w >= 0.0) {
      float g = (uHas & 16) != 0 ? texture(uParallaxMap, vUv * uParallaxParams.x).g : 0.0;
      int ch = int(uParallaxParams.w) + 1;
      float m = base.a;
      if (uLayout != 0) m = ch >= 3 ? nmTex.a : (ch == 2 ? nmTex.b : base.a);
      else if (ch >= 3) m = (uHas & 2) != 0 ? texture(uMro, uv).a : 0.0;
      float nvp = max(dot(n, normalize(uEye - vWorld)), 0.0);
      emissive += mix(uParallaxDark, uParallaxBright, g) * m * m * pow(nvp, uParallaxParams.y) * uParallaxParams.z;
    }
    if (uMode == 3 || uLook == 2) {
      vec3 c = albedo + emissive;
      if (uLook == 2) c *= 0.6;
      outColor = vec4(toSrgb(uMode == 3 ? c : acesModified(c)), alpha);
      return;
    }
    float metal = uMetallic, roughTex = 0.5, ao = 1.0;
    if (uLayout == 0) {
      if ((uHas & 2) != 0) {
        vec3 mro = texture(uMro, uv).rgb;
        metal = mro.r;
        roughTex = mro.g;
        ao = mro.b;
      } else {
        metal = 0.0;
        roughTex = 0.8;
      }
    } else {
      if ((uHas & 4) != 0) { roughTex = nmTex.b; ao = nmTex.a; }
      metal = uLayout == 1 ? base.a : uMetallic;
    }
    // noclip mesh.wgsl: s.occlusion = mix(1, packed.a or mask.b, _OcclusionStrength)
    ao = mix(1.0, ao, uOcclusion);
    float rough = clamp(mix(uRoughness.x, uRoughness.y, roughTex), 0.045, 1.0);
    if (dFade > 0.0) {
      rough = clamp(mix(mix(rough, dRough, dFade), 0.0, dWet), 0.045, 1.0);
      ao = mix(ao, dAo, dFade) * mix(1.0, 0.9, dWet);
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
    float nl = max(dot(n, l), 0.0) * sunShadow(normalize(vNormal) * (gl_FrontFacing ? 1.0 : -1.0));
    float nv = max(dot(n, v), 1e-3);
    float nh = max(dot(n, h), 0.0);
    float a = rough * rough;
    float a2 = a * a;
    float d = nh * nh * (a2 - 1.0) + 1.0;
    float D = a2 / (3.14159 * d * d);
    float k = a * 0.5;
    float G = (nl / (nl * (1.0 - k) + k)) * (nv / (nv * (1.0 - k) + k));
    vec3 f0 = mix(vec3(0.04), albedo, metal);
    vec3 F = f0 + (1.0 - f0) * pow(1.0 - max(dot(h, v), 0.0), 5.0);
    vec3 spec = D * G * F / max(4.0 * nl * nv, 1e-3);
    vec3 diffuse = (1.0 - F) * (1.0 - metal) * albedo / 3.14159;
    // Diffuse ambient = ShadeSH9 of the phase sky SH (noclip ambient_probe; the
    // irradiance volume is not decoded). Specular = the same SH sampled along the
    // reflection vector stands in for the sky reflection map, weighted by the
    // Karis env BRDF and indirectSpecularFactor.
    // After noclip frame.wgsl: rough-bent reflection vector, Lagarde specular
    // occlusion, reflection normalisation against the local irradiance, and
    // multi-bounce occlusion on the diffuse term (composite.wgsl).
    vec3 ambientIrr = ambientIrradiance(vWorld, n);
    vec2 ab = envBrdf(rough, nv);
    vec3 rDir = normalize(mix(reflect(-v, n), n, rough * rough));
    vec3 skyRefl = ambientProbe(rDir) * reflectionNormalisation(ambientIrr, n);
    float specOcc = clamp(pow(nv + ao, exp2(-16.0 * rough - 1.0)) - 1.0 + ao, 0.0, 1.0);
    float aoDiff = multiBounce(ao, dot(albedo, vec3(0.2126, 0.7152, 0.0722)));
    vec3 ambient = aoDiff * ambientIrr * (1.0 - metal) * albedo
        + skyRefl * (f0 * ab.x + ab.y) * specOcc * uIndirect.y;
    vec3 color = (diffuse + spec) * uSunIlluminance * nl + ambient + emissive;
    color = applyFog(color, uEye, vWorld);
    outColor = vec4(toSrgb(acesModified(color)), alpha);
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
  out vec4 outColor;
  ${COMMON}
  void main() {
    vec4 a = uInvViewProj * vec4(vNdc, -1.0, 1.0);
    vec4 b = uInvViewProj * vec4(vNdc, 1.0, 1.0);
    vec3 dir = normalize(b.xyz / b.w - a.xyz / a.w);
    outColor = vec4(toSrgb(acesModified(skyColor(dir))), 1.0);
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
    const sharpRadius = Math.hypot(half, SHADOW_SHARP * Math.tan(FOV / 2) * 1.8) + SHADOW_SHARP_CENTRE_SNAP / 2;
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
      if (index > 0) {
        // Matrix (32 m snap), sun and canvas changes redraw at once. View
        // changes (off-screen caster culling follows the camera) and newly
        // streamed content refresh at most every SHADOW_VIEW_REFRESH ms; a
        // deferred refresh sets S.shadowPending, which asks frame() for an
        // idle redraw without bumping contentGen. (Setting S.dirty here used
        // to bump contentGen on the next frame, which changed this key and
        // forced a full far redraw at every 8 m cell the camera crossed, and
        // every finished fetch bumped it too while streaming.)
        const key = `${Array.from(layer.m).join(",")}|${S.sun.join(",")}|${S.canvas.height}`;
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
          + `|${Math.round(cam.yaw / 0.1)}|${Math.round(cam.pitch / 0.1)}|${S.contentGen || 0}|${S.sun.join(",")}`;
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

  function createGl(canvas) {
    const gl = canvas.getContext("webgl2", { antialias: true });
    if (!gl) return null;
    countDrawCalls(gl);
    const env = ["uFogColor", "uFogLayer0", "uFogLayer1", "uFogRange", "uSun",
      "uAtmoExtinction", "uAtmoRayleigh", "uAtmoMie", "uAtmoAmbient", "uAtmoG",
      "uVfRange", "uVfAlbedo", "uVfSun", "uVfSky", "uVfEmissive"];
    const main = link(gl, VS, FS, [
      ...env, "uView", "uProj", "uBase", "uMro", "uNormalMap", "uEmissive", "uHas", "uLook", "uLayout", "uBlend",
      "uBaseColor", "uEmissiveColor", "uEmission", "uAlbedoAffect", "uParallaxMap", "uParallaxBright", "uParallaxDark", "uParallaxParams", "uST", "uBrighter", "uTintCover", "uMetallic", "uRoughness", "uOcclusion", "uNormalScale",
      "uClip", "uClipChannel", "uMist", "uMistFade", "uMistCard", "uMistWind", "uMistLight", "uMistIndirect", "uWaterA", "uWaterB", "uWaterC", "uWaterD", "uWaterE", "uWaterF", "uWaterG", "uWaterH", "uCloudLo", "uCloudHi", "uMistFresnel", "uMistNoiseST", "uMode", "uTierColor", "uEye", "uSunIlluminance", "uSkyL0", "uSkyL1", "uSh", "uIndirect", "uWetA", "uWetB", "uIvA", "uIvB", "uIvMin", "uIvDims", "uIvDef", "uIvF1A", "uIvF1B", "uIvF1Min", "uIvF1Dims", "uIvF0A", "uIvF0B", "uIvF0Min", "uIvF0Dims",
      "uShadowMap", "uShadowMat0", "uShadowMat1", "uShadowInfo", "uShadowPass",
      "uLayerAlb", "uLayerNrm", "uControl", "uTint", "uCliffIdx", "uHasCliff", "uDetail", "uCells", "uTileMin",
      "uLayerA", "uLayerB", "uLayerC", "uLayerE",
    ]);
    gl.useProgram(main.program);
    gl.uniform1i(main.u.uLayerAlb, 12);
    gl.uniform1i(main.u.uLayerNrm, 13);
    gl.uniform1i(main.u.uControl, 14);
    gl.uniform1i(main.u.uTint, 15);
    const sky = link(gl, SKY_VS, SKY_FS, [...env, "uInvViewProj"]);
    const white = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, white);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([255, 255, 255, 255]));
    const skyVao = gl.createVertexArray();
    const shadow = createShadowTarget(gl);
    return { gl, program: main.program, u: main.u, sky, skyVao, white, shadow };
  }

  // ---------------------------------------------------------------- OBJ
  // AnimeStudio writes one `g <Name>` vertex block followed by one
  // `g <Name>_<k>` face group per submesh, with X negated and the winding
  // reversed, so faces stay counter-clockwise in the mirrored frame.
  function parseObj(text) {
    const pos = [], nor = [], uv = [];
    const groups = [];
    let current = null;
    const lines = text.split("\n");
    for (let i = 0; i < lines.length; i += 1) {
      const line = lines[i];
      const c0 = line.charCodeAt(0), c1 = line.charCodeAt(1);
      if (c0 === 118) { // v
        const p = line.split(/\s+/);
        if (c1 === 32) pos.push(+p[1], +p[2], +p[3]);
        else if (c1 === 110) nor.push(+p[1], +p[2], +p[3]);
        else if (c1 === 116) uv.push(+p[1], +p[2]);
      } else if (c0 === 103 && c1 === 32) { // g
        const name = line.slice(2).trim();
        const match = /_(\d+)$/.exec(name);
        current = { submesh: match ? Number(match[1]) : groups.length, faces: [] };
        groups.push(current);
      } else if (c0 === 102 && c1 === 32) { // f
        if (!current) { current = { submesh: 0, faces: [] }; groups.push(current); }
        const p = line.trim().split(/\s+/);
        for (let k = 2; k + 1 < p.length; k += 1) current.faces.push(p[1], p[k], p[k + 1]);
      }
    }
    const faceGroups = groups.filter((g) => g.faces.length);
    // Index submeshes by their order among face groups, which matches the
    // renderer's submesh index for AnimeStudio OBJ output.
    const remap = new Map();
    const outPos = [], outNor = [], outUv = [];
    const submeshes = [];
    const indices = [];
    for (let gi = 0; gi < faceGroups.length; gi += 1) {
      const start = indices.length;
      for (const token of faceGroups[gi].faces) {
        let index = remap.get(token);
        if (index === undefined) {
          const parts = token.split("/");
          const vi = (parseInt(parts[0], 10) - 1) * 3;
          const ti = parts[1] ? (parseInt(parts[1], 10) - 1) * 2 : -1;
          const ni = parts[2] ? (parseInt(parts[2], 10) - 1) * 3 : -1;
          index = outPos.length / 3;
          outPos.push(pos[vi], pos[vi + 1], pos[vi + 2]);
          if (ni >= 0) outNor.push(nor[ni], nor[ni + 1], nor[ni + 2]);
          else outNor.push(0, 1, 0);
          if (ti >= 0) outUv.push(uv[ti], uv[ti + 1]);
          else outUv.push(0, 0);
          remap.set(token, index);
        }
        indices.push(index);
      }
      submeshes.push({ start, count: indices.length - start });
    }
    return {
      positions: new Float32Array(outPos),
      normals: new Float32Array(outNor),
      uvs: new Float32Array(outUv),
      indices: outPos.length / 3 > 65535 ? new Uint32Array(indices) : new Uint16Array(indices),
      submeshes,
    };
  }

  // One interleaved vertex array (position 3, normal 3, uv 2 = 32 bytes per
  // vertex), built where the OBJ is parsed (normally a worker) so the main
  // thread uploads one vertex buffer per mesh instead of three.
  function interleaveMesh(parsed) {
    const n = parsed.positions.length / 3;
    const vertices = new Float32Array(n * 8);
    const pos = parsed.positions, nor = parsed.normals, uv = parsed.uvs;
    for (let i = 0; i < n; i += 1) {
      const o = i * 8;
      vertices[o] = pos[i * 3]; vertices[o + 1] = pos[i * 3 + 1]; vertices[o + 2] = pos[i * 3 + 2];
      vertices[o + 3] = nor[i * 3]; vertices[o + 4] = nor[i * 3 + 1]; vertices[o + 5] = nor[i * 3 + 2];
      vertices[o + 6] = uv[i * 2]; vertices[o + 7] = uv[i * 2 + 1];
    }
    return { vertices, indices: parsed.indices, submeshes: parsed.submeshes };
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

  function scheduleUpload(fn) {
    (S.uploads || (S.uploads = [])).push(fn);
  }

  function runUploads() {
    const list = S.uploads;
    if (!list || !list.length) return;
    const t0 = performance.now();
    let done = 0;
    while (list.length && (done === 0 || performance.now() - t0 < UPLOAD_BUDGET_MS)) {
      const fn = list.shift();
      const tu = performance.now();
      try { fn(); } catch (error) { /* a failed upload leaves its entry pending */ }
      stallNote("upload", tu);
      done += 1;
    }
    S.perf.uploads = (S.perf.uploads || 0) + done;
    S.dirty = true;
  }

  // OBJ fetch + parse runs in a small worker pool so streaming new cells does
  // not block the main thread; the worker source is parseObj itself (one
  // definition), and the typed arrays come back as transferables. If workers
  // are unavailable the main thread parses as before.
  const PARSE_WORKERS = 2;

  function parseWorkers() {
    if (S.parseWorkers !== undefined) return S.parseWorkers;
    S.parseWorkers = null;
    try {
      const source = `${parseObj.toString()}
${interleaveMesh.toString()}
self.onmessage = async (event) => {
  const { id, url } = event.data;
  try {
    const response = await fetch(url);
    if (!response.ok) { self.postMessage({ id, status: response.status }); return; }
    const parsed = interleaveMesh(parseObj(await response.text()));
    self.postMessage({ id, status: 200, parsed }, [parsed.vertices.buffer, parsed.indices.buffer]);
  } catch (error) {
    self.postMessage({ id, status: 0, error: String(error) });
  }
};`;
      const url = URL.createObjectURL(new Blob([source], { type: "text/javascript" }));
      const pool = { url, workers: [], next: 0, seq: 0, pending: new Map() };
      for (let i = 0; i < PARSE_WORKERS; i += 1) {
        const worker = new Worker(url);
        worker.onmessage = (event) => {
          const job = pool.pending.get(event.data.id);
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

  function releaseParseWorkers() {
    const pool = S.parseWorkers;
    S.parseWorkers = undefined;
    if (!pool) return;
    for (const worker of pool.workers) worker.terminate();
    for (const job of pool.pending.values()) job({ status: 0, error: "released" });
    URL.revokeObjectURL(pool.url);
  }

  async function loadObj(rel) {
    const href = exportHref(rel);
    const pool = parseWorkers();
    if (pool) {
      const id = (pool.seq += 1);
      const worker = pool.workers[pool.next++ % pool.workers.length];
      const reply = await new Promise((resolve) => {
        pool.pending.set(id, resolve);
        worker.postMessage({ id, url: new URL(href, window.location.href).href });
      });
      if (reply.parsed) return { status: 200, parsed: reply.parsed };
      if (reply.status) return { status: reply.status };
      // worker failed for another reason: fall through to the main thread
    }
    const response = await fetch(href);
    if (!response.ok) return { status: response.status };
    const text = await response.text();
    const t0 = performance.now();
    const parsed = interleaveMesh(parseObj(text));
    S.perf.parseMainMs = (S.perf.parseMainMs || 0) + performance.now() - t0;
    return { status: 200, parsed };
  }

  function exportHref(rel) {
    return `/export_full/game/${String(rel).split("/").map(encodeURIComponent).join("/")}`;
  }

  // ---------------------------------------------------------------- loading
  function pump() {
    while (S.fetches < MAX_FETCHES && S.queue.length) {
      const job = S.queue.shift();
      S.fetches += 1;
      job().catch(() => {}).finally(() => {
        S.fetches -= 1;
        S.dirty = true;
        pump();
      });
    }
  }

  // Meshes load lazily, when a selected LOD first needs them.
  function requestMesh(meshIdx) {
    let entry = S.meshes.get(meshIdx);
    if (entry) return entry;
    const info = S.level.meshes[meshIdx];
    entry = { state: "pending", info };
    S.meshes.set(meshIdx, entry);
    if (!info || !info.rel) { entry.state = "missing"; return entry; }
    const generation = S.generation;
    S.queue.push(async () => {
      const { status, parsed } = await loadObj(info.rel);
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
      for (const [loc, size, offset] of [[0, 3, 0], [1, 3, 12], [2, 2, 24]]) {
        gl.enableVertexAttribArray(loc);
        gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 32, offset);
      }
      buffers.push(vbo);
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
      });
      });
    });
    pump();
    return entry;
  }

  // Colour textures (base, emissive) are sampled as sRGB; data textures
  // (MRO, normal) as linear values with no browser colour conversion.
  function requestTexture(rel, srgb) {
    const key = `${rel}|${srgb ? 1 : 0}`;
    let entry = S.textures.get(key);
    if (entry) return entry;
    entry = { state: "pending", tex: null };
    S.textures.set(key, entry);
    const generation = S.generation;
    S.queue.push(async () => {
      // Paths under the published scene3d data (terrain albedo) are served as-is.
      const response = await fetch(rel.startsWith(`${DATA_ROOT}/`) ? rel : exportHref(rel));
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
      gl.generateMipmap(gl.TEXTURE_2D);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.REPEAT);
      const aniso = gl.getExtension("EXT_texture_filter_anisotropic");
      if (aniso) gl.texParameterf(gl.TEXTURE_2D, aniso.TEXTURE_MAX_ANISOTROPY_EXT, 8);
      bitmap.close();
      entry.tex = tex;
      entry.state = "ready";
      });
    });
    pump();
    return entry;
  }

  function chunkUrl(key) {
    return `${DATA_ROOT}/${encodeURIComponent(S.levelId)}/chunks/${encodeURIComponent(key)}.json`;
  }

  function prepareInstance(inst) {
    inst.mirrored = det3(inst.m) < 0;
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
    inst.rows = inst.d.map((row) => {
      const [meshIdx, submesh, matIdx, lod, maxSq, minSq] = row;
      const mat = mats[matIdx] || {};
      return {
        meshIdx, submesh, matIdx, lod, maxSq, minSq,
        hidden: mat.look === "hidden",
        blended: !!(mat.blend && !["opaque", "alphaTest"].includes(mat.blend)),
        key: `${meshIdx}:${submesh}:${matIdx}:${inst.mirrored ? 1 : 0}:0`,
        keyId: batchKeyId(`${meshIdx}:${submesh}:${matIdx}:${inst.mirrored ? 1 : 0}:0`),
        mesh: null,
      };
    });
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

  function loadChunk(row) {
    const record = { row, state: "pending", instances: [] };
    S.chunks.set(row.key, record);
    const generation = S.generation;
    fetch(chunkUrl(row.key))
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((text) => {
        if (generation !== S.generation || S.chunks.get(row.key) !== record) return;
        const t0 = performance.now();
        const data = JSON.parse(text);
        stallNote("chunkJson", t0);
        const t1 = performance.now();
        record.instances = data.instances || [];
        for (const inst of record.instances) prepareInstance(inst);
        record.sphere = chunkSphere(record.instances);
        record.groups = chunkGroups(record.instances);
        stallNote("chunkPrepare", t1);
        record.state = "ready";
        S.hlodVersion = (S.hlodVersion || 0) + 1;
        S.dirty = true;
      })
      .catch(() => { record.state = "failed"; });
  }

  function unloadChunk(key) {
    if (!S.chunks.delete(key)) return;
    S.hlodVersion = (S.hlodVersion || 0) + 1;
    S.dirty = true;
  }

  function cameraCell() {
    const size = S.level.chunkSize || 128;
    return [Math.floor(-S.camera.pos[0] / size), Math.floor(S.camera.pos[2] / size)];
  }

  function streamChunks() {
    if (!S.level) return;
    const [cx, cz] = cameraCell();
    for (const row of S.level.chunks) {
      const resident = S.chunks.has(row.key);
      if (row.x === null || row.x === undefined) {
        if (!resident) loadChunk(row);
        continue;
      }
      const dist = Math.max(Math.abs(row.x - cx), Math.abs(row.z - cz));
      if (!resident && dist <= LOAD_RADIUS_CHUNKS) loadChunk(row);
      else if (resident && dist > UNLOAD_RADIUS_CHUNKS) unloadChunk(row.key);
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
    for (const record of S.chunks.values()) {
      if (record.state !== "ready") continue;
      for (const inst of record.instances) {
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

  function selectDraws(viewProj, casters = false, casterDistance = Infinity, slot = casters ? "far" : "main") {
    const planes = frustumPlanes(viewProj);
    const camPlanes = casters ? S.planes : null;
    const pixelFactor = (S.canvas && S.canvas.height ? S.canvas.height : 900) / (2 * Math.tan(FOV / 2));
    if (!casters) S.planes = planes;
    const eye = S.camera.pos;
    const tanHalf = Math.tan(FOV / 2);
    const [cx, cz] = cameraCell();
    const batches = new Map();
    const order = [];
    const slots = S.batchSlots || (S.batchSlots = {});
    const byId = slots[slot] || (slots[slot] = []);
    const stamp = (S.selectStamp = (S.selectStamp || 0) + 1);
    const blended = [];
    const lodMode = S.mode === "lod";
    let hlod = 0;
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
      for (const inst of record.instances) {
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
        if (inst.dl) squared = distSq;
        else {
          const rel = inst.size / (Math.max(Math.sqrt(distSq), 0.1) * tanHalf);
          squared = rel * rel;
        }
        if (inst.h !== undefined) hlod += 1;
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
            mesh = row.mesh = requestMesh(meshIdx);
          }
          if (mesh.state !== "ready") continue;
          if (row.blended) {
            if (casters) continue;
            blended.push({ meshIdx, submesh, matIdx, lod, hlod: inst.h, mirrored: inst.mirrored, m: inst.m, dist: distSq });
            continue;
          }
          if (!lodMode) {
            let batch = byId[row.keyId];
            if (!batch || batch.stamp !== stamp) {
              batch = { meshIdx, submesh, matIdx, lod, hlod: inst.h, mirrored: inst.mirrored, matrices: [], stamp };
              byId[row.keyId] = batch;
              order.push(batch);
            }
            batch.matrices.push(inst.m);
            continue;
          }
          const key = `${meshIdx}:${submesh}:${matIdx}:${inst.mirrored ? 1 : 0}:${inst.h !== undefined ? "h" : lod}`;
          let batch = batches.get(key);
          if (!batch) {
            batch = { meshIdx, submesh, matIdx, lod, hlod: inst.h, mirrored: inst.mirrored, matrices: [] };
            batches.set(key, batch);
            order.push(batch);
          }
          batch.matrices.push(inst.m);
        }
      }
    }
    const opaque = order;
    let floats = blended.length * 16;
    for (const batch of opaque) floats += batch.matrices.length * 16;
    const arena = instanceArena(slot, floats);
    const data = arena.data;
    let offset = 0;
    for (const batch of opaque) {
      batch.arena = arena;
      batch.offset = offset;
      for (const m of batch.matrices) { data.set(m, offset); offset += 16; }
      batch.count = batch.matrices.length;
      batch.matrices = null;
    }
    // Opaque before alpha-tested, then transparent back to front.
    opaque.sort((a, b) => {
      const qa = (S.level.materials[a.matIdx] || {}).queue || 2000;
      const qb = (S.level.materials[b.matIdx] || {}).queue || 2000;
      // then by material and winding so drawItem can skip rebinding
      return (qa - qb) || (a.matIdx - b.matIdx) || ((a.mirrored ? 1 : 0) - (b.mirrored ? 1 : 0));
    });
    blended.sort((a, b) => {
      const qa = (S.level.materials[a.matIdx] || {}).queue || 3000;
      const qb = (S.level.materials[b.matIdx] || {}).queue || 3000;
      return (qa - qb) || (b.dist - a.dist);
    });
    for (const item of blended) {
      item.arena = arena;
      item.offset = offset;
      data.set(item.m, offset);
      offset += 16;
      item.count = 1;
    }
    uploadArena(arena, offset);
    return { opaque, blended, hlod };
  }

  // ---------------------------------------------------------------- draw
  const BLEND_CODES = { opaque: 0, alphaTest: 1, alphaBlend: 2, custom: 2, premultiplied: 3, additive: 4 };

  function bindMaterial(ctx, mat, batch) {
    const { gl, u, white } = ctx;
    let has = 0;
    const slot = (unit, name, bit, uniform, srgb) => {
      const t = mat && mat.textures && mat.textures[name];
      const entry = t && t.rel ? requestTexture(t.rel, srgb) : null;
      gl.activeTexture(gl.TEXTURE0 + unit);
      if (entry && entry.state === "ready") { gl.bindTexture(gl.TEXTURE_2D, entry.tex); has |= bit; }
      else gl.bindTexture(gl.TEXTURE_2D, white);
      gl.uniform1i(uniform, unit);
    };
    slot(0, "base", 1, u.uBase, !(mat && mat.linearBase));
    slot(1, "mro", 2, u.uMro, false);
    slot(2, "normal", 4, u.uNormalMap, false);
    slot(3, "emissive", 8, u.uEmissive, true);
    const px = mat && mat.parallax && !mat.parallax.worldSpace ? mat.parallax : null;
    {
      // Unit 4 holds the parallax pattern, or a mist card's _NoiseTex.
      const mist = mat && mat.look === "mist" ? mat.mistCard : null;
      const t = px ? px.pattern : mist && mist.noise;
      const entry = t && t.rel ? requestTexture(t.rel, false) : null;
      gl.activeTexture(gl.TEXTURE4);
      if (entry && entry.state === "ready") { gl.bindTexture(gl.TEXTURE_2D, entry.tex); has |= 16; }
      else gl.bindTexture(gl.TEXTURE_2D, white);
      gl.uniform1i(u.uParallaxMap, 4);
    }
    gl.uniform1i(u.uHas, has);
    if (px) {
      gl.uniform3f(u.uParallaxBright, px.bright[0], px.bright[1], px.bright[2]);
      gl.uniform3f(u.uParallaxDark, px.dark[0], px.dark[1], px.dark[2]);
      // Time-averaged pulse: cos remapped to [pulseMinimum, 1] averages to the midpoint.
      gl.uniform4f(u.uParallaxParams, px.tilling || 1, px.fresnelPower || 0,
        0.5 * (1 + (px.pulseMinimum || 0)), px.maskChannel || 0);
    } else {
      gl.uniform4f(u.uParallaxParams, 1, 1, 1, -1);
    }
    const look = mat ? mat.look : "lit";
    gl.uniform1i(u.uLook, look === "mist" ? 1 : look === "unlit" ? 2 : look === "water" ? 3 : 0);
    gl.uniform1i(u.uLayout, mat && Number.isFinite(mat.layout) ? mat.layout : 2);
    const blendCode = BLEND_CODES[(mat && mat.blend) || "opaque"] ?? 0;
    gl.uniform1i(u.uBlend, blendCode);
    const bc = (mat && mat.baseColor) || [1, 1, 1, 1];
    // Material colours are stored gamma-encoded; HGRP linearises them. Mist
    // cards use theirs as HDR linear (noclip mist-card.ts).
    if (look === "mist" || look === "water") gl.uniform4f(u.uBaseColor, bc[0], bc[1], bc[2], bc[3] ?? 1);
    else gl.uniform4f(u.uBaseColor, srgbToLinear(bc[0]), srgbToLinear(bc[1]), srgbToLinear(bc[2]), bc[3] ?? 1);
    // _EmissiveColor is HDR linear and already in the light's pre-exposed
    // units (noclip docs/game-data/materials.md#emission).
    const em = mat && mat.emission && mat.emissiveColor ? mat.emissiveColor : [0, 0, 0];
    gl.uniform3f(u.uEmissiveColor, em[0], em[1], em[2]);
    gl.uniform2i(u.uEmission, mat && mat.emission === "map" ? 1 : mat && mat.emission === "mask" ? 2 : 0,
      (mat && mat.emissiveMaskChannel) || 0);
    gl.uniform1f(u.uAlbedoAffect, mat && Number.isFinite(mat.albedoAffectEmissive) ? mat.albedoAffectEmissive : 1);
    const st = (mat && mat.textures && mat.textures.base && mat.textures.base.st) || [1, 1, 0, 0];
    gl.uniform4f(u.uST, st[0], st[1], st[2], st[3]);
    const num = (key, fallback) => (mat && Number.isFinite(mat[key]) ? mat[key] : fallback);
    gl.uniform1f(u.uBrighter, num("BaseColorBrighterScale", 1));
    gl.uniform1f(u.uTintCover, num("BaseColorTintCover", 0));
    gl.uniform1f(u.uMetallic, num("Metallic", 0));
    gl.uniform2f(u.uRoughness, num("RoughnessMin", 0), num("RoughnessMax", 1));
    gl.uniform1f(u.uOcclusion, num("OcclusionStrength", 1));
    gl.uniform1f(u.uNormalScale, num("NormalScale", 1));
    gl.uniform1f(u.uClip, num("clip", 0.5));
    gl.uniform1i(u.uClipChannel, num("clipChannel", 0));
    if (look === "water") gl.uniform4f(u.uMist, num("specular", 0.5), num("envLightIntensity", 0.2), 1.33, 0);
    else gl.uniform4f(u.uMist, num("BaseAlphaIntensity", 1), num("FogNoiseIntensity", 0),
      num("TopFadeContract", 0), num("TopFadeOffset", 1));
    gl.uniform4f(u.uMistFade, num("DistanceFadeStart", 0), num("DistanceFadeEnd", 0),
      num("NearCameraFadeDistanceStart", 0), num("NearCameraFadeDistanceEnd", 0));
    const mc = look === "mist" && mat.mistCard ? mat.mistCard : null;
    if (mc) {
      const w = mc.wind || [0, 0, 1, 1, 0];
      const d = mc.windDir || [1, 0];
      const ind = mc.indirect || [0, 0, 0];
      const fr = mc.fresnel;
      const nst = (mc.noise && mc.noise.st) || [1, 1, 0, 0];
      gl.uniform4f(u.uMistCard, mc.useWind || 0, w[0], w[1], w[4]);
      gl.uniform4f(u.uMistWind, w[2], w[3], d[0], d[1]);
      gl.uniform4f(u.uMistLight, mc.lit ? 1 : 0, mc.lightFactor || 0, 0, 0);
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
      gl.uniform4f(u.uMistLight, 0, 0, 0, 0);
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
      // The shader writes tonemapped colour; mist writes premultiplied colour.
      if (look === "mist") gl.blendFunc(gl.ONE, blendCode === 4 ? gl.ONE : gl.ONE_MINUS_SRC_ALPHA);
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
    const hf = S.heightFog;
    if (hf) {
      // The level's phase: raw pre-exposed inscatter (noclip derive.ts heightFogLook).
      gl.uniform3f(u.uFogColor, hf.inscatter[0], hf.inscatter[1], hf.inscatter[2]);
      gl.uniform3f(u.uFogLayer0, ...hf.layers[0]);
      gl.uniform3f(u.uFogLayer1, ...hf.layers[1]);
      gl.uniform4f(u.uFogRange, hf.startDistance, hf.cutoffDistance, 1 - hf.maxOpacity, 0);
    } else {
      const fog = FOG.inscatter.map((v) => v * 0.45);
      gl.uniform3f(u.uFogColor, fog[0], fog[1], fog[2]);
      gl.uniform3f(u.uFogLayer0, FOG.density, FOG.falloff, S.fogBase);
      gl.uniform3f(u.uFogLayer1, 0, 0, 0);
      gl.uniform4f(u.uFogRange, 0, 1e9, 0, 0);
    }
    gl.uniform3f(u.uSun, sun[0], sun[1], sun[2]);
    const at = S.atmosphereFog;
    if (at) {
      // noclip post-uniforms.ts packing; the viewer's sun stands in for the
      // phase's atmosphere effect-light direction.
      gl.uniform4f(u.uAtmoExtinction, ...at.extinction, at.startDistance);
      gl.uniform4f(u.uAtmoRayleigh, ...at.rayleigh, at.distanceScale);
      gl.uniform4f(u.uAtmoMie, ...at.mie, 1 / at.fallOffHeight);
      gl.uniform4f(u.uAtmoAmbient, ...at.ambient, at.startHeight / at.fallOffHeight);
      gl.uniform1f(u.uAtmoG, at.mieAnisotropy);
    } else {
      gl.uniform1f(u.uAtmoG, -2);
    }
    const vf = S.volumetricFog;
    if (vf && vf.sun && S.heightFog) {
      // noclip derive.ts volumetricFogLook; the sky term uses the phase sky SH L0.
      const k = vf.skyScale / Math.PI;
      gl.uniform4f(u.uVfRange, vf.startDistance, vf.distance, 1 / Math.max(vf.nearFadeIn, 1e-3), vf.anisotropy);
      gl.uniform4f(u.uVfAlbedo, ...vf.albedo, vf.extinctionScale);
      gl.uniform3f(u.uVfSun, ...vf.sun.map((c) => c * vf.directScale));
      const shv = S.lighting ? S.lighting.skyAmbientSH : DEFAULT_SKY_SH;
      gl.uniform3f(u.uVfSky, ...[0, 9, 18].map((o) => shv[o] * k));
      gl.uniform3f(u.uVfEmissive, ...vf.emissive.map((c) => c * 0.001));
    } else {
      gl.uniform4f(u.uVfRange, 0, 0, 1, 0);
    }
  }

  function drawItem(ctx, item) {
    const { gl } = ctx;
    const mesh = S.meshes.get(item.meshIdx);
    const sub = mesh.submeshes[item.submesh] || (mesh.submeshes.length === 1 ? mesh.submeshes[0] : null);
    if (!sub || !sub.count) return 0;
    // Material state (≈30 uniforms, 5 textures, cull/blend) is only rebound when
    // the material or winding changes; the draw loops reset ctx.boundMat first
    // and draw nothing else in between.
    const matKey = item.mirrored ? -1 - item.matIdx : item.matIdx;
    if (ctx.boundMat !== matKey) {
      bindMaterial(ctx, S.level.materials[item.matIdx], item);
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
    gl.drawElementsInstanced(gl.TRIANGLES, sub.count, mesh.indexType, sub.start * mesh.indexBytes, item.count);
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
  const TERRAIN_LEAF_NEAR = 256;

  // Baked irradiance volume (scripts/webui/map/scene3d_irradiance.py): gzip of
  // A (u32 R11G11B10F L0) then B (rgba8, per z: R, G, B slabs of ny rows).
  async function loadIrradiance(levelId, info) {
    try {
      const res = await fetch(`${DATA_ROOT}/${levelId}/${info.file}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const buf = await new Response(res.body.pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
      if (S.levelId !== levelId || !S.gl) return;
      const { gl } = S.gl;
      const [nx, ny, nz] = info.dims;
      const count = nx * ny * nz;
      if (buf.byteLength !== count * 16) throw new Error(`size ${buf.byteLength}`);
      // Storage first, then z slabs of about 2 MB per queued upload job, so
      // the volume does not reach the GPU process as one large upload.
      const a = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_3D, a);
      gl.texStorage3D(gl.TEXTURE_3D, 1, gl.R11F_G11F_B10F, nx, ny, nz);
      ivParams(gl);
      const b = gl.createTexture();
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
          if (S.levelId !== levelId || S.generation !== generation || !S.gl) return;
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
      const url = `${DATA_ROOT}/${L.levelId}/${L.row.dir}/${L.row.ivLevel}_${key}.bin.gz`;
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
    const leafByParent = new Map();
    for (const row of (info.leaf && info.leaf.tiles) || []) {
      const key = `${row.x >> 1}_${row.z >> 1}`;
      if (!leafByParent.has(key)) leafByParent.set(key, []);
      leafByParent.get(key).push(row);
    }
    if (info.layers) loadTerrainLayers(levelId, info.layers);
    for (const row of info.tiles) {
      const tile = terrainTile(levelId, info, row, info.tileSize);
      tile.centre = [-(row.min[0] + info.tileSize / 2), row.min[1] + info.tileSize / 2];
      tile.leafRows = leafByParent.get(`${row.x}_${row.z}`) || null;
      tile.children = null;
      S.terrain.push(tile);
      queueTerrainTile(tile);
    }
    pump();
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
      C: new Float32Array(TERRAIN_LAYER_MAX * 4), E: new Float32Array(TERRAIN_LAYER_MAX * 4) };
    L.params.forEach((p, i) => {
      const slot = L.textures.indexOf(p.texture);
      pack.A.set([p.tiling, p.offset[0], p.offset[1], Math.max(slot, 0)], i * 4);
      pack.B.set([...p.diffuseScale, p.blendBorder], i * 4);
      pack.C.set([p.height[0], p.height[1], p.roughness[1], p.roughness[0]], i * 4);
      pack.E.set([...p.mean, p.normalScale], i * 4);
    });
    const state = { state: "pending", pack, cellMetres: L.cellMetres || 8, d: null, n: null };
    S.terrainLayers = state;
    const root = `${DATA_ROOT}/${encodeURIComponent(levelId)}/terrain/${L.dir}`;
    const fetchGz = (url) => fetch(url).then((res) => {
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return new Response(res.body.pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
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
    gl.activeTexture(gl.TEXTURE0);
    if (tile.cliffArray) gl.uniform4uiv(u.uCliffIdx, tile.cliffArray);
    gl.uniform1i(u.uHasCliff, tile.cliffArray ? 1 : 0);
    gl.uniform4uiv(u.uCells, tile.cellArray);
    gl.uniform4f(u.uTileMin, row.min[0], row.min[1], tile.tileSize, L.cellMetres);
    gl.uniform4fv(u.uLayerA, L.pack.A);
    gl.uniform4fv(u.uLayerB, L.pack.B);
    gl.uniform4fv(u.uLayerC, L.pack.C);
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

  function queueTerrainTile(tile) {
    const generation = S.generation;
    const { row, info, tileSize } = tile;
    const levelId = S.terrainInfo.levelId;
    const n = info.samples;
    const step = tileSize / (n - 1);
    const scale = info.heightScale / 32768;
    {
      S.queue.push(async () => {
        const response = await fetch(`${DATA_ROOT}/${encodeURIComponent(levelId)}/terrain/${row.key}.json`);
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
        const h = new Uint16Array(n * n);
        for (let i = 0; i < n * n; i += 1) h[i] = raw.charCodeAt(2 * i) | (raw.charCodeAt(2 * i + 1) << 8);
        const pos = new Float32Array(n * n * 3);
        const nrm = new Float32Array(n * n * 3);
        const uv = new Float32Array(n * n * 2);
        const y = (i, j) => info.baseHeight + (h[Math.min(n - 1, Math.max(0, j)) * n + Math.min(n - 1, Math.max(0, i))] & 0x7fff) * scale;
        for (let j = 0; j < n; j += 1) {
          for (let i = 0; i < n; i += 1) {
            const k = j * n + i;
            pos.set([-(row.min[0] + i * step), y(i, j), row.min[1] + j * step], k * 3);
            // Central-difference normal in the viewer frame (X negated).
            const dx = (y(i + 1, j) - y(i - 1, j)) / (2 * step);
            const dz = (y(i, j + 1) - y(i, j - 1)) / (2 * step);
            const len = Math.hypot(dx, 1, dz);
            nrm.set([dx / len, 1 / len, -dz / len], k * 3);
            uv.set([i / (n - 1), 1 - j / (n - 1)], k * 2);
          }
        }
        const indices = [];
        for (let j = 0; j < n - 1; j += 1) {
          for (let i = 0; i < n - 1; i += 1) {
            const a = j * n + i, b = a + 1, c = a + n, d = c + 1;
            if ((h[a] | h[b] | h[c] | h[d]) & info.holeBit) continue;
            indices.push(a, c, b, b, c, d);
          }
        }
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
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(indices), gl.STATIC_DRAW);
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
        Object.assign(tile, { state: "ready", vao, buffers, count: indices.length });
        S.dirty = true;
      });
    }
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
        if (Math.hypot(dx, dz) < TERRAIN_LEAF_NEAR) {
          if (!tile.children) {
            const { levelId, info } = S.terrainInfo;
            tile.children = tile.leafRows.map((row) => terrainTile(levelId, info, row, info.leaf.tileSize));
            for (const child of tile.children) queueTerrainTile(child);
            pump();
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
    for (const tile of list || terrainDrawList()) {
      if (tile.state !== "ready" || !tile.count) continue;
      bindMaterial(ctx, tile.material, { meshIdx: -1, lod: 0, mirrored: false });
      bindTerrainDetail(ctx, tile);
      gl.bindVertexArray(tile.vao);
      gl.drawElementsInstanced(gl.TRIANGLES, tile.count, gl.UNSIGNED_SHORT, 0, 1);
      S.stats.triangles += tile.count / 3;
    }
    ctx.gl.uniform1i(ctx.u.uDetail, 0);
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
    step();
    streamChunks();
    runUploads();
    const ti = performance.now();
    ivFineUpdate();
    stallNote("ivFine", ti);
    const { gl, program, u } = ctx;
    const canvas = S.canvas;
    const dpr = Math.min(window.devicePixelRatio || 1, 2) * S.resScale;
    const w = Math.max(1, Math.floor(canvas.clientWidth * dpr));
    const h = Math.max(1, Math.floor(canvas.clientHeight * dpr));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    // Redraw only when the view or mode changed, or (at most every 400 ms)
    // when streaming made new chunks, meshes or textures ready.
    const cam = S.camera;
    const signature = `${cam.pos.join(",")}|${cam.yaw}|${cam.pitch}|${S.mode}|${w}x${h}`;
    const viewChanged = signature !== S.lastSignature;
    const now = performance.now();
    if (!viewChanged && !((S.dirty || S.shadowPending) && now - (S.lastDraw || 0) > 400)) return;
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
    const proj = perspective(FOV, w / h, 0.5, 12000);
    const view = viewMatrix(cam);
    const viewProj = multiply(proj, view);
    const tSel = performance.now();
    S.selection = selectDraws(viewProj);
    S.perf.selectMs = performance.now() - tSel;
    stallNote("select", tSel);
    gl.viewport(0, 0, w, h);
    gl.clearColor(0, 0, 0, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    // Sky
    gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.BLEND);
    gl.depthMask(false);
    gl.useProgram(ctx.sky.program);
    setEnvironment(ctx, ctx.sky.u);
    gl.uniformMatrix4fv(ctx.sky.u.uInvViewProj, false, invert(viewProj));
    gl.bindVertexArray(ctx.skyVao);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    // Scene
    gl.enable(gl.DEPTH_TEST);
    gl.depthMask(true);
    gl.useProgram(program);
    setEnvironment(ctx, u);
    gl.uniformMatrix4fv(u.uProj, false, proj);
    gl.uniformMatrix4fv(u.uView, false, view);
    gl.uniform3f(u.uEye, ...cam.pos);
    const e = SUN_LUX * PRE_EXPOSURE;
    gl.uniform3f(u.uSunIlluminance, SUN_COLOR[0] * e, SUN_COLOR[1] * e, SUN_COLOR[2] * e);
    const lit = S.lighting;
    const shRaw = lit ? lit.skyAmbientSH : DEFAULT_SKY_SH;
    const kd = lit ? lit.indirectDiffuse : 1;
    gl.uniform3f(u.uSkyL0, ...[0, 9, 18].map((o) => shRaw[o] * kd));
    gl.uniform3f(u.uSkyL1, ...[0, 9, 18].map((o) => shRaw[o + 1] * kd));
    gl.uniform4fv(u.uSh, packShaderSh(shRaw, kd));
    gl.uniform4f(u.uIndirect, kd, lit ? lit.indirectSpecular : 1, 0, 0);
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
    S.stats.drawn = 0;
    S.stats.triangles = 0;
    const shadowsOn = Boolean(ctx.shadow) && S.mode === "shaded";
    gl.uniform1i(u.uShadowPass, 0);
    gl.uniform1i(u.uShadowMap, 5);
    if (shadowsOn) {
      const layers = shadowLayers(cam);
      const tSh = performance.now();
      renderShadows(ctx, layers);
      S.perf.shadowMs = performance.now() - tSh;
      gl.viewport(0, 0, w, h);
      gl.uniformMatrix4fv(u.uProj, false, proj);
      gl.uniformMatrix4fv(u.uView, false, view);
      gl.uniformMatrix4fv(u.uShadowMat0, false, layers[0].m);
      gl.uniformMatrix4fv(u.uShadowMat1, false, layers[1].m);
      gl.uniform4f(u.uShadowInfo, 1, layers[0].texel, layers[1].texel, SHADOW_FAR * 0.8);
      gl.activeTexture(gl.TEXTURE5);
      gl.bindTexture(gl.TEXTURE_2D, ctx.shadow.tex);
    } else {
      gl.uniform4f(u.uShadowInfo, 0, 0, 0, 0);
    }
    ctx.boundMat = null;
    for (const batch of S.selection.opaque) drawItem(ctx, batch);
    drawTerrain(ctx);
    drawWater(ctx);
    ctx.boundMat = null;
    for (const item of S.selection.blended) drawItem(ctx, item);
    gl.bindVertexArray(null);
    gl.depthMask(true);
    gl.disable(gl.BLEND);
    S.stats.hlod = S.selection.hlod;
    perfEnd(ctx);
    updateHud();
  }

  let lastStep = 0;
  function step() {
    const now = performance.now();
    const dt = lastStep ? Math.min((now - lastStep) / 1000, 0.1) : 0;
    lastStep = now;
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
    const chunks = [...S.chunks.values()].filter((c) => c.state === "ready").length;
    const p = S.camera.pos;
    const pending = pendingCount();
    // Positions are shown in Unity world coordinates (X un-mirrored).
    hud.textContent = `cells ${chunks}/${S.level.chunks.length} · meshes ${ready}`
      + ` · draws ${S.stats.drawn} · HLOD ${S.stats.hlod} · tris ${Math.round(S.stats.triangles / 1000)}k`
      + (document.body.classList.contains("show-debug")
        ? ` · cpu ${S.perf.cpuMs.toFixed(1)} ms · calls ${S.perf.calls}`
          + (S.perf.gpuMs !== null ? ` · gpu ${S.perf.gpuMs.toFixed(1)} ms` : "")
        : "")
      + ` · pos ${(-p[0]).toFixed(0)}, ${p[1].toFixed(0)}, ${p[2].toFixed(0)}`
      + (pending ? ` · loading ${pending}` : "");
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

  function resetGpu() {
    S.generation += 1;
    if (S.gl) {
      const { gl } = S.gl;
      for (const mesh of S.meshes.values()) {
        if (mesh.vao) gl.deleteVertexArray(mesh.vao);
        for (const buffer of mesh.buffers || []) gl.deleteBuffer(buffer);
      }
      for (const tex of S.textures.values()) if (tex.tex) gl.deleteTexture(tex.tex);
      for (const a of Object.values(S.arenas || {})) if (a.buffer) gl.deleteBuffer(a.buffer);
    S.arenas = null;
    if (S.irradiance) { gl.deleteTexture(S.irradiance.a); gl.deleteTexture(S.irradiance.b); }
    S.irradiance = null;
    ivFineRelease(gl);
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
      if (S.terrainLayers.d) S.gl.gl.deleteTexture(S.terrainLayers.d);
      if (S.terrainLayers.n) S.gl.gl.deleteTexture(S.terrainLayers.n);
    }
    S.terrainLayers = null;
    if (S.waterPlane) {
      gl.deleteVertexArray(S.waterPlane.vao);
      for (const buffer of S.waterPlane.buffers) gl.deleteBuffer(buffer);
      S.waterPlane = null;
    }
    S.meshes.clear();
    S.batchKeys = null;
    S.batchSlots = null;
    S.textures.clear();
    S.chunks.clear();
    S.queue.length = 0;
    if (S.uploads) S.uploads.length = 0;
    S.selection = null;
    S.dirty = true;
  }

  // The level index (3.4 MB for dung02, mostly the meshes and materials
  // tables) is fetched and parsed in a one-off worker; the large arrays come
  // back in slices of INDEX_SLICE rows, one message each, so no single
  // main-thread task deserialises the whole table.
  const INDEX_SLICE = 400;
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

  async function selectLevel(levelId) {
    resetGpu();
    S.levelId = levelId;
    S.level = null;
    const level = await fetchLevelIndex(`${DATA_ROOT}/${encodeURIComponent(levelId)}/index.json`);
    if (S.levelId !== levelId) return;
    S.level = level;
    if (level.terrain) loadTerrain(levelId, level.terrain);
    if (level.irradiance) { loadIrradiance(levelId, level.irradiance); ivFineInit(levelId, level.irradiance); }
    const streamed = level.chunks.filter((c) => c.x !== null && c.x !== undefined && c.bounds);
    // Height fog starts at the lower quartile of the streamed cells' floors:
    // a viewer stand-in for the level's HGEnvironmentVolume fog height.
    const floors = streamed.map((c) => c.bounds[0][1]).sort((a, b) => a - b);
    S.fogBase = floors.length ? floors[Math.floor(floors.length / 4)] : 0;
    // The level's default name-matched environment phase, when one exists
    // (builder scene3d_environment.py; conditional name join).
    const env = level.environment;
    applyPhase(env && env.default ? env.default : "");
    fillEnvSelect();
    // Start above the densest streamed chunk, else the global chunk centre.
    const pick = streamed.sort((a, b) => b.draws - a.draws)[0] || level.chunks[0];
    if (pick && pick.bounds) {
      const [lo, hi] = pick.bounds;
      const centre = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2];
      const radius = Math.min(200, Math.max(20, Math.hypot(hi[0] - lo[0], hi[2] - lo[2]) / 2));
      S.camera.pos = [centre[0], centre[1] + radius * 0.6, centre[2] + radius];
      S.camera.yaw = 0;
      S.camera.pitch = -0.45;
    }
    const info = S.host.querySelector(".ms3d-evidence");
    if (info) info.textContent = evidenceText(level);
  }

  function bindInput(canvas) {
    let drag = null;
    canvas.addEventListener("pointerdown", (event) => {
      drag = { x: event.clientX, y: event.clientY };
      canvas.setPointerCapture(event.pointerId);
      canvas.focus();
    });
    canvas.addEventListener("pointermove", (event) => {
      if (!drag) return;
      S.camera.yaw += (event.clientX - drag.x) * 0.004;
      S.camera.pitch = Math.max(-1.55, Math.min(1.55, S.camera.pitch - (event.clientY - drag.y) * 0.004));
      drag = { x: event.clientX, y: event.clientY };
    });
    canvas.addEventListener("pointerup", () => { drag = null; });
    canvas.addEventListener("wheel", (event) => {
      event.preventDefault();
      S.camera.speed = Math.max(2, Math.min(2000, S.camera.speed * (event.deltaY < 0 ? 1.2 : 1 / 1.2)));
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
      d3Title: "三维场景（InitChunkData，实验性：着色与光照为近似，未与游戏对齐）",
      experimental: "实验性",
      bar: "3D 场景",
      level: "关卡",
      shading: "着色",
      env: "环境阶段（按名称匹配）",
      res: "渲染分辨率（低于 100% 时更流畅）",
      resShort: "分辨率",
      envDefault: "默认雾（无阶段）",
      modes: { shaded: "着色（HGRP 近似）", unlit: "反照率", tier: "证据等级", lod: "LOD / HLOD", normals: "法线" },
      help: "拖动转向 · WASD 移动 · Q/E 下降/上升 · Shift 加速 · 滚轮调速",
      noData: "没有三维场景数据；请运行 build_map_scene3d",
      noGl: "浏览器不支持 WebGL2",
    },
    en: {
      switchLabel: "Map view",
      d2Title: "2D map",
      d3Title: "3D scene (InitChunkData; experimental: shading and lighting are approximations, not matched to the game)",
      experimental: "Experimental",
      bar: "3D scene",
      level: "Level",
      shading: "Shading",
      env: "Environment phase (name-matched)",
      res: "Render resolution (below 100% is faster)",
      resShort: "Resolution",
      envDefault: "Default fog (no phase)",
      modes: { shaded: "Shaded (HGRP approx.)", unlit: "Albedo", tier: "Evidence tier", lod: "LOD / HLOD", normals: "Normals" },
      help: "Drag to look · WASD move · Q/E down/up · Shift fast · wheel speed",
      noData: "No scene3d data; run build_map_scene3d",
      noGl: "WebGL2 unavailable",
    },
  };
  const isZh = () => String(window.WEBUI_UI_LOCALE || document.documentElement.lang || "zh").toLowerCase().startsWith("zh");
  const tr = (key) => (isZh() ? TEXT.zh : TEXT.en)[key];

  function urlLevel() {
    return new URLSearchParams(location.search).get("scene3d") || "";
  }

  // Fog phase: one of the level's name-matched Env_<level>_* phases, or ""
  // for the viewer's default fog (noclip's default profile has no phase).
  function applyPhase(name) {
    const env = S.level && S.level.environment;
    const phase = env && name ? env.phases.find((item) => item.name === name) : null;
    S.envPhase = phase ? phase.name : "";
    S.heightFog = phase && phase.heightFog && phase.heightFog.inscatter ? phase.heightFog : null;
    S.atmosphereFog = phase && phase.atmosphereFog ? phase.atmosphereFog : null;
    S.volumetricFog = phase && phase.volumetricFog ? phase.volumetricFog : null;
    S.lighting = phase && phase.lighting ? phase.lighting : null;
    S.rain = phase && phase.rain ? phase.rain : null;
  }

  function fillEnvSelect() {
    const select = S.host && S.host.querySelector(".ms3d-env");
    if (!select) return;
    const env = S.level && S.level.environment;
    select.replaceChildren(el("option", { value: "", text: tr("envDefault") }));
    for (const phase of (env && env.phases) || []) {
      select.append(el("option", { value: phase.name, text: phase.name.replace(/^Env_[^_]+_[^_]+_/, "") }));
    }
    select.value = S.envPhase || "";
    select.hidden = !(env && env.phases && env.phases.length);
  }

  function writeUrl(levelId) {
    const url = new URL(location.href);
    if (levelId) url.searchParams.set("scene3d", levelId);
    else url.searchParams.delete("scene3d");
    const next = url.pathname + url.search + url.hash;
    if (next !== location.pathname + location.search + location.hash) history.replaceState(history.state, "", next);
  }

  function buildHost(mapView) {
    const levelSelect = el("select", { class: "ms3d-level" });
    const modeSelect = el("select", { class: "ms3d-mode" });
    for (const value of ["shaded", "unlit", "tier", "lod", "normals"]) modeSelect.append(el("option", { value }));
    modeSelect.addEventListener("change", () => { S.mode = modeSelect.value; renderLegend(); });
    const resSelect = el("select", { class: "ms3d-res" });
    for (const value of RES_SCALES) resSelect.append(el("option", { value: String(value) }));
    resSelect.addEventListener("change", () => setResolutionScale(resSelect.value));
    const envSelect = el("select", { class: "ms3d-env" });
    envSelect.hidden = true;
    envSelect.addEventListener("change", () => applyPhase(envSelect.value));
    levelSelect.addEventListener("change", () => {
      writeUrl(levelSelect.value);
      selectLevel(levelSelect.value).catch(showError);
    });
    S.host = el("div", { class: "ms3d-host" }, [
      el("div", { class: "ms3d-bar" }, [
        el("strong", { class: "ms3d-title" }),
        el("span", { class: "ms-exp-badge" }),
        levelSelect,
        modeSelect,
        resSelect,
        envSelect,
        el("span", { class: "ms3d-stats" }),
      ]),
      el("div", { class: "ms3d-help" }),
      el("div", { class: "ms3d-legend" }),
      el("pre", { class: "ms3d-evidence" }),
    ]);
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
    S.host.querySelector(".ms3d-bar .ms-exp-badge").textContent = tr("experimental");
    S.host.querySelector(".ms3d-level").setAttribute("aria-label", tr("level"));
    const modeSelect = S.host.querySelector(".ms3d-mode");
    modeSelect.setAttribute("aria-label", tr("shading"));
    for (const option of modeSelect.options) option.textContent = tr("modes")[option.value];
    modeSelect.value = S.mode;
    S.host.querySelector(".ms3d-env").setAttribute("aria-label", tr("env"));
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
    }
    if (!S.gl) { showError(new Error(tr("noGl"))); return false; }
    bindInput(canvas);
    return true;
  }

  function releaseGl() {
    S.running = false;
    S.keys.clear();
    resetGpu();
    releaseParseWorkers();
    if (S.gl) {
      const { gl } = S.gl;
      gl.deleteProgram(S.gl.program);
      gl.deleteProgram(S.gl.sky.program);
      gl.deleteVertexArray(S.gl.skyVao);
      gl.deleteTexture(S.gl.white);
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

  async function loadCatalog() {
    if (S.levels.length) return S.levels;
    const response = await fetch(`${DATA_ROOT}/index.json`);
    if (!response.ok) throw new Error(tr("noData"));
    const catalog = await response.json();
    S.levels = (catalog.levels || []).map((row) => (typeof row === "string" ? row : row.level));
    S.host.querySelector(".ms3d-level").replaceChildren(...S.levels.map((id) => el("option", { value: id, text: id })));
    return S.levels;
  }

  async function enter3d(preferredLevel) {
    if (!attachGl()) return;
    const levels = await loadCatalog();
    if (S.dimension !== "3d") return;
    const mapParam = new URLSearchParams(location.search).get("map") || "";
    const levelId = [preferredLevel, urlLevel(), S.lastLevel, mapParam].find((id) => id && levels.includes(id)) || levels[0] || "";
    S.host.querySelector(".ms3d-level").value = levelId;
    writeUrl(levelId);
    // Returning to the level last shown keeps its camera instead of the default.
    const camera = levelId === S.lastLevel ? JSON.parse(JSON.stringify(S.camera)) : null;
    if (levelId && levelId !== S.levelId) await selectLevel(levelId);
    if (S.dimension !== "3d") return;
    if (camera) S.camera = camera;
    S.lastLevel = levelId;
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
    if (info) info.textContent = `Error: ${error && error.message ? error.message : error}`;
  }

  function install() {
    const mapView = document.getElementById("map-view");
    if (!mapView || S.switch) return;
    S.dimension = "2d";
    buildHost(mapView);
    buildSwitch(mapView);
    renderLabels();
    window.addEventListener("webui:ui-locale-changed", renderLabels);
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
    if (view.mode) { S.mode = view.mode; renderLegend(); }
    S.lastSignature = "";
  }
  function status() {
    const chunks = [...S.chunks.values()];
    const meshes = [...S.meshes.values()];
    const textures = [...S.textures.values()];
    return {
      level: S.levelId,
      parseWorkers: S.parseWorkers ? S.parseWorkers.workers.length : 0,
      parseMainMs: S.perf.parseMainMs || 0,
      stalls: S.perf.stalls || {},
      slowRenders: S.perf.slowRenders || [],
      uploadsPending: S.uploads ? S.uploads.length : 0,
      queue: S.queue.length,
      fetches: S.fetches,
      chunksPending: chunks.filter((c) => c.state === "pending").length,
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

  window.WebUI.mapScene3d = { open, close, setDimension, setView, status, bench, setResolutionScale, _parseObj: parseObj };
})();
