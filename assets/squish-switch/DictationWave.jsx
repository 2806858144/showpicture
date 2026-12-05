import './DictationWave.css';

export default function DictationWave({ color, reduceMotion }) {
  return (
    <span className="dictation-wave" data-still={reduceMotion || undefined}
          style={{ color }} aria-hidden="true">
      <i />
      <i />
      <i />
    </span>
  );
}
