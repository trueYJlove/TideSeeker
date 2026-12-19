import type { EChartsType } from 'echarts/core';
import type { EChartsOption } from 'echarts';

export const NAV_PLOT_LAYER = 1;
export const DRAWDOWN_PLOT_LAYER = 2;
export const QUANTILE_PLOT_LAYER = 1;

const ENTRY_DURATION = 1000;
// The supplied Chart.js prototype uses easeOutQuart on the first paint. Sample
// that curve rather than tweening either the previous run's values or its axes.
const ENTRY_FRAMES = Array.from({ length: 33 }, (_, index) => {
  const offset = index / 32;
  return { offset, transform: `scaleY(${1 - (1 - offset) ** 4})` };
});

type PlotLayer = { level: number; axis: number; base: number };

function animatePlotLayers(chart: EChartsType, element: HTMLDivElement, plots: PlotLayer[]) {
  const animations: Animation[] = [];
  for (const { level, axis, base } of plots) {
    // ZRender's canvas painter isolates these series with zlevel. Keep the
    // axes, regime bands and zero line on the static layer. If a future
    // painter no longer exposes the layer, the exact final plot is already drawn.
    const canvas = element.querySelector<HTMLCanvasElement>(`canvas[data-zr-dom-id="zr_${level}"]`);
    if (!canvas?.animate) continue;
    const pixel = chart.convertToPixel({ yAxisIndex: axis }, base);
    if (!Number.isFinite(pixel)) continue;
    const transformOrigin = `0 ${pixel}px`;
    animations.push(canvas.animate(
      ENTRY_FRAMES.map((frame) => ({ ...frame, transformOrigin, pointerEvents: 'none' })),
      { duration: ENTRY_DURATION, fill: 'backwards' },
    ));
  }
  return () => animations.forEach((animation) => animation.cancel());
}

export function animateNavEntry(chart: EChartsType, element: HTMLDivElement, option: EChartsOption) {
  const axis = Array.isArray(option.yAxis) ? option.yAxis[0] : option.yAxis;
  const min = typeof axis?.min === 'number' ? axis.min : 0;
  const max = typeof axis?.max === 'number' ? axis.max : 0;
  return animatePlotLayers(chart, element, [
    { level: NAV_PLOT_LAYER, axis: 0, base: Math.min(max, Math.max(min, 0)) },
    { level: DRAWDOWN_PLOT_LAYER, axis: 1, base: 0 },
  ]);
}

export function animateQuantileEntry(chart: EChartsType, element: HTMLDivElement) {
  return animatePlotLayers(chart, element, [{ level: QUANTILE_PLOT_LAYER, axis: 0, base: 0 }]);
}
