/** Keep this list in step with server/app/services/keyframes.py. */

import type { DepthRegion, Keyframe, Layer, Photo } from "./api";

export type FieldMode = "number" | "hold";

export type FieldDef = { name: string; mode: FieldMode };

export const FRAMING_FIELDS: FieldDef[] = [
  { name: "zoom", mode: "number" },
  { name: "focus", mode: "number" },
  { name: "pan_x", mode: "number" },
  { name: "pan_y", mode: "number" },
  { name: "view_roll", mode: "number" },
  { name: "depth_scale", mode: "number" },
  { name: "depth_ease", mode: "number" },
  { name: "auto_focus", mode: "hold" },
];

const COMMON_FIELDS: FieldDef[] = [
  { name: "x", mode: "number" },
  { name: "y", mode: "number" },
  { name: "w", mode: "number" },
  { name: "h", mode: "number" },
  { name: "rotation", mode: "number" },
  { name: "opacity", mode: "number" },
  { name: "depth", mode: "number" },
  { name: "color", mode: "hold" },
];

const LAYER_EXTRAS: Record<string, FieldDef[]> = {
  rect: [
    { name: "radius", mode: "number" },
    { name: "thickness", mode: "number" },
  ],
  text: [
    { name: "text", mode: "hold" },
    { name: "font", mode: "hold" },
    { name: "font_size", mode: "number" },
    { name: "align", mode: "hold" },
    { name: "valign", mode: "hold" },
    { name: "bold", mode: "hold" },
    { name: "italic", mode: "hold" },
    { name: "thickness", mode: "number" },
  ],
  image: [
    { name: "radius", mode: "number" },
    { name: "fit", mode: "hold" },
  ],
};

export const FIELD_LABELS: Record<string, string> = {
  zoom: "Zoom",
  focus: "Focus",
  auto_focus: "Auto Focus",
  pan_x: "X Position",
  pan_y: "Y Position",
  view_roll: "Rotation",
  depth_scale: "Depth",
  depth_ease: "Depth Ease",
  x: "X",
  y: "Y",
  w: "Width",
  h: "Height",
  rotation: "Rotation",
  opacity: "Opacity",
  depth: "Depth",
  thickness: "Thickness",
  color: "Color",
  radius: "Corner Radius",
  fit: "Image Fit",
  text: "Text",
  font: "Font",
  font_size: "Text Size",
  align: "Alignment",
  valign: "Vertical Alignment",
  bold: "Bold",
  italic: "Italic",
};

export function fieldsFor(kind: string): FieldDef[] {
  return [...COMMON_FIELDS, ...(LAYER_EXTRAS[kind] ?? [])];
}

/** Keep in step with REGION_FIELDS in server/app/services/keyframes.py. */
export const REGION_FIELDS: FieldDef[] = [
  { name: "x", mode: "number" },
  { name: "y", mode: "number" },
  { name: "w", mode: "number" },
  { name: "h", mode: "number" },
  { name: "focus", mode: "number" },
  { name: "depth_scale", mode: "number" },
  { name: "depth_ease", mode: "number" },
];

export function layerKey(layer: Layer, index: number): string {
  if (layer.id) return String(layer.id);
  if (layer.localKey) return layer.localKey;
  return `index:${index}`;
}

export function overlayKeyframe(photo: Photo, moment: number): Photo {
  const keyframes = photo.keyframes ?? [];
  const times = keyframes.map((row) => row.time);
  const framing = { ...framingDefaults(photo) };
  for (const field of FRAMING_FIELDS) {
    const value = resolve(field.mode, framing[field.name], framingEvents(keyframes, field.name), moment, times);
    if (field.mode === "number") framing[field.name] = Number(value);
    else if (typeof value === "boolean") framing[field.name] = value;
  }
  return {
    ...photo,
    zoom: Number(framing.zoom),
    focus: Number(framing.focus),
    auto_focus: framing.auto_focus === true,
    pan_x: Number(framing.pan_x),
    pan_y: Number(framing.pan_y),
    view_roll: Number(framing.view_roll),
    depth_scale: Number(framing.depth_scale),
    depth_ease: Number(framing.depth_ease),
    layers: photo.layers.map((layer, index) => overlayLayer(keyframes, layer, index, moment, times)),
    depth_regions: (photo.depth_regions ?? []).map((region, index) => overlayRegion(keyframes, region, index, moment, times)),
  };
}

export function writeFraming(keyframes: Keyframe[], moment: number, patch: Record<string, number | boolean>): Keyframe[] {
  return writeFields(keyframes, moment, (row) => {
    row.framing = { ...row.framing, ...patch };
  });
}

export function writeRegion(
  keyframes: Keyframe[],
  moment: number,
  key: string,
  patch: Record<string, number>,
): Keyframe[] {
  return writeFields(keyframes, moment, (row) => {
    const regions = row.regions ?? {};
    row.regions = { ...regions, [key]: { ...(regions[key] ?? {}), ...patch } };
  });
}

export function writeLayer(
  keyframes: Keyframe[],
  moment: number,
  key: string,
  patch: Record<string, number | string | boolean>,
): Keyframe[] {
  return writeFields(keyframes, moment, (row) => {
    row.layers = { ...row.layers, [key]: { ...(row.layers[key] ?? {}), ...patch } };
  });
}

export function framingSet(keyframes: Keyframe[], moment: number, name: string): boolean {
  const stamp = ms(moment);
  const row = keyframes.find((item) => ms(item.time) === stamp);
  return Boolean(row && Object.prototype.hasOwnProperty.call(row.framing, name));
}

export function regionKey(region: DepthRegion, index: number): string {
  if (region.id) return String(region.id);
  if (region.localKey) return region.localKey;
  return `index:${index}`;
}

export function regionSet(keyframes: Keyframe[], moment: number, key: string, name: string): boolean {
  const stamp = ms(moment);
  const row = keyframes.find((item) => ms(item.time) === stamp);
  const fields = row?.regions?.[key];
  return Boolean(fields && Object.prototype.hasOwnProperty.call(fields, name));
}

export function clearRegion(keyframes: Keyframe[], moment: number, key: string, name: string): Keyframe[] {
  const stamp = ms(moment);
  const next: Keyframe[] = [];
  for (const row of keyframes) {
    const fields = row.regions?.[key];
    if (ms(row.time) !== stamp || !fields || !Object.prototype.hasOwnProperty.call(fields, name)) {
      next.push(row);
      continue;
    }
    const kept = { ...fields };
    delete kept[name];
    const regions = { ...(row.regions ?? {}) };
    if (Object.keys(kept).length === 0) delete regions[key];
    else regions[key] = kept;
    if (Object.keys(row.framing).length === 0 && Object.keys(row.layers).length === 0 && Object.keys(regions).length === 0) continue;
    next.push({ ...row, regions });
  }
  return next;
}

export function layerSet(keyframes: Keyframe[], moment: number, key: string, name: string): boolean {
  const stamp = ms(moment);
  const row = keyframes.find((item) => ms(item.time) === stamp);
  const fields = row?.layers[key];
  return Boolean(fields && Object.prototype.hasOwnProperty.call(fields, name));
}

export function clearLayer(keyframes: Keyframe[], moment: number, key: string, name: string): Keyframe[] {
  const stamp = ms(moment);
  const next: Keyframe[] = [];
  for (const row of keyframes) {
    const fields = row.layers[key];
    if (ms(row.time) !== stamp || !fields || !Object.prototype.hasOwnProperty.call(fields, name)) {
      next.push(row);
      continue;
    }
    const kept = { ...fields };
    delete kept[name];
    const layers = { ...row.layers };
    if (Object.keys(kept).length === 0) delete layers[key];
    else layers[key] = kept;
    if (Object.keys(row.framing).length === 0 && Object.keys(layers).length === 0 && Object.keys(row.regions ?? {}).length === 0) continue;
    next.push({ ...row, layers });
  }
  return next;
}

export function clearFraming(keyframes: Keyframe[], moment: number, name: string): Keyframe[] {
  const stamp = ms(moment);
  const next: Keyframe[] = [];
  for (const row of keyframes) {
    if (ms(row.time) !== stamp || !Object.prototype.hasOwnProperty.call(row.framing, name)) {
      next.push(row);
      continue;
    }
    const framing = { ...row.framing };
    delete framing[name];
    if (Object.keys(framing).length === 0 && Object.keys(row.layers).length === 0 && Object.keys(row.regions ?? {}).length === 0) continue;
    next.push({ ...row, framing });
  }
  return next;
}

export function dropKeyframe(keyframes: Keyframe[], moment: number): Keyframe[] {
  const stamp = ms(moment);
  return keyframes.filter((row) => ms(row.time) !== stamp);
}

/** Next preview time in this direction. One interval, or the next saved keyframe, whichever comes first. The result stays inside the clip. */
export function nearestStop(moment: number, direction: -1 | 1, interval: number, marks: number[], start: number, end: number): number | null {
  const epsilon = 0.0005;
  if (direction < 0 && moment <= start + epsilon) return null;
  if (direction > 0 && moment >= end - epsilon) return null;
  const options: number[] = [];
  const byInterval = moment + direction * interval;
  const inside = (time: number) => direction > 0
    ? time > moment + epsilon && time <= end + epsilon
    : time < moment - epsilon && time >= start - epsilon;
  if (inside(byInterval)) options.push(byInterval);
  let keyTime: number | null = null;
  for (const mark of marks) {
    if (!inside(mark)) continue;
    if (keyTime === null || (direction > 0 ? mark < keyTime : mark > keyTime)) keyTime = mark;
  }
  if (keyTime !== null) options.push(keyTime);
  if (!options.length) return null;
  return direction > 0 ? Math.min(...options) : Math.max(...options);
}

export function applyChecked(
  keyframes: Keyframe[],
  moment: number,
  checked: {
    framing: Record<string, number | string | boolean>;
    layers: Record<string, Record<string, number | string | boolean>>;
    regions?: Record<string, Record<string, number>>;
  },
  direction: "left" | "right" | "all",
): Keyframe[] {
  const current = ms(moment);
  return keyframes.map((row) => {
    if (ms(row.time) === current || !inDirection(row.time, moment, direction)) return row;
    const framing = { ...row.framing };
    for (const [name, value] of Object.entries(checked.framing)) {
      if (Object.prototype.hasOwnProperty.call(framing, name)) framing[name] = value;
    }
    const layers = Object.fromEntries(Object.entries(row.layers).map(([key, fields]) => [key, { ...fields }]));
    for (const [key, fields] of Object.entries(checked.layers)) {
      const stored = layers[key];
      if (!stored) continue;
      for (const [name, value] of Object.entries(fields)) {
        if (Object.prototype.hasOwnProperty.call(stored, name)) stored[name] = value;
      }
    }
    const regions = Object.fromEntries(Object.entries(row.regions ?? {}).map(([key, fields]) => [key, { ...fields }]));
    for (const [key, fields] of Object.entries(checked.regions ?? {})) {
      const stored = regions[key];
      if (!stored) continue;
      for (const [name, value] of Object.entries(fields)) {
        if (Object.prototype.hasOwnProperty.call(stored, name)) stored[name] = value;
      }
    }
    return { ...row, framing, layers, regions };
  });
}

export function keyframesForSave(photo: Photo): Keyframe[] {
  return (photo.keyframes ?? []).map((row) => {
    const layers: Keyframe["layers"] = {};
    for (const [key, fields] of Object.entries(row.layers)) {
      const index = photo.layers.findIndex((layer, item) => layerKey(layer, item) === key);
      if (index < 0) continue;
      const layer = photo.layers[index];
      layers[layer.id ? String(layer.id) : `index:${index}`] = fields;
    }
    const regions: NonNullable<Keyframe["regions"]> = {};
    for (const [key, fields] of Object.entries(row.regions ?? {})) {
      const index = (photo.depth_regions ?? []).findIndex((region, item) => regionKey(region, item) === key);
      if (index < 0) continue;
      const region = photo.depth_regions[index];
      regions[region.id ? String(region.id) : `index:${index}`] = fields;
    }
    return { time: row.time, framing: row.framing, layers, regions };
  });
}

export function depthLayerTitle(index: number): string {
  return `Depth Layer ${index + 2}`;
}

export function layerTitle(layer: Layer): string {
  if (layer.kind === "text") return layer.text.trim().slice(0, 32) || "Text";
  if (layer.kind === "image") return "Image";
  return "Box";
}

export function layerHeading(layer: Layer, index: number, layers: Layer[]): string {
  const base = layerTitle(layer);
  let count = 0;
  let place = 1;
  layers.forEach((item, itemIndex) => {
    const title = layerTitle(item);
    if (title !== base) return;
    count += 1;
    if (itemIndex === index) place = count;
  });
  return count > 1 ? `${base} ${place}` : base;
}

export function formatField(name: string, value: unknown): string {
  if (typeof value === "boolean") return value ? "On" : "Off";
  if (typeof value === "number") {
    if (name === "depth_ease") return value <= 0 ? "Off" : `${Math.round(value * 100)}%`;
    if (name === "view_roll" || name === "rotation") return `${Math.round(value)}°`;
    return String(Math.round(value * 1000) / 1000);
  }
  if (name === "valign") {
    if (value === "middle") return "Middle";
    if (value === "bottom") return "Bottom";
    return "Top";
  }
  if (name === "fit") return value === "cover" ? "Fill" : "Fit";
  const text = String(value ?? "");
  return text.length > 48 ? `${text.slice(0, 48)}…` : text;
}

function overlayRegion(keyframes: Keyframe[], region: DepthRegion, index: number, moment: number, times: number[]): DepthRegion {
  const next = { ...region };
  const key = regionKey(region, index);
  for (const field of REGION_FIELDS) {
    const value = resolve("number", regionNumber(region, field.name), regionEvents(keyframes, key, field.name), moment, times);
    Object.assign(next, { [field.name]: Number(value) });
  }
  return next;
}

function regionNumber(region: DepthRegion, name: string): number {
  const value = region[name as keyof DepthRegion];
  return typeof value === "number" ? value : 0;
}

function regionEvents(keyframes: Keyframe[], key: string, name: string) {
  return keyframes
    .filter((row) => row.regions?.[key] && Object.prototype.hasOwnProperty.call(row.regions[key], name))
    .map((row) => ({ time: row.time, value: row.regions?.[key][name] ?? 0 }))
    .sort((a, b) => a.time - b.time);
}

function overlayLayer(keyframes: Keyframe[], layer: Layer, index: number, moment: number, times: number[]): Layer {
  const next = { ...layer };
  const key = layerKey(layer, index);
  for (const field of fieldsFor(layer.kind)) {
    const value = resolve(field.mode, layerValue(layer, field.name), layerEvents(keyframes, key, field.name), moment, times);
    Object.assign(next, { [field.name]: value });
  }
  return next;
}

function layerValue(layer: Layer, name: string): number | string | boolean {
  const value = layer[name as keyof Layer];
  if (typeof value === "number" || typeof value === "string" || typeof value === "boolean") return value;
  return "";
}

function framingDefaults(photo: Photo): Record<string, number | boolean> {
  return {
    zoom: photo.zoom,
    focus: photo.focus,
    auto_focus: photo.auto_focus === true,
    pan_x: photo.pan_x,
    pan_y: photo.pan_y,
    view_roll: photo.view_roll ?? 0,
    depth_scale: photo.depth_scale,
    depth_ease: photo.depth_ease ?? 0,
  };
}

function resolve(
  mode: FieldMode,
  fallback: number | string | boolean,
  events: { time: number; value: number | string | boolean }[],
  moment: number,
  times: number[],
) {
  const earlier = events.filter((item) => item.time <= moment + 1e-6);
  if (!earlier.length) {
    if (mode !== "number") return fallback;
    const later = events.filter((item) => item.time > moment + 1e-6);
    if (!later.length) return fallback;
    const right = later[0];
    const priors = times.filter((time) => time < right.time - 1e-6);
    if (!priors.length) return fallback;
    const leftTime = Math.max(...priors);
    if (moment + 1e-6 < leftTime) return fallback;
    return blend(leftTime, fallback, right.time, right.value, moment);
  }
  const left = earlier[earlier.length - 1];
  if (mode !== "number") return left.value;
  const later = events.filter((item) => item.time > moment + 1e-6);
  if (!later.length) return left.value;
  const right = later[0];
  return blend(left.time, left.value, right.time, right.value, moment);
}

function blend(
  leftTime: number,
  leftValue: number | string | boolean,
  rightTime: number,
  rightValue: number | string | boolean,
  moment: number,
) {
  const span = rightTime - leftTime;
  if (span <= 1e-9) return leftValue;
  const start = Number(leftValue);
  const end = Number(rightValue);
  if (!Number.isFinite(start) || !Number.isFinite(end)) return leftValue;
  const weight = Math.min(1, Math.max(0, (moment - leftTime) / span));
  return start + (end - start) * weight;
}

function framingEvents(keyframes: Keyframe[], name: string) {
  return keyframes
    .filter((row) => Object.prototype.hasOwnProperty.call(row.framing, name))
    .map((row) => ({ time: row.time, value: row.framing[name] }))
    .sort((a, b) => a.time - b.time);
}

function layerEvents(keyframes: Keyframe[], key: string, name: string) {
  return keyframes
    .filter((row) => row.layers[key] && Object.prototype.hasOwnProperty.call(row.layers[key], name))
    .map((row) => ({ time: row.time, value: row.layers[key][name] }))
    .sort((a, b) => a.time - b.time);
}

function writeFields(keyframes: Keyframe[], moment: number, edit: (row: Keyframe) => void): Keyframe[] {
  const stamp = ms(moment);
  const next = keyframes.map((row) => ({
    ...row,
    framing: { ...row.framing },
    layers: { ...row.layers },
    regions: { ...(row.regions ?? {}) },
  }));
  let row = next.find((item) => ms(item.time) === stamp);
  if (!row) {
    row = { time: moment, framing: {}, layers: {}, regions: {} };
    next.push(row);
    next.sort((a, b) => a.time - b.time);
  }
  edit(row);
  return next;
}

function inDirection(when: number, moment: number, direction: "left" | "right" | "all"): boolean {
  if (direction === "left") return when < moment - 1e-6;
  if (direction === "right") return when > moment + 1e-6;
  return true;
}

function ms(moment: number): number {
  return Math.round(moment * 1000);
}
