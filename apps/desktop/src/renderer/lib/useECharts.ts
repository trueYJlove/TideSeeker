import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import * as echarts from 'echarts/core';
import { BarChart, CandlestickChart, LineChart } from 'echarts/charts';
import {
  AxisPointerComponent,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  TooltipComponent,
} from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import type { EChartsType } from 'echarts/core';
import type { EChartsOption } from 'echarts';

echarts.use([
  LineChart,
  BarChart,
  CandlestickChart,
  GridComponent,
  LegendComponent,
  TooltipComponent,
  AxisPointerComponent,
  MarkLineComponent,
  MarkAreaComponent,
  CanvasRenderer,
]);

type ChartEntry = {
  run: string;
  drawing: string;
  animate: (chart: EChartsType, element: HTMLDivElement, option: EChartsOption) => (() => void) | undefined;
};

/** Owns one ECharts instance and its resize/listener lifecycle. */
export function useECharts(
  option: EChartsOption | null,
  options?: { synchronous?: boolean; entry?: ChartEntry },
): React.RefCallback<HTMLDivElement> {
  const [element, setElement] = useState<HTMLDivElement | null>(null);
  const chartRef = useRef<EChartsType | null>(null);
  const previousDrawing = useRef<{ run: string; drawing: string } | null>(null);
  const cancelEntry = useRef<(() => void) | undefined>(undefined);
  const { run, drawing, animate } = options?.entry ?? {};
  const synchronous = options?.synchronous ?? false;
  const elementRef = useCallback((node: HTMLDivElement | null) => setElement(node), []);

  useLayoutEffect(() => {
    if (!element) return undefined;

    const chart = echarts.init(element, undefined, { renderer: 'canvas' });
    chartRef.current = chart;
    let frame = 0;
    let { clientWidth: width, clientHeight: height } = element;
    const scheduleResize = () => {
      if (frame) cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        frame = 0;
        // ResizeObserver also fires after the initial observation; an unchanged
        // viewport must not cancel a newly mounted plot's entry.
        if (element.clientWidth === width && element.clientHeight === height) return;
        ({ clientWidth: width, clientHeight: height } = element);
        cancelEntry.current?.();
        cancelEntry.current = undefined;
        if (!chart.isDisposed()) chart.resize();
      });
    };
    const observer = typeof ResizeObserver === 'undefined'
      ? null
      : new ResizeObserver(scheduleResize);
    observer?.observe(element);
    window.addEventListener('resize', scheduleResize, { passive: true });

    return () => {
      cancelEntry.current?.();
      cancelEntry.current = undefined;
      if (frame) cancelAnimationFrame(frame);
      observer?.disconnect();
      window.removeEventListener('resize', scheduleResize);
      chart.dispose();
      if (chartRef.current === chart) chartRef.current = null;
    };
  }, [element]);

  useLayoutEffect(() => {
    const chart = chartRef.current;
    if (!element || !chart || chart.isDisposed()) return;
    cancelEntry.current?.();
    cancelEntry.current = undefined;
    if (option === null) {
      // A delayed plot can detach and remount before its next run arrives.
      if (run === undefined) previousDrawing.current = null;
      chart.clear();
      return;
    }
    const prev = previousDrawing.current;
    previousDrawing.current = run !== undefined && drawing !== undefined ? { run, drawing } : null;
    chart.setOption(option, { notMerge: true, lazyUpdate: !synchronous });
    if (animate && prev && prev.run !== run && prev.drawing !== drawing
      && !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      cancelEntry.current = animate(chart, element, option);
    }
  }, [element, synchronous, option, run, drawing, animate]);

  return elementRef;
}
