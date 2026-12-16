export const TILE_WIDTH = 372;
export const TILE_HEIGHT = 682;

export type FramePlacement = {
  srcX: number;
  srcY: number;
  srcW: number;
  srcH: number;
  destX: number;
  destY: number;
  destW: number;
  destH: number;
};

/** How many times Fit to Width must enlarge before the photo fills the tile. Below 1, the width fit already fills it. */
export function widthZoomFactor(
  imageWidth: number,
  imageHeight: number,
  frameWidth = TILE_WIDTH,
  frameHeight = TILE_HEIGHT,
): number {
  const frameAspect = Math.max(frameWidth, 1) / Math.max(frameHeight, 1);
  const imageAspect = Math.max(imageWidth, 1) / Math.max(imageHeight, 1);
  return imageAspect / frameAspect;
}

export function framePlacement(
  imageWidth: number,
  imageHeight: number,
  fitMode: string,
  panX: number,
  panY: number,
  zoom: number,
  frameWidth = TILE_WIDTH,
  frameHeight = TILE_HEIGHT,
): FramePlacement {
  const px = Math.min(Math.max(panX, -1), 1);
  const py = Math.min(Math.max(panY, -1), 1);
  const imageW = Math.max(imageWidth, 1);
  const imageH = Math.max(imageHeight, 1);
  const frameAspect = Math.max(frameWidth, 1) / Math.max(frameHeight, 1);
  let scale = Math.max(zoom, 0.05);
  if (fitMode === "cover") scale *= widthZoomFactor(imageW, imageH, frameWidth, frameHeight);
  scale = Math.max(scale, 0.05);
  const windowW = imageW / scale;
  const windowH = windowW / frameAspect;
  const srcW = Math.max(Math.min(imageW, windowW), 1);
  const srcH = Math.max(Math.min(imageH, windowH), 1);
  const destW = srcW >= windowW - 1e-6 ? 1 : srcW / windowW;
  const destH = srcH >= windowH - 1e-6 ? 1 : srcH / windowH;
  return {
    srcX: along(px, imageW - srcW),
    srcY: along(py, imageH - srcH),
    srcW,
    srcH,
    destX: along(px, 1 - destW),
    destY: along(py, 1 - destH),
    destW,
    destH,
  };
}

function along(pan: number, slack: number): number {
  return Math.max(slack, 0) * (pan + 1) / 2;
}

export type SourceBox = { x: number; y: number; w: number; h: number };

/** Left eye of a side by side bitmap. A square eye that is already stored alone returns null. */
export function stereoEye(width: number, height: number, pack: string, eye: string): SourceBox | null {
  if (pack === "lr") {
    if (width < height * 1.5) return null;
    const w = Math.floor(width / 2);
    return { x: eye === "rl" ? width - w : 0, y: 0, w, h: height };
  }
  if (pack === "tb") {
    if (height < width * 1.5) return null;
    const h = Math.floor(height / 2);
    return { x: 0, y: eye === "rl" ? height - h : 0, w: width, h };
  }
  return null;
}

export function frameSource(
  imageWidth: number,
  imageHeight: number,
  fitMode: string,
  panX: number,
  panY: number,
  zoom: number,
  frameWidth = TILE_WIDTH,
  frameHeight = TILE_HEIGHT,
  pack = "",
  eye = "",
): FramePlacement {
  const region = stereoEye(imageWidth, imageHeight, pack, eye);
  const box = framePlacement(region?.w ?? imageWidth, region?.h ?? imageHeight, fitMode, panX, panY, zoom, frameWidth, frameHeight);
  return {
    ...box,
    srcX: box.srcX + (region?.x ?? 0),
    srcY: box.srcY + (region?.y ?? 0),
  };
}

/** Median depth in the upper middle of the framed tile. Matches server subject_focus. */
export function subjectFocus(
  image: HTMLImageElement,
  fitMode: string,
  panX: number,
  panY: number,
  zoom: number,
  pack = "",
  eye = "",
): number {
  const width = image.naturalWidth || image.width;
  const height = image.naturalHeight || image.height;
  if (!width || !height) return 0.5;
  const placed = frameSource(width, height, fitMode, panX, panY, zoom, TILE_WIDTH, TILE_HEIGHT, pack, eye);
  const x0 = placed.srcX + placed.srcW * 0.2;
  const x1 = placed.srcX + placed.srcW * 0.8;
  const y0 = placed.srcY + placed.srcH * 0.18;
  const y1 = placed.srcY + placed.srcH * 0.5;
  const sampleW = Math.max(1, Math.min(96, Math.round(x1 - x0)));
  const sampleH = Math.max(1, Math.min(64, Math.round(y1 - y0)));
  const canvas = document.createElement("canvas");
  canvas.width = sampleW;
  canvas.height = sampleH;
  const context = canvas.getContext("2d", { willReadFrequently: true });
  if (!context) return 0.5;
  context.drawImage(image, x0, y0, Math.max(1, x1 - x0), Math.max(1, y1 - y0), 0, 0, sampleW, sampleH);
  const data = context.getImageData(0, 0, sampleW, sampleH).data;
  const values: number[] = [];
  for (let index = 0; index < data.length; index += 4) values.push(data[index] / 255);
  if (!values.length) return 0.5;
  values.sort((left, right) => left - right);
  const mid = (values.length - 1) / 2;
  const low = values[Math.floor(mid)];
  const high = values[Math.ceil(mid)];
  return Math.min(1, Math.max(0, (low + high) / 2));
}

/** Hue 0 at focus 0 and hue 360 at focus 1. */
export function focusRgb(focus: number): [number, number, number] {
  const hue = Math.min(Math.max(focus, 0), 1);
  const saturation = 0.8;
  const lightness = 0.48;
  const span = saturation * Math.min(lightness, 1 - lightness);
  const channel = (offset: number) => {
    const k = (offset + hue * 12) % 12;
    const mix = Math.max(Math.min(k - 3, 9 - k, 1), -1);
    return Math.round((lightness - span * mix) * 255);
  };
  return [channel(0), channel(8), channel(4)];
}
