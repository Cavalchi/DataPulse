/* ══════════════════════════════════════════════════════════════
   DataPulse: the path of the data in 3D
   Cubes are rows. The original copy is a messy pile with the problems
   mixed in; cleaning drops repeated and suspicious cubes into trays
   and stacks the good ones; the results are built from those.
   ══════════════════════════════════════════════════════════════ */
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { CSS2DRenderer, CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";

const LAYERS = ["source", "bronze", "silver", "gold"];
const PILE = { side: 5, floors: 3, size: 0.34, pitch: 0.375 };
const PILE_CUBES = PILE.side ** 2 * PILE.floors;
const BASE = { size: 2.5, height: 0.16 };
const TRAY = { size: 1.25, forward: 2.35 };
const STAGE_HEIGHT = { overview: [220, 368], phone: [360, 640], path: [320, 900] }; // pixels, smallest and largest
const CUBES_PER_UNIT = 1.9; // cubes travelling per unit of track
const SECONDS_PER_TRIP = 7;

/** How many of `cubes` stand for `part` of `total`: real proportion, but a problem never disappears */
export function cubeShare(part, total, cubes) {
  return part > 0 && total > 0 ? Math.min(cubes, Math.max(1, Math.round((part / total) * cubes))) : 0;
}

/** One lane per dataset; results sit near the datasets that feed them */
export function layoutNodes(nodes, links, phone) {
  const feeders = new Map(nodes.map(n => [n.id, []]));
  links.forEach(l => feeders.get(l.target).push(l.source));
  const lane = new Map();
  nodes.filter(n => n.layer === "source").forEach((n, i) => lane.set(n.id, i));
  const laneOf = id => {
    if (!lane.has(id)) {
      const from = feeders.get(id).map(laneOf);
      lane.set(id, from.length ? from.reduce((a, b) => a + b, 0) / from.length : 0);
    }
    return lane.get(id);
  };
  nodes.forEach(n => laneOf(n.id));

  const columns = LAYERS.map(layer => nodes.filter(n => n.layer === layer).sort((a, b) => lane.get(a.id) - lane.get(b.id)));
  const widest = Math.max(...columns.map(c => c.length));
  const stageGap = phone ? Math.max(5.4, widest * 3) : widest > 1 ? 9 : 6;
  const laneGap = phone ? 3.6 : 4.4;
  const positions = new Map();
  columns.forEach((column, stage) => column.forEach((n, i) => {
    const along = stage * stageGap, across = (i - (column.length - 1) / 2) * laneGap;
    positions.set(n.id, phone ? new THREE.Vector3(across, 0, along) : new THREE.Vector3(along, 0, across));
  }));
  return positions;
}

/** Same sequence every time, so the pile does not jump when the page refreshes */
function seededRandom(seed) {
  return () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
}

export function createLineageView(container, data, { t, format, color, icon, phone = false, overview = false, example = false, onSelect }) {
  const colors = {
    paper: new THREE.Color(color("--color-key-face")), line: new THREE.Color(color("--color-rule-2")),
    rows: new THREE.Color(color("--color-accent")), glass: new THREE.Color(color("--color-glyph-2")),
    duplicate: new THREE.Color(color("--color-duplicate")), suspicious: new THREE.Color(color("--color-suspicious")),
    deep: new THREE.Color(color("--color-accent-deep")),
  };
  const lanes = Math.max(...LAYERS.map(layer => data.nodes.filter(n => n.layer === layer).length));

  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.domElement.setAttribute("role", "img");
  renderer.domElement.setAttribute("aria-label", t(example ? "lin.example" : "lin.scene"));
  const labels = new CSS2DRenderer();
  labels.domElement.className = "stage__labels";
  container.append(renderer.domElement, labels.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, -200, 400);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enablePan = controls.enableZoom = false; // the wheel keeps scrolling the page; zoom has buttons
  controls.enableDamping = true;
  controls.minPolarAngle = 0.3;
  controls.maxPolarAngle = 1.35;
  renderer.domElement.style.touchAction = "pan-y"; // a vertical swipe scrolls the page, a horizontal one rotates

  const nodes = new Map(data.nodes.map(n => [n.id, n]));
  const positions = layoutNodes(data.nodes, data.links, phone);
  const area = new THREE.Box3().setFromPoints([...positions.values()]);
  const clickable = [];
  const labelOf = new Map();
  const cubeGeometry = new RoundedBoxGeometry(1, 1, 1, 2, 0.12);
  const cubeMaterial = new THREE.MeshStandardMaterial({ roughness: 0.55 });

  // ── Light and ground ────────────────────────────────────────
  scene.add(new THREE.HemisphereLight(0xffffff, 0xc9d4ea, 2));
  const center = area.getCenter(new THREE.Vector3());
  const reach = area.getSize(new THREE.Vector3()).length() / 2 + 6;
  const sun = new THREE.DirectionalLight(0xffffff, 1.9);
  sun.position.copy(center).add(new THREE.Vector3(-0.5, 1.3, 0.55).multiplyScalar(reach * 1.5));
  sun.target.position.copy(center);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  sun.shadow.radius = 5;
  sun.shadow.normalBias = 0.03;
  Object.assign(sun.shadow.camera, { left: -reach, right: reach, top: reach, bottom: -reach, near: 0.1, far: reach * 4 });
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(reach * 6, reach * 6), new THREE.ShadowMaterial({ color: colors.deep, opacity: 0.22 }));
  ground.rotation.x = -Math.PI / 2;
  ground.position.copy(center);
  ground.receiveShadow = true;
  scene.add(sun, sun.target, ground);

  // ── Steps ───────────────────────────────────────────────────
  const build = { source: buildSheets, bronze: buildMessyPile, silver: buildTidyPile, gold: buildResult };
  const trayAt = (node, kind) => {
    const at = positions.get(node.id).clone();
    // Repeated rows leave on the way in, suspicious ones on the way out
    const side = kind === "duplicate" ? -1 : 1;
    const [x, z] = lanes > 1 ? [2.75, 1.5] : [2.2, TRAY.forward]; // with several lanes, beside the pile so the next lane does not hide it
    return phone ? at.add(new THREE.Vector3(3.1, 0, side * 1.35)) : at.add( // names sit on the left, trays on the right
      new THREE.Vector3(side * x, 0, z));
  };
  for (const node of data.nodes) {
    const group = build[node.layer](node);
    group.position.copy(positions.get(node.id));
    if (phone && lanes === 1) group.rotation.y = 0.4; // seen from the front, a turned block still looks solid
    addClickable(group, node);
    if (node.layer !== "silver") continue;
    for (const [kind, rows] of [["duplicate", node.duplicates], ["suspicious", node.suspicious]]) {
      if (!rows || (phone && lanes > 1)) continue;
      const tray = buildTray(cubeShare(rows, node.rows + node.duplicates, 9), colors[kind]);
      tray.position.copy(trayAt(node, kind));
      addClickable(tray, node);
      const text = overview ? t(`lin.${kind}`) : format(rows);
      addLabel(text, tray.position, [0, 0, 1.15], { title: `${t(`lin.${kind}`)}: ${format(rows)}`, node });
    }
  }

  // ── Names ───────────────────────────────────────────────────
  for (const layer of LAYERS) {
    const column = data.nodes.filter(n => n.layer === layer);
    if (!column.length) continue;
    const front = column.map(n => positions.get(n.id)).reduce((a, b) => (b.z > a.z ? b : a));
    const title = phone
      ? addLabel(t(`lin.${layer}`), front.clone().setX(lanes > 1 ? center.x : front.x), lanes > 1 ? [0, 0, -4.2] : [-1.8, 0.5, 0], { strong: true, align: lanes > 1 ? 0.5 : 1, node: column.length === 1 ? column[0] : null })
      : addLabel(t(`lin.${layer}`), front, [0, 0, 2.05], { strong: true, node: column.length === 1 ? column[0] : null });
    if (overview && column.length === 1) labelOf.set(column[0].id, title);
    if (overview || phone || (layer !== "source" && layer !== "gold")) continue;
    for (const node of column) {
      const side = layer === "source" ? -1 : 1;
      labelOf.set(node.id, addLabel(node.name, positions.get(node.id), [side * 1.5, 0.4, 0], { node, align: side < 0 ? 1 : 0 }));
    }
  }

  // ── Rows on the move ────────────────────────────────────────
  const travellers = [];
  for (const link of data.links) {
    const from = nodes.get(link.source), to = nodes.get(link.target);
    const total = from.rows;
    const mixed = to.layer !== "gold";
    const path = route(positions.get(from.id), positions.get(to.id));
    const count = Math.max(5, Math.round(path.getLength() * CUBES_PER_UNIT));
    const duplicate = mixed ? cubeShare(from.duplicates, total, count) : 0;
    const suspicious = mixed ? cubeShare(from.suspicious, total, count) : 0;
    send(path, count, i => (i < duplicate ? "duplicate" : i < duplicate + suspicious ? "suspicious" : "rows"));
  }
  for (const node of data.nodes.filter(n => n.layer === "silver" && !(phone && lanes > 1))) {
    for (const kind of ["duplicate", "suspicious"]) {
      const rows = kind === "duplicate" ? node.duplicates : node.suspicious;
      if (rows) send(route(positions.get(node.id), trayAt(node, kind), 0.5), cubeShare(rows, node.rows, 5), () => kind);
    }
  }
  const moving = new THREE.InstancedMesh(cubeGeometry, cubeMaterial, travellers.length);
  moving.castShadow = true;
  moving.frustumCulled = false;
  travellers.forEach((cube, i) => moving.setColorAt(i, colors[cube.kind]));
  scene.add(moving);

  // ── Buttons ─────────────────────────────────────────────────
  let paused = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const bar = element("div", "stage__controls");
  const pause = control("", "", () => { paused = !paused; paintPause(); });
  const paintPause = () => { name(pause, paused ? "play" : "pause", t(paused ? "lin.play" : "lin.pause")); };
  paintPause();
  bar.append(pause);
  if (!overview) bar.append(control("plus", t("lin.zoomIn"), () => zoom(1.25)), control("minus", t("lin.zoomOut"), () => zoom(0.8)), control("frame", t("lin.reset"), frameScene));
  container.append(bar);

  // A click selects; a drag only rotates
  const raycaster = new THREE.Raycaster();
  let pressed = null;
  const nodeAt = e => {
    const box = renderer.domElement.getBoundingClientRect();
    raycaster.setFromCamera(new THREE.Vector2(((e.clientX - box.left) / box.width) * 2 - 1, 1 - ((e.clientY - box.top) / box.height) * 2), camera);
    const hit = raycaster.intersectObjects(clickable)[0];
    return hit && !example ? hit.object.userData.node : null;
  };
  renderer.domElement.addEventListener("pointerdown", e => { pressed = e; });
  renderer.domElement.addEventListener("pointermove", e => { if (!e.buttons) renderer.domElement.style.cursor = nodeAt(e) ? "pointer" : "grab"; });
  renderer.domElement.addEventListener("click", e => {
    if (pressed && Math.hypot(e.clientX - pressed.clientX, e.clientY - pressed.clientY) <= 5) select(nodeAt(e));
  });

  const resizer = new ResizeObserver(resize);
  resizer.observe(container);
  resize();

  // ── Animation, only while the scene is on screen ────────────
  let time = 0, last = performance.now();
  const watcher = new IntersectionObserver(([entry]) => renderer.setAnimationLoop(entry.isIntersecting ? draw : null));
  watcher.observe(container);
  draw(last);

  return {
    dispose() {
      renderer.setAnimationLoop(null);
      resizer.disconnect();
      watcher.disconnect();
      controls.dispose();
      scene.traverse(part => {
        part.geometry?.dispose();
        part.material?.map?.dispose();
        part.material?.dispose();
        if (part.isInstancedMesh) part.dispose();
      });
      sun.shadow.map?.dispose();
      renderer.dispose();
      renderer.forceContextLoss();
      container.replaceChildren();
      container.style.height = "";
    },
  };

  function draw(now) {
    const delta = Math.min((now - last) / 1000, 0.1);
    last = now;
    if (!paused) time += delta;
    moveCubes(moving, travellers, time);
    controls.update();
    renderer.render(scene, camera);
    labels.render(scene, camera);
  }

  function select(node) {
    labelOf.forEach((label, id) => label.classList.toggle("stage__label--selected", id === node?.id));
    onSelect(node);
  }

  // ── Objects ─────────────────────────────────────────────────
  function box(width, height, depth, material, radius = 0.06) {
    const mesh = new THREE.Mesh(new RoundedBoxGeometry(width, height, depth, 3, radius), material);
    mesh.castShadow = mesh.receiveShadow = true;
    return mesh;
  }
  function paperMaterial() { return new THREE.MeshStandardMaterial({ color: colors.paper, roughness: 0.9 }); }

  function buildBase(size = BASE.size) {
    const group = new THREE.Group();
    const slab = box(size, BASE.height, size, paperMaterial());
    slab.position.y = BASE.height / 2;
    group.add(slab);
    return group;
  }

  /** A stack of spreadsheets */
  function buildSheets(node) {
    const group = new THREE.Group();
    const random = seededRandom(7);
    for (let i = 0; i < 5; i++) {
      const sheet = box(1.9, 0.07, 2.3, paperMaterial(), 0.02);
      sheet.position.y = 0.05 + i * 0.12;
      sheet.rotation.y = i === 4 ? 0 : (random() - 0.5) * 0.16;
      group.add(sheet);
    }
    const page = new THREE.Mesh(new THREE.PlaneGeometry(1.78, 2.18), new THREE.MeshStandardMaterial({ map: sheetTexture(node), roughness: 0.9 }));
    page.rotation.x = -Math.PI / 2;
    page.position.y = 0.57;
    page.receiveShadow = true;
    group.add(page);
    return group;
  }

  /** Spreadsheet cells, with the problem ones painted */
  function sheetTexture(node) {
    const canvas = Object.assign(document.createElement("canvas"), { width: 356, height: 436 });
    const ctx = canvas.getContext("2d");
    const css = c => `#${c.getHexString()}`;
    ctx.fillStyle = css(colors.paper);
    ctx.fillRect(0, 0, 356, 436);
    const marks = { "2,3": node.duplicates ? "duplicate" : "", "1,6": node.suspicious ? "suspicious" : "" };
    for (let row = 0; row < 9; row++) {
      for (let col = 0; col < 4; col++) {
        const mark = marks[`${col},${row}`];
        ctx.fillStyle = css(row === 0 ? colors.rows : mark ? colors[mark] : colors.line);
        ctx.fillRect(18 + col * 82, 18 + row * 45, 72, row === 0 || mark ? 32 : 14);
      }
    }
    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = 8;
    return texture;
  }

  function buildGlass(height) {
    const width = PILE.side * PILE.pitch + 0.14;
    const geometry = new THREE.BoxGeometry(width, height, width);
    const group = new THREE.Group();
    group.add(
      new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ color: colors.glass, transparent: true, opacity: 0.12, depthWrite: false })),
      new THREE.LineSegments(new THREE.EdgesGeometry(geometry), new THREE.LineBasicMaterial({ color: colors.glass })));
    group.position.y = BASE.height + height / 2;
    return group;
  }

  /** place(i) → {x, y, z, spin, kind}; x, y and z count cubes */
  function buildCubes(count, place) {
    const mesh = new THREE.InstancedMesh(cubeGeometry, cubeMaterial, count);
    const dummy = new THREE.Object3D();
    for (let i = 0; i < count; i++) {
      const { x, y, z, spin, kind } = place(i);
      dummy.position.set((x - (PILE.side - 1) / 2) * PILE.pitch, BASE.height + (y + 0.5) * PILE.pitch, (z - (PILE.side - 1) / 2) * PILE.pitch);
      dummy.rotation.set(spin * 0.7, spin, spin * 0.4);
      dummy.scale.setScalar(PILE.size);
      dummy.updateMatrix();
      mesh.setMatrixAt(i, dummy.matrix);
      mesh.setColorAt(i, kind);
    }
    mesh.castShadow = mesh.receiveShadow = true;
    return mesh;
  }
  function slot(i) { return { x: i % PILE.side, z: Math.floor(i / PILE.side) % PILE.side, y: Math.floor(i / PILE.side ** 2) }; }

  function buildMessyPile(node) {
    const group = buildBase();
    const random = seededRandom(41);
    const duplicate = cubeShare(node.duplicates, node.rows, PILE_CUBES), suspicious = cubeShare(node.suspicious, node.rows, PILE_CUBES);
    // Problems sit on the top floor, where they can be seen
    const order = Array.from({ length: PILE_CUBES }, (_, i) => i).sort((a, b) => slot(b).y - slot(a).y || (a * 7) % 25 - (b * 7) % 25);
    const kinds = new Map(order.map((i, rank) => [i, rank < duplicate ? colors.duplicate : rank < duplicate + suspicious ? colors.suspicious : colors.rows]));
    group.add(buildCubes(PILE_CUBES, i => {
      const at = slot(i);
      return { x: at.x + (random() - 0.5) * 0.35, z: at.z + (random() - 0.5) * 0.35, y: at.y * 0.95 + random() * 0.3, spin: (random() - 0.5) * 1.5, kind: kinds.get(i) };
    }), buildGlass(1.5));
    return group;
  }

  function buildTidyPile(node) {
    const group = buildBase();
    const total = node.rows + (node.duplicates || 0);
    const gone = cubeShare(node.duplicates, total, PILE_CUBES) + cubeShare(node.suspicious, total, PILE_CUBES);
    group.add(buildCubes(Math.max(1, PILE_CUBES - gone), i => ({ ...slot(i), spin: 0, kind: colors.rows })), buildGlass(1.5));
    return group;
  }

  function buildResult() {
    const group = buildBase();
    [0.6, 1.05, 1.6].forEach((height, i) => {
      const bar = box(0.5, height, 0.9, new THREE.MeshStandardMaterial({ color: colors.deep, roughness: 0.5 }));
      bar.position.set((i - 1) * 0.68, BASE.height + height / 2, 0);
      group.add(bar);
    });
    return group;
  }

  function buildTray(count, kind) {
    const group = buildBase(TRAY.size);
    const mesh = new THREE.InstancedMesh(cubeGeometry, cubeMaterial, count);
    const dummy = new THREE.Object3D();
    for (let i = 0; i < count; i++) {
      const column = count === 1 ? 0 : (i % 3) - 1, row = count <= 3 ? 0 : Math.floor(i / 3) - 1;
      dummy.position.set(column * 0.37, BASE.height + PILE.size / 2, row * 0.37);
      dummy.scale.setScalar(PILE.size);
      dummy.updateMatrix();
      mesh.setMatrixAt(i, dummy.matrix);
      mesh.setColorAt(i, kind);
    }
    mesh.castShadow = true;
    group.add(mesh);
    return group;
  }

  /** A track on the ground between two steps */
  function route(from, to, reachScale = 1) {
    const direction = to.clone().sub(from);
    const gap = BASE.size / 2 + 0.1;
    const forward = phone ? new THREE.Vector3(0, 0, 1) : new THREE.Vector3(1, 0, 0);
    const curved = reachScale === 1;
    const out = curved ? forward : direction.clone().normalize();
    const start = from.clone().addScaledVector(out, gap), end = to.clone().addScaledVector(out, curved ? -gap : -TRAY.size / 2);
    const bend = start.distanceTo(end) * 0.45;
    const path = new THREE.CubicBezierCurve3(start, start.clone().addScaledVector(out, bend), end.clone().addScaledVector(out, -bend), end);
    const track = new THREE.Mesh(new THREE.TubeGeometry(path, 32, 0.045, 6), new THREE.MeshStandardMaterial({ color: colors.line, roughness: 1 }));
    track.position.y = 0.04;
    track.receiveShadow = true;
    scene.add(track);
    return path;
  }
  function send(path, count, kindOf) {
    // Spread the few problem cubes along the line instead of sending them together
    const step = [5, 3, 2, 1].find(n => count % n || n === 1 || count === 1);
    for (let i = 0; i < count; i++) travellers.push({ path, kind: kindOf((i * step) % count), offset: i / count });
  }

  // ── Labels and controls ─────────────────────────────────────
  function addClickable(group, node) {
    group.traverse(part => { part.userData.node = node; });
    scene.add(group);
    clickable.push(group);
  }
  function addLabel(text, base, [x, y, z], { strong = false, node = null, title = "", align = 0.5 } = {}) {
    if (example) node = title = null; // an example has nothing to open
    const el = element(node ? "button" : "span", `stage__label${strong ? " stage__label--strong" : ""}`);
    el.textContent = text;
    if (node) { el.type = "button"; el.addEventListener("click", () => select(node)); }
    if (title) { el.title = title; el.setAttribute("aria-label", title); }
    const label = new CSS2DObject(el);
    label.center.set(align, 0.5);
    label.position.set(base.x + x, base.y + y, base.z + z);
    scene.add(label);
    return el;
  }
  function element(tag, className) { return Object.assign(document.createElement(tag), { className }); }
  function name(button, iconName, label) {
    button.innerHTML = icon(iconName);
    button.title = label;
    button.setAttribute("aria-label", label);
  }
  function control(iconName, label, onClick) {
    const button = element("button", "icon-button");
    button.type = "button";
    if (iconName) name(button, iconName, label);
    button.addEventListener("click", onClick);
    return button;
  }

  // ── Camera ──────────────────────────────────────────────────
  function zoom(factor) {
    camera.zoom = THREE.MathUtils.clamp(camera.zoom * factor, 0.6, 4);
    camera.updateProjectionMatrix();
  }
  function resize() {
    if (container.clientWidth && container.clientHeight) frameScene();
  }
  /** Fits the steps, with a margin in pixels for the names around them */
  function frameScene() {
    const width = container.clientWidth;
    const names = THREE.MathUtils.clamp(width * 0.16, 130, 192); // room for the names on each side
    if (!phone && !overview) container.style.setProperty("--stage-name", `${names - 16}px`);
    const margin = phone ? { left: lanes > 1 ? 12 : 96, right: 12, top: lanes > 1 ? 72 : 24, bottom: 16 }
      : overview ? { left: 48, right: 48, top: 8, bottom: 16 } : { left: names, right: names, top: 40, bottom: 32 };
    const room = width - margin.left - margin.right;
    const direction = (phone ? new THREE.Vector3(0, 1, 0.95) : new THREE.Vector3(-0.14, lanes > 1 ? 0.85 : 0.62, 1)).normalize();
    camera.zoom = 1;
    camera.position.copy(center).addScaledVector(direction, 60);
    camera.lookAt(center);
    camera.updateMatrixWorld();

    const { min, max } = area;
    const half = BASE.size / 2, front = phone ? half : lanes > 1 ? 2.3 : TRAY.forward + 1.3, right = phone && lanes === 1 ? 4.1 : half;
    const seen = new THREE.Box2();
    for (const x of [min.x - half, max.x + right]) for (const y of [0, 1.9]) for (const z of [min.z - half, max.z + front]) {
      const p = new THREE.Vector3(x, y, z).applyMatrix4(camera.matrixWorldInverse);
      seen.expandByPoint(new THREE.Vector2(p.x, p.y));
    }
    const size = seen.getSize(new THREE.Vector2()), middle = seen.getCenter(new THREE.Vector2());
    if (!(overview && phone)) {
      const ideal = (size.y / size.x) * room + margin.top + margin.bottom;
      container.style.height = `${Math.round(THREE.MathUtils.clamp(ideal, ...STAGE_HEIGHT[phone ? "phone" : overview ? "overview" : "path"]))}px`;
    }
    const height = container.clientHeight;
    renderer.setSize(width, height);
    labels.setSize(width, height);
    const unit = Math.max(size.x / room, size.y / (height - margin.top - margin.bottom)); // world size of a pixel
    Object.assign(camera, { left: (-width / 2) * unit, right: (width / 2) * unit, top: (height / 2) * unit, bottom: (-height / 2) * unit });
    const across = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 0), up = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 1);
    controls.target.copy(center).addScaledVector(across, middle.x + ((margin.right - margin.left) / 2) * unit).addScaledVector(up, middle.y + ((margin.top - margin.bottom) / 2) * unit);
    camera.position.copy(controls.target).addScaledVector(direction, 60);
    camera.updateProjectionMatrix();
    controls.update();
  }
}

const dummy = new THREE.Object3D();
function moveCubes(mesh, travellers, time) {
  travellers.forEach(({ path, offset }, i) => {
    const progress = (time / SECONDS_PER_TRIP + offset) % 1;
    path.getPoint(progress, dummy.position);
    dummy.position.y += 0.17;
    // They grow when leaving a step and shrink when arriving
    dummy.scale.setScalar(0.22 * Math.min(1, progress * 12, (1 - progress) * 12) + 0.0001);
    dummy.updateMatrix();
    mesh.setMatrixAt(i, dummy.matrix);
  });
  mesh.instanceMatrix.needsUpdate = true;
}
