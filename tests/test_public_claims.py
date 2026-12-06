from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_showcase_contains_no_unverified_social_proof():
    page = (ROOT / "templates" / "showcase.html").read_text(encoding="utf-8")
    forbidden = (
        "4.8/5",
        "127 reviews",
        "Sarah M.",
        "David K.",
        "proven by clients",
        "We closed 2 clinic websites",
        "Trustpilot",
    )
    for phrase in forbidden:
        assert phrase not in page


def test_showcase_keeps_concepts_explicitly_labeled():
    page = (ROOT / "templates" / "showcase.html").read_text(encoding="utf-8")
    assert "REACHMARK CONCEPT GALLERY" in page
    assert "Original design directions created to demonstrate what Reachmark can build." in page


def test_sample_sites_are_described_as_concepts_not_client_work():
    page = (ROOT / "templates" / "sample-site.html").read_text(encoding="utf-8")
    assert "concept" in page.lower()
    assert "not client work" in page.lower()
    assert "fictional" not in page.lower()


def test_home_leads_with_the_report_not_designer_praise():
    home = (ROOT / "templates" / "home.html").read_text(encoding="utf-8")
    app = (ROOT / "web" / "app.py").read_text(encoding="utf-8")
    seo = (ROOT / "web" / "public_url.py").read_text(encoding="utf-8")
    home_fn = app.split("def home():", 1)[1].split("def workspace():", 1)[0]
    assert "World-class website designer" not in home_fn
    assert "8 premium" not in home_fn
    assert "no Google API" not in home_fn
    assert "SEO_HOME_TITLE" in home_fn
    assert "Find potential. Make your mark." in seo
    assert "Digital Opportunity Report" in seo
    assert "Reachmark Digital | Website Audits and SEO for Business Growth" in seo
    assert 'id="sample-report"' in home
    assert '<ins class="adsbygoogle"' not in home  # verification tag only, no ad units
    assert "adsense-homepage-banner" not in home
    assert 'href="/sample-report"' in home
    assert 'x-who-design' not in home
    hero = home.split('<section class="x-hero"', 1)[1].split('</section>', 1)[0]
    visitor_hero = hero.split('{% else %}', 1)[1].split('{% endif %}', 1)[0]
    assert 'href="/review"' in visitor_hero  # owner-first: the free review, not the internal tool
    assert 'href="/sample-report"' in visitor_hero
    assert 'href="/dashboard"' in hero  # signed-in customers jump to their dashboard; the admin console is never linked
    assert 'href="/signup"' in home
    assert 'href="/enquire"' in home
    assert 'href="/signin"' in hero
    assert 'Get the app' not in hero
    assert 'Open Reachmark' not in hero
    assert 'hero-signin' in hero
    footer = (ROOT / "templates" / "footer-public.html").read_text(encoding="utf-8")
    assert "{% include 'footer-public.html' %}" in home
    assert "home.foot_started" in footer  # the "Get started" column lives in the shared footer
    assert 'id="plans-preview"' in home
    assert 'rm-preview-window' in home  # the sample report is the product proof, not an internal tour
    assert home.find("sample-report") < home.find("x-pipe")
    assert home.find("x-pipe") < home.find("x-concepts")
    assert home.find("x-concepts") < home.find("x-cta")


def test_reviews_page_does_not_invent_ratings():
    page = (ROOT / "templates" / "reviews.html").read_text(encoding="utf-8")
    assert "4.8/5" not in page
    assert "Trustpilot" not in page
    assert "review-form" in page
    assert "rev.empty" not in page
    assert "nothing has been reviewed" not in page.lower()


def test_marketing_pages_do_not_invent_ratings():
    forbidden = ("4.8/5", "127 reviews", "Sarah M.", "David K.", "Trustpilot")
    for name in ("about.html", "enquire.html", "signup.html", "login.html", "app.html"):
        page = (ROOT / "templates" / name).read_text(encoding="utf-8")
        for phrase in forbidden:
            assert phrase not in page, f"{name} still contains {phrase!r}"
    en = (ROOT / "static" / "locales" / "en.json").read_text(encoding="utf-8")
    for phrase in ("4.8/5", "127 reviews", "Sarah M.", "David K."):
        assert phrase not in en, f"en.json still contains {phrase!r}"


def test_sample_and_sending_pages_exist():
    assert (ROOT / "templates" / "sending.html").exists()
    opp = (ROOT / "web" / "opportunity.py").read_text(encoding="utf-8")
    assert "def fictional_sample_report" in opp
    assert "/sample-report" in opp


def test_home_studio_pulse_uses_real_signals_not_invented_proof():
    home = (ROOT / "templates" / "home.html").read_text(encoding="utf-8")
    pulse = (ROOT / "web" / "public_pulse.py").read_text(encoding="utf-8")
    assert "rm-pulse" in home
    assert "rm-desk" in home
    assert "pulse.library.reviews" in home
    assert "pulse.events" in home
    assert "review_scans" in pulse
    assert "client_reviews" in pulse
    assert "approved=1" in pulse
    for phrase in ("4.8/5", "127 reviews", "Sarah M.", "David K.", "Trustpilot"):
        assert phrase not in home
    en = (ROOT / "static" / "locales" / "en.json").read_text(encoding="utf-8")
    assert "not client work" in en
