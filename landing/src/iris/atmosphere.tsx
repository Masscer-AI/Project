import { useEffect, useRef } from "react";

/** Still crystal from the IRIS home study. It holds the frame until a film is playing. */
export function Crystal({ className }: { className?: string }) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const etch = ref.current;
    const c = etch?.getContext("2d");
    if (!c) return;

    c.clearRect(0, 0, 1000, 550);
    const g = c.createLinearGradient(80, 70, 910, 475);
    ["#81cfff", "#f1e9ff", "#b38aff", "#8054fe", "#9af0ff"].forEach((color, i) => {
      g.addColorStop(i / 4, color);
    });
    c.lineCap = "round";
    c.lineJoin = "round";
    c.strokeStyle = g;
    c.fillStyle = g;
    c.shadowColor = "#9b64ff";
    c.shadowBlur = 13;

    const path = (d: string, w: number) => {
      c.lineWidth = w;
      c.stroke(new Path2D(d));
    };
    const circle = (x: number, y: number, r: number, w = 0, s = 0, e = Math.PI * 2) => {
      c.beginPath();
      c.arc(x, y, r, s, e);
      if (w) {
        c.lineWidth = w;
        c.stroke();
      } else {
        c.fill();
      }
    };

    path("M66 277 Q486 -93 934 277 Q511 644 66 277Z", 11);
    path("M162 171Q496 -64 837 170M170 386Q482 609 830 385", 3);
    circle(500, 275, 158, 6);
    circle(500, 275, 137, 16, 0.26, 3.64);
    circle(500, 275, 137, 16, 3.96, 6.12);
    circle(500, 275, 101, 4);
    circle(500, 275, 82, 13, 1.46, 6.9);
    for (let k = 0; k < 80; k++) {
      const a = (k * Math.PI) / 40;
      circle(500, 275, 115, k % 5 === 0 ? 7 : 2, a, a + 0.017);
    }
    for (const flip of [-1, 1]) {
      c.save();
      c.translate(500, 275);
      c.scale(flip, 1);
      c.translate(-500, -275);
      for (let j = -2; j <= 2; j++) {
        const y = 275 + 37 * j;
        const x = 875 - Math.abs(j) * 63;
        path(`M${659 - Math.abs(j) * 5} ${y}h32l22 ${j * 10}H${x}`, j === 0 ? 7 : 4);
        circle(x, y + j * 10, 6);
      }
      path("M627 179 682 124H791M616 381 667 432H748", 4);
      circle(791, 124, 7);
      circle(748, 432, 7);
      c.restore();
    }
    const pupil = c.createRadialGradient(488, 262, 2, 500, 275, 54);
    pupil.addColorStop(0, "#fffbe2");
    pupil.addColorStop(0.5, "#f4ce94");
    pupil.addColorStop(1, "#b77744");
    c.fillStyle = pupil;
    c.shadowColor = "#ffc682";
    c.shadowBlur = 36;
    circle(500, 275, 39);
  }, []);

  return <canvas ref={ref} className={className} width={1000} height={550} aria-hidden="true" />;
}

type WiresProps = {
  paused: boolean;
  className?: string;
};

/** Traveling light along the fibers. Stops when motion is paused. */
export function Wires({ paused, className }: WiresProps) {
  const ref = useRef<HTMLCanvasElement>(null);
  const pausedRef = useRef(paused);
  pausedRef.current = paused;

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;

    let width = 0;
    let height = 0;
    let ratio = 1;
    let clock = 0;
    let last = 0;
    let px = 0;
    let py = 0;
    let frame = 0;

    const point = (k: number, x: number, t: number): [number, number] => {
      const q = k % 5;
      const group = Math.floor(k / 5);
      const baseY = group === 0 ? 0.17 : group === 1 ? 0.84 : 0.58;
      const y =
        baseY +
        (q - 2) * 0.013 +
        (0.08 + 0.025 * group) * Math.sin(5.1 * x + t * 0.35 + group * 2.6 + q * 0.26) +
        0.037 * Math.cos(x * 9 - t * 0.52 + k * 0.29) +
        py * 0.025;
      return [x * width + px * 6, y * height];
    };

    const draw = (t: number) => {
      const c = ctx;
      c.setTransform(ratio, 0, 0, ratio, 0, 0);
      c.clearRect(0, 0, width, height);
      c.globalCompositeOperation = "lighter";
      const mobile = width < 760;
      const count = mobile ? 10 : 15;
      for (let k = 0; k < count; k++) {
        const color = k % 5 === 3 ? "124,200,255" : k % 5 === 1 ? "243,169,226" : "166,107,255";
        const alpha = k % 5 === 2 ? 0.39 : 0.22;
        const grad = c.createLinearGradient(0, 0, width, 0);
        [0.48, 0.08, 0.12, 0.54, 0.18, 0.78].forEach((v, i) => {
          grad.addColorStop(i / 5, `rgba(${color},${alpha * v})`);
        });
        c.beginPath();
        for (let u = 0; u <= 88; u++) {
          const [x, y] = point(k, u / 88, t);
          if (!u) c.moveTo(x, y);
          else c.lineTo(x, y);
        }
        c.lineWidth = k % 5 === 2 ? 1.35 : 0.78;
        c.strokeStyle = grad;
        c.stroke();
        for (let j = 0; j < 2; j++) {
          let q = (t * (0.062 + (k % 4) * 0.019) + k * 0.196 + j * 0.51) % 1;
          const side = k % 4 === 1 ? -1 : 1;
          if (side < 0) q = 1 - q;
          const [x, y] = point(k, q, t);
          c.globalAlpha = (mobile ? 0.5 : q > 0.48 ? 0.95 : 0.4) * (k % 5 === 2 ? 1 : 0.62);
          const tail = c.createLinearGradient(x - side * width * 0.065, 0, x, 0);
          tail.addColorStop(0, `rgba(${color},0)`);
          tail.addColorStop(1, `rgba(${color},.96)`);
          c.strokeStyle = tail;
          c.lineWidth = 1.3;
          c.beginPath();
          for (let m = 0; m < 10; m++) {
            const p = point(k, q - side * (9 - m) * 0.007, t);
            if (!m) c.moveTo(p[0], p[1]);
            else c.lineTo(p[0], p[1]);
          }
          c.stroke();
          c.shadowColor = `rgb(${color})`;
          c.shadowBlur = 8;
          c.fillStyle = "#e8dfff";
          c.fillRect(x - 2, y - 1, 4, 2);
          c.shadowBlur = 0;
          c.globalAlpha = 1;
        }
      }
    };

    const resize = () => {
      width = window.innerWidth;
      height = window.innerHeight;
      ratio = Math.min(window.devicePixelRatio || 1, 1.6);
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      draw(clock);
    };

    const onMove = (e: PointerEvent) => {
      if (pausedRef.current || e.pointerType !== "mouse" || !width || !height) return;
      px = e.clientX / width - 0.5;
      py = e.clientY / height - 0.5;
      document.documentElement.style.setProperty("--mx", `${px * 18}px`);
    };

    const loop = (ms: number) => {
      if (!last) last = ms;
      if (!pausedRef.current && !document.hidden && ms - last > 32) {
        clock += Math.min(0.08, (ms - last) / 1000);
        draw(clock);
        last = ms;
      } else if (pausedRef.current) {
        last = ms;
      }
      frame = requestAnimationFrame(loop);
    };

    resize();
    frame = requestAnimationFrame(loop);
    window.addEventListener("resize", resize);
    window.addEventListener("pointermove", onMove);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", resize);
      window.removeEventListener("pointermove", onMove);
    };
  }, []);

  return <canvas ref={ref} className={className} aria-hidden="true" />;
}
