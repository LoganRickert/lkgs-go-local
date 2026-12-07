import type { Layer } from "./api";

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
  lines.forEach((line, index) => {
    const width = ctx.measureText(line).width;
    let left = x;
    if (layer.align === "center") left = x + (w - width) / 2;
    if (layer.align === "right") left = x + w - width;
    ctx.fillText(line, left, y + index * lineHeight);
  });
  ctx.restore();
}

export function drawLayerBox(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, radius: number) {
  const curve = Math.max(0, Math.min(radius, 0.5)) * Math.min(Math.max(w, 0), Math.max(h, 0));
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, curve);
  ctx.fill();
}
