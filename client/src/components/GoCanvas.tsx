import { useEffect, useRef, useState } from "react";
import type { DepthRegion, Layer } from "../api";
import { fillOwnerMap } from "../depthRegions";
import { TILE_HEIGHT, TILE_WIDTH, focusRgb } from "../frame";
import { paintFrame, positionSlides } from "../project";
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
  stereoPack?: "" | "lr" | "tb";
  stereoEye?: "" | "lr" | "rl";
  viewRoll?: number;
  grade: Grade;
  layers: Layer[];
  activeLayer: number | null;
  depthRegions?: DepthRegion[];
  activeDepth?: number | null;
  onLayerChange: (index: number, patch: Partial<Layer>) => void;
  onDepthChange?: (index: number, patch: Partial<DepthRegion>) => void;
  onPan: (x: number, y: number) => void;
};

type Drag =
  | { mode: "pan"; x: number; y: number; panX: number; panY: number }
  | { mode: "move"; x: number; y: number; layerX: number; layerY: number; layerW: number; layerH: number; index: number }
  | { mode: "resize"; x: number; y: number; layerX: number; layerY: number; layerW: number; layerH: number; index: number };

export function GoCanvas({ image, depth, fitMode, panX, panY, zoom, focus, showFocus, stereoPack = "", stereoEye = "", viewRoll = 0, grade, layers, activeLayer, depthRegions = [], activeDepth = null, onLayerChange, onDepthChange, onPan }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const drag = useRef<Drag | null>(null);
  const [fontTick, setFontTick] = useState(0);
  const [imageTick, setImageTick] = useState(0);
  const imageKey = layers
    .filter((layer) => layer.kind === "image" && layer.enabled && layer.image_url)
    .map((layer) => layer.image_url)
    .join("|");
  useEffect(() => {
    const pending = imageKey.split("|").filter((src) => src && !peekLayerImage(src));
    if (!pending.length) return;
    let cancel = false;
    void Promise.all(pending.map((src) => loadLayerImage(src))).then((rows) => {
      if (!cancel && rows.some(Boolean)) setImageTick((value) => value + 1);
    });
    return () => {
      cancel = true;
    };
  }, [imageKey]);
  const paintedFonts = useRef(0);
  const viewRef = useRef({
    image, depth, fitMode, panX, panY, zoom, focus, showFocus, stereoPack, stereoEye, viewRoll, grade, layers, activeLayer, depthRegions, activeDepth, fontTick, imageTick,
  });
  viewRef.current = {
    image, depth, fitMode, panX, panY, zoom, focus, showFocus, stereoPack, stereoEye, viewRoll, grade, layers, activeLayer, depthRegions, activeDepth, fontTick, imageTick,
  };
  const scheduleRef = useRef<() => void>(() => {});

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const width = TILE_WIDTH;
    const height = TILE_HEIGHT;
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    const photo = document.createElement("canvas");
    photo.width = width;
    photo.height = height;
    const photoCtx = photo.getContext("2d");
    const depthSample = document.createElement("canvas");
    depthSample.width = width;
    depthSample.height = height;
    const depthCtx = depthSample.getContext("2d", { willReadFrequently: true });
    const drawings = document.createElement("canvas");
    drawings.width = width;
    drawings.height = height;
    const drawingCtx = drawings.getContext("2d");
    const scratch = document.createElement("canvas");
    scratch.width = width;
    scratch.height = height;
    const mask = document.createElement("canvas");
    mask.width = width;
    mask.height = height;
    const maskCtx = mask.getContext("2d", { willReadFrequently: true });
    const band = maskCtx?.createImageData(width, height) ?? null;
    const owners = new Int16Array(width * height);
    if (!ctx || !photoCtx || !depthCtx || !drawingCtx || !maskCtx || !band) return;
    let pictureKey = "";
    let layerKey = "";
    let drawingsStale = true;
    let focusKey = "";
    let ownerKey = "";
    let compositeKey = "";
    let pictureStamp = 0;
    let lastImage: HTMLImageElement | null = null;
    let lastDepth: HTMLImageElement | null = null;
    let depthPixels: Uint8ClampedArray | null = null;
    let placed = { x: 0, y: 0, w: width, h: height };
    let raf = 0;
    let alive = true;
    const draw = () => {
      raf = 0;
      const view = viewRef.current;
      if (!view.image) {
        if (pictureKey !== "empty") {
          pictureKey = "empty";
          layerKey = "";
          drawingsStale = true;
          focusKey = "";
          ownerKey = "";
          compositeKey = "";
          lastImage = null;
          lastDepth = null;
          depthPixels = null;
          ctx.fillStyle = "#111";
          ctx.fillRect(0, 0, width, height);
        }
        return;
      }
      const needDepth = Boolean(view.depth && (view.showFocus || view.layers.some((layer) => layer.enabled)));
      const nextPicture = pictureSignature(view, needDepth);
      if (nextPicture !== pictureKey || view.image !== lastImage || view.depth !== lastDepth) {
        pictureKey = nextPicture;
        pictureStamp += 1;
        lastImage = view.image;
        lastDepth = view.depth;
        drawingsStale = true;
        focusKey = "";
        photoCtx.fillStyle = "#111";
        photoCtx.fillRect(0, 0, width, height);
        depthPixels = null;
        placed = paintFrame(photoCtx, view.image, view.fitMode, view.panX, view.panY, view.zoom, width, height, view.stereoPack, view.stereoEye, view.viewRoll);
        gradeRect(photoCtx, placed.x, placed.y, placed.w, placed.h, view.grade);
        if (needDepth && view.depth) {
          depthCtx.fillStyle = "#000";
          depthCtx.fillRect(0, 0, width, height);
          paintFrame(depthCtx, view.depth, view.fitMode, view.panX, view.panY, view.zoom, width, height, view.stereoPack, view.stereoEye, view.viewRoll);
          depthPixels = depthCtx.getImageData(0, 0, width, height).data;
        }
      }
      const nextLayers = layerSignature(view.layers, view.fontTick, view.imageTick);
      if (nextLayers !== layerKey || drawingsStale) {
        const contentChanged = nextLayers !== layerKey;
        layerKey = nextLayers;
        drawingsStale = false;
        drawingCtx.clearRect(0, 0, width, height);
        for (const layer of layersInDepthOrder(view.layers)) {
          if (!layer.enabled) continue;
          const x = layer.x * width;
          const y = layer.y * height;
          const w = layer.w * width;
          const h = layer.h * height;
          if (depthPixels) {
            drawCoveredLayer(drawingCtx, scratch, layer, x, y, w, h, height, depthPixels);
            continue;
          }
          spin(drawingCtx, x, y, w, h, layer.rotation || 0, () => {
            drawingCtx.globalAlpha = layer.opacity;
            if (layer.kind === "image") {
              const picture = layer.image_url ? peekLayerImage(layer.image_url) : null;
              if (picture) drawLayerImage(drawingCtx, layer, picture, x, y, w, h);
              return;
            }
            drawingCtx.fillStyle = layer.color;
            if (layer.kind === "text") drawLayerText(drawingCtx, layer, x, y, w, h, height);
            else drawLayerBox(drawingCtx, x, y, w, h, layer.radius || 0);
          });
        }
        if (contentChanged) {
          const missing = view.layers
            .filter((layer) => layer.kind === "text" && layer.enabled && layer.text.trim())
            .map((layer) => layerFont(layer, height))
            .filter((spec) => !document.fonts.check(spec));
          void loadLayerFonts().then((rows) => {
            if (alive && rows.length !== paintedFonts.current) {
              paintedFonts.current = rows.length;
              setFontTick((value) => value + 1);
            }
          });
          if (missing.length) {
            void Promise.allSettled(missing.map((spec) => document.fonts.load(spec))).then(() => {
              if (alive && missing.some((spec) => document.fonts.check(spec))) setFontTick((value) => value + 1);
            });
          }
        }
      }
      const regions = view.depthRegions;
      const nextOwners = regions.length ? ownerSignature(regions) : "";
      if (nextOwners !== ownerKey) {
        ownerKey = nextOwners;
        if (regions.length) fillOwnerMap(owners, width, height, regions);
        focusKey = "";
      }
      const nextFocus = focusSignature(view);
      if (nextFocus !== focusKey) {
        focusKey = nextFocus;
        if (view.showFocus && depthPixels) {
          band.data.fill(0);
          paintFocusBand(band, depthPixels, width, height, placed, view.focus, regions, regions.length ? owners : null);
          maskCtx.putImageData(band, 0, 0);
        }
      }
      const nextComposite = `${pictureStamp}|${layerKey}|${ownerKey}|${focusKey}|${view.activeLayer ?? ""}|${view.activeDepth ?? ""}`;
      if (nextComposite === compositeKey) return;
      compositeKey = nextComposite;
      ctx.clearRect(0, 0, width, height);
      ctx.drawImage(photo, 0, 0);
      if (view.showFocus && depthPixels) {
        ctx.save();
        ctx.filter = "blur(4px)";
        ctx.drawImage(mask, 0, 0);
        ctx.restore();
      }
      ctx.drawImage(drawings, 0, 0);
      const selected = view.activeLayer === null ? undefined : view.layers[view.activeLayer];
      const selectedDepth = view.activeLayer !== null || view.activeDepth === null ? undefined : regions[view.activeDepth];
      paintHandle(ctx, selectedDepth, width, height);
      if (selected) {
        const x = selected.x * width;
        const y = selected.y * height;
        const w = selected.w * width;
        const h = selected.h * height;
        const handle = Math.max(width * 0.045, 14);
        spin(ctx, x, y, w, h, selected.rotation || 0, () => {
          ctx.strokeStyle = "#ffffff";
          ctx.lineWidth = 2;
          ctx.setLineDash([8, 6]);
          ctx.strokeRect(x, y, w, h);
          ctx.setLineDash([]);
          ctx.fillStyle = "#ffffff";
          ctx.fillRect(x + w - handle, y + h - handle, handle, handle);
        });
      }
    };
    const schedule = () => {
      if (raf) return;
      raf = requestAnimationFrame(draw);
    };
    scheduleRef.current = schedule;
    schedule();
    return () => {
      alive = false;
      cancelAnimationFrame(raf);
      scheduleRef.current = () => {};
    };
  }, []);

  useEffect(() => {
    scheduleRef.current();
  });

  return (
    <canvas
      ref={canvasRef}
      aria-label="Photo on the Go frame"
      style={{ touchAction: "none", cursor: activeLayer === null && activeDepth === null ? "grab" : "move" }}
      onPointerDown={(event) => {
        const point = pointerFraction(event.currentTarget, event.clientX, event.clientY);
        const selected = activeLayer === null ? undefined : layers[activeLayer];
        const box = activeLayer !== null || activeDepth === null ? undefined : depthRegions[activeDepth];
        if (selected && hitsHandle(selected, point.x, point.y)) {
          drag.current = { mode: "resize", x: point.x, y: point.y, layerX: selected.x, layerY: selected.y, layerW: selected.w, layerH: selected.h, index: activeLayer! };
        } else if (selected && hitsLayer(selected, point.x, point.y)) {
          drag.current = { mode: "move", x: point.x, y: point.y, layerX: selected.x, layerY: selected.y, layerW: selected.w, layerH: selected.h, index: activeLayer! };
        } else if (box && hitsRectHandle(box, point.x, point.y)) {
          drag.current = { mode: "resize", x: point.x, y: point.y, layerX: box.x, layerY: box.y, layerW: box.w, layerH: box.h, index: activeDepth! };
        } else if (box && hitsRect(box, point.x, point.y)) {
          drag.current = { mode: "move", x: point.x, y: point.y, layerX: box.x, layerY: box.y, layerW: box.w, layerH: box.h, index: activeDepth! };
        } else {
          drag.current = { mode: "pan", x: event.clientX, y: event.clientY, panX, panY };
        }
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {
        const current = drag.current;
        if (!current) return;
        if (current.mode === "pan") {
          const dx = (event.clientX - current.x) / 180;
          const dy = (event.clientY - current.y) / 180;
          const slide = image
            ? positionSlides(image, fitMode, zoom, TILE_WIDTH, TILE_HEIGHT, stereoPack, stereoEye)
            : { x: false, y: false };
          const nextX = current.panX + dx * (slide.x ? 1 : -1);
          const nextY = current.panY + dy * (slide.y ? 1 : -1);
          onPan(Math.min(Math.max(nextX, -1), 1), Math.min(Math.max(nextY, -1), 1));
          return;
        }
        const point = pointerFraction(event.currentTarget, event.clientX, event.clientY);
        const dx = point.x - current.x;
        const dy = point.y - current.y;
        const depthDrag = activeLayer === null && activeDepth !== null;
        const turned = localDelta(depthDrag ? 0 : layers[current.index]?.rotation || 0, dx, dy);
        const patch = current.mode === "resize"
          ? {
              w: clampRange(current.layerW + turned.x, 0.05, 1 - current.layerX),
              h: clampRange(current.layerH + turned.y, 0.05, 1 - current.layerY),
            }
          : {
              x: clampRange(current.layerX + dx, 0, 1 - current.layerW),
              y: clampRange(current.layerY + dy, 0, 1 - current.layerH),
            };
        if (depthDrag) onDepthChange?.(current.index, patch);
        else onLayerChange(current.index, patch);
      }}
      onPointerUp={() => {
        drag.current = null;
      }}
    />
  );
}

function pictureSignature(
  view: {
    fitMode: string;
    panX: number;
    panY: number;
    zoom: number;
    stereoPack: string;
    stereoEye: string;
    viewRoll: number;
    grade: Grade;
  },
  needDepth: boolean,
) {
  const grade = view.grade;
  return `${view.fitMode}|${view.panX}|${view.panY}|${view.zoom}|${view.stereoPack}|${view.stereoEye}|${view.viewRoll}|${grade.brightness}|${grade.contrast}|${grade.saturation}|${grade.warmth}|${grade.tint}|${grade.hue}|${needDepth ? 1 : 0}`;
}

function layerSignature(layers: Layer[], fontTick: number, imageTick: number) {
  let key = `${fontTick}|${imageTick}`;
  for (const layer of layers) {
    key += `|${layer.kind}|${layer.enabled ? 1 : 0}|${layer.x}|${layer.y}|${layer.w}|${layer.h}|${layer.rotation || 0}|${layer.opacity}|${layer.color}|${layer.text}|${layer.font}|${layer.bold ? 1 : 0}|${layer.italic ? 1 : 0}|${layer.align}|${layer.valign}|${layer.font_size}|${layer.depth}|${layer.radius || 0}|${layer.image_url}|${layer.fit}|${layer.asset}`;
  }
  return key;
}

function ownerSignature(regions: DepthRegion[]) {
  let key = "";
  for (const region of regions) key += `${region.x},${region.y},${region.w},${region.h};`;
  return key;
}

function focusSignature(view: { showFocus: boolean; focus: number; depthRegions: DepthRegion[] }) {
  let key = `${view.showFocus ? 1 : 0}|${view.focus}`;
  for (const region of view.depthRegions) key += `|${region.focus}`;
  return key;
}

function paintFocusBand(
  band: ImageData,
  depthPixels: Uint8ClampedArray,
  width: number,
  height: number,
  placed: { x: number; y: number; w: number; h: number },
  focus: number,
  regions: DepthRegion[],
  owners: Int16Array | null,
) {
  const left = Math.max(0, Math.floor(placed.x));
  const top = Math.max(0, Math.floor(placed.y));
  const right = Math.min(width, Math.ceil(placed.x + placed.w));
  const bottom = Math.min(height, Math.ceil(placed.y + placed.h));
  const core = 0.018;
  const edge = 0.05;
  const span = edge - core;
  const baseColor = focusRgb(focus);
  const colors = regions.map((region) => focusRgb(region.focus));
  const focuses = regions.map((region) => region.focus);
  const data = band.data;
  for (let y = top; y < bottom; y += 1) {
    const row = y * width;
    for (let x = left; x < right; x += 1) {
      const i = (row + x) * 4;
      const owner = owners ? owners[row + x] : -1;
      const layerFocus = owner < 0 ? focus : focuses[owner];
      const distance = Math.abs(depthPixels[i] / 255 - layerFocus);
      if (distance >= edge) continue;
      const fadeSpan = distance <= core ? 1 : 1 - (distance - core) / span;
      const fade = fadeSpan * fadeSpan * (3 - 2 * fadeSpan);
      const color = owner < 0 ? baseColor : colors[owner];
      data[i] = color[0];
      data[i + 1] = color[1];
      data[i + 2] = color[2];
      data[i + 3] = Math.round(200 * fade);
    }
  }
}

function paintHandle(
  ctx: CanvasRenderingContext2D,
  box: { x: number; y: number; w: number; h: number } | undefined,
  width: number,
  height: number,
) {
  if (!box) return;
  const x = box.x * width;
  const y = box.y * height;
  const w = box.w * width;
  const h = box.h * height;
  const handle = Math.max(width * 0.045, 14);
  ctx.strokeStyle = "#ffffff";
  ctx.lineWidth = 2;
  ctx.setLineDash([8, 6]);
  ctx.strokeRect(x, y, w, h);
  ctx.setLineDash([]);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(x + w - handle, y + h - handle, handle, handle);
}

function drawCoveredLayer(
  ctx: CanvasRenderingContext2D,
  scratch: HTMLCanvasElement,
  layer: Layer,
  x: number,
  y: number,
  w: number,
  h: number,
  frameHeight: number,
  depthPixels: Uint8ClampedArray,
) {
  const layerCtx = scratch.getContext("2d", { willReadFrequently: true });
  if (!layerCtx) return;
  layerCtx.clearRect(0, 0, scratch.width, scratch.height);
  spin(layerCtx, x, y, w, h, layer.rotation || 0, () => {
    layerCtx.globalAlpha = layer.opacity;
    if (layer.kind === "image") {
      const picture = layer.image_url ? peekLayerImage(layer.image_url) : null;
      if (picture) drawLayerImage(layerCtx, layer, picture, x, y, w, h);
      return;
    }
    layerCtx.fillStyle = layer.color;
    if (layer.kind === "text") {
      drawLayerText(layerCtx, layer, x, y, w, h, frameHeight);
    } else {
      drawLayerBox(layerCtx, x, y, w, h, layer.radius || 0);
    }
  });
  const image = layerCtx.getImageData(0, 0, scratch.width, scratch.height);
  const pixels = image.data;
  for (let i = 0; i < pixels.length; i += 4) {
    if (pixels[i + 3] === 0) continue;
    if (depthPixels[i] / 255 > layer.depth) pixels[i + 3] = 0;
  }
  layerCtx.putImageData(image, 0, 0);
  ctx.drawImage(scratch, 0, 0);
}

function pointerFraction(canvas: HTMLCanvasElement, clientX: number, clientY: number) {
  const rect = canvas.getBoundingClientRect();
  return {
    x: (clientX - rect.left) / Math.max(rect.width, 1),
    y: (clientY - rect.top) / Math.max(rect.height, 1),
  };
}

function spin(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  degrees: number,
  draw: () => void,
) {
  ctx.save();
  if (degrees) {
    ctx.translate(x + w / 2, y + h / 2);
    ctx.rotate((degrees * Math.PI) / 180);
    ctx.translate(-(x + w / 2), -(y + h / 2));
  }
  draw();
  ctx.restore();
}

function layerLocal(layer: Layer, x: number, y: number) {
  const degrees = layer.rotation || 0;
  if (!degrees) return { x, y };
  const cx = layer.x + layer.w / 2;
  const cy = layer.y + layer.h / 2;
  const radians = (degrees * Math.PI) / 180;
  const dx = x - cx;
  const dy = y - cy;
  const cos = Math.cos(radians);
  const sin = Math.sin(radians);
  return { x: cx + dx * cos + dy * sin, y: cy - dx * sin + dy * cos };
}

function localDelta(degrees: number, dx: number, dy: number) {
  if (!degrees) return { x: dx, y: dy };
  const radians = (degrees * Math.PI) / 180;
  const cos = Math.cos(radians);
  const sin = Math.sin(radians);
  return { x: dx * cos + dy * sin, y: -dx * sin + dy * cos };
}

function hitsRect(box: { x: number; y: number; w: number; h: number }, x: number, y: number) {
  return x >= box.x && y >= box.y && x <= box.x + box.w && y <= box.y + box.h;
}

function hitsRectHandle(box: { x: number; y: number; w: number; h: number }, x: number, y: number) {
  const size = 0.06;
  return x >= box.x + box.w - size && y >= box.y + box.h - size && x <= box.x + box.w + 0.02 && y <= box.y + box.h + 0.02;
}

function hitsLayer(layer: Layer, x: number, y: number) {
  const point = layerLocal(layer, x, y);
  return point.x >= layer.x && point.y >= layer.y && point.x <= layer.x + layer.w && point.y <= layer.y + layer.h;
}

function hitsHandle(layer: Layer, x: number, y: number) {
  const point = layerLocal(layer, x, y);
  const size = 0.06;
  return point.x >= layer.x + layer.w - size && point.y >= layer.y + layer.h - size && point.x <= layer.x + layer.w + 0.02 && point.y <= layer.y + layer.h + 0.02;
}

function clampRange(value: number, min: number, max: number) {
  return Math.round(Math.min(Math.max(value, min), Math.max(min, max)) * 100) / 100;
}
