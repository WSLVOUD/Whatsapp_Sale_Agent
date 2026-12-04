import { useRef, useEffect, useCallback } from 'react';

interface Particle {
  x: number;
  y: number;
  z: number;        // depth (0-1),用于视差
  vx: number;
  vy: number;
  size: number;
  opacity: number;
  pulse: number;     // 脉冲相位
  pulseSpeed: number;
  hue: number;       // HSL hue for color variation
}

interface ShootingStar {
  x: number;
  y: number;
  vx: number;
  vy: number;
  life: number;
  maxLife: number;
  size: number;
}

/**
 * 宇宙粒子加载动画
 * - 星空粒子 + 视差深度
 * - 近距离粒子连线（星座效果）
 * - 流星
 * - 鼠标交互
 */
const CosmicLoading: React.FC = () => {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const animRef = useRef<number>(0);
  const mouseRef = useRef({ x: -999, y: -999 });
  const particlesRef = useRef<Particle[]>([]);
  const starsRef = useRef<ShootingStar[]>([]);

  const initParticles = useCallback((w: number, h: number) => {
    const count = Math.min(160, Math.floor((w * h) / 6000));
    const particles: Particle[] = [];
    for (let i = 0; i < count; i++) {
      particles.push({
        x: Math.random() * w,
        y: Math.random() * h,
        z: Math.random() * 0.8 + 0.2,
        vx: (Math.random() - 0.5) * 0.15,
        vy: (Math.random() - 0.5) * 0.15,
        size: Math.random() * 1.5 + 0.4,
        opacity: Math.random() * 0.6 + 0.4,
        pulse: Math.random() * Math.PI * 2,
        pulseSpeed: Math.random() * 0.02 + 0.005,
        hue: Math.random() < 0.6 ? 220 + Math.random() * 40 : 260 + Math.random() * 40,
      });
    }
    particlesRef.current = particles;
  }, []);

  const spawnShootingStar = useCallback((w: number, h: number) => {
    return {
      x: Math.random() * w * 0.8 + w * 0.1,
      y: Math.random() * h * 0.3,
      vx: (Math.random() - 0.5) * 6,
      vy: Math.random() * 4 + 2,
      life: 0,
      maxLife: 40 + Math.random() * 40,
      size: Math.random() * 1.5 + 1,
    };
  }, []);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let w = window.innerWidth;
    let h = window.innerHeight;
    canvas.width = w;
    canvas.height = h;

    initParticles(w, h);
    let stars = starsRef.current;

    // 初始生成几个流星
    for (let i = 0; i < 2; i++) {
      stars.push(spawnShootingStar(w, h));
    }

    const handleResize = () => {
      w = window.innerWidth;
      h = window.innerHeight;
      canvas.width = w;
      canvas.height = h;
      initParticles(w, h);
    };

    const handleMouse = (e: MouseEvent) => {
      mouseRef.current = { x: e.clientX, y: e.clientY };
    };

    window.addEventListener('resize', handleResize);
    window.addEventListener('mousemove', handleMouse);

    let frameCount = 0;

    const draw = () => {
      const particles = particlesRef.current;
      const mx = mouseRef.current.x;
      const my = mouseRef.current.y;
      frameCount++;

      // Dark space background with subtle gradient
      const bgGrad = ctx.createRadialGradient(w / 2, h / 2, h * 0.2, w / 2, h / 2, h * 1.2);
      bgGrad.addColorStop(0, '#0d1030');
      bgGrad.addColorStop(0.5, '#080b20');
      bgGrad.addColorStop(1, '#030510');
      ctx.fillStyle = bgGrad;
      ctx.fillRect(0, 0, w, h);

      // Update & draw particles
      const connDist = 100;
      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];

        // Move
        p.x += p.vx * p.z;
        p.y += p.vy * p.z;
        p.pulse += p.pulseSpeed;

        // Wrap around
        if (p.x < -20) p.x = w + 20;
        if (p.x > w + 20) p.x = -20;
        if (p.y < -20) p.y = h + 20;
        if (p.y > h + 20) p.y = -20;

        // Parallax toward mouse
        const dx = (mx - p.x) * 0.00003 * p.z;
        const dy = (my - p.y) * 0.00003 * p.z;
        p.x += dx;
        p.y += dy;

        // Pulse glow
        const glow = Math.sin(p.pulse) * 0.35 + 0.65;
        const alpha = p.opacity * glow;

        // Draw star
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
        ctx.fillStyle = `hsla(${p.hue}, 80%, 70%, ${alpha})`;
        ctx.fill();

        // Glow halo for larger/nearby particles
        if (p.size > 1) {
          ctx.beginPath();
          ctx.arc(p.x, p.y, p.size * 2.5, 0, Math.PI * 2);
          ctx.fillStyle = `hsla(${p.hue}, 90%, 65%, ${alpha * 0.15})`;
          ctx.fill();
        }

        // Connections - only for nearby particles
        for (let j = i + 1; j < particles.length; j++) {
          const q = particles[j];
          const dist = Math.hypot(p.x - q.x, p.y - q.y);
          if (dist < connDist) {
            const lineAlpha = (1 - dist / connDist) * 0.12 * ((p.z + q.z) / 2);
            ctx.beginPath();
            ctx.moveTo(p.x, p.y);
            ctx.lineTo(q.x, q.y);
            ctx.strokeStyle = `hsla(230, 70%, 60%, ${lineAlpha})`;
            ctx.lineWidth = 0.4;
            ctx.stroke();
          }
        }
      }

      // Shooting stars
      for (let i = stars.length - 1; i >= 0; i--) {
        const s = stars[i];
        s.life++;
        if (s.life > s.maxLife) {
          stars.splice(i, 1);
          continue;
        }

        const progress = s.life / s.maxLife;
        const alpha = progress < 0.15
          ? progress / 0.15
          : progress > 0.8
            ? (1 - progress) / 0.2
            : 1;

        s.x += s.vx;
        s.y += s.vy;

        // Trail
        const trailLen = 30;
        ctx.beginPath();
        ctx.moveTo(s.x, s.y);
        ctx.lineTo(s.x - s.vx * trailLen, s.y - s.vy * trailLen);
        const trailGrad = ctx.createLinearGradient(
          s.x, s.y,
          s.x - s.vx * trailLen, s.y - s.vy * trailLen,
        );
        trailGrad.addColorStop(0, `rgba(200, 220, 255, ${alpha * 0.9})`);
        trailGrad.addColorStop(1, 'rgba(200, 220, 255, 0)');
        ctx.strokeStyle = trailGrad;
        ctx.lineWidth = s.size;
        ctx.stroke();

        // Head glow
        ctx.beginPath();
        ctx.arc(s.x, s.y, s.size * 2, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(220, 240, 255, ${alpha * 0.7})`;
        ctx.fill();
      }

      // Periodically spawn shooting stars
      if (frameCount % 140 === 0 && stars.length < 3) {
        stars.push(spawnShootingStar(w, h));
      }

      animRef.current = requestAnimationFrame(draw);
    };

    animRef.current = requestAnimationFrame(draw);

    return () => {
      cancelAnimationFrame(animRef.current);
      window.removeEventListener('resize', handleResize);
      window.removeEventListener('mousemove', handleMouse);
    };
  }, [initParticles, spawnShootingStar]);

  return (
    <div style={{
      position: 'fixed',
      inset: 0,
      zIndex: 9999,
      display: 'flex',
      flexDirection: 'column',
      alignItems: 'center',
      justifyContent: 'center',
      background: '#030510',
    }}>
      <canvas
        ref={canvasRef}
        style={{ position: 'absolute', inset: 0 }}
      />

      {/* 中央加载文案 */}
      <div style={{
        position: 'relative',
        zIndex: 1,
        textAlign: 'center',
      }}>
        {/* Logo / 标题 */}
        <div style={{
          fontSize: 42,
          fontWeight: 800,
          letterSpacing: 6,
          background: 'linear-gradient(135deg, #4f6ef7 0%, #00d4ff 40%, #a78bfa 70%, #4f6ef7 100%)',
          backgroundSize: '200% 200%',
          WebkitBackgroundClip: 'text',
          WebkitTextFillColor: 'transparent',
          animation: 'cosmicGradient 3s ease-in-out infinite',
          marginBottom: 12,
          userSelect: 'none',
        }}>
          ISEMC 方舟
        </div>

        {/* 副标题 */}
        <div style={{
          fontSize: 14,
          color: 'rgba(148, 163, 184, 0.8)',
          letterSpacing: 4,
          marginBottom: 32,
          userSelect: 'none',
        }}>
          信息管理系统
        </div>

        {/* 加载指示器 - 脉冲环 */}
        <div style={{
          position: 'relative',
          width: 40,
          height: 40,
          margin: '0 auto',
        }}>
          {/* 外环 */}
          <div style={{
            position: 'absolute',
            inset: -4,
            borderRadius: '50%',
            border: '2px solid transparent',
            borderTopColor: '#4f6ef7',
            borderRightColor: '#00d4ff',
            animation: 'cosmicSpin 1.2s linear infinite',
          }} />
          {/* 内环 */}
          <div style={{
            position: 'absolute',
            inset: 4,
            borderRadius: '50%',
            border: '2px solid transparent',
            borderBottomColor: '#a78bfa',
            borderLeftColor: '#4f6ef7',
            animation: 'cosmicSpin 0.8s linear infinite reverse',
          }} />
          {/* 中心点 */}
          <div style={{
            position: 'absolute',
            inset: '50%',
            width: 4,
            height: 4,
            marginLeft: -2,
            marginTop: -2,
            borderRadius: '50%',
            background: '#fff',
            boxShadow: '0 0 12px #4f6ef7, 0 0 24px #00d4ff',
          }} />
        </div>

        <div style={{
          marginTop: 20,
          fontSize: 13,
          color: 'rgba(148, 163, 184, 0.6)',
          letterSpacing: 2,
          animation: 'cosmicPulse 2s ease-in-out infinite',
        }}>
          验证登录状态…
        </div>
      </div>

      {/* 注入 CSS 关键帧 */}
      <style>{`
        @keyframes cosmicGradient {
          0%, 100% { background-position: 0% 50%; }
          50% { background-position: 100% 50%; }
        }
        @keyframes cosmicSpin {
          to { transform: rotate(360deg); }
        }
        @keyframes cosmicPulse {
          0%, 100% { opacity: 0.4; }
          50% { opacity: 1; }
        }
      `}</style>
    </div>
  );
};

export default CosmicLoading;
