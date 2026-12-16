/** Light study behind Órbita. Each scene keeps its own material when the film is absent. */
export const HOUSE_PAL = [
  ["#f6f3ec", "#b7a18b", "#653f83"],
  ["#f1ede6", "#afbec1", "#7843b0"],
  ["#edf0ec", "#8197b4", "#572d82"],
  ["#f8f0e5", "#bf885e", "#874f6b"],
  ["#f8f0df", "#d59a47", "#794091"],
  ["#241d2c", "#644b4e", "#ce91ff"],
  ["#221c2d", "#705773", "#ddbcff"],
  ["#f5ece2", "#ba9583", "#7a53a4"],
] as const;

export function drawHouse(canvas: HTMLCanvasElement, scene: number, phase: number) {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (!width || !height) return;

  const ratio = Math.min(window.devicePixelRatio || 1, 1.65, 1500 / Math.max(width, height));
  const nextW = Math.round(width * ratio);
  const nextH = Math.round(height * ratio);
  if (canvas.width !== nextW || canvas.height !== nextH) {
    canvas.width = nextW;
    canvas.height = nextH;
  }

  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const [paper, wall, accent] = HOUSE_PAL[scene] ?? HOUSE_PAL[0];
  const mobile = width < 760 || width / height < 1.2;
  const size = mobile ? Math.min(width * 0.95, height * 0.53) : Math.min(width * 0.49, height * 0.86);
  const originX = width * (mobile ? 0.51 : 0.735);
  const originY = height * (mobile ? 0.304 : 0.48);

  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, width, height);
  const fill = ctx.createLinearGradient(0, height, width, 0);
  fill.addColorStop(0, paper);
  fill.addColorStop(1, wall);
  ctx.fillStyle = fill;
  ctx.fillRect(0, 0, width, height);

  ctx.save();
  ctx.translate(originX, originY);
  ctx.scale(size, size);
  ctx.lineWidth = 0.002;

  const arch = (x: number, y: number, w: number, l: number) => {
    ctx.beginPath();
    ctx.moveTo(x - w, y + l);
    ctx.lineTo(x - w, y);
    ctx.arc(x, y, w, Math.PI, Math.PI * 2);
    ctx.lineTo(x + w, y + l);
    ctx.closePath();
  };

  for (let k = 0; k < 6; k++) {
    const w = 0.69 - 0.067 * k;
    const x = 0.038 * Math.sin(phase + k * 0.37);
    const y = 0.01 - 0.03 * k;
    arch(x, y, w, 1.9);
    const shade = ctx.createLinearGradient(-w, 0, w, 0);
    shade.addColorStop(0, wall);
    shade.addColorStop(0.28, paper);
    shade.addColorStop(0.79, wall);
    shade.addColorStop(1, paper);
    ctx.fillStyle = shade;
    ctx.fill();
    ctx.strokeStyle = "#ffffff55";
    ctx.stroke();
  }

  ctx.save();
  arch(0, -0.105, 0.325, 1.9);
  ctx.clip();
  const opening = ctx.createLinearGradient(-0.28, -0.35, 0.23, 0.39);
  opening.addColorStop(0, paper);
  opening.addColorStop(0.65, wall);
  opening.addColorStop(1, accent);
  ctx.fillStyle = opening;
  ctx.fillRect(-1, -1, 2, 2);
  for (let k = -6; k < 8; k++) {
    ctx.fillStyle = k % 2 ? "#ffffff24" : "#2c183011";
    ctx.fillRect(0.065 * k, -0.6, 0.004, 1.5);
  }
  ctx.restore();

  const glow = ctx.createRadialGradient(0.15, -0.21, 0.004, 0.15, -0.21, 0.34);
  glow.addColorStop(0, "#fffde782");
  glow.addColorStop(1, "#fffdea00");
  ctx.fillStyle = glow;
  ctx.fillRect(-0.5, -0.6, 1.2, 1.3);
  ctx.fillStyle = "#261b3436";
  ctx.beginPath();
  ctx.ellipse(0, 0.32, 0.36, 0.046, 0, 0, 7);
  ctx.fill();

  const circle = (x: number, y: number, r: number, color: string) => {
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fillStyle = color;
    ctx.fill();
  };

  ctx.save();
  ctx.translate(0, 0.015 * Math.sin(phase));
  ctx.strokeStyle = accent;
  ctx.lineWidth = 0.006;
  ctx.lineCap = "round";
  ctx.shadowColor = "#2110224f";
  ctx.shadowBlur = 13;
  ctx.shadowOffsetY = 6;
  const metallic = ctx.createLinearGradient(-0.22, -0.21, 0.19, 0.21);
  metallic.addColorStop(0, "#ece0d7");
  metallic.addColorStop(0.27, "#7b7281");
  metallic.addColorStop(0.52, "#38303e");
  metallic.addColorStop(0.94, "#201a27");
  metallic.addColorStop(1, accent);

  const k = scene;
  if (k === 0 || k === 7) {
    circle(0.075, -0.13, 0.137, "#fff8d8de");
    ctx.rotate(-0.13);
    ctx.beginPath();
    ctx.ellipse(-0.032, 0.146, 0.224, 0.139, 0, 0, 7);
    ctx.fillStyle = metallic;
    ctx.fill();
  } else if (k === 1) {
    for (let q = 0; q < 13; q++) {
      ctx.rotate(0.09);
      ctx.beginPath();
      ctx.ellipse(0, 0, 0.284, 0.036 + q * 0.007, phase * 0.12, 0, 7);
      ctx.strokeStyle = q === 7 ? accent : "#ffffffaa";
      ctx.lineWidth = 0.0025;
      ctx.stroke();
    }
  } else if (k === 2) {
    ctx.strokeStyle = accent;
    ctx.lineWidth = 0.012;
    ctx.beginPath();
    ctx.arc(0.07, -0.02, 0.107, 0, 7);
    ctx.moveTo(0.147, 0.055);
    ctx.lineTo(0.232, 0.14);
    ctx.stroke();
  } else if (k === 3) {
    ctx.fillStyle = metallic;
    ctx.beginPath();
    ctx.arc(0, 0.104, 0.208, Math.PI, 2 * Math.PI);
    ctx.fill();
    ctx.fillRect(-0.25, 0.122, 0.5, 0.036);
    circle(0, -0.125, 0.034, "#57404e");
  } else if (k === 4) {
    ctx.rotate(-0.17);
    ctx.fillStyle = "#fcf4e6";
    ctx.fillRect(-0.18, -0.238, 0.36, 0.48);
    ctx.fillStyle = wall;
    ctx.fillRect(-0.158, -0.21, 0.316, 0.35);
    circle(0.019, -0.056, 0.095, accent);
  } else if (k === 5) {
    ctx.rotate(-0.22);
    for (let q = -2; q <= 2; q++) {
      for (let r = -2; r <= 2; r++) {
        const hot = q === 1 && r === -1;
        ctx.fillStyle = hot ? accent : "#f1dfc8af";
        ctx.fillRect(q * 0.087 - 0.037, r * 0.087 - 0.037, 0.072, 0.072);
      }
    }
  } else if (k === 6) {
    ctx.rotate(0.18 * phase);
    for (let q = 0; q < 20; q++) {
      ctx.rotate(Math.PI / 10);
      const r = 0.174 + 0.069 * Math.cos(q * 1.256 + phase * 0.44);
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.lineTo(r, 0);
      ctx.strokeStyle = "#f2dfff70";
      ctx.lineWidth = 0.001;
      ctx.stroke();
      circle(r, 0, 0.013, q % 4 === 0 ? accent : "#fdf1dc");
    }
  }
  ctx.restore();
  ctx.restore();
}
