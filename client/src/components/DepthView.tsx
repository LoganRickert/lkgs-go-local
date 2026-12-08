import { useEffect, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { Layer } from "../api";
import { TILE_HEIGHT, TILE_WIDTH } from "../frame";
import { paintFrame } from "../project";
import { gradeRect, type Grade } from "../grade";
import { drawLayerBox, drawLayerText, layerFont, layersInDepthOrder, loadLayerFonts } from "../layerDraw";

type Props = {
  image: HTMLImageElement | null;
  depth: HTMLImageElement | null;
  fitMode: "cover" | "width";
  panX: number;
  panY: number;
  zoom: number;
  focus: number;
  showFocus: boolean;
  depthScale: number;
  depthEdge: "" | "black" | "background";
  stereoPack?: "" | "lr" | "tb";
  stereoEye?: "" | "lr" | "rl";
  viewRoll?: number;
  grade: Grade;
  layers: Layer[];
};

export function DepthView(props: Props) {
  const host = useRef<HTMLDivElement>(null);
  const propsRef = useRef(props);
  propsRef.current = props;

  useEffect(() => {
    const parent = host.current;
    if (!parent) return;
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    parent.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(35, TILE_WIDTH / TILE_HEIGHT, 0.01, 20);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enablePan = false;
    controls.target.set(0, 0, 0);
    // Same motion as a front view: zoom out, drag left to right, then drag top to bottom.
    const distance = 3.1;
    const azimuth = -Math.PI / 4;
    const polar = Math.PI / 2 - Math.PI / 4;
    camera.position.set(
      distance * Math.sin(polar) * Math.sin(azimuth),
      distance * Math.cos(polar),
      distance * Math.sin(polar) * Math.cos(azimuth),
    );
    camera.lookAt(controls.target);
    controls.update();
    // A lit material divides color by pi. These two sum to pi on a face aimed
    // at the camera, so the photo stays at its own brightness and the relief
    // still shades where the surface turns away.
    const light = new THREE.DirectionalLight(0xffffff, Math.PI * 0.82);
    light.position.set(0, 0, 1);
    scene.add(light);
    scene.add(new THREE.AmbientLight(0xffffff, Math.PI * 0.18));

    const colorCanvas = document.createElement("canvas");
    const depthCanvas = document.createElement("canvas");
    colorCanvas.width = TILE_WIDTH;
    colorCanvas.height = TILE_HEIGHT;
    depthCanvas.width = TILE_WIDTH;
    depthCanvas.height = TILE_HEIGHT;
    const colorTex = new THREE.CanvasTexture(colorCanvas);
    colorTex.colorSpace = THREE.SRGBColorSpace;
    const depthTex = new THREE.CanvasTexture(depthCanvas);
    const material = new THREE.MeshStandardMaterial({
      map: colorTex,
      displacementMap: depthTex,
      displacementScale: 0.2,
      roughness: 1,
      metalness: 0,
    });
    const planeW = 0.9;
    const planeH = planeW * (TILE_HEIGHT / TILE_WIDTH);
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(planeW, planeH, 80, 140), material);
    const surfaceMat = new THREE.MeshStandardMaterial({ map: colorTex, roughness: 1, metalness: 0 });
    const blackMat = new THREE.MeshBasicMaterial({ color: 0x000000, side: THREE.DoubleSide });
    const backgroundMat = new THREE.MeshBasicMaterial({ map: colorTex, side: THREE.DoubleSide });
    const surfaceMesh = new THREE.Mesh(new THREE.BufferGeometry(), surfaceMat);
    const cliffMesh = new THREE.Mesh(new THREE.BufferGeometry(), blackMat);
    surfaceMesh.visible = false;
    cliffMesh.visible = false;
    const focusTint = new THREE.Color();
    const focusPlane = new THREE.Mesh(
      new THREE.PlaneGeometry(planeW + 0.08, planeH + 0.08),
      new THREE.MeshBasicMaterial({ color: focusTint, transparent: true, opacity: 0.28, side: THREE.DoubleSide }),
    );
    const layerGroup = new THREE.Group();
    scene.add(mesh, surfaceMesh, cliffMesh, focusPlane, layerGroup);

    let frame = 0;
    let layerKey = "";
    const triedFonts = new Set<string>();
    void loadLayerFonts().then(() => {
      layerKey = "";
    });
    const draw = () => {
      const view = propsRef.current;
      const width = parent.clientWidth || 320;
      const height = width * (TILE_HEIGHT / TILE_WIDTH);
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      paint(colorCanvas, view.image, view, "#000000", true);
      paint(depthCanvas, view.depth, view, "#000000", false);
      colorTex.needsUpdate = true;
      depthTex.needsUpdate = true;
      // 200 on the slider matches the relief the old 0.012 factor showed at 25.
      material.displacementScale = view.depthScale * 0.0015;
      const edge = view.depthEdge === "black" || view.depthEdge === "background" ? view.depthEdge : "";
      const split = edge !== "" && view.depthScale > 0;
      mesh.visible = !split;
      if (split && edge) {
        const built = reliefGeometry(depthCanvas, planeW, planeH, material.displacementScale, edge);
        surfaceMesh.geometry.dispose();
        cliffMesh.geometry.dispose();
        surfaceMesh.geometry = built.surface;
        cliffMesh.geometry = built.cliffs;
        cliffMesh.material = edge === "black" ? blackMat : backgroundMat;
        surfaceMesh.visible = true;
        cliffMesh.visible = built.hasCliffs;
      } else {
        surfaceMesh.visible = false;
        cliffMesh.visible = false;
      }
      focusTint.setHSL(Math.min(Math.max(view.focus, 0), 1), 0.8, 0.48);
      focusPlane.position.z = view.focus * material.displacementScale;
      focusPlane.visible = view.showFocus;
      const specs = view.layers
        .filter((layer) => layer.kind === "text" && layer.enabled && layer.text.trim())
        .map((layer) => layerFont(layer, TILE_HEIGHT));
      const waiting = specs.filter((spec) => !document.fonts.check(spec) && !triedFonts.has(spec));
      if (waiting.length) {
        for (const spec of waiting) triedFonts.add(spec);
        void Promise.allSettled(waiting.map((spec) => document.fonts.load(spec))).then(() => {
          layerKey = "";
        });
      }
      const nextKey = JSON.stringify({ layers: view.layers, scale: material.displacementScale, focus: view.focus });
      if (nextKey !== layerKey) {
        layerKey = nextKey;
        syncLayers(layerGroup, view, material.displacementScale);
      }
      controls.update();
      renderer.render(scene, camera);
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(frame);
      controls.dispose();
      surfaceMat.dispose();
      blackMat.dispose();
      backgroundMat.dispose();
      surfaceMesh.geometry.dispose();
      cliffMesh.geometry.dispose();
      renderer.dispose();
      parent.removeChild(renderer.domElement);
    };
  }, []);

  return <div ref={host} className="relief" role="img" aria-label="Depth relief of the cropped photo" />;
}

const SEG_X = 80;
const SEG_Y = 140;
const DROP = 0.18;

function reliefGeometry(
  canvas: HTMLCanvasElement,
  planeW: number,
  planeH: number,
  scale: number,
  edge: "black" | "background",
) {
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  const empty = new THREE.BufferGeometry();
  if (!ctx) return { surface: empty, cliffs: empty.clone(), hasCliffs: false };
  const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
  const cols = SEG_X + 1;
  const rows = SEG_Y + 1;
  const samples = new Float32Array(cols * rows);
  for (let iy = 0; iy < rows; iy += 1) {
    const py = Math.min(canvas.height - 1, Math.round((1 - iy / SEG_Y) * (canvas.height - 1)));
    for (let ix = 0; ix < cols; ix += 1) {
      const px = Math.min(canvas.width - 1, Math.round((ix / SEG_X) * (canvas.width - 1)));
      samples[iy * cols + ix] = pixels[(py * canvas.width + px) * 4] / 255;
    }
  }
  let smooth = 0;
  let cliffs = 0;
  for (let iy = 0; iy < SEG_Y; iy += 1) {
    for (let ix = 0; ix < SEG_X; ix += 1) {
      const i00 = iy * cols + ix;
      const values = [samples[i00], samples[i00 + 1], samples[i00 + cols], samples[i00 + cols + 1]];
      if (Math.max(...values) - Math.min(...values) >= DROP) cliffs += 1;
      else smooth += 1;
    }
  }
  const surfacePos = new Float32Array(smooth * 18);
  const surfaceUv = new Float32Array(smooth * 12);
  const cliffPos = new Float32Array(cliffs * 18);
  const cliffUv = new Float32Array(cliffs * 12);
  let surfaceAt = 0;
  let cliffAt = 0;
  const place = (ix: number, iy: number, at: number, positions: Float32Array, uvs: Float32Array, uvIndex: number) => {
    const u = ix / SEG_X;
    const v = iy / SEG_Y;
    const sample = samples[iy * cols + ix];
    positions[at] = (u - 0.5) * planeW;
    positions[at + 1] = (v - 0.5) * planeH;
    positions[at + 2] = sample * scale;
    const uvAt = (at / 3) * 2;
    uvs[uvAt] = (uvIndex % cols) / SEG_X;
    uvs[uvAt + 1] = Math.floor(uvIndex / cols) / SEG_Y;
  };
  for (let iy = 0; iy < SEG_Y; iy += 1) {
    for (let ix = 0; ix < SEG_X; ix += 1) {
      const i00 = iy * cols + ix;
      const i10 = i00 + 1;
      const i01 = i00 + cols;
      const i11 = i01 + 1;
      const values = [samples[i00], samples[i10], samples[i01], samples[i11]];
      const drop = Math.max(...values) - Math.min(...values) >= DROP;
      const positions = drop ? cliffPos : surfacePos;
      const uvs = drop ? cliffUv : surfaceUv;
      let at = drop ? cliffAt : surfaceAt;
      let far = i00;
      if (drop && edge === "background") {
        for (const index of [i10, i01, i11]) if (samples[index] < samples[far]) far = index;
      }
      const paintUv = drop && edge === "background" ? far : null;
      const corners = [
        [ix, iy, paintUv ?? i00],
        [ix + 1, iy, paintUv ?? i10],
        [ix, iy + 1, paintUv ?? i01],
        [ix + 1, iy, paintUv ?? i10],
        [ix + 1, iy + 1, paintUv ?? i11],
        [ix, iy + 1, paintUv ?? i01],
      ];
      for (const [vx, vy, uv] of corners) {
        place(vx, vy, at, positions, uvs, uv);
        at += 3;
      }
      if (drop) cliffAt = at;
      else surfaceAt = at;
    }
  }
  const surface = new THREE.BufferGeometry();
  surface.setAttribute("position", new THREE.BufferAttribute(surfacePos, 3));
  surface.setAttribute("uv", new THREE.BufferAttribute(surfaceUv, 2));
  surface.computeVertexNormals();
  const cliffGeo = new THREE.BufferGeometry();
  cliffGeo.setAttribute("position", new THREE.BufferAttribute(cliffPos, 3));
  cliffGeo.setAttribute("uv", new THREE.BufferAttribute(cliffUv, 2));
  return { surface, cliffs: cliffGeo, hasCliffs: cliffs > 0 };
}

function paint(
  canvas: HTMLCanvasElement,
  image: HTMLImageElement | null,
  view: Props,
  fill: string,
  adjust: boolean,
) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.fillStyle = fill;
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  if (!image) return;
  const placed = paintFrame(
    ctx,
    image,
    view.fitMode,
    view.panX,
    view.panY,
    view.zoom,
    canvas.width,
    canvas.height,
    view.stereoPack || "",
    view.stereoEye || "",
    view.viewRoll || 0,
  );
  if (adjust) gradeRect(ctx, placed.x, placed.y, placed.w, placed.h, view.grade);
}

function syncLayers(group: THREE.Group, view: Props, scale: number) {
  for (const child of [...group.children]) {
    group.remove(child);
    const mesh = child as THREE.Mesh;
    mesh.geometry.dispose();
    const material = mesh.material;
    if (!Array.isArray(material)) {
      if ("map" in material && material.map instanceof THREE.Texture) material.map.dispose();
      material.dispose();
    }
  }
  const planeW = 0.9;
  const planeH = planeW * (TILE_HEIGHT / TILE_WIDTH);
  layersInDepthOrder(view.layers).forEach((layer, order) => {
    if (!layer.enabled) return;
    if (layer.kind === "text" && !layer.text.trim()) return;
    const textMap = layer.kind === "text" ? textTexture(layer) : (layer.radius || 0) > 0 ? boxTexture(layer) : null;
    const material = textMap
      ? new THREE.MeshBasicMaterial({
          map: textMap,
          transparent: true,
          opacity: layer.opacity,
          side: THREE.DoubleSide,
          depthWrite: false,
        })
      : new THREE.MeshStandardMaterial({
          color: layer.color,
          transparent: true,
          opacity: layer.opacity,
          roughness: 0.9,
          side: THREE.DoubleSide,
          depthWrite: false,
        });
    const mesh = new THREE.Mesh(
      new THREE.PlaneGeometry(Math.max(layer.w, 0.02) * planeW, Math.max(layer.h, 0.02) * planeH, textMap ? 1 : 24, textMap ? 1 : 40),
      material,
    );
    // Overlays sit in front of the relief. A sliced layer sits on its own
    // depth, so photo pixels closer than that depth cover it.
    const z = layer.sliced
      ? layer.depth * scale + 0.001
      : scale + 0.02 + layer.depth * Math.max(scale * 0.2, 0.015);
    mesh.position.set((layer.x + layer.w / 2 - 0.5) * planeW, (0.5 - (layer.y + layer.h / 2)) * planeH, z);
    mesh.rotation.z = -((layer.rotation || 0) * Math.PI) / 180;
    mesh.renderOrder = order + 1;
    group.add(mesh);
  });
}

function textTexture(layer: Layer): THREE.CanvasTexture {
  const width = Math.max(Math.round(layer.w * TILE_WIDTH), 1);
  const height = Math.max(Math.round(layer.h * TILE_HEIGHT), 1);
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (ctx) {
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = layer.color;
    drawLayerText(ctx, layer, 0, 0, width, height, TILE_HEIGHT);
  }
  return canvasTexture(canvas);
}

function boxTexture(layer: Layer): THREE.CanvasTexture {
  const width = Math.max(Math.round(layer.w * TILE_WIDTH), 1);
  const height = Math.max(Math.round(layer.h * TILE_HEIGHT), 1);
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (ctx) {
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = layer.color;
    drawLayerBox(ctx, 0, 0, width, height, layer.radius || 0);
  }
  return canvasTexture(canvas);
}

function canvasTexture(canvas: HTMLCanvasElement): THREE.CanvasTexture {
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.needsUpdate = true;
  return texture;
}
