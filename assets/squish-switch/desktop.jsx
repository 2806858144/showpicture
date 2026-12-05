import { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import SquishSwitch from './SquishSwitch';
import LatticeLoader from './LatticeLoader';
import EffortSlider from './EffortSlider';
import ComposerSparks from './ComposerSparks';
import DictationWave from './DictationWave';
import './desktop.css';

function Switch({ state, label, ariaLabel, checked, enabled, onChange }) {
  return (
    <SquishSwitch
      checked={checked}
      onChange={onChange}
      label={label}
      ariaLabel={ariaLabel}
      disabled={!enabled}
      reduceMotion={state.reduceMotion}
      trackColor={state.trackColor}
      trackOnColor={state.accentColor}
      thumbColor={state.textColor}
      thumbOnColor={state.accentTextColor}
      width={46}
      height={24}
      radius={12}
    />
  );
}

function DesktopComponent({ bridge }) {
  const [state, setState] = useState(bridge.state);

  useEffect(() => {
    const update = () => setState(bridge.state);
    bridge.stateChanged.connect(update);
    update();
    return () => bridge.stateChanged.disconnect(update);
  }, [bridge]);

  if (state.kind === 'composer-sparks') {
    return state.visible ? <ComposerSparks color={state.color} changes={state.changes}
      reduceMotion={state.reduceMotion || window.matchMedia('(prefers-reduced-motion: reduce)').matches} /> : null;
  }

  if (state.kind === 'dictation-wave') {
    return state.visible ? <DictationWave color={state.color} reduceMotion={state.reduceMotion} /> : null;
  }

  if (state.kind === 'effort') {
    return state.visible ? <EffortSlider state={state} onClose={() => bridge.requestClose()}
      onChange={value => {
        setState(current => ({ ...current, value }));
        bridge.requestEffort(value);
      }} /> : null;
  }

  if (state.kind === 'waiting') {
    return state.visible ? (
      <div className="waiting-lattice" style={{ backgroundColor: state.surface }}>
        <LatticeLoader
          ariaLabel={state.label}
          label=""
          pattern="orbit"
          cellSize={5}
          color={state.color}
          className={state.reduceMotion ? 'waiting-lattice-still' : undefined}
          showTimer={false}
        />
      </div>
    ) : null;
  }

  const appearance = { color: state.textColor, '--focus-color': state.focusColor };
  const changeChecked = checked => {
    setState(current => ({ ...current, checked }));
    bridge.requestChecked(checked);
  };
  const changeRow = (row, checked) => {
    setState(current => ({
      ...current,
      rows: current.rows.map(item => item.row === row ? { ...item, checked } : item)
    }));
    bridge.requestRowChecked(state.revision, row, checked);
  };

  if (state.rows) {
    return state.rows.map(item => (
      <div key={state.revision + ':' + item.row} className="switch-row switch-row-layer"
        style={{ ...appearance, top: item.top, height: item.height }}>
        <Switch state={state} ariaLabel={item.label} checked={item.checked} enabled={item.enabled}
          onChange={checked => changeRow(item.row, checked)} />
      </div>
    ));
  }

  return (
    <div className={state.wrapLabel ? 'switch-row switch-row-wrap' : 'switch-row'} style={appearance}>
      <Switch state={state} label={state.label} checked={state.checked} enabled={state.enabled}
        onChange={changeChecked} />
    </div>
  );
}

new window.QWebChannel(window.qt.webChannelTransport, channel => {
  createRoot(document.getElementById('root')).render(<DesktopComponent bridge={channel.objects.componentState} />);
});
