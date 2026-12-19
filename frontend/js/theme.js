/**
 * LOCUS — Theme & Surface Material Controller
 * Handles Dark/Light modes and Liquid Glass optical refraction toggles.
 */

(function (window, document) {
  'use strict';

  function triggerSmoothTransition() {
    const root = document.documentElement;
    root.classList.add('theme-transitioning');
    clearTimeout(triggerSmoothTransition._timer);
    triggerSmoothTransition._timer = setTimeout(function () {
      root.classList.remove('theme-transitioning');
    }, 320);
  }

  function getCurrentTheme() {
    const saved = localStorage.getItem('theme');
    if (saved === 'dark' || saved === 'light') {
      return saved;
    }
    return 'dark';
  }

  function getLiquidGlass() {
    const saved = localStorage.getItem('liquidGlass');
    if (saved === 'on') return true;
    if (saved === 'off') return false;
    return true;
  }

  function emitSurfaceChange() {
    document.dispatchEvent(new CustomEvent('locus:surface-change', {
      detail: {
        theme: getCurrentTheme(),
        glass: getLiquidGlass()
      }
    }));
    if (window.LocusGlass && typeof window.LocusGlass.recompute === 'function') {
      window.LocusGlass.recompute();
    }
  }

  function applyTheme(theme, isExplicitUserAction = false) {
    const isDark = theme === 'dark' || theme === 'glass';
    const effectiveTheme = isDark ? 'dark' : 'light';

    if (isExplicitUserAction) {
      triggerSmoothTransition();
      localStorage.setItem('theme', effectiveTheme);
    }

    document.documentElement.classList.toggle('dark-theme', isDark);
    document.body && document.body.classList.toggle('dark-theme', isDark);
    document.documentElement.setAttribute('data-theme', isDark ? 'dark' : 'light');

    const darkSwitches = document.querySelectorAll('[data-dark-switch], #darkModeSwitch');
    darkSwitches.forEach(el => {
      el.setAttribute('aria-checked', String(isDark));
      el.classList.toggle('is-on', isDark);
    });

    if (typeof window.onThemeChanged === 'function') {
      window.onThemeChanged(effectiveTheme);
    }
    emitSurfaceChange();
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
    emitSurfaceChange();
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
})(window, document);
