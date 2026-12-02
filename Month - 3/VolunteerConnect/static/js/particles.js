(() => {
  const canvas = document.getElementById('particle-canvas');
  if (!canvas) return;

  const ctx = canvas.getContext('2d');
  if (!ctx) return;

  canvas.style.position = 'fixed';
  canvas.style.top = '0';
  canvas.style.left = '0';
  canvas.style.width = '100vw';
  canvas.style.height = '100vh';
  canvas.style.zIndex = '-1';
  canvas.style.pointerEvents = 'none';

  const motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
  const COLORS = [
    { r: 20, g: 184, b: 166 }, // Teal #14B8A6
    { r: 79, g: 70, b: 229 }   // Indigo #4F46E5
  ];

  let width = window.innerWidth;
  let height = window.innerHeight;
  let dpr = Math.min(window.devicePixelRatio || 1, 2);
  let particles = [];
  let animationId = null;

  let targetMouseX = 0;
  let targetMouseY = 0;
  let currentMouseX = 0;
  let currentMouseY = 0;
  const PARALLAX_STRENGTH = 48;

  function getTargetCount() {
    return window.innerWidth < 768 ? 100 : 300;
  }

  function createParticle() {
    const z = 0.1 + Math.random() * 0.9;
    const c = COLORS[Math.random() < 0.55 ? 0 : 1];
    const alpha = 0.1 + Math.random() * 0.05;
    const speedScale = 0.08 + z * 0.14;
    const angle = Math.random() * Math.PI * 2;

    return {
      x: Math.random() * width,
      y: Math.random() * height,
      z,
      radius: 0.7 + z * 2.3,
      vx: Math.cos(angle) * speedScale,
      vy: Math.sin(angle) * speedScale,
      color: `rgba(${c.r}, ${c.g}, ${c.b}, ${alpha.toFixed(3)})`
    };
  }

  function syncParticleCount() {
    const target = getTargetCount();
    if (particles.length < target) {
      while (particles.length < target) {
        particles.push(createParticle());
      }
    } else if (particles.length > target) {
      particles.length = target;
    }
  }

  function resize() {
    width = window.innerWidth;
    height = window.innerHeight;
    dpr = Math.min(window.devicePixelRatio || 1, 2);

    canvas.width = Math.floor(width * dpr);
    canvas.height = Math.floor(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    syncParticleCount();
  }

  function drawFrame(animateDrift) {
    const theme = document.body.getAttribute('data-theme');
    const isBlackTheme = theme === 'black';
    const isLightTheme = theme === 'light';

    ctx.clearRect(0, 0, width, height);
    if (isLightTheme) return; // Canvas is hidden in light theme

    if (animateDrift) {
      currentMouseX += (targetMouseX - currentMouseX) * 0.05;
      currentMouseY += (targetMouseY - currentMouseY) * 0.05;
    }

    const margin = 60;
    const spanW = width + margin * 2;
    const spanH = height + margin * 2;
    const now = Date.now();

    for (let i = 0; i < particles.length; i++) {
      const p = particles[i];

      if (animateDrift) {
        p.x += p.vx;
        p.y += p.vy;

        if (p.x < -margin) p.x += spanW;
        else if (p.x > width + margin) p.x -= spanW;

        if (p.y < -margin) p.y += spanH;
        else if (p.y > height + margin) p.y -= spanH;
      }

      const drawX = p.x + currentMouseX * PARALLAX_STRENGTH * p.z;
      const drawY = p.y + currentMouseY * PARALLAX_STRENGTH * p.z;

      ctx.beginPath();
      if (isBlackTheme) {
        const twinkle = Math.abs(Math.sin(now * 0.002 + p.x));
        ctx.fillStyle = `rgba(255, 255, 255, ${0.1 + (twinkle * 0.8)})`;
      } else {
        ctx.fillStyle = p.color;
      }
      ctx.arc(drawX, drawY, p.radius, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  function loop() {
    if (document.hidden || motionQuery.matches) {
      animationId = null;
      return;
    }
    drawFrame(true);
    animationId = window.requestAnimationFrame(loop);
  }

  function start() {
    if (motionQuery.matches) {
      stop();
      drawFrame(false);
      return;
    }
    if (!document.hidden && animationId === null) {
      animationId = window.requestAnimationFrame(loop);
    }
  }

  function stop() {
    if (animationId !== null) {
      window.cancelAnimationFrame(animationId);
      animationId = null;
    }
  }

  window.addEventListener('mousemove', (e) => {
    if (motionQuery.matches) return;
    targetMouseX = e.clientX / Math.max(width, 1) - 0.5;
    targetMouseY = e.clientY / Math.max(height, 1) - 0.5;
  }, { passive: true });

  window.addEventListener('resize', () => {
    resize();
    if (motionQuery.matches) {
      drawFrame(false);
    }
  }, { passive: true });

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      stop();
    } else {
      start();
    }
  });

  if (typeof motionQuery.addEventListener === 'function') {
    motionQuery.addEventListener('change', () => {
      if (motionQuery.matches) {
        stop();
        drawFrame(false);
      } else {
        start();
      }
    });
  }

  resize();
  start();
})();
