/** Shared with server/app/services/quilt.py shape_disparity. Ease 0 stays linear. */

export function easedDepth(depth: number, focus: number, ease: number): number {
  const amount = Math.min(Math.max(ease || 0, 0), 1);
  if (amount <= 0) return depth;
  const width = 0.12 + (1 - amount) * 2.5;
  return focus + width * Math.tanh((depth - focus) / width);
}
