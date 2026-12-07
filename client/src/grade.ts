/** Same steps as server/app/services/grade.py. */

export type Grade = {
  brightness: number;
  contrast: number;
  saturation: number;
  warmth: number;
  tint: number;
  hue: number;
};

export function gradeIsFlat(grade: Grade): boolean {
  return (
    Math.abs(grade.brightness) < 0.0001 &&
    Math.abs(grade.contrast) < 0.0001 &&
    Math.abs(grade.saturation) < 0.0001 &&
    Math.abs(grade.warmth) < 0.0001 &&
    Math.abs(grade.tint) < 0.0001 &&
    Math.abs(grade.hue) < 0.01
  );
}

export function gradeRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  grade: Grade,
) {
  if (gradeIsFlat(grade)) return;
  const left = Math.max(0, Math.floor(x));
  const top = Math.max(0, Math.floor(y));
  const width = Math.min(ctx.canvas.width - left, Math.ceil(x + w) - left);
  const height = Math.min(ctx.canvas.height - top, Math.ceil(y + h) - top);
  if (width < 1 || height < 1) return;
  const image = ctx.getImageData(left, top, width, height);
  applyGrade(image.data, grade);
  ctx.putImageData(image, left, top);
}

function applyGrade(pixels: Uint8ClampedArray, grade: Grade) {
  const hue = Math.abs(grade.hue) >= 0.01 ? hueMatrix(grade.hue) : null;
  const saturate = Math.abs(grade.saturation) >= 0.0001;
  const amount = 1 + grade.saturation;
  const warm = Math.abs(grade.warmth) >= 0.0001 || Math.abs(grade.tint) >= 0.0001;
  const contrast = Math.abs(grade.contrast) >= 0.0001;
  const scale = 1 + grade.contrast;
  for (let i = 0; i < pixels.length; i += 4) {
    let red = pixels[i] / 255;
    let green = pixels[i + 1] / 255;
    let blue = pixels[i + 2] / 255;
    if (hue) {
      const nextRed = hue[0] * red + hue[1] * green + hue[2] * blue;
      const nextGreen = hue[3] * red + hue[4] * green + hue[5] * blue;
      const nextBlue = hue[6] * red + hue[7] * green + hue[8] * blue;
      red = nextRed;
      green = nextGreen;
      blue = nextBlue;
    }
    if (saturate) {
      const luma = red * 0.2126 + green * 0.7152 + blue * 0.0722;
      red = luma + (red - luma) * amount;
      green = luma + (green - luma) * amount;
      blue = luma + (blue - luma) * amount;
    }
    if (warm) {
      red += grade.warmth * 0.2 + grade.tint * 0.1;
      green += grade.tint * -0.15;
      blue += grade.warmth * -0.2 + grade.tint * 0.05;
    }
    if (contrast) {
      red = (red - 0.5) * scale + 0.5;
      green = (green - 0.5) * scale + 0.5;
      blue = (blue - 0.5) * scale + 0.5;
    }
    red += grade.brightness;
    green += grade.brightness;
    blue += grade.brightness;
    pixels[i] = clampByte(red);
    pixels[i + 1] = clampByte(green);
    pixels[i + 2] = clampByte(blue);
  }
}

function hueMatrix(degrees: number): number[] {
  const angle = (degrees * Math.PI) / 180;
  const cosine = Math.cos(angle);
  const sine = Math.sin(angle);
  return [
    0.213 + cosine * 0.787 - sine * 0.213,
    0.715 - cosine * 0.715 - sine * 0.715,
    0.072 - cosine * 0.072 + sine * 0.928,
    0.213 - cosine * 0.213 + sine * 0.143,
    0.715 + cosine * 0.285 + sine * 0.14,
    0.072 - cosine * 0.072 - sine * 0.283,
    0.213 - cosine * 0.213 - sine * 0.787,
    0.715 - cosine * 0.715 + sine * 0.715,
    0.072 + cosine * 0.928 + sine * 0.072,
  ];
}

function clampByte(value: number): number {
  return Math.max(0, Math.min(255, Math.round(value * 255)));
}
