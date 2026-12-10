import type { Layer } from "./api";
import { TILE_HEIGHT, TILE_WIDTH } from "./frame";

export type LayerFontChoice = { id: string; label: string };

const installed = new Set<string>();
let choices: LayerFontChoice[] = [{ id: "dejavu-sans", label: "DejaVu Sans" }];
let loading: Promise<LayerFontChoice[]> | null = null;

export function loadLayerFonts(): Promise<LayerFontChoice[]> {
  loading ??= fetch("/api/fonts", { credentials: "include" })
    .then((response) => response.json())
    .then((rows: LayerFontChoice[]) => {
      if (rows.length) choices = rows;
      return choices;
    })
    .catch(() => choices);
  return loading;
}

export function layerFont(layer: Layer, frameHeight: number): string {
  const size = Math.max(layer.font_size * frameHeight, 12);
  const weight = layer.bold ? "700" : "400";
  const style = layer.italic ? "italic" : "normal";
  const choice = choices.find((item) => item.id === layer.font) ?? choices[0];
  ensureLayerFont(choice.id, choice.label);
  return `${style} ${weight} ${size}px "LKGS ${choice.label.replace(/"/g, "")}"`;
}

function ensureLayerFont(id: string, label: string) {
  if (installed.has(id)) return;
  installed.add(id);
  const family = `LKGS ${label.replace(/"/g, "")}`;
  const faces = [
    ["regular", 400, "normal"],
    ["bold", 700, "normal"],
    ["italic", 400, "italic"],
    ["bold-italic", 700, "italic"],
  ];
  const style = document.createElement("style");
  style.textContent = faces
    .map(
      ([slot, weight, slant]) =>
        `@font-face { font-family: "${family}"; src: url("/api/fonts/${encodeURIComponent(id)}/${slot}"); font-weight: ${weight}; font-style: ${slant}; font-display: swap; }`,
    )
    .join("\n");
  document.head.appendChild(style);
}

export function layersInDepthOrder<T extends { depth: number }>(layers: T[]): T[] {
  return layers
    .map((layer, index) => ({ layer, index }))
    .sort((a, b) => a.layer.depth - b.layer.depth || a.index - b.index)
    .map((item) => item.layer);
}

export function wrapText(measure: (line: string) => number, text: string, maxWidth: number): string[] {
  const lines: string[] = [];
  for (const paragraph of text.split("\n")) {
    if (!paragraph) {
      lines.push("");
      continue;
    }
    let current = "";
    for (const word of paragraph.split(" ")) {
      const trial = current ? `${current} ${word}` : word;
      if (current && measure(trial) > maxWidth) {
        lines.push(current);
        current = word;
      } else {
        current = trial;
      }
    }
    lines.push(current);
  }
  return lines;
}

export function drawLayerText(
  ctx: CanvasRenderingContext2D,
  layer: Layer,
  x: number,
  y: number,
  w: number,
  h: number,
  frameHeight: number,
) {
  const fontPx = Math.max(layer.font_size * frameHeight, 12);
  ctx.save();
  ctx.beginPath();
  ctx.rect(x, y, Math.max(w, 1), Math.max(h, 1));
  ctx.clip();
  ctx.font = layerFont(layer, frameHeight);
  ctx.textBaseline = "top";
  const lines = wrapText((line) => ctx.measureText(line).width, layer.text, Math.max(w, 1));
  const lineHeight = fontPx * 1.25;
  const block = lines.length * lineHeight;
  const offset = layer.valign === "middle" ? (h - block) / 2 : layer.valign === "bottom" ? h - block : 0;
  lines.forEach((line, index) => {
    const width = ctx.measureText(line).width;
    let left = x;
    if (layer.align === "center") left = x + (w - width) / 2;
    if (layer.align === "right") left = x + w - width;
    ctx.fillText(line, left, y + offset + index * lineHeight);
  });
  ctx.restore();
}

const pictures = new Map<string, HTMLImageElement>();
const pictureLoads = new Map<string, Promise<HTMLImageElement | null>>();

export function peekLayerImage(src: string): HTMLImageElement | null {
  const image = pictures.get(src);
  if (image && image.complete && image.naturalWidth > 0) return image;
  return null;
}

export function loadLayerImage(src: string): Promise<HTMLImageElement | null> {
  const ready = peekLayerImage(src);
  if (ready) return Promise.resolve(ready);
  const pending = pictureLoads.get(src);
  if (pending) return pending;
  const promise = new Promise<HTMLImageElement | null>((resolve) => {
    const image = new Image();
    image.onload = () => {
      pictures.set(src, image);
      resolve(image);
    };
    image.onerror = () => {
      pictures.delete(src);
      pictureLoads.delete(src);
      resolve(null);
    };
    image.src = src;
  });
  pictureLoads.set(src, promise);
  return promise;
}

export function drawLayerImage(
  ctx: CanvasRenderingContext2D,
  layer: Layer,
  image: HTMLImageElement,
  x: number,
  y: number,
  w: number,
  h: number,
) {
  if (w < 1 || h < 1 || image.naturalWidth < 1 || image.naturalHeight < 1) return;
  const cover = layer.fit === "cover";
  const scale = cover
    ? Math.max(w / image.naturalWidth, h / image.naturalHeight)
    : Math.min(w / image.naturalWidth, h / image.naturalHeight);
  const dw = image.naturalWidth * scale;
  const dh = image.naturalHeight * scale;
  const curve = Math.max(0, Math.min(layer.radius || 0, 0.5)) * Math.min(w, h);
  ctx.save();
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, curve);
  ctx.clip();
  ctx.drawImage(image, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh);
  ctx.restore();
}

export function placedImageBox(pixelW: number, pixelH: number): { x: number; y: number; w: number; h: number } {
  const frameAspect = TILE_WIDTH / TILE_HEIGHT;
  const imageAspect = pixelW / Math.max(pixelH, 1);
  let h = 0.42;
  let w = h * (imageAspect / frameAspect);
  if (w > 0.86) {
    w = 0.86;
    h = w * (frameAspect / imageAspect);
  }
  if (h > 0.86) {
    h = 0.86;
    w = h * (imageAspect / frameAspect);
  }
  w = Math.min(Math.max(w, 0.12), 0.86);
  h = Math.min(Math.max(h, 0.12), 0.86);
  return {
    x: Math.round((1 - w) * 50) / 100,
    y: Math.round((1 - h) * 50) / 100,
    w: Math.round(w * 100) / 100,
    h: Math.round(h * 100) / 100,
  };
}

export function matchedImageBox(pixelW: number, pixelH: number, x: number, y: number, height: number): { w: number; h: number } {
  const frameAspect = TILE_WIDTH / TILE_HEIGHT;
  const imageAspect = pixelW / Math.max(pixelH, 1);
  const maxW = Math.max(0.05, 1 - x);
  const maxH = Math.max(0.05, 1 - y);
  let h = Math.min(Math.max(height, 0.05), maxH);
  let w = h * (imageAspect / frameAspect);
  if (w > maxW) {
    w = maxW;
    h = Math.min(w * (frameAspect / imageAspect), maxH);
    w = h * (imageAspect / frameAspect);
  }
  return {
    w: Math.round(Math.min(Math.max(w, 0.05), maxW) * 100) / 100,
    h: Math.round(Math.min(Math.max(h, 0.05), maxH) * 100) / 100,
  };
}

export function drawLayerBox(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, radius: number) {
  const curve = Math.max(0, Math.min(radius, 0.5)) * Math.min(Math.max(w, 0), Math.max(h, 0));
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, curve);
  ctx.fill();
}
