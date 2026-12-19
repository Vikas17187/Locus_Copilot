/**
 * LOCUS - Theme & Surface Material Controller
 * Handles Light/Dark Mode + Independent Liquid Glass Optics
 */

(function (window) {
  'use strict';

  function triggerSmoothTransition() {
    const root = document.documentElement;
    root.classList.add('theme-transitioning');
    clearTimeout(triggerSmoothTransition._timer);
    triggerSmoothTransition._timer = setTimeout(function () {
      root.classList.remove('theme-transitioning');
    }, 380);
  }

  function getSystemPreference() {
    return (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) ? 'dark' : 'light';
  }

  function getCurrentTheme() {
    const saved = localStorage.getItem('theme');
    if (saved === 'dark' || saved === 'light') {
      return saved;
    }
    return getSystemPreference();
  }

  function getLiquidGlass() {
    const saved = localStorage.getItem('liquidGlass');
    if (saved === 'on') return true;
    if (saved === 'off') return false;
    return true;
  }

  function applyTheme(theme, isExplicitUserAction = false) {
    const isGlassDark = theme === 'dark' || theme === 'glass';
    const effectiveTheme = isGlassDark ? 'dark' : 'light';

    if (isExplicitUserAction) {
      triggerSmoothTransition();
      localStorage.setItem('theme', effectiveTheme);
    }

    if (isGlassDark) {
      document.documentElement.classList.add('dark-theme');
      document.body && document.body.classList.add('dark-theme');
      document.documentElement.setAttribute('data-theme', 'glass-mono');
    } else {
      document.documentElement.classList.remove('dark-theme');
      document.body && document.body.classList.remove('dark-theme');
      document.documentElement.setAttribute('data-theme', 'executive-class');
    }

    // Update legacy theme switch pills across interior pages
    const toggles = document.querySelectorAll('.theme-switch-pill, .theme-switch-btn, .theme-toggle-btn, #themeToggleBtn');
    toggles.forEach(btn => {
      btn.setAttribute('aria-label', isGlassDark ? 'Switch to Executive Class theme' : 'Switch to Obsidian Glass theme');
      btn.title = isGlassDark ? 'Current: Obsidian Glass · Click for Executive Class' : 'Current: Executive Class · Click for Obsidian Glass';

      const labelEl = btn.querySelector('.theme-pill-text') || btn.querySelector('.pill-label');
      if (labelEl) {
        labelEl.textContent = isGlassDark ? 'Obsidian Glass' : 'Executive Class';
      } else {
        btn.innerHTML = isGlassDark
          ? '<span class="theme-pill-dot" style="margin-right:4px;"></span><span class="theme-pill-text">Obsidian Glass</span>'
          : '<span class="theme-pill-dot" style="margin-right:4px;"></span><span class="theme-pill-text">Executive Class</span>';
      }
    });

    // Update dedicated dark-mode switches (e.g. on index.html)
    const darkSwitches = document.querySelectorAll('[data-dark-switch], #darkModeSwitch');
    darkSwitches.forEach(el => {
      el.setAttribute('aria-checked', String(isGlassDark));
      el.classList.toggle('is-on', isGlassDark);
    });

    // Notify map or vector listeners
    if (typeof window.onThemeChanged === 'function') {
      window.onThemeChanged(effectiveTheme);
    }
  }

  function applyLiquidGlass(enabled, isExplicitUserAction = false) {
    const isOn = Boolean(enabled);

    if (isExplicitUserAction) {
      triggerSmoothTransition();
      localStorage.setItem('liquidGlass', isOn ? 'on' : 'off');
    }

    document.documentElement.classList.toggle('liquid-glass', isOn);
    document.body && document.body.classList.toggle('liquid-glass', isOn);
    document.documentElement.setAttribute('data-glass', isOn ? 'on' : 'off');

    const glassSwitches = document.querySelectorAll('[data-glass-switch], #liquidGlassSwitch');
    glassSwitches.forEach(el => {
      el.setAttribute('aria-checked', String(isOn));
      el.classList.toggle('is-on', isOn);
    });

    if (typeof window.onLiquidGlassChanged === 'function') {
      window.onLiquidGlassChanged(isOn);
    }
  }

  function toggleTheme() {
    const current = getCurrentTheme();
    const next = (current === 'dark' || current === 'glass') ? 'light' : 'dark';
    applyTheme(next, true);
  }

  function toggleLiquidGlass() {
    applyLiquidGlass(!getLiquidGlass(), true);
  }

  function initTheme() {
    applyTheme(getCurrentTheme(), false);
    applyLiquidGlass(getLiquidGlass(), false);

    if (window.matchMedia) {
      window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', (e) => {
        if (!localStorage.getItem('theme')) {
          applyTheme(e.matches ? 'dark' : 'light', false);
        }
      });
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initTheme);
  } else {
    initTheme();
  }

  window.Theme = {
    getCurrentTheme: getCurrentTheme,
    getLiquidGlass: getLiquidGlass,
    applyTheme: applyTheme,
    applyLiquidGlass: applyLiquidGlass,
    toggleTheme: toggleTheme,
    toggleLiquidGlass: toggleLiquidGlass,
    initTheme: initTheme
  };

  window.toggleTheme = toggleTheme;
  window.toggleLiquidGlass = toggleLiquidGlass;

})(window);
