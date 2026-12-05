import { useEffect, useRef } from 'react';
import './EffortSlider.css';

const EDGE = 11;
const point = (index, count) => 'calc(' + EDGE + 'px + (100% - ' + (2 * EDGE) + 'px) * ' + (index / (count - 1)) + ')';

export default function EffortSlider({ state, onChange, onClose }) {
  const slider = useRef(null);
  const levels = state.levels;
  const index = levels.findIndex(level => level.key === state.value);
  const label = levels[index]?.label ?? state.defaultLabel;
  const highlighted = levels[index]?.highlighted;
  const glass = state.glassMode !== 'off' ? state.glassMode : undefined;

  useEffect(() => {
    slider.current?.focus({ preventScroll: true });
  }, []);

  const select = next => {
    const level = levels[Math.max(0, Math.min(levels.length - 1, next))];
    if (level.key !== state.value) onChange(level.key);
  };

  const selectFromPointer = event => {
    const bounds = event.currentTarget.getBoundingClientRect();
    const fraction = (event.clientX - bounds.left - EDGE) / Math.max(1, bounds.width - 2 * EDGE);
    select(Math.round(fraction * (levels.length - 1)));
  };

  const keyDown = event => {
    if (event.key === 'Escape') {
      event.preventDefault();
      onClose();
    } else if (event.key === 'Home' || event.key === 'End') {
      event.preventDefault();
      event.currentTarget.dataset.keyboardFocus = '';
      select(event.key === 'Home' ? 0 : levels.length - 1);
    } else if (['ArrowRight', 'ArrowUp', 'ArrowLeft', 'ArrowDown'].includes(event.key)) {
      event.preventDefault();
      event.currentTarget.dataset.keyboardFocus = '';
      const step = event.key === 'ArrowRight' || event.key === 'ArrowUp' ? 1 : -1;
      select(index < 0 ? 0 : index + step);
    }
  };

  return (
    <div className={'effort-popup' + (state.reduceMotion ? ' effort-static' : '')}
         data-glass={glass}
         style={{ color: state.text, '--effort-muted': state.muted, '--effort-ink': state.text,
                  '--effort-track': state.track, '--effort-fill': highlighted ? state.accentFill : state.fill }}>
      <div className="effort-head">
        <span>{state.title}</span>
        <strong>{label}</strong>
        {index >= 0 && (
          <button type="button" className="effort-reset" onClick={() => {
            onChange('');
            slider.current?.focus();
          }}
                  onKeyDown={event => { if (event.key === 'Escape') onClose(); }}
                  title={state.defaultHint}>{state.defaultLabel}</button>
        )}
        <span className="effort-help" title={state.hint} aria-label={state.hint}>?</span>
      </div>
      <div className="effort-ends"><span>{state.faster}</span><span>{state.smarter}</span></div>
      <div className="effort-track" ref={slider} tabIndex={0} role="slider" aria-label={state.title}
           aria-valuemin={0} aria-valuemax={levels.length - 1} aria-valuenow={Math.max(0, index)}
           aria-valuetext={label} onKeyDown={keyDown}
           onBlur={event => { delete event.currentTarget.dataset.keyboardFocus; }}
           style={{ '--thumb-x': index < 0 ? EDGE + 'px' : point(index, levels.length) }}
           onPointerDown={event => {
             if (event.button !== 0) return;
             delete event.currentTarget.dataset.keyboardFocus;
             event.currentTarget.setPointerCapture(event.pointerId);
             event.currentTarget.dataset.dragging = '';
             selectFromPointer(event);
           }}
           onPointerMove={event => {
             if (event.currentTarget.hasPointerCapture(event.pointerId)) selectFromPointer(event);
           }}
           onLostPointerCapture={event => { delete event.currentTarget.dataset.dragging; }}>
        <span className="effort-track-fill" data-selected={index >= 0 || undefined} />
        {levels.map((level, i) => <i key={level.key} className="effort-dot" style={{ left: point(i, levels.length) }} />)}
        {index >= 0 && <span className="effort-thumb" style={{ '--effort-thumb-color': highlighted ? state.accent : state.text }} />}
      </div>
    </div>
  );
}
