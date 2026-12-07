import { useEffect, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { Layer } from "../api";
import { TILE_HEIGHT, TILE_WIDTH, framePlacement } from "../frame";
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
    const focusTint = new THREE.Color();
    const focusPlane = new THREE.Mesh(
      new THREE.PlaneGeometry(planeW + 0.08, planeH + 0.08),
      new THREE.MeshBasicMaterial({ color: focusTint, transparent: true, opacity: 0.28, side: THREE.DoubleSide }),
    );
    const layerGroup = new THREE.Group();
    scene.add(mesh, focusPlane, layerGroup);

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
      renderer.dispose();
      parent.removeChild(renderer.domElement);
    };
  }, []);

  return <div ref={host} className="relief" role="img" aria-label="Depth relief of the cropped photo" />;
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
  const box = framePlacement(image.naturalWidth, image.naturalHeight, view.fitMode, view.panX, view.panY, view.zoom, canvas.width, canvas.height);
  ctx.drawImage(
    image,
    box.srcX,
    box.srcY,
    box.srcW,
    box.srcH,
    box.destX * canvas.width,
    box.destY * canvas.height,
    box.destW * canvas.width,
    box.destH * canvas.height,
  );
  if (adjust) gradeRect(ctx, box.destX * canvas.width, box.destY * canvas.height, box.destW * canvas.width, box.destH * canvas.height, view.grade);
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
