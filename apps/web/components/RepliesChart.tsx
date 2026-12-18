"use client";

import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import type { RepliesByWeek } from "@/lib/api/client";

type Week = RepliesByWeek["weeks"][number];

// Series colours in DESIGN.md §6.8 order. Sky is below 3:1 on white, so the chart always
// has a legend, end-of-line values, a hover tooltip and a table view.
const SERIES = [
  { key: "replies", label: "Replies", color: "var(--chart-1)" },
  { key: "interested", label: "Interested", color: "var(--chart-2)" },
] as const;

const HEIGHT = 240;
const PAD = { top: 12, right: 40, bottom: 28, left: 32 };

const weekLabel = (iso: string) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });

/** A round axis maximum with 4 steps: 4, 8, 12, 20, 40, 100… */
function niceMax(value: number): number {
  if (value <= 4) return 4;
  const step = Math.pow(10, Math.floor(Math.log10(value / 4)));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * step * 4 >= value) return m * step * 4;
  return Math.ceil(value / 4) * 4;
}

/** Width of the element the returned callback ref is attached to (re-attaches on remount). */
function useWidth<T extends HTMLElement>() {
  const [node, setNode] = useState<T | null>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    if (!node) return;
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(node);
    return () => observer.disconnect();
  }, [node]);
  return [setNode, width] as const;
}

/** Replies and interested replies per week: two lines, one axis, crosshair tooltip. */
export function RepliesChart({ weeks }: { weeks: Week[] }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const [asTable, setAsTable] = useState(false);

  const max = niceMax(Math.max(0, ...weeks.map((w) => w.replies)));
  const plotW = Math.max(0, width - PAD.left - PAD.right);
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const x = (i: number) => PAD.left + (weeks.length > 1 ? (i / (weeks.length - 1)) * plotW : plotW / 2);
  const y = (v: number) => PAD.top + plotH - (v / max) * plotH;
  const ticks = [0, 1, 2, 3, 4].map((i) => (max / 4) * i);
  const labelEvery = Math.max(1, Math.ceil(weeks.length / Math.max(1, Math.floor(plotW / 64))));
  const last = weeks.length - 1;
  const total = weeks.reduce((n, w) => n + w.replies, 0);
  // End labels only when the two line ends are apart; otherwise legend + tooltip carry it.
  const endsApart = last >= 0 && Math.abs(y(weeks[last].replies) - y(weeks[last].interested)) >= 14;

  function onMove(e: React.PointerEvent<SVGRectElement>) {
    const box = e.currentTarget.getBoundingClientRect();
    const rel = (e.clientX - box.left) / Math.max(1, box.width);
    setHover(Math.min(last, Math.max(0, Math.round(rel * last))));
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <ul className="m-0 flex list-none gap-4 p-0 text-xs text-body" aria-label="Legend">
          {SERIES.map((s) => (
            <li key={s.key} className="flex items-center gap-2">
              <span className="h-0.5 w-4 rounded-full" style={{ background: s.color }} aria-hidden />
              {s.label}
            </li>
          ))}
        </ul>
        <Button variant="ghost" size="sm" onClick={() => setAsTable(!asTable)}>
          {asTable ? "Show chart" : "Show as table"}
        </Button>
      </div>

      {asTable ? (
        <div className="max-h-[240px] overflow-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="label text-left">
                <th scope="col" className="py-2 font-medium">Week of</th>
                <th scope="col" className="py-2 text-right font-medium">Replies</th>
                <th scope="col" className="py-2 text-right font-medium">Interested</th>
              </tr>
            </thead>
            <tbody>
              {weeks.map((w) => (
                <tr key={w.week_start} className="border-t border-border">
                  <td className="py-1.5">{weekLabel(w.week_start)}</td>
                  <td className="py-1.5 text-right tabular-nums">{w.replies}</td>
                  <td className="py-1.5 text-right tabular-nums">{w.interested}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div ref={ref} className="relative w-full" style={{ height: HEIGHT }}>
          {width > 0 && (
            <svg
              width={width}
              height={HEIGHT}
              role="img"
              aria-label={`Replies per week over the last ${weeks.length} weeks: ${total} in all.`}
            >
              {ticks.map((t) => (
                <g key={t}>
                  <line x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} stroke="var(--border)" strokeWidth={1} />
                  <text x={PAD.left - 8} y={y(t)} dy="0.32em" textAnchor="end" className="fill-[var(--text-muted)] text-[11px]">
                    {Number.isInteger(t) ? t : t.toFixed(1)}
                  </text>
                </g>
              ))}
              {weeks.map((w, i) =>
                i % labelEvery === (last % labelEvery) ? (
                  <text key={w.week_start} x={x(i)} y={HEIGHT - 8} textAnchor="middle" className="fill-[var(--text-muted)] text-[11px]">
                    {weekLabel(w.week_start)}
                  </text>
                ) : null,
              )}

              {hover !== null && (
                <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + plotH} stroke="var(--text-muted)" strokeWidth={1} />
              )}

              {SERIES.map((s) => (
                <g key={s.key}>
                  <path
                    d={weeks.map((w, i) => `${i ? "L" : "M"}${x(i)},${y(w[s.key])}`).join("")}
                    fill="none"
                    stroke={s.color}
                    strokeWidth={2}
                    strokeLinejoin="round"
                    strokeLinecap="round"
                  />
                  {last >= 0 && (
                    <circle cx={x(hover ?? last)} cy={y(weeks[hover ?? last][s.key])} r={4} fill={s.color} stroke="#fff" strokeWidth={2} />
                  )}
                  {endsApart && hover === null && (
                    <text x={x(last) + 8} y={y(weeks[last][s.key])} dy="0.32em" className="fill-[var(--rocket-ink)] text-[12px] font-medium tabular-nums">
                      {weeks[last][s.key]}
                    </text>
                  )}
                </g>
              ))}

              <rect
                x={PAD.left - 12}
                y={PAD.top}
                width={plotW + 24}
                height={plotH}
                fill="transparent"
                onPointerMove={onMove}
                onPointerLeave={() => setHover(null)}
              />
            </svg>
          )}

          {hover !== null && (
            <div
              className="pointer-events-none absolute top-2 z-10 flex min-w-36 flex-col gap-1 rounded-md border border-border bg-white px-3 py-2 text-xs shadow-popover"
              style={
                x(hover) > width / 2
                  ? { right: width - x(hover) + 12 }
                  : { left: x(hover) + 12 }
              }
            >
              <span className="font-medium text-rocket-ink">Week of {weekLabel(weeks[hover].week_start)}</span>
              {SERIES.map((s) => (
                <span key={s.key} className="flex items-center justify-between gap-4 text-body">
                  <span className="flex items-center gap-2">
                    <span className="size-2 rounded-full" style={{ background: s.color }} aria-hidden />
                    {s.label}
                  </span>
                  <span className="font-medium text-rocket-ink tabular-nums">{weeks[hover][s.key]}</span>
                </span>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
