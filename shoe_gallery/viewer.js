import * as T from "three";
import { TrackballControls } from "./node_modules/three/examples/jsm/controls/TrackballControls.js";

const $ = (s) => document.querySelector(s);
const stage = $("#stage");
const renderer = new T.WebGLRenderer({ antialias: true, alpha: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
stage.append(renderer.domElement);
const scene = new T.Scene();
const camera = new T.OrthographicCamera(-1, 1, 1, -1, 0.01, 10);
camera.position.x = 2;
const controls = new TrackballControls(camera, renderer.domElement);
controls.rotateSpeed = 3;
controls.minZoom = 0.4;
controls.maxZoom = 8;
controls.staticMoving = true;
let current,
  root,
  generation = 0,
  spinning = false,
  side = 0,
  view = "Studio",
  size = 0.25;
const loader = new T.TextureLoader();
const section = { value: false };

// Browser adaptation of DecodePackedNormal and the cloth branch in
// EndfieldCharacterNPRGameLike.shader. Derive a tangent frame from the OBJ UVs.
async function cloth({ maps }) {
  const textures = {};
  await Promise.all(
    Object.entries(maps).map(async ([key, [file]]) => {
      const t = await loader.loadAsync("data/" + file);
      t.wrapS = t.wrapT = T.RepeatWrapping;
      t.anisotropy = 4;
      if (key === "d") t.colorSpace = T.SRGBColorSpace;
      textures[key] = { value: t };
    }),
  );
  return new T.ShaderMaterial({
    uniforms: { ...textures, section },
    side: T.DoubleSide,
    vertexShader: `
      varying vec2 st;
      varying vec3 N,V;
      varying float cut;
      void main(){
        cut=position.x-sign(position.x)*.079;
        st=uv;
        N=normalMatrix*normal;
        V=(modelViewMatrix*vec4(position,1.)).xyz;
        gl_Position=projectionMatrix*vec4(V,1.);
      }`,
    fragmentShader: `
      uniform sampler2D d,n,p;
      uniform bool section;
      varying float cut;
      varying vec2 st;
      varying vec3 N,V;
      void main(){
        vec3 base=texture2D(d,st).rgb;
        vec4 nm=texture2D(n,st);
        vec4 packedMap=${maps.p ? "texture2D(p,st)" : "vec4(0.,.5,1.,.5)"};
        vec2 xy=(vec2(nm.r*nm.a,nm.g)*2.-1.)*.65;
        vec3 m=normalize(N);
        vec3 a=cross(dFdy(V),m), b=cross(m,dFdx(V));
        vec3 t=a*dFdx(st.x)+b*dFdy(st.x);
        vec3 u=a*dFdx(st.y)+b*dFdy(st.y);
        float k=inversesqrt(max(1e-16,max(dot(t,t),dot(u,u))));
        m=normalize(k*(t*xy.x+u*xy.y)+m*sqrt(max(.01,1.-dot(xy,xy))));
        vec3 l=normalize(vec3(-.45,.78,.6));
        float lambert=dot(m,l);
        float metal=min(.03,.35*packedMap.r);
        float spec=clamp(mix(.5,packedMap.g,.35),.42,.62);
        float gloss=clamp(mix(.52,packedMap.a,.35),.52,.76);
        float mask=mix(1.,packedMap.b,.58);
        float key=.48+.42*smoothstep(-.22,.19,lambert)+.37*max(lambert,0.);
        float spot=pow(max(0.,dot(m,normalize(l+vec3(0,0,1)))),exp2(4.+gloss*4.));
        float rim=pow(1.-abs(m.z),3.)*smoothstep(-.4,.6,m.y);
        vec3 color=base*key*mask+mix(vec3(.18),base,metal)*spec*spot+vec3(.095)*rim;
        if(section && cut>0.) discard;
        gl_FragColor=vec4(gl_FrontFacing?color:base*.23,1.);
        #include <colorspace_fragment>
      }`,
  });
}

function interior() {
  return new T.ShaderMaterial({
    side: T.DoubleSide,
    vertexShader: `
      attribute float shade;
      varying float ao;
      varying vec3 coord;
      void main(){
        coord=position; ao=shade;
        gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);
      }`,
    fragmentShader: `
      varying vec3 coord;
      varying float ao;
      void main(){
        vec3 wave=sin(coord*4100.);
        float weave=1.+.12*wave.x*wave.y+.09*wave.z;
        weave*=1.-.5*smoothstep(.68,.82,wave.x*wave.y)*step(.45,ao);
        float stitch=smoothstep(.90,.98,ao)*step(.2,sin((coord.x+coord.y)*1100.));
        gl_FragColor=vec4(vec3(.086,.08,.074)*ao*weave+.09*stitch,1.);
        #include <colorspace_fragment>
      }`,
  });
}

function fittedInterior() {
  return new T.ShaderMaterial({
    uniforms: { section },
    side: T.DoubleSide,
    vertexShader: `
      varying vec3 coord, N;
      varying vec2 surface;
      void main(){
        coord=position;
        N=normalMatrix*normal;
        surface=uv;
        gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);
      }`,
    fragmentShader: `
      uniform bool section;
      varying vec3 coord, N;
      varying vec2 surface;
      void main(){
        vec3 n=normalize(N);
        vec3 l=normalize(vec3(-.4,.65,.8));
        vec3 p=coord*1000.;
        float density=1.-smoothstep(.35,1.3,length(fwidth(p)));
        float grain=sin(5.*(p.x+p.z))*sin(5.*(p.y-p.z));
        float kind=surface.y;
        vec3 base=vec3(.068,.049,.052);
        // Centre seam and paired stitches on the suede heel counter.
        float seam=abs(abs(p.x)-79.);
        if(kind<.5 && p.y>36. && p.z>51.) {
          base*=.52+.48*smoothstep(.15,.85,seam);
          float thread=1.-smoothstep(.17,.48,abs(seam-2.1));
          base+=vec3(.13,.098,.062)*thread*smoothstep(-.45,.2,sin(p.z*1.9));
        }
        if(kind>.5) base=vec3(.043,.033,.035);
        if(kind>1.5) {
          base=vec3(.153,.102,.074);
          vec2 grid=fract(p.xy/3.2)-.5;
          float holes=1.-smoothstep(.09,.18,length(grid));
          base*=1.-.65*holes*max(.28,density);
          base*=.32+.68*smoothstep(-95.,12.,p.y);
        }
        float light=.58+.54*max(0.,dot(n,l));
        float sheen=pow(max(0.,dot(n,normalize(l+vec3(0,0,1)))),14.);
        vec3 color=base*(1.+.15*density*grain)*light+sheen*.026;
        if(section && coord.x>sign(coord.x)*.079) discard;
        gl_FragColor=vec4(color*surface.x,1.);
        #include <colorspace_fragment>
      }`,
  });
}

async function pair(item) {
  const group = new T.Group();
  const materials = await Promise.all(item.parts.map(cloth));
  const lining = item.sides[0].some(([id]) => id === -2) ? fittedInterior() : interior();
  await Promise.all(
    item.sides.map(async (parts, i) => {
      const response = await fetch("data/" + item.id + "-" + i + ".bin");
      if (!response.ok) throw Error(response.status);
      const bytes = await response.arrayBuffer();
      const shoe = new T.Group();
      let offset = 0;
      for (const [id, count] of parts) {
        const stride = id === -1 ? 4 : 8;
        const a = new Float32Array(bytes, offset, count * 3 * stride);
        offset += a.byteLength;
        const data = new T.InterleavedBuffer(a, stride);
        const geo = new T.BufferGeometry();
        function attr(name, length, index) {
          geo.setAttribute(
            name,
            new T.InterleavedBufferAttribute(data, length, index),
          );
        }
        attr("position", 3, 0);
        if (id === -1) attr("shade", 1, 3);
        else {
          attr("normal", 3, 3);
          attr("uv", 2, 6);
        }
        shoe.add(new T.Mesh(geo, id < 0 ? lining : materials[id]));
      }
      shoe.name = String(i);
      group.add(shoe);
    }),
  );
  return group;
}
function dispose(group) {
  const mats = new Set();
  group.traverse((o) => {
    if (o.isMesh) {
      o.geometry.dispose();
      mats.add(o.material);
    }
  });
  for (const m of mats) {
      Object.values(m.uniforms).forEach((t) => t.value.dispose?.());
    m.dispose();
  }
  scene.remove(group);
}
function resize() {
  const w = stage.clientWidth,
    h = stage.clientHeight;
  const scale = size / Math.min(w * 0.76, h * (w < 520 ? 0.49 : 0.6));
  Object.assign(camera, {
    left: (-w * scale) / 2,
    right: (w * scale) / 2,
    top: (h * scale) / 2,
    bottom: (-h * scale) / 2,
  });
  camera.updateProjectionMatrix();
  renderer.setSize(w, h);
  drawn = undefined;
  controls.handleResize();
}
new ResizeObserver(resize).observe(stage);
function toggle(selector, key) {
  document.querySelectorAll("[data-" + selector + "]").forEach((b) => {
    const active = b.dataset[selector] === String(key);
    b.classList.toggle("active", active);
    b.setAttribute("aria-pressed", active);
  });
}
function spin(on) {
  spinning = on;
  $("#spin").classList.toggle("active", on);
  $("#spin").textContent = on ? "Ⅱ   Pause" : "▷   Rotate";
}
function frame(next) {
  view = next;
  section.value = view === "Section";
  spin(false);
  toggle("view", view);
  if (!root) return;
  root.rotation.z = 0;
  const box = new T.Box3();
  for (const shoe of root.children) {
    shoe.visible = side === 2 || shoe.name === String(side);
    if (shoe.visible) box.expandByObject(shoe);
  }
  const center = box.getCenter(new T.Vector3());
  const dims = box.getSize(new T.Vector3());
  size = Math.max(
    dims.x,
    dims.y,
    view === "Profile" || view === "Studio" || section.value ? dims.z : 0,
  );
  camera.zoom = 1;
  controls.target.copy(center);
  camera.position
    .set(
      ...{
        Studio: [1, -0.62, 0.37],
        Profile: [1, 0, 0.001],
        Section: [1, -.18, .45],
        Inside: [0.001, 0, 1],
        Sole: [0.001, 0, -1],
      }[view],
    )
    .normalize()
    .multiplyScalar(2)
    .add(center);
  camera.up.set(
    ...(view === "Inside"
      ? [-1, 0, 0]
      : view === "Sole"
        ? [1, 0, 0]
        : [0, 0, 1]),
  );
  camera.lookAt(center);
  resize();
  controls.update();
}
function zoom(factor) {
  camera.zoom = T.MathUtils.clamp(camera.zoom * factor, 0.4, 8);
  camera.updateProjectionMatrix();
}
$("#plus").onclick = () => zoom(1.25);
$("#minus").onclick = () => zoom(0.8);
$("#reset").onclick = () => frame("Studio");
$("#spin").onclick = () => spin(!spinning);
controls.addEventListener("start", () => spin(false));
document
  .querySelectorAll("[data-view]")
  .forEach((b) => (b.onclick = () => frame(b.dataset.view)));
document.querySelectorAll("[data-side]").forEach(
  (b) =>
    (b.onclick = () => {
      side = Number(b.dataset.side);
      toggle("side", side);
      frame(view);
    }),
);
$("#info").onclick = () => $("dialog").showModal();
$("#close").onclick = () => $("dialog").close();
let last = 0,
  drawn;
const projection = new T.Matrix4(),
  pose = new T.Matrix4();
renderer.setAnimationLoop((now) => {
  if (spinning && root) {
    const axis = new T.Vector3(0, 0, 1);
    const angle = Math.min(50, now - last) * 0.00065;
    camera.position
      .sub(controls.target)
      .applyAxisAngle(axis, angle)
      .add(controls.target);
    camera.up.applyAxisAngle(axis, angle);
  }
  last = now;
  controls.update();
  camera.updateMatrixWorld();
  if (
    drawn === root &&
    projection.equals(camera.projectionMatrix) &&
    pose.equals(camera.matrixWorld)
  )
    return;
  drawn = root;
  projection.copy(camera.projectionMatrix);
  pose.copy(camera.matrixWorld);
  $("#shadow").style.opacity = root
    ? Math.min(
        1,
        2 *
          (1 -
            Math.abs(
              camera.position.clone().sub(controls.target).normalize().z,
            )),
      )
    : 0;
  renderer.render(scene, camera);
});

const catalog = await fetch("data/catalog.json").then((r) => r.json());
function name(item) {
  return item.name + ({ endminm: " (M)", endminf: " (F)" }[item.id] || "");
}
async function select(item) {
  const token = ++generation;
  current = item;
  $('[data-view="Section"]').style.display = item.sides?.[0].some(([id]) => id === -2) ? "flex" : "none";
  spin(false);
  if (root) dispose(root);
  root = null;
  history.replaceState(null, "", "#" + item.id);
  $("h1").textContent = name(item);
  $("#number").textContent = "OPERATOR  /  " + item.key.split("_")[1];
  $("#source").textContent = item.parts
    .map((p) => p.mesh + " · " + p.maps.d[1])
    .join(" / ");
  $("nav")
    .querySelectorAll("button")
    .forEach((b) => b.classList.toggle("active", b.id === item.id));
  $("#status").textContent = item.status || "Loading model…";
  document
    .querySelectorAll("#tools button,footer button,#side button")
    .forEach((b) => (b.disabled = !!item.status));
  if (item.status) return;
  try {
    const model = await pair(item);
    if (token !== generation) {
      dispose(model);
      return;
    }
    root = model;
    scene.add(root);
    frame("Studio");
    $("#status").textContent = "";
  } catch (e) {
    console.error(e);
    $("#status").textContent = "Model unavailable. Check the local export.";
  }
}
function list() {
  const filtered = catalog.filter((i) =>
    name(i).toLowerCase().includes($("#find").value.trim().toLowerCase()),
  );
  $("#count").textContent = filtered.length;
  $("nav").replaceChildren(
    ...filtered.map((item) => {
      const b = document.createElement("button");
      b.id = item.id;
      b.classList.toggle("active", item === current);
      if (item.portrait) {
        const img = new Image();
        img.loading = "lazy";
        img.src = "data/" + item.key + ".png";
        img.alt = "";
        b.append(img);
      }
      b.append(name(item) + (item.status ? " · N/A" : ""));
      b.onclick = () => select(item);
      return b;
    }),
  );
  if (!filtered.length) $("nav").textContent = "No matching operators";
}
$("#find").oninput = list;
list();
toggle("side", side);
await select(
  catalog.find((i) => i.id === location.hash.slice(1)) || catalog[1],
);
$("#" + current.id).scrollIntoView({ block: "nearest", inline: "nearest" });
