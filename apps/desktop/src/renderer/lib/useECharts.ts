import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import * as echarts from 'echarts';
import type { ECharts, EChartsOption } from 'echarts';

/** Owns one ECharts instance and its resize/listener lifecycle. */
export function useECharts(
  option: EChartsOption | null,
  options?: { synchronous?: boolean; reveal?: { run: string; drawing: string } },
): React.RefCallback<HTMLDivElement> {
  const [element, setElement] = useState<HTMLDivElement | null>(null);
  const chartRef = useRef<ECharts | null>(null);
  const previousDrawing = useRef<{ run: string; drawing: string } | null>(null);
  const run = options?.reveal?.run;
  const drawing = options?.reveal?.drawing;
  const synchronous = options?.synchronous ?? false;
  const elementRef = useCallback((node: HTMLDivElement | null) => setElement(node), []);

  useLayoutEffect(() => {
    if (!element) return undefined;

    const chart = echarts.init(element, undefined, { renderer: 'canvas' });
    chartRef.current = chart;
    previousDrawing.current = null;

    let frame = 0;
    const scheduleResize = () => {
      if (frame) cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        frame = 0;
        if (!chart.isDisposed()) chart.resize();
      });
    };
    const observer = typeof ResizeObserver === 'undefined'
      ? null
      : new ResizeObserver(scheduleResize);
    observer?.observe(element);
    window.addEventListener('resize', scheduleResize, { passive: true });

    return () => {
      if (frame) cancelAnimationFrame(frame);
      observer?.disconnect();
      window.removeEventListener('resize', scheduleResize);
      chart.dispose();
      if (chartRef.current === chart) chartRef.current = null;
    };
  }, [element]);

  useLayoutEffect(() => {
    if (!chartRef.current || chartRef.current.isDisposed()) return;
    if (option === null) {
      previousDrawing.current = null;
      chartRef.current.clear();
      return;
    }
    const prev = previousDrawing.current;
    previousDrawing.current = run && drawing ? { run, drawing } : null;
    const reveal = prev && run && drawing && prev.run !== run && prev.drawing !== drawing
      && !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    // Non-merging line initialization reveals final geometry, rather than interpolating
    // old values under the new axes. The new series and labels commit in the same paint.
    chartRef.current.setOption(reveal
      ? { ...option, animation: true, animationDuration: 260, animationEasing: 'cubicOut', animationDurationUpdate: 0 }
      : option, { notMerge: true, lazyUpdate: !synchronous });
  }, [element, synchronous, option, run, drawing]);

  return elementRef;
}
