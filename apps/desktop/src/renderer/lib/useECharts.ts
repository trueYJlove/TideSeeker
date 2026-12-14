import { useCallback, useEffect, useRef, useState } from 'react';
import * as echarts from 'echarts';
import type { ECharts, EChartsOption } from 'echarts';

/** Owns one ECharts instance and its resize/listener lifecycle. */
export function useECharts(
  option: EChartsOption | null,
  options?: { merge?: boolean },
): React.RefCallback<HTMLDivElement> {
  const [element, setElement] = useState<HTMLDivElement | null>(null);
  const chartRef = useRef<ECharts | null>(null);
  const merge = options?.merge ?? false;
  const elementRef = useCallback((node: HTMLDivElement | null) => setElement(node), []);

  useEffect(() => {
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

  useEffect(() => {
    if (!chartRef.current || chartRef.current.isDisposed()) return;
    if (option === null) {
      chartRef.current.clear();
      return;
    }
    if (merge) {
      chartRef.current.setOption(option, { notMerge: false, replaceMerge: ['series'], lazyUpdate: true });
    } else {
      chartRef.current.setOption(option, { notMerge: true, lazyUpdate: true });
    }
  }, [element, merge, option]);

  return elementRef;
}
