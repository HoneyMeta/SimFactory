// Look of the 3D scenes (7.1): sky, ground, light, environment reflections, floor texture, soft contact shadows and beveled boxes.
// Shared by the factory scene (scene.ts) and the training-cell preview (panels/cell/CellPreview.vue). No image files: everything is generated.
// Quality "low" (client settings, vf_quality) leaves out the environment map, the shadows and the bevels.
import * as THREE from 'three';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { RoundedBoxGeometry } from 'three/examples/jsm/geometries/RoundedBoxGeometry.js';

export const lowQuality = () => { try { return localStorage.getItem('vf_quality') === 'low'; } catch { return false; } };

/** Paint of the machines: matte white and cool gray bodies, graphite details, honey amber and cobalt accents (same palette as the illustrations). */
export const PAINT = { white: 0xf4f6f9, shell: 0xe2e8ef, grey: 0xb7c1cd, steel: 0x8f9cab, dark: 0x39434f, black: 0x20272f, amber: 0xe8a12c, cobalt: 0x1f63cc, teal: 0x17a08f, glass: 0x14283c, screen: 0x0d2a4d };

/** Horizon color: fog, far ground and the lower sky share it, so the ground has no visible end. */
const HORIZON = 0xe8eef6, ZENITH = 0xbfd3ec;
/** Objects on this layer are drawn but never picked or outlined (contact shadows); see FactoryScene.draw(). */
export const FX_LAYER = 1;

const SKY_V = 'varying vec3 d; void main() { d = position; vec4 p = projectionMatrix * mat4(mat3(modelViewMatrix)) * vec4(position, 1.0); gl_Position = p.xyww; }';
const SKY_F = `uniform vec3 lo; uniform vec3 hi; varying vec3 d;
void main() { float h = clamp(normalize(d).y, 0.0, 1.0); gl_FragColor = vec4(mix(lo, hi, pow(smoothstep(0.0, 0.85, h), 0.8)), 1.0);
#include <colorspace_fragment>
}`;

export function addSky(scene: THREE.Scene) {
  const m = new THREE.Mesh(new THREE.SphereGeometry(1, 24, 12), new THREE.ShaderMaterial({ vertexShader: SKY_V, fragmentShader: SKY_F, side: THREE.BackSide, depthWrite: false, toneMapped: false,
    uniforms: { lo: { value: new THREE.Color(HORIZON) }, hi: { value: new THREE.Color(ZENITH) } } }));
  m.frustumCulled = false; m.renderOrder = -100; m.raycast = () => {}; scene.add(m);
  scene.background = new THREE.Color(HORIZON);
  return m;
}

/** Renderer settings + image-based light + sun. The caller fits the shadow box with fitShadow(). */
export function addLight(renderer: THREE.WebGLRenderer, scene: THREE.Scene, low = lowQuality()) {
  renderer.toneMapping = THREE.NeutralToneMapping; renderer.toneMappingExposure = 1.0;
  if (!low) {
    const gen = new THREE.PMREMGenerator(renderer), room = new RoomEnvironment();
    scene.environment = gen.fromScene(room, 0.05).texture; scene.environmentIntensity = 0.42;
    room.traverse((o: any) => { o.geometry?.dispose?.(); o.material?.dispose?.(); }); gen.dispose();
  }
  scene.add(new THREE.HemisphereLight(0xffffff, 0xc3cedb, low ? 2.5 : 0.72));
  const sun = new THREE.DirectionalLight(0xfffaf3, low ? 1.9 : 2.0);
  sun.position.set(-46, 88, 52); sun.castShadow = !low; sun.shadow.mapSize.set(4096, 4096); sun.shadow.bias = -0.0003; sun.shadow.normalBias = 0.04; sun.shadow.radius = 3.5; sun.shadow.intensity = 0.72;
  scene.add(sun, sun.target);
  return sun;
}

/** Shadow camera around a floor of w x d meters: a tight box gives crisp shadows in small cells and covers large halls. */
export function fitShadow(sun: THREE.DirectionalLight, w: number, d: number) {
  const r = Math.hypot(w, d) / 2 + 4, k = Math.max(1, r / 60);
  sun.position.set(-46 * k, 88 * k, 52 * k);
  Object.assign(sun.shadow.camera, { left: -r, right: r, top: r * 0.86, bottom: -r * 0.86, near: 1, far: 260 * k + r });
  sun.shadow.camera.updateProjectionMatrix();
}

/** Ground around the building: receives its shadow and fades into the horizon. */
export function addGround(scene: THREE.Scene, y = -0.06) {
  const m = new THREE.Mesh(new THREE.CircleGeometry(880, 48), new THREE.MeshStandardMaterial({ color: 0xc9d6e6, roughness: 1, envMapIntensity: 0.4 }));
  m.rotation.x = -Math.PI / 2; m.position.y = y; m.receiveShadow = true; scene.add(m);
  return m;
}

/** Light epoxy floor: 1 m lines, 6 m joints, faint cloudiness. One tile covers 6 x 6 m. */
export function floorTexture() {
  const c = document.createElement('canvas'); c.width = c.height = 768;
  const g = c.getContext('2d')!, n = 768;
  g.fillStyle = '#e4e9f0'; g.fillRect(0, 0, n, n);
  for (let i = 0; i < 46; i++) {
    const x = Math.random() * n, y = Math.random() * n, r = 60 + Math.random() * 130, a = 0.015 + Math.random() * 0.025, col = Math.random() < 0.5 ? '255,255,255' : '176,190,208';
    for (const [dx, dy] of [[0, 0], [n, 0], [-n, 0], [0, n], [0, -n]]) {       // wraps around, so the tiles have no seams
      const q = g.createRadialGradient(x + dx, y + dy, 0, x + dx, y + dy, r); q.addColorStop(0, `rgba(${col},${a * 2})`); q.addColorStop(1, `rgba(${col},0)`);
      g.fillStyle = q; g.fillRect(x + dx - r, y + dy - r, r * 2, r * 2);
    }
  }
  g.strokeStyle = 'rgba(52,84,136,.16)'; g.lineWidth = 1.5;
  for (let k = 1; k < 6; k++) { const p = k * n / 6; g.beginPath(); g.moveTo(p, 0); g.lineTo(p, n); g.moveTo(0, p); g.lineTo(n, p); g.stroke(); }
  g.strokeStyle = 'rgba(44,74,124,.34)'; g.lineWidth = 3; g.strokeRect(0, 0, n, n);
  const t = new THREE.CanvasTexture(c); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; return t;
}

let _soft: THREE.CanvasTexture | null = null;
const contactMats = new Map<number, THREE.MeshBasicMaterial>();
/** Soft dark patch under a machine (ambient occlusion on the floor). Drawn on FX_LAYER. */
export function contactShadow(L: number, W: number, opacity = 0.34) {
  if (!_soft) {
    const c = document.createElement('canvas'); c.width = c.height = 128; const g = c.getContext('2d')!;
    g.shadowColor = '#16263f'; g.shadowBlur = 26; g.shadowOffsetX = 400; g.fillStyle = '#16263f'; g.fillRect(-400 + 30, 30, 68, 68);
    _soft = new THREE.CanvasTexture(c);
  }
  let m = contactMats.get(opacity);
  if (!m) { m = new THREE.MeshBasicMaterial({ map: _soft, transparent: true, opacity, depthWrite: false, toneMapped: false }); contactMats.set(opacity, m); }
  const pad = Math.min(2.2, 0.5 + Math.min(L, W) * 0.35), q = new THREE.Mesh(new THREE.PlaneGeometry((L + pad) * 1.28, (W + pad) * 1.28), m);
  q.rotation.x = -Math.PI / 2; q.position.y = 0.035; q.renderOrder = 1; q.layers.set(FX_LAYER); return q;
}

const geos = new Map<string, THREE.BufferGeometry>();
/** Box geometry with a small bevel that catches the light; thin parts stay plain. Equal sizes share one geometry. */
export function boxGeo(w: number, h: number, d: number): THREE.BufferGeometry {
  const s = Math.min(w, h, d), k = w.toFixed(3) + '/' + h.toFixed(3) + '/' + d.toFixed(3);
  let g = geos.get(k);
  if (!g) { g = s < 0.22 || lowQuality() ? new THREE.BoxGeometry(w, h, d) : new RoundedBoxGeometry(w, h, d, 1, Math.min(0.09, s * 0.16)); geos.set(k, g); if (geos.size > 600) geos.delete(geos.keys().next().value!); }
  return g;
}
