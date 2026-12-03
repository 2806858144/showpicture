import { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import SquishSwitch from './SquishSwitch';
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

function DesktopSwitch({ bridge }) {
  const [state, setState] = useState(bridge.state);

  useEffect(() => {
    const update = () => setState(bridge.state);
    bridge.stateChanged.connect(update);
    update();
    return () => bridge.stateChanged.disconnect(update);
  }, [bridge]);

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
  createRoot(document.getElementById('root')).render(<DesktopSwitch bridge={channel.objects.switchState} />);
});
