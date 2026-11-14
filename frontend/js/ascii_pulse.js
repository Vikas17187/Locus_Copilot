/**
 * ASCII Urban Pulse: Living Geospatial Flow Field
 * Interactive ASCII matrix simulating metropolitan footfall gravity, commuter streams, and economic currents.
 * Inspired by ASCII fluid mechanics, tailored to the living soul of an urban commercial grid.
 */

(function(window) {
  'use strict';

  // Character ramps from low to high density
  const GLYPH_RAMP = "   ··..---~~==++**##%%@@██";
  const RUNIC_GLYPHS = ['·', '•', '∿', '≈', '⌁', '⌖', '⟡', '◈', '✦', '▲', '◆'];
  const WAVE_GLYPHS = ['✦', '⟡', '◈', '⌖', '✶', '✳', '█'];

  // Theme palettes (RGB triplets for smooth lerping)
  const PALETTES = {
    dark: {
      bgRgb: [0, 0, 0],
      bg: '#000000',
      lowText: '#27272A',
      midText: '#38BDF8',
      accentText: '#34D399',
      warmText: '#FBBF24',
      peakText: '#FFFFFF',
      crestText: '#38BDF8',
      glow: 'rgba(56, 189, 248, 0.35)',
    },
    light: {
      bgRgb: [248, 249, 250],
      bg: '#F8F9FA',
      lowText: '#CBD5E1',
      midText: '#0E7490',
      accentText: '#15803D',
      warmText: '#D97706',
      peakText: '#0A192F',
      crestText: '#0284C7',
      glow: 'rgba(14, 116, 144, 0.25)',
    }
  };

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function lerpRgb(c1, c2, t) {
    const r = Math.round(lerp(c1[0], c2[0], t));
    const g = Math.round(lerp(c1[1], c2[1], t));
    const b = Math.round(lerp(c1[2], c2[2], t));
    return `rgb(${r},${g},${b})`;
  }

  class AsciiUrbanPulse {
    constructor(canvasElement, options = {}) {
      this.canvas = canvasElement;
      this.ctx = this.canvas.getContext('2d');
      this.options = Object.assign({
        cellWidth: 10,
        cellHeight: 14,
        fontSize: 11,
        fontFamily: "'IBM Plex Mono', 'Courier New', monospace",
        numParticles: 60,
        showHud: true
      }, options);

      this.cols = 0;
      this.rows = 0;
      this.width = 0;
      this.height = 0;
      this.animationFrameId = null;

      // Theme state
      this.theme = this.detectCurrentTheme();
      this.targetTheme = this.theme;
      this.themeTransition = this.theme === 'dark' ? 1.0 : 0.0; // 0.0 = Light, 1.0 = Dark
      this.themeWaveRadius = -1;
      this.themeWaveCenter = { x: 0, y: 0 };

      // Interaction state
      this.mouse = { x: -9999, y: -9999, vx: 0, vy: 0, isDown: false, radius: 95 };
      this.lastMouse = { x: -9999, y: -9999 };
      this.shockwaves = [];

      // Simulation Nodes (Urban Attractor Hubs representing Chennai Commercial Nodes)
      this.hubs = [
        { name: "Central Commercial Core", xNorm: 0.50, yNorm: 0.48, strength: 1.45, freq: 0.0016, phase: 0 },
        { name: "Retail High-Street", xNorm: 0.32, yNorm: 0.36, strength: 1.25, freq: 0.0020, phase: 1.2 },
        { name: "Tech Innovation Corridor", xNorm: 0.72, yNorm: 0.68, strength: 1.35, freq: 0.0018, phase: 2.5 },
        { name: "Transit Arterial Node", xNorm: 0.64, yNorm: 0.28, strength: 1.15, freq: 0.0022, phase: 3.8 },
        { name: "Coastal Commercial Vein", xNorm: 0.86, yNorm: 0.46, strength: 0.95, freq: 0.0014, phase: 5.1 },
      ];

      // Commuter / Traffic Flow Particles
      this.particles = [];
      this.time = 0;
      this.fps = 60;
      this.lastTimestamp = performance.now();
      this.frameCount = 0;
      this.actualFps = 60;

      this.init();
    }

    detectCurrentTheme() {
      return document.documentElement.classList.contains('dark-theme') ? 'dark' : 'light';
    }

    init() {
      this.resize();
      this.initParticles();
      this.bindEvents();
      this.start();
    }

    resize() {
      const rect = this.canvas.parentElement 
        ? this.canvas.parentElement.getBoundingClientRect() 
        : { width: window.innerWidth, height: 240 };

      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      this.width = Math.floor(rect.width || 600);
      this.height = Math.floor(rect.height || 240);

      this.canvas.width = Math.floor(this.width * dpr);
      this.canvas.height = Math.floor(this.height * dpr);
      this.canvas.style.width = `${this.width}px`;
      this.canvas.style.height = `${this.height}px`;

      this.ctx.setTransform(1, 0, 0, 1, 0, 0);
      this.ctx.scale(dpr, dpr);
      this.ctx.font = `${this.options.fontSize}px ${this.options.fontFamily}`;
      this.ctx.textBaseline = 'top';

      this.cols = Math.floor(this.width / this.options.cellWidth);
      this.rows = Math.floor(this.height / this.options.cellHeight);
    }

    initParticles() {
      this.particles = [];
      for (let i = 0; i < this.options.numParticles; i++) {
        this.particles.push({
          x: Math.random() * this.width,
          y: Math.random() * this.height,
          vx: (Math.random() - 0.5) * 1.5,
          vy: (Math.random() - 0.5) * 1.5,
          life: Math.random() * 200 + 100,
          maxLife: 300,
          speed: Math.random() * 1.2 + 0.6,
          hubTarget: Math.floor(Math.random() * this.hubs.length),
          glyph: RUNIC_GLYPHS[Math.floor(Math.random() * RUNIC_GLYPHS.length)]
        });
      }
    }

    bindEvents() {
      const getPos = (e) => {
        const rect = this.canvas.getBoundingClientRect();
        return {
          x: (e.clientX || (e.touches && e.touches[0] ? e.touches[0].clientX : 0)) - rect.left,
          y: (e.clientY || (e.touches && e.touches[0] ? e.touches[0].clientY : 0)) - rect.top
        };
      };

      this.canvas.addEventListener('mousemove', (e) => {
        const pos = getPos(e);
        this.mouse.vx = pos.x - this.mouse.x;
        this.mouse.vy = pos.y - this.mouse.y;
        this.mouse.x = pos.x;
        this.mouse.y = pos.y;
      });

      this.canvas.addEventListener('mouseleave', () => {
        this.mouse.x = -9999;
        this.mouse.y = -9999;
      });

      this.canvas.addEventListener('click', (e) => {
        const pos = getPos(e);
        this.triggerShockwave(pos.x, pos.y, 7);
      });

      // Touch support
      this.canvas.addEventListener('touchmove', (e) => {
        e.preventDefault();
        const pos = getPos(e);
        this.mouse.x = pos.x;
        this.mouse.y = pos.y;
      }, { passive: false });

      this.canvas.addEventListener('touchend', () => {
        this.mouse.x = -9999;
        this.mouse.y = -9999;
      });

      window.addEventListener('resize', () => {
        this.resize();
      });

      // Universal Theme Controller hook
      const prevOnTheme = window.onThemeChanged;
      window.onThemeChanged = (newTheme) => {
        if (typeof prevOnTheme === 'function') {
          try { prevOnTheme(newTheme); } catch (err) { console.warn(err); }
        }
        this.onThemeSwitch(newTheme);
      };
    }

    onThemeSwitch(newTheme) {
      this.targetTheme = newTheme === 'dark' ? 'dark' : 'light';
      this.themeWaveRadius = 0;
      this.themeWaveCenter = {
        x: this.mouse.x > 0 ? this.mouse.x : this.width / 2,
        y: this.mouse.y > 0 ? this.mouse.y : this.height / 2
      };
      // Propagate an expanding seismic theme shockwave
      this.triggerShockwave(this.themeWaveCenter.x, this.themeWaveCenter.y, 9);
    }

    triggerShockwave(x, y, speed = 6) {
      this.shockwaves.push({
        x: x,
        y: y,
        radius: 0,
        maxRadius: Math.max(this.width, this.height) * 1.5,
        speed: speed,
        strength: 1.0
      });
    }

    update() {
      this.time++;

      // Smooth theme transition interpolation
      const targetVal = this.targetTheme === 'dark' ? 1.0 : 0.0;
      this.themeTransition += (targetVal - this.themeTransition) * 0.06;

      if (Math.abs(this.themeTransition - targetVal) < 0.004) {
        this.themeTransition = targetVal;
        this.theme = this.targetTheme;
      }

      // Progress theme wave
      if (this.themeWaveRadius >= 0) {
        this.themeWaveRadius += 12;
        if (this.themeWaveRadius > Math.max(this.width, this.height) * 1.6) {
          this.themeWaveRadius = -1;
        }
      }

      // Update shockwaves
      for (let i = this.shockwaves.length - 1; i >= 0; i--) {
        const sw = this.shockwaves[i];
        sw.radius += sw.speed;
        sw.strength *= 0.955;
        if (sw.radius > sw.maxRadius || sw.strength < 0.015) {
          this.shockwaves.splice(i, 1);
        }
      }

      // Update Particles
      this.particles.forEach(p => {
        const hub = this.hubs[p.hubTarget];
        const hx = hub.xNorm * this.width;
        const hy = hub.yNorm * this.height;

        const dx = hx - p.x;
        const dy = hy - p.y;
        const dist = Math.sqrt(dx * dx + dy * dy) || 1;

        // Attract toward current target hub
        const force = 0.085 * p.speed;
        p.vx += (dx / dist) * force;
        p.vy += (dy / dist) * force;

        // Swirl / Curvature
        p.vx += (-dy / dist) * 0.045;
        p.vy += (dx / dist) * 0.045;

        // Mouse avoidance/attraction
        const mdx = this.mouse.x - p.x;
        const mdy = this.mouse.y - p.y;
        const mdist = Math.sqrt(mdx * mdx + mdy * mdy);
        if (mdist < this.mouse.radius) {
          const repel = (1 - mdist / this.mouse.radius) * 1.8;
          p.vx -= (mdx / mdist) * repel;
          p.vy -= (mdy / mdist) * repel;
        }

        // Apply friction
        p.vx *= 0.935;
        p.vy *= 0.935;

        p.x += p.vx;
        p.y += p.vy;

        p.life--;

        // Arrived at hub or life expired: choose new hub
        if (dist < 26 || p.life <= 0) {
          p.hubTarget = (p.hubTarget + 1 + Math.floor(Math.random() * (this.hubs.length - 1))) % this.hubs.length;
          p.life = Math.random() * 200 + 100;
          if (Math.random() < 0.25) {
            p.x = Math.random() * this.width;
            p.y = Math.random() * this.height;
          }
        }
      });

      // FPS tracking
      this.frameCount++;
      const now = performance.now();
      if (now - this.lastTimestamp >= 1000) {
        this.actualFps = this.frameCount;
        this.frameCount = 0;
        this.lastTimestamp = now;
      }
    }

    render() {
      const isDarkRatio = this.themeTransition; // 1.0 = dark, 0.0 = light
      const darkPalette = PALETTES.dark;
      const lightPalette = PALETTES.light;

      // Fill interpolated background color
      const currentBg = lerpRgb(lightPalette.bgRgb, darkPalette.bgRgb, isDarkRatio);
      this.ctx.fillStyle = currentBg;
      this.ctx.fillRect(0, 0, this.width, this.height);

      const cw = this.options.cellWidth;
      const ch = this.options.cellHeight;
      const tSec = this.time * 0.02;

      // Sample density grid
      for (let r = 0; r < this.rows; r++) {
        const y = r * ch;
        for (let c = 0; c < this.cols; c++) {
          const x = c * cw;

          // 1. Hub gravitational potential
          let intensity = 0;
          for (let h = 0; h < this.hubs.length; h++) {
            const hub = this.hubs[h];
            const hx = hub.xNorm * this.width;
            const hy = hub.yNorm * this.height;

            const dx = x - hx;
            const dy = y - hy;
            const dSq = dx * dx + dy * dy;

            // Breathing pulse
            const pulse = Math.sin(this.time * hub.freq * 10 + hub.phase) * 0.25 + 0.75;
            intensity += (hub.strength * pulse * 3400) / (dSq + 1500);
          }

          // 2. Ambient harmonic wave motion
          const wave = Math.sin(x * 0.015 + tSec) * Math.cos(y * 0.015 + tSec * 0.7);
          intensity += wave * 0.12;

          // 3. Mouse influence
          const mdx = x - this.mouse.x;
          const mdy = y - this.mouse.y;
          const mDist = Math.sqrt(mdx * mdx + mdy * mdy);
          if (mDist < this.mouse.radius) {
            const mWeight = 1 - (mDist / this.mouse.radius);
            intensity += mWeight * 0.7;
          }

          // 4. Click shockwaves ripple influence
          for (let s = 0; s < this.shockwaves.length; s++) {
            const sw = this.shockwaves[s];
            const sdx = x - sw.x;
            const sdy = y - sw.y;
            const sDist = Math.sqrt(sdx * sdx + sdy * sdy);
            const ringDist = Math.abs(sDist - sw.radius);
            if (ringDist < 45) {
              const ringStrength = (1 - ringDist / 45) * sw.strength;
              intensity += ringStrength * 0.95;
            }
          }

          // 5. Theme Transition Shockwave frontier
          let onThemeFrontier = false;
          let cellThemeRatio = isDarkRatio;
          if (this.themeWaveRadius >= 0) {
            const twDist = Math.hypot(x - this.themeWaveCenter.x, y - this.themeWaveCenter.y);
            const frontierDist = Math.abs(twDist - this.themeWaveRadius);
            if (frontierDist < 36) {
              onThemeFrontier = true;
              intensity += (1 - frontierDist / 36) * 1.2;
            }
            // Cells inside the wave front adopt the target theme immediately
            cellThemeRatio = twDist < this.themeWaveRadius 
              ? (this.targetTheme === 'dark' ? 1.0 : 0.0) 
              : (this.targetTheme === 'dark' ? 0.0 : 1.0);
          }

          // Clamp intensity between 0 and 1
          const normIntensity = Math.max(0, Math.min(1, intensity));

          // Map intensity to ASCII character
          let char;
          if (onThemeFrontier) {
            char = WAVE_GLYPHS[(c * 2 + r * 5) % WAVE_GLYPHS.length];
          } else {
            const rampIndex = Math.min(
              GLYPH_RAMP.length - 1,
              Math.floor(normIntensity * (GLYPH_RAMP.length - 1))
            );
            char = GLYPH_RAMP[rampIndex];

            // Occasional runic accents for high-intensity nodes
            if (normIntensity > 0.78 && (c + r) % 5 === 0) {
              char = RUNIC_GLYPHS[(c * 3 + r * 7) % RUNIC_GLYPHS.length];
            }
          }

          if (char === ' ') continue;

          // Color selection based on theme and intensity
          let charColor;
          if (onThemeFrontier) {
            charColor = cellThemeRatio > 0.5 ? darkPalette.crestText : lightPalette.crestText;
          } else if (cellThemeRatio > 0.5) {
            // Dark Obsidian Glass palette
            if (normIntensity > 0.82) {
              charColor = darkPalette.peakText;
            } else if (normIntensity > 0.60) {
              charColor = darkPalette.midText;
            } else if (normIntensity > 0.35) {
              charColor = darkPalette.accentText;
            } else {
              charColor = darkPalette.lowText;
            }
          } else {
            // Light Executive Class palette
            if (normIntensity > 0.82) {
              charColor = lightPalette.peakText;
            } else if (normIntensity > 0.60) {
              charColor = lightPalette.midText;
            } else if (normIntensity > 0.35) {
              charColor = lightPalette.accentText;
            } else {
              charColor = lightPalette.lowText;
            }
          }

          this.ctx.fillStyle = charColor;
          this.ctx.fillText(char, x, y);
        }
      }

      // Render commuter particles as drifting light runes
      this.particles.forEach(p => {
        const normLife = p.life / p.maxLife;
        if (normLife <= 0) return;

        const pColor = isDarkRatio > 0.5 
          ? (normLife > 0.5 ? darkPalette.warmText : darkPalette.midText)
          : (normLife > 0.5 ? lightPalette.warmText : lightPalette.midText);

        this.ctx.fillStyle = pColor;
        this.ctx.fillText(p.glyph, Math.floor(p.x), Math.floor(p.y));
      });

      // Render HUD Overlay telemetry
      if (this.options.showHud) {
        this.renderHud(isDarkRatio);
      }
    }

    renderHud(isDarkRatio) {
      const pad = 12;
      const fg = isDarkRatio > 0.5 ? 'rgba(255,255,255,0.7)' : 'rgba(10,25,47,0.7)';
      const accent = isDarkRatio > 0.5 ? '#38BDF8' : '#0E7490';

      this.ctx.font = `10px ${this.options.fontFamily}`;
      
      // Top Left: Mode & City Grid
      this.ctx.fillStyle = accent;
      this.ctx.fillText("LOCUS // ASCII URBAN PULSE", pad, pad);
      this.ctx.fillStyle = fg;
      this.ctx.fillText(`NODES: 5 HUBS  ·  FLOW: ${this.particles.length} COMMUTERS  ·  FPS: ${this.actualFps}`, pad, pad + 14);

      // Top Right: Theme state
      const themeLabel = isDarkRatio > 0.5 ? "OBSIDIAN GLASS [NIGHT VEINS]" : "EXECUTIVE CLASS [BLUEPRINT]";
      const tWidth = this.ctx.measureText(themeLabel).width;
      this.ctx.fillStyle = accent;
      this.ctx.fillText(themeLabel, this.width - tWidth - pad, pad);

      // Bottom Instructions
      const hint = "HOVER TO DISRUPT FOOTFALL · CLICK FOR SHOCKWAVE";
      this.ctx.fillStyle = isDarkRatio > 0.5 ? 'rgba(255,255,255,0.4)' : 'rgba(10,25,47,0.4)';
      this.ctx.fillText(hint, pad, this.height - pad - 4);
    }

    start() {
      if (this.animationFrameId) return;
      const loop = () => {
        this.update();
        this.render();
        this.animationFrameId = requestAnimationFrame(loop);
      };
      this.animationFrameId = requestAnimationFrame(loop);
    }

    stop() {
      if (this.animationFrameId) {
        cancelAnimationFrame(this.animationFrameId);
        this.animationFrameId = null;
      }
    }

    destroy() {
      this.stop();
    }
  }

  window.AsciiUrbanPulse = AsciiUrbanPulse;

})(window);
