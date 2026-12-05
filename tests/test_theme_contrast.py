"""Regression guards for the light/dark contrast work.

These are structural checks: the pages are styled by several layers and a
light-only surface (or a dark-mode token applied to light mode) is what made
copy disappear before. Each assertion names the rule that fixes it.
"""
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(path):
    with open(os.path.join(ROOT, path), encoding='utf-8') as f:
        return f.read()


class ThemeLayerTests(unittest.TestCase):
    def test_readability_layer_loads_after_glass(self):
        head = read('templates/_theme_head.html')
        self.assertIn('/static/readability.css', head)
        self.assertGreater(head.index('readability.css'), head.index('reachmark-glass.css'),
                           'readability.css must win the cascade over the glass layer')

    def test_light_mode_active_nav_stays_ink(self):
        css = read('static/theme.css')
        # The active nav pill is transparent in the editorial header, so cream
        # text on it was invisible. It must stay ink in light mode.
        self.assertNotRegex(css, r'html:not\(\[data-theme="dark"\]\)[^{}]*a\[aria-current="page"\][^{}]*\{[^}]*#f4f8ea')
        self.assertRegex(css, r'html:not\(\[data-theme="dark"\]\)[^{}]*a\[aria-current="page"\][^{}]*\{[^}]*#1c2219')

    def test_dark_overrides_cover_light_only_glass_surfaces(self):
        css = read('static/readability.css')
        for selector in ('.ed-kpi', '.ed-hero-side', '.x-pipe', '.ed-out',
                         '.rm-panel', '.rv-paper', '.oe-sheet'):
            self.assertIn(selector, css, selector)
        self.assertIn('html[data-theme="dark"] .rm-panel', css)
        self.assertIn('html[data-theme="dark"] .oe-sheet', css)

    def test_editorial_cta_cards_do_not_keep_glass_white(self):
        css = read('static/readability.css')
        self.assertRegex(css, r'\.x-cta\[data-ed="cta"\] \.ed-path\{[^}]*background:transparent!important')

    def test_pricing_inline_style_has_dark_support(self):
        pricing = read('templates/pricing.html')
        self.assertIn('data-theme', pricing)
        self.assertIn('html[data-theme="dark"]', pricing)


class HomepagePositioningTests(unittest.TestCase):
    KEYS = [
        'home.hx_h1a', 'home.hx_h1b', 'home.hx_sub', 'home.hx_cta',
        'home.offer_h', 'home.d1h', 'home.moat_h', 'home.q_h',
        'home.who_review', 'home.cta_send',
    ]

    def test_hero_sells_the_free_review(self):
        home = read('templates/home.html')
        self.assertIn('href="/review"', home)
        self.assertNotIn('href="#try-url">{{ icon(\'scan\'', home)

    def test_internal_workspace_tour_is_gone(self):
        home = read('templates/home.html')
        self.assertNotIn('class="x-shots"', home)
        self.assertNotIn('THE REACHMARK WORKSPACE', home)

    def test_new_copy_exists_in_every_locale(self):
        locale_dir = os.path.join(ROOT, 'static', 'locales')
        catalogues = {}
        for name in sorted(os.listdir(locale_dir)):
            if not name.endswith('.json'):
                continue
            with open(os.path.join(locale_dir, name), encoding='utf-8') as f:
                catalogues[name] = json.load(f)
        baseline = set(catalogues['en.json'])
        for name, data in catalogues.items():
            self.assertEqual(set(data), baseline, f'{name} key set drifted')
        for key in self.KEYS:
            self.assertIn(key, catalogues['en.json'])


if __name__ == '__main__':
    unittest.main()
