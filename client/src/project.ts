import { TILE_HEIGHT, TILE_WIDTH, frameSource, stereoEye } from "./frame";

const WIDTH_FIELD = 100;

/** Zoom that grows the Fit to Width square until it fills a portrait tile. */
export function vrScreenZoom(frameWidth = TILE_WIDTH, frameHeight = TILE_HEIGHT): number {
  return Math.max(frameHeight / Math.max(frameWidth, 1), 1);
}

export type ViewRect = { x: number; y: number; w: number; h: number };

const painted = new Map<string, HTMLCanvasElement>();
const pixels = new WeakMap<HTMLImageElement, ImageData>();

/** True when that axis still has black around the photo, so position slides it instead of cropping. */
export function positionSlides(
  image: HTMLImageElement,
  fitMode: string,
  zoom: number,
  frameWidth: number,
  frameHeight: number,
  pack: string,
  eye: string,
): { x: boolean; y: boolean } {
  if (isVr180(image.naturalWidth, image.naturalHeight, pack)) {
    let scale = Math.max(zoom, 0.05);
    if (fitMode === "cover") scale *= vrScreenZoom(frameWidth, frameHeight);
    return {
      x: frameWidth * scale < frameWidth - 0.5,
      y: frameWidth * scale < frameHeight - 0.5,
    };
  }
  const box = frameSource(image.naturalWidth, image.naturalHeight, fitMode, 0, 0, zoom, frameWidth, frameHeight, pack, eye);
  return { x: box.destW < 0.999, y: box.destH < 0.999 };
}

export function isVr180(width: number, height: number, pack: string): boolean {
  if (pack !== "lr" && pack !== "tb") return false;
  const eye = stereoEye(width, height, pack, "lr");
  const viewW = eye?.w ?? width;
  const viewH = eye?.h ?? height;
  if (Math.min(viewW, viewH) < 8) return false;
  return Math.abs(viewW - viewH) <= 0.08 * Math.max(viewW, viewH);
}

/** Draw the Go frame. A VR180 eye is a perspective view. Anything else is a crop. */
export function paintFrame(
  ctx: CanvasRenderingContext2D,
  image: HTMLImageElement,
  fitMode: string,
  panX: number,
  panY: number,
  zoom: number,
  frameWidth: number,
  frameHeight: number,
  pack: string,
  eye: string,
  roll = 0,
): ViewRect {
  const region = stereoEye(image.naturalWidth, image.naturalHeight, pack, eye);
  if (!isVr180(image.naturalWidth, image.naturalHeight, pack)) {
    const box = frameSource(image.naturalWidth, image.naturalHeight, fitMode, panX, panY, zoom, frameWidth, frameHeight, pack, eye);
    const x = box.destX * frameWidth;
    const y = box.destY * frameHeight;
    const w = box.destW * frameWidth;
    const h = box.destH * frameHeight;
    if (Math.abs(roll) < 0.05) {
      ctx.drawImage(image, box.srcX, box.srcY, box.srcW, box.srcH, x, y, w, h);
      return { x, y, w, h };
    }
    ctx.save();
    ctx.translate(frameWidth / 2, frameHeight / 2);
    ctx.rotate((roll * Math.PI) / 180);
    ctx.translate(-frameWidth / 2, -frameHeight / 2);
    ctx.drawImage(image, box.srcX, box.srcY, box.srcW, box.srcH, x, y, w, h);
    ctx.restore();
    return { x: 0, y: 0, w: frameWidth, h: frameHeight };
  }
  const aim = perspectiveAim(fitMode, panX, panY, zoom, frameWidth, frameHeight);
  const key = [image.src, image.naturalWidth, image.naturalHeight, fitMode, panX, panY, zoom, frameWidth, frameHeight, pack, eye, roll].join("|");
  let sheet = painted.get(key);
  if (!sheet) {
    sheet = renderPerspective(image, region, aim, frameWidth, frameHeight, roll);
    painted.set(key, sheet);
    if (painted.size > 8) {
      const oldest = painted.keys().next().value;
      if (oldest !== undefined) painted.delete(oldest);
    }
  }
  ctx.drawImage(sheet, 0, 0);
  return { x: aim.destX * frameWidth, y: aim.destY * frameHeight, w: aim.viewW, h: aim.viewH };
}

type Aim = { yaw: number; pitch: number; hfov: number; viewW: number; viewH: number; destX: number; destY: number; destH: number };

function perspectiveAim(fitMode: string, panX: number, panY: number, zoom: number, frameWidth: number, frameHeight: number): Aim {
  let safeZoom = Math.max(zoom, 0.05);
  const px = Math.min(Math.max(panX, -1), 1);
  const py = Math.min(Math.max(panY, -1), 1);
  const frameW = Math.max(frameWidth, 1);
  const frameH = Math.max(frameHeight, 1);
  if (fitMode === "cover") safeZoom *= vrScreenZoom(frameW, frameH);
  const hfov = Math.min(zoomed(WIDTH_FIELD, safeZoom), (160 * Math.PI) / 180);
  const viewW = Math.max(Math.round(Math.min(frameW, frameW * safeZoom)), 1);
  const viewH = Math.max(Math.round(Math.min(frameH, frameW * safeZoom)), 1);
  const destH = viewH / frameH;
  const destX = Math.max(frameW - viewW, 0) * (px + 1) / 2 / frameW;
  const destY = Math.max(frameH - viewH, 0) * (py + 1) / 2 / frameH;
  const vfov = 2 * Math.atan(Math.tan(hfov / 2) / Math.max(viewW / viewH, 1e-6));
  const yaw = px * Math.max(Math.PI / 2 - hfov / 2, 0);
  const pitch = -py * Math.max(Math.PI / 2 - vfov / 2, 0);
  return { yaw, pitch, hfov, viewW, viewH, destX, destY, destH };
}

function zoomed(degrees: number, zoom: number) {
  const half = Math.tan((degrees * Math.PI) / 360) / zoom;
  return 2 * Math.atan(half);
}

function renderPerspective(
  image: HTMLImageElement,
  region: { x: number; y: number; w: number; h: number } | null,
  aim: Aim,
  frameWidth: number,
  frameHeight: number,
  roll: number,
): HTMLCanvasElement {
  const sheet = document.createElement("canvas");
  sheet.width = frameWidth;
  sheet.height = frameHeight;
  const ctx = sheet.getContext("2d");
  if (!ctx) return sheet;
  const source = pixelsOf(image);
  const originX = region?.x ?? 0;
  const originY = region?.y ?? 0;
  const sourceW = region?.w ?? image.naturalWidth;
  const sourceH = region?.h ?? image.naturalHeight;
  const aspect = Math.max(aim.viewW, 1) / Math.max(aim.viewH, 1);
  const vfov = 2 * Math.atan(Math.tan(aim.hfov / 2) / aspect);
  const cosYaw = Math.cos(aim.yaw);
  const sinYaw = Math.sin(aim.yaw);
  const cosPitch = Math.cos(aim.pitch);
  const sinPitch = Math.sin(aim.pitch);
  const tanH = Math.tan(aim.hfov / 2);
  const tanV = Math.tan(vfov / 2);
  const radians = (roll * Math.PI) / 180;
  const cosRoll = Math.cos(radians);
  const sinRoll = Math.sin(radians);
  const dy = Math.min(Math.max(Math.round(aim.destY * frameHeight), 0), Math.max(frameHeight - 1, 0));
  const dx = Math.min(Math.max(Math.round(aim.destX * frameWidth), 0), Math.max(frameWidth - 1, 0));
  const out = ctx.createImageData(frameWidth, frameHeight);
  const data = out.data;
  const src = source.data;
  const fullW = source.width;
  for (let row = 0; row < aim.viewH; row += 1) {
    const gy = 1 - (row + 0.5) / aim.viewH * 2;
    const cameraY = gy * tanV;
    for (let col = 0; col < aim.viewW; col += 1) {
      const gx = (col + 0.5) / aim.viewW * 2 - 1;
      const rawX = gx * tanH;
      const cameraX = cosRoll * rawX - sinRoll * cameraY;
      const cameraYRolled = sinRoll * rawX + cosRoll * cameraY;
      const turnedX = cosYaw * cameraX + sinYaw;
      const turnedZ = -sinYaw * cameraX + cosYaw;
      const worldY = cosPitch * cameraYRolled + sinPitch * turnedZ;
      const worldZ = -sinPitch * cameraYRolled + cosPitch * turnedZ;
      if (worldZ <= 0) continue;
      const longitude = Math.atan2(turnedX, worldZ);
      const latitude = Math.atan2(worldY, Math.hypot(turnedX, worldZ));
      const sx = (longitude / Math.PI + 0.5) * sourceW - 0.5 + originX;
      const sy = (0.5 - latitude / Math.PI) * sourceH - 0.5 + originY;
      const pixelX = dx + col;
      const pixelY = dy + row;
      if (pixelX >= frameWidth || pixelY >= frameHeight) continue;
      const pixel = pixelY * frameWidth + pixelX;
      const [r, g, b, a] = bilinear(src, fullW, source.height, sx, sy);
      data[pixel * 4] = r;
      data[pixel * 4 + 1] = g;
      data[pixel * 4 + 2] = b;
      data[pixel * 4 + 3] = a;
    }
  }
  ctx.putImageData(out, 0, 0);
  return sheet;
}

function pixelsOf(image: HTMLImageElement): ImageData {
  const cached = pixels.get(image);
  if (cached) return cached;
  const canvas = document.createElement("canvas");
  canvas.width = image.naturalWidth;
  canvas.height = image.naturalHeight;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return new ImageData(1, 1);
  ctx.drawImage(image, 0, 0);
  const data = ctx.getImageData(0, 0, canvas.width, canvas.height);
  pixels.set(image, data);
  return data;
}

function bilinear(src: Uint8ClampedArray, width: number, height: number, x: number, y: number): [number, number, number, number] {
  if (x < -1 || y < -1 || x > width || y > height) return [0, 0, 0, 0];
  const x0 = Math.floor(x);
  const y0 = Math.floor(y);
  const x1 = x0 + 1;
  const y1 = y0 + 1;
  const tx = x - x0;
  const ty = y - y0;
  const p00 = at(src, width, height, x0, y0);
  const p10 = at(src, width, height, x1, y0);
  const p01 = at(src, width, height, x0, y1);
  const p11 = at(src, width, height, x1, y1);
  return [0, 1, 2, 3].map((channel) => {
    const top = p00[channel] * (1 - tx) + p10[channel] * tx;
    const bottom = p01[channel] * (1 - tx) + p11[channel] * tx;
    return Math.round(top * (1 - ty) + bottom * ty);
  }) as [number, number, number, number];
}

function at(src: Uint8ClampedArray, width: number, height: number, x: number, y: number): [number, number, number, number] {
  if (x < 0 || y < 0 || x >= width || y >= height) return [0, 0, 0, 0];
  const i = (y * width + x) * 4;
  return [src[i], src[i + 1], src[i + 2], src[i + 3]];
}
