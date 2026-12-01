import type { ChallengeResponse, TrajectoryPoint } from "@cursora/api-client";
import { useEffect, useRef, type PointerEvent } from "react";

import { Panel, WidgetCard } from "@/components/card";

type Point = [number, number];

const DOT_RADIUS = 10;
const INSTRUCTIONS_ID = "cursora-route-instructions";

const toPoint = (p: number[]): Point => [p[0] ?? 0, p[1] ?? 0];
const distance = (a: Point, b: Point) => Math.hypot(a[0] - b[0], a[1] - b[1]);
// One decimal is far below a CSS pixel and keeps the answer small.
const round = (n: number) => Math.round(n * 10) / 10;

/**
 * The route CAPTCHA: drag the dot from the start of the route to the ring at its end, staying in
 * the shaded band. One drag is one answer: releasing the dot sends it, wherever it is, and the
 * server decides (a drag that stops short counts as a failed attempt, BR-18).
 *
 * TODO(team): the API rejects drags over 20 s (MAX_DURATION_MS), while BR-17 gives the pointer
 * task 2 minutes, so a slow human drag fails today.
 * TODO(team): the keyboard and on-screen arrow variant (BR-41, FR-31, WCAG 2.5.7) — it needs
 * ten times the pointer limit (20 minutes), which the API does not allow yet.
 * TODO(team): BR-16 names "draw a line without touching the shapes" as the MVP task; the API and
 * CAPTHCA-20 implement this route task. Update BR-16 or replace the task.
 */
export function RouteChallengeState({
  challenge,
  onAnswer,
}: {
  challenge: ChallengeResponse;
  onAnswer?: (trajectory: TrajectoryPoint[]) => void;
}) {
  const { width, height, tolerance } = challenge;
  const route = challenge.route.map(toPoint);
  const start = route[0] ?? [0, 0];

  const canvasRef = useRef<HTMLCanvasElement>(null);
  const dot = useRef<Point>(start);
  const drag = useRef<{ startedAt: number; samples: TrajectoryPoint[] } | null>(null);
  const answered = useRef(false);

  const redraw = () => draw(canvasRef.current, challenge, dot.current);
  useEffect(redraw);

  // Pointer position in canvas pixels; the canvas may be scaled down to fit the card.
  const canvasPoint = (event: PointerEvent<HTMLCanvasElement>): Point => {
    const rect = event.currentTarget.getBoundingClientRect();
    return [
      ((event.clientX - rect.left) * width) / rect.width,
      ((event.clientY - rect.top) * height) / rect.height,
    ];
  };

  const record = (event: PointerEvent<HTMLCanvasElement>) => {
    if (!drag.current) return;
    const point = canvasPoint(event);
    drag.current.samples.push({
      t: round(event.timeStamp - drag.current.startedAt),
      x: round(point[0]),
      y: round(point[1]),
    });
    dot.current = point;
    redraw();
  };

  return (
    <WidgetCard state="captcha" title="One more step">
      <Panel className="flex flex-col gap-2.5">
        <p id={INSTRUCTIONS_ID} className="text-[12px] font-semibold">
          Drag the dot along the path to the ring. Stay inside the shaded band.
        </p>
        <canvas
          ref={canvasRef}
          role="img"
          aria-label="Path to follow with the dot"
          aria-describedby={INSTRUCTIONS_ID}
          style={{ aspectRatio: `${width} / ${height}` }}
          className="block w-full cursor-grab touch-none rounded-lg border border-white bg-white/80 active:cursor-grabbing"
          onPointerDown={(event) => {
            if (answered.current || drag.current || event.button !== 0) return;
            // The drag has to pick the dot up at the start of the route.
            if (distance(canvasPoint(event), start) > tolerance) return;
            event.currentTarget.setPointerCapture?.(event.pointerId);
            drag.current = { startedAt: event.timeStamp, samples: [] };
            record(event);
          }}
          onPointerMove={record}
          onPointerUp={(event) => {
            if (!drag.current) return;
            record(event);
            const { samples } = drag.current;
            drag.current = null;
            answered.current = true;
            onAnswer?.(samples);
          }}
          onPointerCancel={() => {
            // The browser took the pointer (a scroll, a system gesture): not the visitor's answer.
            drag.current = null;
            dot.current = start;
            redraw();
          }}
        />
      </Panel>
    </WidgetCard>
  );
}

function draw(canvas: HTMLCanvasElement | null, challenge: ChallengeResponse, dot: Point) {
  // Null where canvas is unsupported (jsdom in the tests).
  const ctx = canvas?.getContext("2d");
  if (!canvas || !ctx) return;

  const { width, height, tolerance } = challenge;
  const route = challenge.route.map(toPoint);
  const end = route.at(-1) ?? [0, 0];

  // Sharp on high-density screens: the backing store has device pixels, drawing uses canvas ones.
  const ratio = canvas.ownerDocument.defaultView?.devicePixelRatio ?? 1;
  if (canvas.width !== width * ratio) {
    canvas.width = width * ratio;
    canvas.height = height * ratio;
  }
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, width, height);

  // The widget's colour tokens, inherited from the shadow host.
  const style = getComputedStyle(canvas);
  const color = (token: string, fallback: string) =>
    style.getPropertyValue(`--color-cursora-${token}`).trim() || fallback;
  const accent = color("accent", "#2986cc");
  const blue = color("blue", "#0b5394");
  const success = color("success", "#6aa84f");

  const tracePath = () => {
    ctx.beginPath();
    route.forEach(([x, y], i) => (i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y)));
  };
  ctx.lineCap = "round";
  ctx.lineJoin = "round";

  // The band the server accepts: within `tolerance` of the route.
  tracePath();
  ctx.globalAlpha = 0.18;
  ctx.strokeStyle = accent;
  ctx.lineWidth = tolerance * 2;
  ctx.stroke();
  ctx.globalAlpha = 1;

  tracePath();
  ctx.setLineDash([6, 6]);
  ctx.lineWidth = 2;
  ctx.stroke();
  ctx.setLineDash([]);

  ctx.beginPath();
  ctx.arc(end[0], end[1], DOT_RADIUS + 4, 0, Math.PI * 2);
  ctx.lineWidth = 3;
  ctx.strokeStyle = success;
  ctx.stroke();

  ctx.beginPath();
  ctx.arc(dot[0], dot[1], DOT_RADIUS, 0, Math.PI * 2);
  ctx.fillStyle = blue;
  ctx.fill();
}
