import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import * as echarts from 'echarts';
import type { ECharts, EChartsOption } from 'echarts';

/** Owns one ECharts instance and its resize/listener lifecycle. */
export function useECharts(
  option: EChartsOption | null,
  options?: { synchronous?: boolean },
): React.RefCallback<HTMLDivElement> {
  const [element, setElement] = useState<HTMLDivElement | null>(null);
  const chartRef = useRef<ECharts | null>(null);
  const synchronous = options?.synchronous ?? false;
  const elementRef = useCallback((node: HTMLDivElement | null) => setElement(node), []);

  useLayoutEffect(() => {
    if (!element) return undefined;

    const chart = echarts.init(element, undefined, { renderer: 'canvas' });
    chartRef.current = chart;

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
      chartRef.current.clear();
      return;
    }
    // Interactive report labels and their series must change in the same paint.
    chartRef.current.setOption(option, { notMerge: true, lazyUpdate: !synchronous });
  }, [element, synchronous, option]);

  return elementRef;
}
