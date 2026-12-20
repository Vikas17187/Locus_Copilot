/**
 * LOCUS — Unified Architectural Shell
 * Injects ambient horizon canvas, uniform 1.5px stroke icons, connected header/footer,
 * mobile dock (including Clusters shortcut), and single-pass theme/glass sync.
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

  function buildSwitchesHtml() {
    const isDark = document.documentElement.classList.contains('dark-theme');
    const isGlass = document.documentElement.classList.contains('liquid-glass');

    return `
      <div class="locus-switch-group">
        <button
          type="button"
          class="locus-switch-btn${isDark ? ' is-on' : ''}"
          id="darkModeSwitch"
          data-dark-switch
          role="switch"
          aria-checked="${isDark}"
          aria-label="Toggle dark mode"
          title="Dark mode"
          onclick="Theme.toggleTheme()"
        >
          <svg class="locus-switch-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"></path>
          </svg>
          <span class="locus-switch-label">Dark</span>
          <span class="locus-switch-track" aria-hidden="true">
            <span class="locus-switch-thumb"></span>
          </span>
        </button>

        <button
          type="button"
          class="locus-switch-btn${isGlass ? ' is-on' : ''}"
          id="liquidGlassSwitch"
          data-glass-switch
          role="switch"
          aria-checked="${isGlass}"
          aria-label="Toggle liquid glass surface"
          title="Liquid Glass optics"
          onclick="Theme.toggleLiquidGlass()"
        >
          <svg class="locus-switch-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <polygon points="12 2 2 7 12 12 22 7 12 2"></polygon>
            <polyline points="2 17 12 22 22 17"></polyline>
            <polyline points="2 12 12 17 22 12"></polyline>
          </svg>
          <span class="locus-switch-label">Liquid Glass</span>
          <span class="locus-switch-track" aria-hidden="true">
            <span class="locus-switch-thumb"></span>
          </span>
        </button>
      </div>
    `.trim();
  }

  function renderNavItems(activeKey) {
    const isClusters = activeKey === 'analysis' && new URLSearchParams(window.location.search).get('mode') === 'clusters';
    const items = [
      { key: 'home', href: 'index.html', label: 'Home' },
      { key: 'analysis', href: 'app.html', label: 'Analysis' },
      { key: 'clusters', href: 'app.html?mode=clusters', label: 'Clusters' },
      { key: 'dashboard', href: 'dashboard.html', label: 'Dashboard' },
      { key: 'about', href: 'about.html', label: 'About' },
      { key: 'contact', href: 'contact.html', label: 'Contact' }
    ];

    const resolvedActive = isClusters ? 'clusters' : activeKey;
    const linksHtml = items.map(item => {
      const active = item.key === resolvedActive;
      return `<li><a href="${item.href}"${active ? ' class="active" aria-current="page"' : ''}>${item.label}</a></li>`;
    }).join('');

    const adminActive = activeKey === 'admin';
    return linksHtml + `<li id="navAdminItem" style="display:none;"><a href="admin.html"${adminActive ? ' class="active" aria-current="page"' : ''}>Admin</a></li>`;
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
    const switchesHtml = buildSwitchesHtml();

    const headerHost = document.querySelector('[data-shell="header"]');
    if (headerHost) {
      const active = headerHost.getAttribute('data-active') || '';
      headerHost.className = 'site-header';
      headerHost.setAttribute('role', 'banner');
      headerHost.innerHTML = `
        <div class="nav-container">
          <a href="index.html" class="brand-logo" aria-label="LOCUS">
            ${LOCUS_MARK_SVG}
            <span>LOCUS</span>
          </a>
          <nav aria-label="Global Navigation">
            <ul class="nav-links">${renderNavItems(active)}</ul>
          </nav>
          <div class="nav-actions">
            ${switchesHtml}
            <span class="locus-nav-divider" aria-hidden="true"></span>
            <div id="navAuthContainer" data-auth-mode="minimal">
              <div class="nav-auth-pair">
                <a href="login.html" class="nav-auth-link">Sign in</a>
                <a href="register.html" class="btn btn-primary btn-sm nav-signup-btn">Sign up</a>
              </div>
            </div>
          </div>
        </div>
      `;
    }

    const authHeaderHost = document.querySelector('[data-shell="auth-header"]');
    if (authHeaderHost) {
      authHeaderHost.className = 'auth-header-bar';
      authHeaderHost.innerHTML = `
        <a href="index.html" class="brand-logo" aria-label="Return to LOCUS">
          ${LOCUS_MARK_SVG}
          <span>LOCUS</span>
        </a>
        ${switchesHtml}
      `;
    }

    const footerHost = document.querySelector('[data-shell="footer"]');
    if (footerHost) {
      footerHost.className = 'site-footer';
      footerHost.setAttribute('role', 'contentinfo');
      footerHost.innerHTML = `
        <div class="footer-container">
          <div class="footer-copy">
            &copy; 2026 LOCUS &middot; Commercial location intelligence
          </div>
          <ul class="footer-nav">
            <li><a href="app.html">Analysis</a></li>
            <li><a href="dashboard.html">Dashboard</a></li>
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
      const rawActive = mobileHost.getAttribute('data-active') || '';
      const isClusters = rawActive === 'analysis' && new URLSearchParams(window.location.search).get('mode') === 'clusters';
      const active = isClusters ? 'clusters' : rawActive;
      mobileHost.className = 'phone-tab-bar';
      mobileHost.setAttribute('aria-label', 'Mobile Navigation');
      mobileHost.innerHTML = `
        <a href="index.html" class="phone-tab-item${active === 'home' ? ' active" aria-current="page' : ''}">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"></path></svg>
          <span>Home</span>
        </a>
        <a href="app.html" class="phone-tab-item${active === 'analysis' ? ' active" aria-current="page' : ''}">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"></circle><path d="M12 3a14 14 0 0 0 0 18 14 14 0 0 0 0-18"></path><path d="M3 12h18"></path></svg>
          <span>Analysis</span>
        </a>
        <a href="app.html?mode=clusters" class="phone-tab-item${active === 'clusters' ? ' active" aria-current="page' : ''}">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="12 2 2 7 12 12 22 7 12 2"></polygon><polyline points="2 17 12 22 22 17"></polyline><polyline points="2 12 12 17 22 12"></polyline></svg>
          <span>Clusters</span>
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
    if (window.Auth && typeof window.Auth.renderNavAuth === 'function') {
      window.Auth.renderNavAuth();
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
    buildSwitchesHtml: buildSwitchesHtml,
    mountShell: mountShell
  };
})(window, document);
