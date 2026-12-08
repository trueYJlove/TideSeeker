import { useEffect, useId, useRef } from 'react';
import * as echarts from 'echarts';
import type { ECharts, EChartsOption } from 'echarts';

/** Owns one ECharts instance and its resize/listener lifecycle. */
export function useECharts(option: EChartsOption | null): React.RefObject<HTMLDivElement | null> {
  const elementRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<ECharts | null>(null);
  const groupId = `tideseeker-chart-${useId().replaceAll(':', '')}`;

  useEffect(() => {
    const element = elementRef.current;
    if (!element) return undefined;

    const chart = echarts.init(element, undefined, { renderer: 'canvas' });
    chart.group = groupId;
    echarts.connect(groupId);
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
      echarts.disconnect(groupId);
      chart.dispose();
      if (chartRef.current === chart) chartRef.current = null;
    };
  }, [groupId]);

  useEffect(() => {
    if (!option || !chartRef.current || chartRef.current.isDisposed()) return;
    chartRef.current.setOption(option, { notMerge: true, lazyUpdate: true });
  }, [option]);

  return elementRef;
}
