import { useEffect, useRef } from 'react';
import './ComposerSparks.css';

export default function ComposerSparks({ color, changes, reduceMotion }) {
  const canvasRef = useRef(null);
  const activity = useRef({ changes, energy: 0, pulse: 0 });

  useEffect(() => {
    const typing = activity.current;
    const strokes = Math.min(4, Math.max(0, changes - typing.changes));
    typing.changes = changes;
    if (strokes && !reduceMotion) {
      typing.energy = Math.min(1.6, typing.energy + 0.22 * strokes);
      typing.pulse = 1;
    }
  }, [changes, reduceMotion]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (reduceMotion || !canvas) return undefined;
    const ctx = canvas.getContext('2d');
    if (!ctx) return undefined;
    let frame;
    let last = performance.now();
    let width = 0;
    let height = 0;
    let spawnTime = 0;
    let speed = 1;
    const particles = [];
    const resize = () => {
      const bounds = canvas.getBoundingClientRect();
      const ratio = Math.min(2, window.devicePixelRatio || 1);
      width = bounds.width;
      height = bounds.height;
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    };
    const spawn = scattered => {
      particles.push({
        x: Math.random() * width,
        y: scattered ? height * (0.12 + Math.random() * 0.8) : height + 3,
        radius: 0.9 + Math.random() * 1.1,
        velocity: -(7 + Math.random() * 9),
        sway: (Math.random() - 0.5) * 10,
        phase: Math.random() * Math.PI * 2,
        age: scattered ? 0.35 + Math.random() * 1.2 : 0,
        lifetime: 2.4 + Math.random() * 2.4
      });
    };
    const tick = now => {
      const delta = Math.min(0.05, (now - last) / 1000);
      last = now;
      const typing = activity.current;
      typing.energy *= Math.exp(-delta / 0.8);
      typing.pulse *= Math.exp(-delta / 0.16);
      const { energy, pulse } = typing;
      speed += (1 + energy * 6 - speed) * (1 - Math.exp(-delta / 0.15));
      spawnTime += delta;
      while (spawnTime > 0.14) {
        spawnTime -= 0.14;
        if (particles.length < 30) spawn(false);
      }

      ctx.clearRect(0, 0, width, height);
      ctx.fillStyle = color;
      ctx.shadowColor = color;
      ctx.shadowBlur = 5 + energy * 8 + pulse * 5;
      for (let i = particles.length - 1; i >= 0; i -= 1) {
        const particle = particles[i];
        particle.age += delta;
        if (particle.age >= particle.lifetime) {
          particles.splice(i, 1);
          continue;
        }
        const flicker = 0.72 + 0.28 * Math.sin(now / 160 + particle.phase);
        particle.y += particle.velocity * delta * speed;
        if (particle.y < -4) {
          particle.y = height + 3;
          particle.x = Math.random() * width;
        }
        const edge = Math.max(0, Math.min(1, particle.y / 10, (height - particle.y) / 10));
        ctx.globalAlpha = Math.min(1, Math.sin(particle.age / particle.lifetime * Math.PI) *
          (0.92 + energy * 0.24) * flicker) * edge;
        ctx.beginPath();
        ctx.arc(particle.x + Math.sin(now / 900 + particle.phase) * particle.sway,
          particle.y, particle.radius * flicker * (1 + energy * 0.28), 0, Math.PI * 2);
        ctx.fill();
      }
      frame = requestAnimationFrame(tick);
    };

    resize();
    for (let i = 0; i < 22; i += 1) spawn(true);
    const observer = new ResizeObserver(resize);
    observer.observe(canvas);
    frame = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
    };
  }, [color, reduceMotion]);

  return <div className="composer-sparks" data-static={reduceMotion || undefined} style={{ '--spark-color': color }} aria-hidden="true">
    {!reduceMotion && <canvas ref={canvasRef} />}
  </div>;
}
