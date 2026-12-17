/* Reachmark mobile navigation enhancement.
   Keeps the existing delegated nav click handlers intact by moving the same buttons. */
(() => {
  function installMobileMoreMenu() {
    const nav = document.querySelector('#sidebar nav');
    if (!nav || nav.querySelector('.nav-more')) return;

    const hiddenLinks = [...nav.querySelectorAll('.nav-group > .nav:not([data-priority])')];
    if (!hiddenLinks.length) return;

    const details = document.createElement('details');
    details.className = 'nav-more';
    const summary = document.createElement('summary');
    summary.setAttribute('aria-label', 'More workspace sections');
    summary.textContent = 'More';
    const group = document.createElement('div');
    group.className = 'nav-group nav-more-items';
    group.setAttribute('aria-label', 'More workspace sections');

    hiddenLinks.forEach((button) => group.appendChild(button));
    details.append(summary, group);
    nav.appendChild(details);

    group.addEventListener('click', (event) => {
      if (event.target.closest('.nav')) details.open = false;
    });

    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') details.open = false;
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', installMobileMoreMenu, { once: true });
  } else {
    installMobileMoreMenu();
  }
})();
