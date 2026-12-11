import { useEffect, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { DepthRegion, Layer } from "../api";
import { TILE_HEIGHT, TILE_WIDTH, focusRgb } from "../frame";
import { curveAt, fillOwnerMap } from "../depthRegions";
import { easedDepth } from "../depthEase";
import { paintFrame } from "../project";
import { gradeRect, type Grade } from "../grade";
import { drawLayerBox, drawLayerImage, drawLayerText, layerFont, layersInDepthOrder, loadLayerFonts, loadLayerImage, peekLayerImage } from "../layerDraw";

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
  depthEase: number;
  depthEdge: "" | "black" | "background";
  stereoPack?: "" | "lr" | "tb";
  stereoEye?: "" | "lr" | "rl";
  viewRoll?: number;
  grade: Grade;
  layers: Layer[];
  depthRegions?: DepthRegion[];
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
      new THREE.MeshBasicMaterial({
        color: focusTint,
        transparent: true,
        opacity: 0.28,
        side: THREE.DoubleSide,
        depthWrite: false,
      }),
    );
    // Layers use a higher render order, so they paint after this tint.
    focusPlane.renderOrder = 0;
    const layerGroup = new THREE.Group();
    const focusGroup = new THREE.Group();
    scene.add(mesh, surfaceMesh, cliffMesh, focusPlane, focusGroup, layerGroup);

    let frame = 0;
    let layerKey = "";
    let focusKey = "";
    let colorKey = "";
    let depthKey = "";
    let sizeKey = "";
    let ownerKey = "";
    let lastColor: HTMLImageElement | null = null;
    let lastDepth: HTMLImageElement | null = null;
    const owners = new Int16Array(TILE_WIDTH * TILE_HEIGHT);
    const triedFonts = new Set<string>();
    const triedImages = new Set<string>();
    void loadLayerFonts().then(() => {
      layerKey = "";
    });
    const draw = () => {
      const view = propsRef.current;
      const width = parent.clientWidth || 320;
      const height = width * (TILE_HEIGHT / TILE_WIDTH);
      const nextSize = `${Math.round(width)}x${Math.round(height)}`;
      if (nextSize !== sizeKey) {
        sizeKey = nextSize;
        renderer.setSize(width, height, false);
        camera.aspect = width / Math.max(height, 1);
        camera.updateProjectionMatrix();
      }
      const regions = view.depthRegions ?? [];
      const grade = view.grade;
      const placement = `${view.fitMode}|${view.panX}|${view.panY}|${view.zoom}|${view.stereoPack || ""}|${view.stereoEye || ""}|${view.viewRoll || 0}`;
      const nextColor = `${placement}|${grade.brightness}|${grade.contrast}|${grade.saturation}|${grade.warmth}|${grade.tint}|${grade.hue}`;
      if (nextColor !== colorKey || view.image !== lastColor) {
        colorKey = nextColor;
        lastColor = view.image;
        paint(colorCanvas, view.image, view, "#000000", true);
        colorTex.needsUpdate = true;
      }
      const regionKey = regions.map((region) => `${region.x},${region.y},${region.w},${region.h},${region.focus},${region.depth_scale},${region.depth_ease || 0}`).join(";");
      const nextDepth = `${placement}|${view.focus}|${view.depthScale}|${view.depthEase || 0}|${view.depthEdge}|${regionKey}`;
      if (nextDepth !== depthKey || view.depth !== lastDepth) {
        depthKey = nextDepth;
        lastDepth = view.depth;
        paint(depthCanvas, view.depth, view, "#000000", false);
        const maxScale = Math.max(view.depthScale, ...regions.map((region) => region.depth_scale), 0);
        if (regions.length) {
          const boxes = regions.map((region) => `${region.x},${region.y},${region.w},${region.h}`).join(";");
          if (boxes !== ownerKey) {
            ownerKey = boxes;
            fillOwnerMap(owners, depthCanvas.width, depthCanvas.height, regions);
          }
          easeDepthRegions(depthCanvas, view, regions, maxScale, owners);
        } else {
          ownerKey = "";
          easeDepthCanvas(depthCanvas, view.focus, view.depthEase || 0);
        }
        depthTex.needsUpdate = true;
        // 200 on the slider matches the relief the old 0.012 factor showed at 25.
        material.displacementScale = (regions.length ? maxScale : view.depthScale) * 0.0015;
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
      }
      focusTint.setHSL(Math.min(Math.max(view.focus, 0), 1), 0.8, 0.48);
      focusPlane.position.z = view.focus * view.depthScale * 0.0015;
      focusPlane.visible = view.showFocus;
      const nextFocus = JSON.stringify({
        show: view.showFocus,
        focus: view.focus,
        scale: view.depthScale,
        regions,
      });
      if (nextFocus !== focusKey) {
        focusKey = nextFocus;
        syncFocusPlanes(focusGroup, view, regions, planeW, planeH);
      }
      const waitingImages = view.layers
        .filter((layer) => layer.kind === "image" && layer.enabled && layer.image_url && !peekLayerImage(layer.image_url) && !triedImages.has(layer.image_url))
        .map((layer) => layer.image_url);
      if (waitingImages.length) {
        for (const src of waitingImages) triedImages.add(src);
        void Promise.all(waitingImages.map((src) => loadLayerImage(src))).then(() => {
          layerKey = "";
        });
      }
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
      const nextKey = JSON.stringify({
        layers: view.layers,
        scale: view.depthScale,
        focus: view.focus,
        ease: view.depthEase || 0,
        regions,
      });
      if (nextKey !== layerKey) {
        layerKey = nextKey;
        syncLayers(layerGroup, view, regions);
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

function easeDepthRegions(canvas: HTMLCanvasElement, view: Props, regions: DepthRegion[], maxScale: number, owners: Int16Array) {
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx || maxScale <= 0) return;
  const image = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const data = image.data;
  const baseFocus = view.focus;
  const baseEase = view.depthEase || 0;
  const baseScale = view.depthScale;
  for (let y = 0; y < canvas.height; y += 1) {
    const row = y * canvas.width;
    for (let x = 0; x < canvas.width; x += 1) {
      const owner = owners[row + x];
      const region = owner < 0 ? undefined : regions[owner];
      const focus = region ? region.focus : baseFocus;
      const ease = region ? region.depth_ease || 0 : baseEase;
      const scale = region ? region.depth_scale : baseScale;
      const i = (row + x) * 4;
      const eased = Math.min(1, Math.max(0, easedDepth(data[i] / 255, focus, ease)));
      const byte = Math.round(eased * (scale / maxScale) * 255);
      data[i] = byte;
      data[i + 1] = byte;
      data[i + 2] = byte;
    }
  }
  ctx.putImageData(image, 0, 0);
}

function syncFocusPlanes(group: THREE.Group, view: Props, regions: DepthRegion[], planeW: number, planeH: number) {
  for (const child of [...group.children]) {
    group.remove(child);
    const mesh = child as THREE.Mesh;
    mesh.geometry.dispose();
    (mesh.material as THREE.Material).dispose();
  }
  if (!view.showFocus || regions.length === 0) return;
  regions.forEach((region, index) => {
    const [red, green, blue] = focusRgb(region.focus);
    const material = new THREE.MeshBasicMaterial({
      color: new THREE.Color(red / 255, green / 255, blue / 255),
      transparent: true,
      opacity: 0.28,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    const faceW = Math.max(region.w, 0.02) * planeW;
    const faceH = Math.max(region.h, 0.02) * planeH;
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(faceW, faceH), material);
    mesh.position.set((region.x + region.w / 2 - 0.5) * planeW, (0.5 - (region.y + region.h / 2)) * planeH, region.focus * region.depth_scale * 0.0015);
    mesh.renderOrder = index + 1;
    group.add(mesh);
  });
}

function easeDepthCanvas(canvas: HTMLCanvasElement, focus: number, ease: number) {
  if (ease <= 0) return;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return;
  const image = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const data = image.data;
  for (let i = 0; i < data.length; i += 4) {
    const stored = Math.min(1, Math.max(0, easedDepth(data[i] / 255, focus, ease)));
    const byte = Math.round(stored * 255);
    data[i] = byte;
    data[i + 1] = byte;
    data[i + 2] = byte;
  }
  ctx.putImageData(image, 0, 0);
}

function reliefZ(depth: number, focus: number, ease: number, scale: number) {
  return Math.min(1, Math.max(0, easedDepth(depth, focus, ease))) * scale;
}

function syncLayers(group: THREE.Group, view: Props, regions: DepthRegion[]) {
  for (const child of [...group.children]) {
    group.remove(child);
    const mesh = child as THREE.Mesh;
    mesh.geometry.dispose();
    const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    const seen = new Set<THREE.Material>();
    for (const material of materials) {
      if (seen.has(material)) continue;
      seen.add(material);
      if ("map" in material && material.map instanceof THREE.Texture) material.map.dispose();
      material.dispose();
    }
  }
  const planeW = 0.9;
  const planeH = planeW * (TILE_HEIGHT / TILE_WIDTH);
  layersInDepthOrder(view.layers).forEach((layer, order) => {
    if (!layer.enabled) return;
    if (layer.kind === "text" && !layer.text.trim()) return;
    if (layer.kind === "image" && !layer.image_url) return;
    const textMap = layer.kind === "text" ? textTexture(layer) : layer.kind === "image" ? imageTexture(layer) : (layer.radius || 0) > 0 ? boxTexture(layer) : null;
    if (layer.kind === "image" && !textMap) return;
    const material = textMap
      ? new THREE.MeshBasicMaterial({
          map: textMap,
          transparent: true,
          opacity: layer.opacity,
          side: THREE.DoubleSide,
          depthWrite: false,
          polygonOffset: true,
          polygonOffsetFactor: -1,
          polygonOffsetUnits: -1,
        })
      : new THREE.MeshStandardMaterial({
          color: layer.color,
          transparent: true,
          opacity: layer.opacity,
          roughness: 0.9,
          side: THREE.DoubleSide,
          depthWrite: false,
          polygonOffset: true,
          polygonOffsetFactor: -1,
          polygonOffsetUnits: -1,
        });
    const widthSeg = textMap ? 1 : 24;
    const heightSeg = textMap ? 1 : 40;
    const faceW = Math.max(layer.w, 0.02) * planeW;
    const faceH = Math.max(layer.h, 0.02) * planeH;
    // A flat plane at the layer depth. The photo mesh covers it where the
    // photo is closer. The bias keeps an equal depth on the layer. Thickness
    // hangs behind that face and does not move it.
    const curve = curveAt(layer.x + layer.w / 2, layer.y + layer.h / 2, { focus: view.focus, depthScale: view.depthScale, depthEase: view.depthEase || 0 }, regions);
    const local = curve.depthScale * 0.0015;
    const frontZ = reliefZ(layer.depth, curve.focus, curve.depthEase, local) + local * 0.004;
    const placeX = (layer.x + layer.w / 2 - 0.5) * planeW;
    const placeY = (0.5 - (layer.y + layer.h / 2)) * planeH;
    const turn = -((layer.rotation || 0) * Math.PI) / 180;
    const thickness = layer.kind === "image" ? 0 : Math.min(1, Math.max(0, layer.thickness || 0));
    const extrusion = Math.max(reliefZ(layer.depth, curve.focus, curve.depthEase, local) - reliefZ(Math.max(0, layer.depth - thickness), curve.focus, curve.depthEase, local), 0);
    if (!textMap && extrusion > 0.0004) {
      const side = sideMaterial(layer);
      const slab = new THREE.Mesh(new THREE.BoxGeometry(faceW, faceH, extrusion), [side, side, side, side, material, side]);
      slab.position.set(placeX, placeY, frontZ - extrusion / 2);
      slab.rotation.z = turn;
      slab.renderOrder = order + 1;
      group.add(slab);
      return;
    }
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(faceW, faceH, widthSeg, heightSeg), material);
    mesh.position.set(placeX, placeY, frontZ);
    mesh.rotation.z = turn;
    mesh.renderOrder = order + 1;
    group.add(mesh);
    const canvas = textMap?.image instanceof HTMLCanvasElement ? textMap.image : null;
    if (canvas && extrusion > 0.0004) {
      const side = glyphThickness(canvas, faceW, faceH, extrusion, sideMaterial(layer));
      if (!side) return;
      side.position.set(placeX, placeY, frontZ - extrusion / 2);
      side.rotation.z = turn;
      side.renderOrder = order;
      group.add(side);
    }
  });
}

function sideMaterial(layer: Layer) {
  const color = new THREE.Color(layer.color);
  color.multiplyScalar(0.55);
  return new THREE.MeshBasicMaterial({
    color,
    transparent: layer.opacity < 0.999,
    opacity: layer.opacity,
    side: THREE.DoubleSide,
  });
}

function glyphThickness(canvas: HTMLCanvasElement, faceW: number, faceH: number, extrusion: number, material: THREE.Material) {
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx || canvas.width < 1 || canvas.height < 1) return null;
  const cols = Math.min(96, Math.max(12, Math.round(canvas.width / 4)));
  const rows = Math.min(160, Math.max(8, Math.round(canvas.height / 4)));
  const image = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const data = image.data;
  const on = new Uint8Array(cols * rows);
  for (let y = 0; y < canvas.height; y += 1) {
    const row = Math.min(rows - 1, Math.floor((y * rows) / canvas.height));
    for (let x = 0; x < canvas.width; x += 1) {
      if (data[(y * canvas.width + x) * 4 + 3] <= 40) continue;
      on[row * cols + Math.min(cols - 1, Math.floor((x * cols) / canvas.width))] = 1;
    }
  }
  let count = 0;
  for (let i = 0; i < on.length; i += 1) count += on[i];
  if (!count) return null;
  const mesh = new THREE.InstancedMesh(new THREE.BoxGeometry(faceW / cols, faceH / rows, extrusion), material, count);
  const dummy = new THREE.Object3D();
  let index = 0;
  for (let row = 0; row < rows; row += 1) {
    for (let col = 0; col < cols; col += 1) {
      if (!on[row * cols + col]) continue;
      dummy.position.set((col + 0.5) / cols * faceW - faceW / 2, faceH / 2 - (row + 0.5) / rows * faceH, 0);
      dummy.updateMatrix();
      mesh.setMatrixAt(index, dummy.matrix);
      index += 1;
    }
  }
  mesh.instanceMatrix.needsUpdate = true;
  mesh.frustumCulled = false;
  return mesh;
}

function imageTexture(layer: Layer): THREE.CanvasTexture | null {
  const picture = layer.image_url ? peekLayerImage(layer.image_url) : null;
  if (!picture) return null;
  const width = Math.max(Math.round(layer.w * TILE_WIDTH), 1);
  const height = Math.max(Math.round(layer.h * TILE_HEIGHT), 1);
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (ctx) drawLayerImage(ctx, layer, picture, 0, 0, width, height);
  return canvasTexture(canvas);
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
