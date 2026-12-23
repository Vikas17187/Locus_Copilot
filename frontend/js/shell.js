/**
 * Locus — Unified Navigation & Footer Shell
 * Minimal 2-link header (Analysis, Dashboard) + Sun/Moon theme button;
 * logo links Home; About and Contact live in the borderless footer on every page.
 */

(function (window, document) {
  'use strict';

  const LOCUS_MARK_SVG = `
    <svg class="brand-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M8 3.5H5A1.5 1.5 0 0 0 3.5 5v3"></path>
      <path d="M16 3.5h3A1.5 1.5 0 0 1 20.5 5v3"></path>
      <path d="M20.5 16v3a1.5 1.5 0 0 1-1.5 1.5h-3"></path>
      <path d="M3.5 16v3A1.5 1.5 0 0 0 5 20.5h3"></path>
      <circle cx="12" cy="12" r="4"></circle>
      <circle cx="12" cy="12" r="1.3" fill="currentColor" stroke="none"></circle>
    </svg>
  `.trim();

  const THEME_BTN_HTML = `
    <button type="button" class="theme-icon-btn" data-theme-toggle-btn onclick="Theme.toggleTheme()" aria-label="Switch theme" title="Switch theme">
      <svg class="icon-sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <circle cx="12" cy="12" r="4"></circle>
        <path d="M12 2v2"></path>
        <path d="M12 20v2"></path>
        <path d="m4.93 4.93 1.41 1.41"></path>
        <path d="m17.66 17.66 1.41 1.41"></path>
        <path d="M2 12h2"></path>
        <path d="M20 12h2"></path>
        <path d="m6.34 17.66-1.41 1.41"></path>
        <path d="m19.07 4.93-1.41 1.41"></path>
      </svg>
      <svg class="icon-moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"></path>
      </svg>
    </button>
  `.trim();

  function renderNavItems(activeKey) {
    const items = [
      { key: 'analysis', href: 'app.html', label: 'Analysis' },
      { key: 'dashboard', href: 'dashboard.html', label: 'Saved' }
    ];

    return items.map(item => {
      const active = item.key === activeKey;
      return `<li><a href="${item.href}"${active ? ' class="active" aria-current="page"' : ''}>${item.label}</a></li>`;
    }).join('');
  }

  function injectAmbientField() {
    if (!document.querySelector('.locus-ambient-field')) {
      const field = document.createElement('div');
      field.className = 'locus-ambient-field';
      field.setAttribute('aria-hidden', 'true');
      document.body.insertBefore(field, document.body.firstChild);
    }
  }

  function mountShell() {
    injectAmbientField();

    const headerHost = document.querySelector('[data-shell="header"]');
    if (headerHost) {
      const active = headerHost.getAttribute('data-active') || '';
      headerHost.className = 'site-header';
      headerHost.setAttribute('role', 'banner');
      headerHost.innerHTML = `
        <div class="nav-container">
          <a href="index.html" class="brand-logo" aria-label="Locus home">
            ${LOCUS_MARK_SVG}
            <span>LOCUS</span>
          </a>
          <nav aria-label="Primary navigation">
            <ul class="nav-links">${renderNavItems(active)}</ul>
          </nav>
          <div class="nav-actions">
            ${THEME_BTN_HTML}
            <button type="button" class="theme-icon-btn" data-glass-toggle-btn onclick="Theme && Theme.toggleLiquidGlass && Theme.toggleLiquidGlass()" aria-label="Toggle liquid glass" title="Toggle liquid glass">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <polygon points="12 2 2 7 12 12 22 7 12 2"></polygon>
                <polyline points="2 17 12 22 22 17"></polyline>
                <polyline points="2 12 12 17 22 12"></polyline>
              </svg>
            </button>
          </div>
        </div>
      `;
    }

    const authHeaderHost = document.querySelector('[data-shell="auth-header"]');
    if (authHeaderHost) {
      authHeaderHost.className = 'auth-header-bar';
      authHeaderHost.innerHTML = `
        <div class="auth-header-inner">
          <a href="index.html" class="brand-logo" aria-label="Return to Locus home">
            ${LOCUS_MARK_SVG}
            <span>LOCUS</span>
          </a>
          <div class="auth-header-actions">
            ${THEME_BTN_HTML}
            <a href="app.html" class="nav-auth-link">Open analysis</a>
          </div>
        </div>
      `;
    }

    const footerHost = document.querySelector('[data-shell="footer"]');
    if (footerHost) {
      footerHost.className = 'site-footer';
      footerHost.setAttribute('role', 'contentinfo');
      footerHost.innerHTML = `
        <div class="footer-container">
          <div class="footer-copy">
            &copy; 2026 Locus &middot; Data: <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer" style="color:var(--color-text-secondary);">OpenStreetMap</a> &amp; <a href="https://overturemaps.org/" target="_blank" rel="noopener noreferrer" style="color:var(--color-text-secondary);">Overture Maps</a>
          </div>
          <ul class="footer-nav">
            <li><a href="about.html">About</a></li>
            <li><a href="contact.html">Contact</a></li>
            <li><a href="privacy.html">Privacy</a></li>
            <li><a href="terms.html">Terms</a></li>
            <li><a href="https://github.com/Vikas17187/Locus_Copilot" target="_blank" rel="noopener noreferrer">GitHub</a></li>
          </ul>
        </div>
      `;
    }

    const mobileHost = document.querySelector('[data-shell="mobile"]');
    if (mobileHost) {
      const active = mobileHost.getAttribute('data-active') || '';
      mobileHost.className = 'phone-tab-bar';
      mobileHost.setAttribute('aria-label', 'Mobile navigation');
      mobileHost.innerHTML = `
        <a href="app.html" class="phone-tab-item${active === 'analysis' ? ' active" aria-current="page' : ''}">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"></circle><path d="M12 3a14 14 0 0 0 0 18 14 14 0 0 0 0-18"></path><path d="M3 12h18"></path></svg>
          <span>Analysis</span>
        </a>
        <a href="dashboard.html" class="phone-tab-item${active === 'dashboard' ? ' active" aria-current="page' : ''}">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"></path></svg>
          <span>Saved</span>
        </a>
        <a href="about.html" class="phone-tab-item${active === 'about' ? ' active" aria-current="page' : ''}">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"></circle><line x1="12" y1="16" x2="12" y2="12"></line><line x1="12" y1="8" x2="12.01" y2="8"></line></svg>
          <span>About</span>
        </a>
      `;
    }

    if (window.Theme && typeof window.Theme.syncSwitches === 'function') {
      window.Theme.syncSwitches();
    }
    if (window.LocusGlass && typeof window.LocusGlass.refresh === 'function') {
      window.LocusGlass.refresh();
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', mountShell);
  } else {
    mountShell();
  }

  window.LocusShell = {
    markSvg: LOCUS_MARK_SVG,
    mountShell: mountShell
  };
})(window, document);
