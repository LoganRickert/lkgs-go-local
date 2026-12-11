/** Which depth layer owns a point on the framed tile. Later layers win overlaps. */

import type { DepthRegion } from "./api";

export type DepthCurve = { focus: number; depthScale: number; depthEase: number };

/** Later regions overwrite, using the same half-open boxes as curveAt. -1 is the full frame. */
export function fillOwnerMap(owners: Int16Array, width: number, height: number, regions: DepthRegion[]) {
  owners.fill(-1);
  regions.forEach((region, index) => {
    const left = Math.max(0, Math.floor(region.x * width));
    const top = Math.max(0, Math.floor(region.y * height));
    const right = Math.min(width, Math.ceil((region.x + region.w) * width));
    const bottom = Math.min(height, Math.ceil((region.y + region.h) * height));
    for (let y = top; y < bottom; y += 1) {
      const py = (y + 0.5) / height;
      if (py < region.y || py >= region.y + region.h) continue;
      const row = y * width;
      for (let x = left; x < right; x += 1) {
        const px = (x + 0.5) / width;
        if (px < region.x || px >= region.x + region.w) continue;
        owners[row + x] = index;
      }
    }
  });
}

export function curveAt(x: number, y: number, base: DepthCurve, regions: DepthRegion[]): DepthCurve {
  let chosen = base;
  for (const region of regions) {
    const right = region.x + region.w;
    const bottom = region.y + region.h;
    if (x >= region.x && x < right && y >= region.y && y < bottom) {
      chosen = {
        focus: region.focus,
        depthScale: region.depth_scale,
        depthEase: region.depth_ease || 0,
      };
    }
  }
  return chosen;
}
