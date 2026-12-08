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
  const safeZoom = Math.max(zoom, 0.05);
  const px = Math.min(Math.max(panX, -1), 1);
  const py = Math.min(Math.max(panY, -1), 1);
  const imageW = Math.max(imageWidth, 1);
  const imageH = Math.max(imageHeight, 1);
  const frameAspect = Math.max(frameWidth, 1) / Math.max(frameHeight, 1);
  const imageAspect = imageW / imageH;
  let destW: number;
  let destH: number;
  let fitW: number;
  let fitH: number;
  if (fitMode === "width") {
    destW = 1;
    destH = Math.min(1, frameAspect / imageAspect);
    fitW = imageW;
    fitH = imageH;
    if (destH >= 1) {
      fitH = Math.min(imageH, imageW / frameAspect);
      fitW = fitH * frameAspect;
    }
  } else {
    destH = 1;
    destW = Math.min(1, imageAspect / frameAspect);
    fitW = imageW;
    fitH = imageH;
    if (destW >= 1) {
      fitW = Math.min(imageW, imageH * frameAspect);
      fitH = fitW / frameAspect;
    }
  }
  const scale = Math.min(1, 1 / safeZoom);
  const srcW = Math.max(fitW * scale, 1);
  const srcH = Math.max(fitH * scale, 1);
  return {
    srcX: Math.max(imageW - srcW, 0) * (px + 1) / 2,
    srcY: Math.max(imageH - srcH, 0) * (py + 1) / 2,
    srcW,
    srcH,
    destX: (1 - destW) / 2,
    destY: (1 - destH) / 2,
    destW,
    destH,
  };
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
