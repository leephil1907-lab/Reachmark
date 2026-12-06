/* Reachmark Atelier motion.
   A small, original ambient field: slow moss spores and a pointer light.
   No dependency, no network, no layout reads in the animation frame.
   Honors reduced motion and pauses when the tab or canvas is off-screen. */
(function () {
  'use strict';
  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var canvas = document.querySelector('[data-rm-moss]');
  var hero = canvas && canvas.closest('.x-hero, .app-hero');

  if (canvas && hero && !reduce) {
    var ctx = canvas.getContext('2d', { alpha: true });
    if (ctx) {
      var width = 0, height = 0, dpr = 1, frame = 0, visible = true;
      var px = 0.72, py = 0.28, tx = px, ty = py;
      var spores = [];
      var COLORS = ['rgba(213,242,104,', 'rgba(157,181,138,', 'rgba(243,245,234,'];

      function resize() {
        var rect = hero.getBoundingClientRect();
        width = Math.max(1, Math.round(rect.width));
        height = Math.max(1, Math.round(rect.height));
        dpr = Math.min(window.devicePixelRatio || 1, 1.6);
        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);
        canvas.style.width = width + 'px';
        canvas.style.height = height + 'px';
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      }

      function seed() {
        spores = [];
        var count = window.innerWidth < 700 ? 24 : 52;
        for (var i = 0; i < count; i++) {
          spores.push({
            x: Math.random(),
            y: Math.random(),
            r: Math.random() * 2.4 + 0.7,
            vx: (Math.random() - 0.5) * 0.00013,
            vy: -Math.random() * 0.00022 - 0.00004,
            phase: Math.random() * Math.PI * 2,
            speed: Math.random() * 0.0007 + 0.00035,
            color: COLORS[i % COLORS.length],
            alpha: Math.random() * 0.38 + 0.12
          });
        }
      }

      function draw(t) {
        frame = 0;
        if (!visible) return;
        ctx.clearRect(0, 0, width, height);
        px += (tx - px) * 0.045;
        py += (ty - py) * 0.045;

        var glow = ctx.createRadialGradient(px * width, py * height, 0, px * width, py * height, Math.max(width, height) * 0.62);
        glow.addColorStop(0, 'rgba(213,242,104,.10)');
        glow.addColorStop(0.42, 'rgba(157,181,138,.045)');
        glow.addColorStop(1, 'rgba(11,17,11,0)');
        ctx.fillStyle = glow;
        ctx.fillRect(0, 0, width, height);

        ctx.globalCompositeOperation = 'lighter';
        for (var i = 0; i < spores.length; i++) {
          var s = spores[i];
          s.x += s.vx + Math.sin(t * s.speed + s.phase) * 0.00006;
          s.y += s.vy;
          if (s.y < -0.03) { s.y = 1.03; s.x = Math.random(); }
          if (s.x < -0.03) s.x = 1.03;
          if (s.x > 1.03) s.x = -0.03;
          var twinkle = 0.45 + 0.55 * Math.abs(Math.sin(t * 0.0007 + s.phase));
          ctx.beginPath();
          ctx.arc(s.x * width, s.y * height, s.r * (0.8 + twinkle * 0.35), 0, Math.PI * 2);
          ctx.fillStyle = s.color + (s.alpha * twinkle).toFixed(3) + ')';
          ctx.fill();
        }
        ctx.globalCompositeOperation = 'source-over';
        if (visible) frame = requestAnimationFrame(draw);
      }

      function start() {
        if (!frame && visible) frame = requestAnimationFrame(draw);
      }
      function stop() {
        if (frame) cancelAnimationFrame(frame);
        frame = 0;
      }

      resize();
      seed();
      start();

      var resizeTimer = 0;
      window.addEventListener('resize', function () {
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(function () { resize(); seed(); start(); }, 160);
      }, { passive: true });

      if (window.PointerEvent && window.matchMedia('(pointer:fine)').matches) {
        hero.addEventListener('pointermove', function (event) {
          var rect = hero.getBoundingClientRect();
          tx = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
          ty = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height));
        }, { passive: true });
      }

      if ('IntersectionObserver' in window) {
        new IntersectionObserver(function (entries) {
          visible = entries[0].isIntersecting;
          if (visible) start(); else stop();
        }, { threshold: 0.02 }).observe(hero);
      }
      document.addEventListener('visibilitychange', function () {
        if (document.hidden) stop(); else start();
      });
    }
  }

  /* Pointer sheen on glass surfaces. CSS does the painting. */
  if (!reduce && window.matchMedia && window.matchMedia('(pointer:fine)').matches) {
    var surfaces = document.querySelectorAll('.ed-console, .x-step, .x-trust-grid>a, .x-plain-item, .x-plans-grid article, .card, .app-card');
    Array.prototype.forEach.call(surfaces, function (el) {
      el.addEventListener('pointermove', function (event) {
        var rect = el.getBoundingClientRect();
        el.style.setProperty('--rm-mx', ((event.clientX - rect.left) / rect.width * 100).toFixed(1) + '%');
        el.style.setProperty('--rm-my', ((event.clientY - rect.top) / rect.height * 100).toFixed(1) + '%');
      }, { passive: true });
    });
  }

  /* The locale select is progressively enhanced; the raw event handler is gone
     so public pages can keep script-src-attr 'none'. */
  var locale = document.querySelector('[data-locale-select]');
  if (locale && !locale.dataset.rmBound) {
    locale.dataset.rmBound = '1';
    locale.addEventListener('change', function () {
      if (typeof window.setLocale === 'function') window.setLocale(locale.value);
    });
  }
})();
