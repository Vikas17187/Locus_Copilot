/**
 * LOCUS — DOM Utilities & Security
 * HTML Escaping | Accessible Stacked Modals with Scroll Lock | Toast Notifications
 */

(function (window) {
  'use strict';

  function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  const modalStack = [];
  const focusStack = [];

  function onBackdropClick(e) {
    if (e.target === e.currentTarget && e.currentTarget.classList.contains('open')) {
      closeModal(e.currentTarget.id);
    }
  }

  function openModal(modalId) {
    const backdrop = document.getElementById(modalId);
    if (!backdrop) return;

    if (!modalStack.includes(modalId)) {
      focusStack.push(document.activeElement);
      modalStack.push(modalId);
    }

    backdrop.classList.add('open');
    backdrop.setAttribute('aria-hidden', 'false');
    backdrop.removeEventListener('click', onBackdropClick);
    backdrop.addEventListener('click', onBackdropClick);
    document.body.classList.add('modal-open');

    const dialog = backdrop.querySelector('.modal-dialog') || backdrop;
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    if (dialog !== backdrop) {
      backdrop.removeAttribute('role');
      backdrop.removeAttribute('aria-modal');
    }

    if (window.LocusGlass && typeof window.LocusGlass.recompute === 'function') {
      requestAnimationFrame(() => window.LocusGlass.recompute());
    }

    const focusable = dialog.querySelectorAll('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])');
    if (focusable.length > 0) {
      setTimeout(() => focusable[0].focus(), 50);
    } else {
      dialog.setAttribute('tabindex', '-1');
      dialog.focus();
    }

    if (modalStack.length === 1) {
      document.addEventListener('keydown', handleModalKeyDown);
    }
  }

  function closeModal(modalId) {
    const backdrop = document.getElementById(modalId);
    if (!backdrop) return;

    backdrop.classList.remove('open');
    backdrop.setAttribute('aria-hidden', 'true');
    backdrop.removeEventListener('click', onBackdropClick);

    const idx = modalStack.lastIndexOf(modalId);
    let lastActive = null;
    if (idx !== -1) {
      modalStack.splice(idx, 1);
      lastActive = focusStack.splice(idx, 1)[0] || null;
    }

    if (modalStack.length === 0) {
      document.removeEventListener('keydown', handleModalKeyDown);
      document.body.classList.remove('modal-open');
    }

    if (lastActive && typeof lastActive.focus === 'function') {
      lastActive.focus();
    }
  }

  function handleModalKeyDown(e) {
    if (modalStack.length === 0) return;
    const openBackdrop = document.getElementById(modalStack[modalStack.length - 1]);
    if (!openBackdrop) return;

    if (e.key === 'Escape') {
      e.preventDefault();
      closeModal(openBackdrop.id);
      return;
    }

    if (e.key === 'Tab') {
      const dialog = openBackdrop.querySelector('.modal-dialog') || openBackdrop;
      const focusable = dialog.querySelectorAll('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])');
      if (focusable.length === 0) return;

      const first = focusable[0];
      const last = focusable[focusable.length - 1];

      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
  }

  function showToast(message, type) {
    let region = document.getElementById('locusToastRegion');
    if (!region) {
      region = document.createElement('div');
      region.id = 'locusToastRegion';
      region.className = 'locus-toast-region';
      region.setAttribute('aria-live', 'polite');
      document.body.appendChild(region);
    }

    // Cap simultaneous stacked toasts
    while (region.children.length >= 3) {
      region.firstElementChild.remove();
    }

    const toast = document.createElement('div');
    toast.className = 'locus-toast' + (type === 'error' ? ' is-error' : type === 'success' ? ' is-success' : '');
    toast.setAttribute('role', type === 'error' ? 'alert' : 'status');
    toast.setAttribute('aria-atomic', 'true');
    toast.textContent = String(message || '');
    region.appendChild(toast);

    requestAnimationFrame(() => toast.classList.add('visible'));

    setTimeout(() => {
      toast.classList.remove('visible');
      setTimeout(() => toast.remove(), 220);
    }, 3200);
  }

  window.DOM = {
    escapeHtml: escapeHtml,
    openModal: openModal,
    closeModal: closeModal,
    showToast: showToast
  };

  window.escapeHtml = escapeHtml;
})(window);
