import { useEffect, useRef, useState } from "react";
import type { Layer } from "../api";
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
  onLayerChange: (index: number, patch: Partial<Layer>) => void;
  onPan: (x: number, y: number) => void;
};

type Drag =
  | { mode: "pan"; x: number; y: number; panX: number; panY: number }
  | { mode: "move"; x: number; y: number; layerX: number; layerY: number; layerW: number; layerH: number; index: number }
  | { mode: "resize"; x: number; y: number; layerX: number; layerY: number; layerW: number; layerH: number; index: number };

export function GoCanvas({ image, depth, fitMode, panX, panY, zoom, focus, showFocus, stereoPack = "", stereoEye = "", viewRoll = 0, grade, layers, activeLayer, onLayerChange, onPan }: Props) {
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

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const width = TILE_WIDTH;
    const height = TILE_HEIGHT;
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = "#111";
    ctx.fillRect(0, 0, width, height);
    if (!image) return;
    const placed = paintFrame(ctx, image, fitMode, panX, panY, zoom, width, height, stereoPack, stereoEye, viewRoll);
    gradeRect(ctx, placed.x, placed.y, placed.w, placed.h, grade);
    const depthPixels = depth && (showFocus || layers.some((layer) => layer.enabled))
      ? framedDepth(depth, fitMode, panX, panY, zoom, width, height, stereoPack, stereoEye, viewRoll)
      : null;
    if (depth && depthPixels && showFocus) {
      const depthX = placed.x;
      const depthY = placed.y;
      const depthW = placed.w;
      const depthH = placed.h;
      const mask = document.createElement("canvas");
      mask.width = width;
      mask.height = height;
      const maskCtx = mask.getContext("2d");
      if (maskCtx) {
        const band = maskCtx.createImageData(width, height);
        const [red, green, blue] = focusRgb(focus);
        const left = Math.floor(depthX);
        const top = Math.floor(depthY);
        const right = Math.ceil(depthX + depthW);
        const bottom = Math.ceil(depthY + depthH);
        const core = 0.018;
        const edge = 0.05;
        for (let y = top; y < bottom; y += 1) {
          for (let x = left; x < right; x += 1) {
            const i = (y * width + x) * 4;
            const distance = Math.abs(depthPixels[i] / 255 - focus);
            if (distance >= edge) continue;
            const span = distance <= core ? 1 : 1 - (distance - core) / (edge - core);
            const fade = span * span * (3 - 2 * span);
            band.data[i] = red;
            band.data[i + 1] = green;
            band.data[i + 2] = blue;
            band.data[i + 3] = Math.round(200 * fade);
          }
        }
        maskCtx.putImageData(band, 0, 0);
        ctx.save();
        ctx.filter = "blur(4px)";
        ctx.drawImage(mask, 0, 0);
        ctx.restore();
      }
    }
    for (const layer of layersInDepthOrder(layers)) {
      if (!layer.enabled) continue;
      const x = layer.x * width;
      const y = layer.y * height;
      const w = layer.w * width;
      const h = layer.h * height;
      if (depthPixels) {
        drawCoveredLayer(ctx, layer, x, y, w, h, height, depthPixels);
        continue;
      }
      spin(ctx, x, y, w, h, layer.rotation || 0, () => {
        ctx.globalAlpha = layer.opacity;
        if (layer.kind === "image") {
          const picture = layer.image_url ? peekLayerImage(layer.image_url) : null;
          if (picture) drawLayerImage(ctx, layer, picture, x, y, w, h);
          return;
        }
        ctx.fillStyle = layer.color;
        if (layer.kind === "text") {
          drawLayerText(ctx, layer, x, y, w, h, height);
        } else {
          drawLayerBox(ctx, x, y, w, h, layer.radius || 0);
        }
      });
    }
    const selected = activeLayer === null ? undefined : layers[activeLayer];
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
    const missing = layers
      .filter((layer) => layer.kind === "text" && layer.enabled && layer.text.trim())
      .map((layer) => layerFont(layer, height))
      .filter((spec) => !document.fonts.check(spec));
    let cancel = false;
    void loadLayerFonts().then((rows) => {
      if (!cancel && rows.length !== paintedFonts.current) {
        paintedFonts.current = rows.length;
        setFontTick((value) => value + 1);
      }
    });
    if (missing.length) {
      void Promise.allSettled(missing.map((spec) => document.fonts.load(spec))).then(() => {
        if (!cancel && missing.some((spec) => document.fonts.check(spec))) setFontTick((value) => value + 1);
      });
    }
    return () => {
      cancel = true;
    };
  }, [image, depth, fitMode, panX, panY, zoom, focus, showFocus, stereoPack, stereoEye, viewRoll, grade.brightness, grade.contrast, grade.saturation, grade.warmth, grade.tint, grade.hue, layers, activeLayer, fontTick, imageTick]);

  return (
    <canvas
      ref={canvasRef}
      aria-label="Photo on the Go frame"
      style={{ touchAction: "none", cursor: activeLayer === null ? "grab" : "move" }}
      onPointerDown={(event) => {
        const point = pointerFraction(event.currentTarget, event.clientX, event.clientY);
        const selected = activeLayer === null ? undefined : layers[activeLayer];
        if (selected && hitsHandle(selected, point.x, point.y)) {
          drag.current = { mode: "resize", x: point.x, y: point.y, layerX: selected.x, layerY: selected.y, layerW: selected.w, layerH: selected.h, index: activeLayer! };
        } else if (selected && hitsLayer(selected, point.x, point.y)) {
          drag.current = { mode: "move", x: point.x, y: point.y, layerX: selected.x, layerY: selected.y, layerW: selected.w, layerH: selected.h, index: activeLayer! };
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
        const turned = localDelta(layers[current.index]?.rotation || 0, dx, dy);
        if (current.mode === "resize") {
          onLayerChange(current.index, {
            w: clampRange(current.layerW + turned.x, 0.05, 1 - current.layerX),
            h: clampRange(current.layerH + turned.y, 0.05, 1 - current.layerY),
          });
          return;
        }
        onLayerChange(current.index, {
          x: clampRange(current.layerX + dx, 0, 1 - current.layerW),
          y: clampRange(current.layerY + dy, 0, 1 - current.layerH),
        });
      }}
      onPointerUp={() => {
        drag.current = null;
      }}
    />
  );
}

function framedDepth(
  depth: HTMLImageElement,
  fitMode: "cover" | "width",
  panX: number,
  panY: number,
  zoom: number,
  width: number,
  height: number,
  pack: "" | "lr" | "tb",
  eye: "" | "lr" | "rl",
  roll: number,
): Uint8ClampedArray | null {
  const sample = document.createElement("canvas");
  sample.width = width;
  sample.height = height;
  const sampleCtx = sample.getContext("2d", { willReadFrequently: true });
  if (!sampleCtx) return null;
  paintFrame(sampleCtx, depth, fitMode, panX, panY, zoom, width, height, pack, eye, roll);
  return sampleCtx.getImageData(0, 0, width, height).data;
}

function drawCoveredLayer(
  ctx: CanvasRenderingContext2D,
  layer: Layer,
  x: number,
  y: number,
  w: number,
  h: number,
  frameHeight: number,
  depthPixels: Uint8ClampedArray,
) {
  const scratch = document.createElement("canvas");
  scratch.width = ctx.canvas.width;
  scratch.height = ctx.canvas.height;
  const layerCtx = scratch.getContext("2d", { willReadFrequently: true });
  if (!layerCtx) return;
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
