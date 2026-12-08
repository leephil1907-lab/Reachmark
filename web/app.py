import os, csv, io, json, sqlite3, uuid, re, ssl, smtplib, subprocess, sys, time, threading, hmac, hashlib
from web.i18n import t as _t, locale_now
from datetime import datetime, timezone
from urllib.parse import urlparse
from email.message import EmailMessage
import requests
from web import analytics
from flask import Flask, g, request, jsonify, render_template, Response, abort, redirect, send_from_directory, session

app = Flask(__name__, template_folder='../templates', static_folder='../static')
def _money_filter(value, currency='USD'):
    from web.operations import display_money
    return display_money(value, currency)
app.jinja_env.filters['money'] = _money_filter
app.config['MAX_CONTENT_LENGTH'] = 3 * 1024 * 1024
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_dotenv():
    env_path = os.path.join(ROOT, '.env')
    if os.path.isfile(env_path):
        with open(env_path, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                k, v = line.split('=', 1)
                k = k.strip()
                if not (v.strip().startswith('"') or v.strip().startswith("'")):
                    v = v.split('#')[0]
                v = v.strip().strip("'\"")
                if k and k not in os.environ:
                    os.environ[k] = v


_load_dotenv()
from web.mail_env import normalize_smtp_env, profile_defaults, PROFILE_KEYS, from_header, from_domain
normalize_smtp_env()
DB = os.getenv('DATABASE_PATH', os.path.join(ROOT, 'prospect.sqlite3'))
lock = threading.Lock()
last_discovery = 0
CATEGORIES = {'Auto repair':('shop','car_repair'),'Hair salon':('shop','hairdresser'),'Bakery':('shop','bakery'),'Restaurant':('amenity','restaurant'),'Dentist':('amenity','dentist'),'Florist':('shop','florist'),'Plumber':('craft','plumber'),'Electrician':('craft','electrician'),'HVAC contractor':('craft','hvac'),'Roofing contractor':('craft','roofer'),'Tattoo studio':('shop','tattoo'),'Physiotherapist':('healthcare','physiotherapist'),'Pet groomer':('shop','pet_grooming'),'Accountant':('office','accountant')}
CATEGORIES.update({'Café':('amenity','cafe'),'Fast food':('amenity','fast_food'),'Bar':('amenity','bar'),'Hotel':('tourism','hotel'),'Guest house':('tourism','guest_house'),'Pharmacy':('amenity','pharmacy'),'Clinic':('amenity','clinic'),'Veterinarian':('amenity','veterinary'),'Gym':('leisure','fitness_centre'),'Beauty salon':('shop','beauty'),'Clothing shop':('shop','clothes'),'Supermarket':('shop','supermarket'),'Convenience store':('shop','convenience'),'Laundry':('shop','laundry'),'Car wash':('amenity','car_wash'),'Carpenter':('craft','carpenter'),'Painter':('craft','painter'),'Photographer':('craft','photographer'),'Lawyer':('office','lawyer'),'Estate agent':('office','estate_agent'),'Travel agency':('shop','travel_agency')})
SOCIAL = ('facebook.com','instagram.com','linktr.ee','linktree.com','fb.com','business.site')
def now(): return datetime.now(timezone.utc).isoformat()
from contextlib import contextmanager
@contextmanager
def db():
    parent = os.path.dirname(os.path.abspath(DB))
    if parent and not os.path.isdir(parent):
        try:
            os.makedirs(parent, exist_ok=True)
        except OSError:
            raise RuntimeError('Database directory does not exist: %s. Create it or fix DATABASE_PATH '
                               '(on Railway: attach a volume mounted at /data).' % parent)
    c = sqlite3.connect(DB, timeout=20); c.row_factory=sqlite3.Row
    c.execute('PRAGMA busy_timeout=20000')
    try:
        with c:
            yield c
    finally:
        c.close()
from web.schema import initialize_database
initialize_database(db)
from web.services import discover_location, audit_website
from web.portfolio import SAMPLES
from web.public_pulse import public_pulse
from web import google_places_reviews
DEFAULTS={**profile_defaults(),'public_base_url':'','offer':'clear, mobile-friendly websites that make it easier for customers to learn about services and get in touch'}
def settings():
    with db() as c: r=c.execute('SELECT data FROM settings WHERE id=1').fetchone()
    saved=json.loads(r[0]) if r else {}
    # A blank sender field falls back to the studio's published details instead of an empty signature.
    saved={k:v for k,v in saved.items() if not (k in PROFILE_KEYS and not str(v or '').strip())}
    base={**DEFAULTS,**profile_defaults(),**saved}
    from web.public_url import resolve_public_base_url
    base['public_base_url']=resolve_public_base_url(base.get('public_base_url',''))
    return base
def log(kind, message):
    with db() as c: c.execute('INSERT INTO activity(kind,message,created) VALUES(?,?,?)',(kind,message,now()))
def client_owner():
    from flask import session
    if session.get('client_id') and session.get('role') == 'client' and not session.get('owner'):
        return session.get('client_id')
    return None
def lead(lid):
    with db() as c: r=c.execute('SELECT * FROM leads WHERE id=?',(lid,)).fetchone()
    if not r: abort(404)
    d = dict(r)
    cid = client_owner()
    if cid and d.get('owner_user_id') != cid: abort(404)
    return d
def classify(url):
    if not url.strip(): return 'NOT_LISTED'
    try: host=(urlparse(url if '://' in url else 'https://'+url).hostname or '').lower()
    except ValueError: return 'HAS_WEBSITE'
    return 'SOCIAL_ONLY' if any(host==s or host.endswith('.'+s) for s in SOCIAL) else 'HAS_WEBSITE'
def add_lead(v):
    lid=uuid.uuid4().hex; stamp=now()
    website=v.get('website','').strip()
    key=v.get('source_key') or '|'.join(v.get(k,'').strip().lower() for k in ('name','city','phone'))
    with db() as c:
        cur=c.execute('INSERT OR IGNORE INTO leads(id,source_key,name,category,city,address,phone,email,website,status,source,source_url,token,created,updated,owner_user_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(lid,key,v['name'][:200],v.get('category','')[:100],v.get('city','')[:200],v.get('address','')[:500],v.get('phone','')[:100],v.get('email','')[:250],website[:1000],classify(website),v.get('source','CSV'),v.get('source_url',''),uuid.uuid4().hex,stamp,stamp,v.get('owner_user_id')))
        count=cur.rowcount
        if count:
            c.execute('UPDATE leads SET latitude=?,longitude=?,opening_hours=?,social_url=?,source_tags=? WHERE id=?',(v.get('latitude'),v.get('longitude'),v.get('opening_hours',''),v.get('social_url',''),json.dumps(v.get('source_tags',{})),lid))
        c.execute('UPDATE leads SET source_seen_at=? WHERE source_key=?',(stamp,key))
        return count
from web.security import install_security
install_security(app,db)
from web.accounts import register_accounts
register_accounts(app,db,log)
from web.lead_qualifier import register_lead_qualifier
register_lead_qualifier(app,db,log,add_lead)
@app.context_processor
def inject_branding():
    try: s=settings()
    except Exception: s={}
    return {'app_settings': s}
@app.before_request
def set_locale():
    try:
        from web.i18n import resolve_locale
        query_loc = request.args.get('locale') or request.args.get('lang')
        g.locale = resolve_locale(request.cookies.get('rm_locale'), request.headers.get('Accept-Language', ''), query_loc)
    except Exception:
        g.locale = 'en'

@app.after_request
def persist_locale_cookie(response):
    query_loc = request.args.get('locale') or request.args.get('lang')
    if query_loc and query_loc in ('en', 'es', 'fr', 'de', 'pt', 'zh'):
        response.set_cookie('rm_locale', query_loc, max_age=31536000, path='/', samesite='Lax')
    return response

@app.context_processor
def inject_google_verification():
    from web.public_url import google_maps_browser_key, google_site_tokens, whatsapp_url
    tokens = google_site_tokens()
    return {
        'google_verifications': tokens,
        'google_verification': tokens[0] if tokens else '',
        'google_maps_key': google_maps_browser_key(),
        'whatsapp_url': whatsapp_url(),
    }

@app.context_processor
def inject_i18n():
    from web.i18n import LOCALES, LOCALE_NAMES, t as translate
    loc = getattr(g, 'locale', 'en')
    if loc not in LOCALES:
        loc = 'en'
    return {'t': lambda key, **kw: translate(key, loc, **kw), 'locale': loc,
            'locales': LOCALES, 'locale_names': LOCALE_NAMES}

@app.context_processor
def inject_adsense():
    return {'adsense_client': ADSENSE_CLIENT,
            'adsense_display_slot': os.getenv('ADSENSE_DISPLAY_SLOT','').strip()}
@app.before_request
def custom_domain_redirect():
    """Railway hostname → custom domain only. Never redirect a host to itself (that 301-loops the site)."""
    try:
        if request.path.startswith(('/healthz','/static/')):
            return None
        base = settings().get('public_base_url','').strip().rstrip('/')
        if not base.startswith('https://'):
            return None
        dest_host = (urlparse(base).hostname or '').lower()
        req_host = (request.host or '').split(':')[0].lower()
        if not dest_host or dest_host == req_host:
            return None
        if 'railway.app' not in req_host or 'railway.app' in dest_host:
            return None
        path = request.path
        if request.query_string:
            path = request.path + '?' + request.query_string.decode()
        return redirect('https://' + dest_host + path, code=301)
    except Exception:
        pass

@app.before_request
def same_origin():
    from web.i18n import t as _t
    loc = getattr(g,'locale',None) or 'en'
    if request.is_json and request.method in ('POST','PATCH','PUT'):
        body=request.get_json(silent=True)
        if not isinstance(body,dict): return jsonify(error=_t('enq.err_json',loc)),400
    if request.method in ('POST','PATCH','DELETE'):
        origin=request.headers.get('Origin')
        if origin and urlparse(origin).netloc != request.host: return jsonify(error=_t('api.csrf',loc)),403
@app.after_request
def headers(r):
    # Private application responses must not appear in search results. Keep
    # these routes crawlable so Google can read this header and de-index them.
    private_paths = (
        '/api/', '/preview/', '/unsubscribe/', '/workspace', '/dashboard',
        '/admin', '/signin', '/signup', '/client-login', '/forgot', '/reset',
        '/verify', '/magic-link', '/login', '/logout', '/portal',
    )
    if request.path.startswith(private_paths):
        r.headers['X-Robots-Tag'] = 'noindex, nofollow, noarchive, nosnippet'
        r.headers['Cache-Control'] = 'private, no-store, max-age=0'
        r.headers['Pragma'] = 'no-cache'
    r.headers['X-Content-Type-Options'] = 'nosniff'
    r.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    return r

ADSENSE_DISABLED = os.getenv('ADSENSE_DISABLED', '').strip().lower() in ('1', 'true', 'yes', 'on')
ADSENSE_CLIENT = '' if ADSENSE_DISABLED else os.getenv('ADSENSE_CLIENT', 'ca-pub-5678865896620902').strip()
ADSENSE_PATHS = {'/about', '/showcase', '/enquire', '/receptionist', '/pricing', '/reviews', '/workspace', '/admin',
                 '/privacy', '/terms', '/disclosure', '/app'}
# Sample detail pages, unsubscribe confirmations and prospect website mockups (/preview/<token>).
ADSENSE_PREFIXES = ('/showcase/', '/unsubscribe/', '/preview/')

@app.after_request
def adsense_tags(response):
    """Serve the AdSense loader + account meta on public marketing pages.

    Injected at serve time so templates are never edited for ads. /workspace is
    included for the sidebar
    unit; sample detail pages match by prefix; APIs, review links and the ad
    recording stage stay excluded.
    """
    try:
        if not ADSENSE_CLIENT or (request.path not in ADSENSE_PATHS
                                  and not request.path.startswith(ADSENSE_PREFIXES)):
            return response
        if 'text/html' not in response.headers.get('Content-Type', ''):
            return response
        if request.path == '/admin' and 'adsense-sidebar' not in response.get_data(as_text=True):
            return response  # the owner password form never carries ads
        body = response.get_data(as_text=True)
        if 'googlesyndication.com/pagead/js/adsbygoogle.js' in body:
            return response
        tags = ('\n<meta name="google-adsense-account" content="' + ADSENSE_CLIENT + '">'
                '\n<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client='
                + ADSENSE_CLIENT + '" crossorigin="anonymous"></script>')
        updated, count = re.subn(r'(<head[^>]*>)', r'\g<1>' + tags, body, count=1)
        if not count:
            return response
        response.set_data(updated)
        if 'Content-Length' in response.headers:
            response.headers['Content-Length'] = str(len(response.get_data()))
    except Exception:
        pass
    return response
@app.errorhandler(413)
def too_big(e): return jsonify(error=_t('er_051', locale_now())),413
@app.route('/')
def home():
    base=settings()['public_base_url'].rstrip('/')
    canonical = (base + '/') if base else None
    from web.public_url import SEO_HOME_DESCRIPTION, SEO_HOME_KEYWORDS, SEO_HOME_TITLE, faq_schema, organization_schema, website_schema
    seo = {
        'title': SEO_HOME_TITLE,
        'description': SEO_HOME_DESCRIPTION,
        'keywords': SEO_HOME_KEYWORDS,
        'canonical': canonical,
        'og_image': (base + '/static/social-card-v2.png') if base else '/static/social-card-v2.png',
        'noindex': False,
    }
    gsv = os.getenv('GOOGLE_SITE_VERIFICATION','ClnMo7q76egyEoNRIagLZrMmf8G18w1zYFjTxS3QzQg').strip() or 'ClnMo7q76egyEoNRIagLZrMmf8G18w1zYFjTxS3QzQg'
    origin = base or request.url_root.rstrip('/')
    structured=[organization_schema(origin, seo['description']), website_schema(origin, seo['description']), faq_schema()]
    ga_id, gt_id, gtm_id = analytics.ga_id(), analytics.gt_id(), analytics.gtm_id()
    try:
        from web.funnel import record as funnel_record
        funnel_record(db, now, 'visit', {'path': '/'})
    except Exception:
        pass
    pulse = public_pulse(db, SAMPLES)
    google = google_places_reviews.public_data(db)
    testimonials = google_places_reviews.wall(pulse['reviews'], google)
    return render_template('home.html',base=base,structured=structured,samples=SAMPLES,pulse=pulse,
                           testimonials=testimonials,google=google,seo=seo,google_verification=gsv,
                           ga_id=ga_id,gt_id=gt_id,gtm_id=gtm_id)
@app.route('/admin',methods=['GET','POST'])
def admin():
    """The owner's admin console. It is reached only by typing /admin: nothing on
    the public site links here. Signed out, it shows the owner password form."""
    if request.method=='GET' and app._owner_ok():
        return render_template('index.html',samples=SAMPLES,admin_console=True)
    return app._owner_login()
@app.route('/workspace')
def workspace():
    """Old address of the owner workspace, kept so bookmarks still work."""
    from flask import session
    if session.get('owner'):
        return redirect('/admin')
    if session.get('client_id') and session.get('role')=='client':
        return redirect('/dashboard')
    return redirect('/signin')
@app.route('/dashboard')
def client_dashboard():
    """Signed-up users land here; the owner is sent to the admin workspace."""
    from flask import session
    if session.get('owner'):
        return redirect('/admin')
    if session.get('client_id') and session.get('role')=='client':
        return render_template('index.html',samples=SAMPLES,client_view=True)
    return redirect('/signin')
_backup_lock = threading.Lock()

@app.post('/api/cron/backup')
def cron_backup():
    """Scheduled by .github/workflows/backup.yml. Requires CRON_SECRET."""
    secret = os.getenv('CRON_SECRET', '').strip()
    supplied = request.headers.get('X-Cron-Secret', '')
    if not secret or not hmac.compare_digest(supplied, secret):
        return jsonify(error='Not found.'), 404
    if not _backup_lock.acquire(blocking=False):
        return jsonify(ok=False, state='running'), 409
    def work():
        try:
            proc = subprocess.run(
                [sys.executable, os.path.join(ROOT, 'scripts', 'backup.py'), 'backup'],
                capture_output=True, text=True, timeout=1800,
                env={**os.environ, 'DATABASE_PATH': DB})
            if proc.returncode == 0:
                log('backup', 'Scheduled off-host backup completed: ' + (proc.stdout or '').strip()[-400:])
            else:
                log('error', 'Scheduled backup failed: ' + (proc.stderr or proc.stdout or '').strip()[-400:])
        except Exception as exc:
            log('error', f'Scheduled backup could not start ({type(exc).__name__}).')
        finally:
            _backup_lock.release()
    threading.Thread(target=work, daemon=True, name='offhost-backup').start()
    return jsonify(ok=True, state='started'), 202

@app.route('/healthz')
def healthz():
    # Liveness only. The absolute database path and filesystem layout are
    # operational details, so they live behind owner auth at /admin/health.
    with db() as c: c.execute('SELECT id FROM leads LIMIT 1').fetchone()
    return jsonify(status='ok', release=os.getenv('RELEASE_SHA','local'))

@app.route('/ads.txt')
def ads_txt():
    if not ADSENSE_CLIENT:
        return Response('', status=404, mimetype='text/plain')
    seller = ADSENSE_CLIENT[3:] if ADSENSE_CLIENT.startswith('ca-') else ADSENSE_CLIENT
    return Response('google.com, %s, DIRECT, f08c47fec0942fa0\n' % seller, mimetype='text/plain')
@app.route('/about')
def about():
    base=settings()['public_base_url'].rstrip('/')
    canonical = (base + '/about') if base else None
    seo = {
        'title': 'About Reachmark — Find potential. Make your mark.',
        'description': 'Reachmark is a website diagnosis studio at reachmarkdigital.xyz. We read public sites, write Digital Opportunity Reports of measured observations, and build or repair the pages that lose enquiries.',
        'keywords': 'Reachmark, Reachmark Digital, website diagnosis, Digital Opportunity Report',
        'canonical': canonical,
        'og_image': (base + '/static/social-card-v2.png') if base else '/static/social-card-v2.png',
        'noindex': False,
    }
    gsv = os.getenv('GOOGLE_SITE_VERIFICATION','ClnMo7q76egyEoNRIagLZrMmf8G18w1zYFjTxS3QzQg').strip() or 'ClnMo7q76egyEoNRIagLZrMmf8G18w1zYFjTxS3QzQg'
    from web.public_url import organization_schema, website_schema
    origin = base or request.url_root.rstrip('/')
    structured=[organization_schema(origin, seo['description']), website_schema(origin, seo['description'])]
    ga_id, gt_id, gtm_id = analytics.ga_id(), analytics.gt_id(), analytics.gtm_id()
    return render_template('about.html',base=base,structured=structured,samples=SAMPLES,seo=seo,google_verification=gsv,ga_id=ga_id,gt_id=gt_id,gtm_id=gtm_id)

# Legal pages — English-authoritative like /about (standard for legal documents).
@app.route('/privacy')
def privacy():
    from web.accounts import support_email
    return render_template('privacy.html', support_email=support_email())

@app.route('/terms')
def terms():
    from web.accounts import support_email
    return render_template('terms.html', support_email=support_email())

@app.route('/disclosure')
def disclosure():
    from web.accounts import support_email
    return render_template('disclosure.html', support_email=support_email())
@app.route('/app')
def install_app():
    """Browser + installable app hub. Same product either way."""
    return render_template('app.html')


@app.route('/sw.js')
def service_worker_root():
    from flask import send_from_directory
    return send_from_directory(os.path.join(ROOT, 'static'), 'sw.js', mimetype='application/javascript')


@app.after_request
def pwa_headers(response):
    """Let the service worker control the whole site, and never cache the worker itself."""
    if request.path in ('/static/sw.js', '/sw.js'):
        response.headers['Service-Worker-Allowed'] = '/'
        response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        response.headers['Content-Type'] = 'application/javascript'
    elif request.path in ('/static/manifest.webmanifest', '/static/app.webmanifest'):
        response.headers['Content-Type'] = 'application/manifest+json'
        response.headers['Cache-Control'] = 'public, max-age=3600'
    return response


@app.route('/offline')
def offline_page():
    # Served by the service worker when a page was never visited on this device.
    return Response('''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>Offline · Reachmark</title><link rel="stylesheet" href="/static/fonts.css">
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#F5F5EF;color:#20251F;font:16px/1.6 Manrope,system-ui,sans-serif;padding:24px}
main{max-width:520px;background:#fff;border:1px solid #e2e6d8;border-radius:20px;padding:32px}h1{font-size:26px;letter-spacing:-.6px;margin:0 0 10px}
p{color:#535f4c}a{color:#20251F;font-weight:700}</style></head><body><main>
<img src="/static/logo-primary.svg" alt="Reachmark" style="height:34px;margin-bottom:16px">
<h1>You are offline.</h1>
<p>This page has not been saved on this device, so there is nothing honest to show you. The
pages you have already visited still work, and nothing is ever displayed as live data when it
is not.</p>
<p>When the connection is back, <a href="/">start at the home page</a>.</p>
</main></body></html>''', mimetype='text/html')


@app.route('/robots.txt')
def robots():
    """Serve the reviewed root crawler policy and advertise the public sitemap."""
    base = settings()['public_base_url'].rstrip('/') or request.url_root.rstrip('/')
    policy_path = os.path.join(ROOT, 'robots.txt')
    try:
        with open(policy_path, encoding='utf-8') as policy:
            body = policy.read().rstrip() + '\n'
    except OSError:
        body = 'User-agent: *\n'
    body += 'Sitemap: ' + base + '/sitemap.xml\n'
    return Response(body, mimetype='text/plain', headers={'Cache-Control': 'public, max-age=3600'})
@app.route('/sitemap.xml')
def sitemap():
    from xml.sax.saxutils import escape
    base=settings()['public_base_url'].rstrip('/') or request.url_root.rstrip('/')
    # Core public pages + all 10 showcase samples — every indexable route for Google.
    # No lastmod: this deployment has no per-page modification date, and stamping
    # every request as "changed now" teaches crawlers to distrust the sitemap.
    paths = ['/','/review','/about','/showcase','/enquire','/receptionist','/reviews','/pricing','/need','/sourcing','/sending','/sample-report','/privacy','/terms','/disclosure','/app'] + [f'/showcase/{s["slug"]}' for s in SAMPLES]
    urls = []
    for path in paths:
        loc = escape(base+path)
        # Priority & changefreq tuned for Google crawl budget
        if path == '/': pri, freq = '1.0', 'weekly'
        elif path == '/showcase': pri, freq = '0.9', 'weekly'
        elif path.startswith('/showcase/'): pri, freq = '0.8', 'monthly'
        elif path == '/review': pri, freq = '0.9', 'weekly'
        elif path == '/enquire': pri, freq = '0.7', 'monthly'
        else: pri, freq = '0.8', 'weekly'
        urls.append(f'<url><loc>{loc}</loc><changefreq>{freq}</changefreq><priority>{pri}</priority></url>')
    body = '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + ''.join(urls) + '</urlset>'
    return Response(body, mimetype='application/xml', headers={'Cache-Control':'public, max-age=3600'})

@app.route('/<filename>')
def google_verify_file_generic(filename):
    # Google Search Console HTML-file verification at the site root.
    # Only the two files actually issued by Google answer: a catch-all would
    # turn every google*.html URL into a 200 soft-404 for crawlers.
    verify_files = {'googled647aceebb4093df.html', 'googlee75a778b14224ae6.html'}
    if filename in verify_files:
        return Response('google-site-verification: ' + filename, mimetype='text/html')
    abort(404)
@app.route('/api/state')
def state():
    from flask import session
    is_client = bool(session.get('client_id') and session.get('role')=='client')
    paid_tools = False
    client_email, client_name = '', ''
    if is_client:
        from web.billing import tier_status
        with db() as c:
            urow = c.execute('SELECT * FROM users WHERE id=?', (session.get('client_id'),)).fetchone()
        paid_tools = tier_status(dict(urow) if urow else None)[0] in ('starter', 'pro')
        if urow:
            client_email = (urow['email'] or '').strip().lower()
            client_name = urow['name'] or ''
    cid = client_owner() if is_client else None
    with db() as c:
        if is_client and cid:
            # Clients — including free — see only the leads they own (onboarding, then paid tools).
            leads=[dict(r) for r in c.execute("SELECT l.*,r.verification,r.reviewed_at FROM leads l LEFT JOIN lead_reviews r ON r.lead_id=l.id WHERE l.owner_user_id=? ORDER BY l.created DESC",(cid,))]
            activity=[]
            sent=c.execute("SELECT count(*) FROM sends s JOIN leads l ON l.id=s.lead_id WHERE s.state='sent' AND l.owner_user_id=?",(cid,)).fetchone()[0]
            suppressed=[]
            # Enquiries are agency-wide inbound; a client may only count messages
            # sent from their own verified address.
            enquiry_count=c.execute(
                "SELECT count(*) FROM enquiries WHERE status='New' AND lower(email)=lower(?)",
                (client_email,),
            ).fetchone()[0] if client_email else 0
            jobs=[dict(r) for r in c.execute('SELECT * FROM jobs WHERE owner_user_id=? ORDER BY created DESC LIMIT 15',(cid,))]
        else:
            leads=[dict(r) for r in c.execute("SELECT l.*,r.verification,r.reviewed_at FROM leads l LEFT JOIN lead_reviews r ON r.lead_id=l.id ORDER BY l.created DESC")]
            activity=([] if is_client else [dict(r) for r in c.execute('SELECT * FROM activity ORDER BY id DESC LIMIT 12')])
            sent=c.execute("SELECT count(*) FROM sends WHERE state='sent'").fetchone()[0]
            suppressed=([] if is_client else [r[0] for r in c.execute('SELECT email FROM suppression')])
            enquiry_count=c.execute("SELECT count(*) FROM enquiries WHERE status='New'").fetchone()[0]
            jobs=[dict(r) for r in c.execute('SELECT * FROM jobs ORDER BY created DESC LIMIT 15')]
    role='client' if is_client else 'owner' if session.get('owner') else 'none'
    try:
        from web.opportunity import attach_latest
        attach_latest(db, leads)
    except Exception:
        pass
    if is_client:
        # Do not hand the agency's sender profile, offer copy or suppression list
        # to a client workspace. Return only what the client UI renders.
        public_settings = {'client_name': client_name, 'public_base_url': settings().get('public_base_url', '')}
    else:
        public_settings = settings()
    return jsonify(leads=leads,enquiry_count=enquiry_count,jobs=jobs,activity=activity,sent=sent,settings=public_settings,categories=list(CATEGORIES),smtp_ready=bool(os.getenv('SMTP_HOST') and os.getenv('SMTP_FROM')),suppressed=suppressed,role=role)
@app.route('/api/settings',methods=['POST'])
def save_settings():
    data=request.get_json() or {}; s={k:str(data.get(k,''))[:1500].strip() for k in DEFAULTS}
    u=s['public_base_url']
    if s['reply_email'] and not re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+',s['reply_email']): return jsonify(error=_t('er_048', locale_now())),400
    if u and (urlparse(u).scheme!='https' or not urlparse(u).netloc): return jsonify(error=_t('er_097', locale_now())),400
    with db() as c: c.execute('INSERT OR REPLACE INTO settings VALUES(1,?)',(json.dumps(s),))
    log('settings','Sender profile updated'); return jsonify(ok=True)
@app.route('/api/leads',methods=['POST'])
def create_lead():
    v=request.get_json() or {}
    if not str(v.get('name','')).strip(): return jsonify(error=_t('er_012', locale_now())),400
    v={k:str(val).strip() for k,val in v.items()}; v['source']='Manual'; v['owner_user_id']=client_owner()
    count=add_lead(v); log('import',f'{count} business added manually'); return jsonify(added=count)
@app.route('/api/leads/<lid>',methods=['PATCH','DELETE'])
def update_lead(lid):
    existing=lead(lid)
    if request.method=='DELETE':
        with db() as c: c.execute('DELETE FROM leads WHERE id=?',(lid,))
        return jsonify(ok=True)
    data=request.get_json() or {}; allowed={'name','email','phone','website','note','stage','subject','body'}
    data={k:str(v)[:10000] for k,v in data.items() if k in allowed}
    if 'name' in data and not data['name'].strip(): return jsonify(error=_t('er_012', locale_now())),400
    if 'stage' in data and data['stage'] not in ['New','Drafted','Contacted','Replied','Won','Not now','Not a fit']: return jsonify(error=_t('er_057', locale_now())),400
    if 'website' in data:
        data['status']=classify(data['website'])
        if data['website']!=lead(lid)['website']:
            data.update(audit_status=None,audit_reason=None,http_code=None,checked_at=None)
            with db() as c:c.execute('DELETE FROM lead_reviews WHERE lead_id=?',(lid,))
    data['updated']=now()
    with db() as c: c.execute('UPDATE leads SET '+','.join(k+'=?' for k in data)+' WHERE id=?',[*data.values(),lid])
    if 'stage' in data and data['stage'] != existing.get('stage'):
        log('pipeline', f"{existing.get('name') or 'Lead'} moved from {existing.get('stage') or 'New'} to {data['stage']}")
    return jsonify(ok=True)
@app.route('/api/import',methods=['POST'])
def import_csv():
    f=request.files.get('file')
    if not f: return jsonify(error=_t('er_015', locale_now())),400
    try:
        reader=csv.DictReader(io.StringIO(f.read().decode('utf-8-sig')))
        if not reader.fieldnames or 'name' not in reader.fieldnames: return jsonify(error=_t('er_013', locale_now())),400
        rows=list(reader)
        if len(rows)>5000: return jsonify(error=_t('er_053', locale_now())),400
        count=0
        for r in rows:
            v={k:(val or '').strip() for k,val in r.items() if isinstance(val,(str,type(None))) and k}
            v['website']=v.get('website') or v.get('listed_website',''); v['city']=v.get('city') or v.get('city_searched',''); v['source']='CSV'; v['owner_user_id']=client_owner()
            if v.get('name'): count+=add_lead(v)
        log('import',f'Imported {count} businesses from CSV'); return jsonify(added=count,skipped=len(rows)-count)
    except (UnicodeError,csv.Error,TypeError): return jsonify(error=_t('er_030', locale_now())),400
@app.route('/api/export')
def export():
    cid = client_owner()
    with db() as c:
        if cid: rows=[dict(r) for r in c.execute('SELECT * FROM leads WHERE owner_user_id=? ORDER BY created DESC',(cid,))]
        else: rows=[dict(r) for r in c.execute('SELECT * FROM leads ORDER BY created DESC')]
    fields=['name','category','city','address','phone','email','website','status','stage','source','source_url','note','audit_status','audit_reason','checked_at','http_code','latitude','longitude','opening_hours','social_url']
    f=io.StringIO(); w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore'); w.writeheader()
    for row in rows:
        w.writerow({k: ("'"+str(v) if str(v).startswith(('=','+','-','@','\t','\r')) else v) for k,v in row.items()})
    return Response(f.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=reachmark-leads.csv'})
def search_save(location, category, include_websites=False, owner=None):
    rows, resolved=discover_location(location,CATEGORIES[category])
    added=0; candidates=0
    for row in rows:
        row['category']=category
        if owner: row['owner_user_id']=owner
        if not include_websites and classify(row['website'])=='HAS_WEBSITE': continue
        candidates+=1; added+=add_lead(row)
    return {'added':added,'scanned':len(rows),'candidates':candidates,'resolved':resolved},rows

@app.route('/api/discover',methods=['POST'])
def discover():
    global last_discovery
    v=request.get_json() or {}; city=str(v.get('city','')).strip(); category=v.get('category')
    if not city or len(city)>150 or not isinstance(category,str) or category not in CATEGORIES: return jsonify(error=_t('er_017', locale_now())),400
    with lock:
        if time.monotonic()-last_discovery<10: return jsonify(error=_t('er_154', locale_now())),429
        last_discovery=time.monotonic()
    try:
        result,_=search_save(city,category,owner=client_owner())
        log('discovery',f"{city} · {category}: {result['added']} new candidates from {result['scanned']} listings")
        return jsonify(result)
    except (requests.RequestException,ValueError,KeyError) as e:
        detail=str(e).strip()
        return jsonify(error=(detail[:400] if len(detail)>12 else _t('er_096', locale_now()))),502

def run_job(jid,locations,category,check):
    added=checked=failures=0
    with db() as c:
        jrow=c.execute('SELECT owner_user_id FROM jobs WHERE id=?',(jid,)).fetchone()
    owner=jrow['owner_user_id'] if jrow else None
    try:
        for i,location in enumerate(locations):
            with db() as c:
                if c.execute('SELECT state FROM jobs WHERE id=?',(jid,)).fetchone()[0]=='cancelled': return
                c.execute("UPDATE jobs SET state='running',message=?,updated=? WHERE id=?",('Searching '+location,now(),jid))
            try:
                result,rows=search_save(location,category,include_websites=check,owner=owner);added+=result['added']
                # Bound website audits per location; remaining saved URLs can be checked manually.
                if check:
                    for row in [r for r in rows if r.get('website')][:12]:
                        with db() as c:
                            if c.execute('SELECT state FROM jobs WHERE id=?',(jid,)).fetchone()[0]=='cancelled': return
                            l=(c.execute('SELECT id FROM leads WHERE source_key=? AND owner_user_id=?',(row['source_key'],owner)).fetchone() if owner else c.execute('SELECT id FROM leads WHERE source_key=?',(row['source_key'],)).fetchone())
                        if l:
                            save_audit(l['id'], owner);checked+=1
                            with db() as c: c.execute('UPDATE jobs SET added=?,checked=?,message=?,updated=? WHERE id=?',(added,checked,'Checking websites in '+location,now(),jid))
                message=f"{location}: {result['scanned']} listings checked, {result['added']} added"
                log('discovery',message)
            except (requests.RequestException,ValueError,KeyError):
                failures+=1;message=location+': source unavailable or location not found';log('error',message)
            with db() as c:
                c.execute('UPDATE jobs SET progress=?,added=?,checked=?,message=?,updated=? WHERE id=?',(i+1,added,checked,message,now(),jid))
            if i<len(locations)-1: time.sleep(2)
        with db() as c: c.execute("UPDATE jobs SET state=?,message=?,updated=? WHERE id=? AND state!='cancelled'",('completed' if failures==0 else 'partial' if failures<len(locations) else 'failed',f'{added} businesses saved; {checked} URL checks; {failures} source failures.',now(),jid))
    except Exception:
        with db() as c: c.execute("UPDATE jobs SET state='failed',message='Job interrupted by a server error; saved results remain available.',updated=? WHERE id=?",(now(),jid))

@app.route('/api/jobs',methods=['POST'])
def start_job():
    v=request.get_json() or {}; locations=v.get('locations',[]); category=v.get('category')
    if not isinstance(locations,list) or not 1<=len(locations)<=8 or any(not isinstance(x,str) or not x.strip() or len(x)>150 for x in locations) or not isinstance(category,str) or category not in CATEGORIES: return jsonify(error=_t('er_041', locale_now())),400
    locations=list(dict.fromkeys(x.strip() for x in locations));jid=uuid.uuid4().hex
    cid=client_owner()
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        busy=(c.execute("SELECT 1 FROM jobs WHERE state IN ('queued','running') AND owner_user_id=?",(cid,)).fetchone() if cid else c.execute("SELECT 1 FROM jobs WHERE state IN ('queued','running')").fetchone())
        if busy: return jsonify(error=_t('er_001', locale_now())),409
        c.execute('INSERT INTO jobs(id,state,locations,category,progress,total,added,checked,message,created,updated,owner_user_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(jid,'queued',json.dumps(locations),category,0,len(locations),0,0,'Waiting for public map services',now(),now(),cid))
    threading.Thread(target=run_job,args=(jid,locations,category,bool(v.get('check_websites'))),daemon=True).start()
    return jsonify(id=jid),202

@app.route('/api/jobs/<jid>/cancel',methods=['POST'])
def cancel_job(jid):
    cid=client_owner()
    with db() as c:
        if cid: c.execute("UPDATE jobs SET state='cancelled',message='Cancelled. An in-flight source request may finish saving results.',updated=? WHERE id=? AND state IN ('queued','running') AND owner_user_id=?",(now(),jid,cid))
        else: c.execute("UPDATE jobs SET state='cancelled',message='Cancelled. An in-flight source request may finish saving results.',updated=? WHERE id=? AND state IN ('queued','running')",(now(),jid))
    return jsonify(ok=True)

def _lead_for_background(lid, owner):
    # Background jobs run outside a Flask request, so session-based lead() would
    # raise "Working outside of request context". Resolve the owner explicitly.
    with db() as c:
        r=c.execute('SELECT * FROM leads WHERE id=? AND owner_user_id=?',(lid,owner)).fetchone()
    if not r: abort(404)
    return dict(r)

def save_audit(lid, owner=None):
    l=_lead_for_background(lid, owner) if owner else lead(lid)
    result=audit_website(l['website'])
    with db() as c: c.execute('UPDATE leads SET audit_status=?,audit_reason=?,http_code=?,checked_at=? WHERE id=?',(result['status'],result['reason'],result.get('http_code'),now(),lid))
    return result

@app.route('/api/leads/<lid>/audit',methods=['POST'])
def audit_lead(lid):
    try:
        from web.funnel import record as funnel_record
        funnel_record(db, now, 'audit_started', {'lead_id': lid})
    except Exception:
        pass
    result=save_audit(lid)
    try:
        from web.funnel import record as funnel_record
        funnel_record(db, now, 'audit_completed', {'lead_id': lid, 'status': result.get('status')})
    except Exception:
        pass
    log('audit',f"Website checked for {lead(lid)['name']}: {result['status']}");return jsonify(result)

def compose(l, tone, include_preview):
    """Build the outreach message for a lead.

    The message the business receives is the Reachmark-branded proposal e-mail: the
    logo, the write-up built from the business's own saved fields and measured audit,
    a button to open the finished one-page website, and the single question with three
    one-tap answers. Returns ``(subject, text, html)``; ``html`` is ``''`` only if the
    branded build is unavailable, in which case the plain-text draft is used.
    """
    _cl=locale_now()
    s=settings()
    try:
        from web.outreach_email import build_outreach_email_for
        email=build_outreach_email_for(db, now, l, s, _cl)
        if email.get('subject') and email.get('text'):
            return email['subject'], email['text'], email.get('html','')
    except Exception:
        pass
    # Plain-text fallback (kept so a draft is always available).
    who=s['sender_name'] or _t('oc.who',_cl); agency=s['agency'] or _t('oc.ag',_cl)
    subject=_t('oc.sub',_cl,n=l['name'])
    intro=_t('oc.intro',_cl,n=l['name'])
    context=_t('oc.ctx',_cl,w=who,a=agency,c=_t('oc.ctx_city',_cl,c=l['city']) if l['city'] else '')
    pitch=_t('oc.pitch',_cl,o=s['offer'].rstrip('.'))
    if tone=='Concise': pitch=_t('oc.pitch_c',_cl)
    if tone=='Warm': context+=_t('oc.warm',_cl)
    preview=''
    if include_preview:
        if s['public_base_url']: preview=_t('oc.prev',_cl,u=s['public_base_url'].rstrip('/')+'/preview/'+l['token'])+'\n'+_t('oc.prev_b',_cl)
        else: preview=_t('oc.prev_nourl',_cl)
    close=_t('oc.close',_cl)
    footer=_t('oc.best',_cl)+f"\n{who}\n{agency}"
    if s['reply_email']: footer+='\n'+s['reply_email']
    if s['postal_address']: footer+='\n'+s['postal_address']
    footer+='\n\n'+_t('oc.optout',_cl)
    if s['public_base_url']: footer+='\n'+_t('oc.opturl',_cl,u=s['public_base_url'].rstrip('/')+'/unsubscribe/'+l['token'])
    return subject,'\n\n'.join(x for x in [intro,context,pitch,preview,close,footer] if x),''
@app.route('/api/leads/<lid>/compose',methods=['POST'])
def draft(lid):
    l=lead(lid); v=request.get_json() or {}; subject,body,html=compose(l,v.get('tone','Professional'),v.get('preview',True))
    with db() as c: c.execute("UPDATE leads SET subject=?,body=?,html=?,stage=CASE WHEN stage='New' THEN 'Drafted' ELSE stage END,updated=? WHERE id=?",(subject,body,html,now(),lid))
    log('draft',f'Draft created for {l["name"]}'); return jsonify(subject=subject,body=body,html=bool(html))
@app.route('/preview/<token>')
def preview(token):
    with db() as c: r=c.execute('SELECT * FROM leads WHERE token=?',(token,)).fetchone()
    if not r: abort(404)
    from web.concept import detect_archetype, concept_copy, build_theme
    lead=dict(r); loc=getattr(g,'locale','en')
    digits=re.sub(r'\D','',lead.get('phone') or '')
    wa=digits if len(digits)>=7 else ''
    arch=detect_archetype(lead.get('category'))
    brand={}
    try:
        from agents.agent_auditor import latest_audit, ensure_tables as ensure_audit_tables
        ensure_audit_tables(db)
        _audit=latest_audit(db,lead['id'])
        if _audit: brand=(_audit.get('observations') or {}).get('brand') or {}
    except Exception:
        brand={}
    return render_template('preview.html',lead=lead,studio=settings()['agency'] or 'Reachmark Studio',copy=concept_copy(arch,loc),wa=wa,theme=build_theme(arch,brand,f"{lead.get('category') or ''} {lead.get('name') or ''}"))
@app.route('/unsubscribe/<token>',methods=['GET','POST'])
def unsubscribe(token):
    with db() as c:
        l=c.execute('SELECT email FROM optout_links WHERE token=?',(token,)).fetchone() or c.execute('SELECT email FROM leads WHERE token=?',(token,)).fetchone()
    if not l: abort(404)
    done=False
    if request.method=='POST':
        with db() as c:
            if l['email']: c.execute('INSERT OR IGNORE INTO suppression VALUES(?,?)',(l['email'].strip().lower(),now()))
        if l['email']: log('suppression', f"{l['email'].strip().lower()} unsubscribed from outreach")
        done=True
    return render_template('unsubscribe.html',done=done)
@app.route('/api/leads/<lid>/suppress',methods=['POST'])
def suppress(lid):
    l=lead(lid)
    if not l['email']: return jsonify(error=_t('er_006', locale_now())),400
    with db() as c: c.execute('INSERT OR IGNORE INTO suppression VALUES(?,?)',(l['email'].lower().strip(),now()))
    log('suppression',f'Outreach blocked for {l["name"]}'); return jsonify(ok=True)
@app.route('/api/leads/<lid>/send',methods=['POST'])
def send(lid):
    l=lead(lid); v=request.get_json() or {}; s=settings(); recipient=l['email'].strip().lower()
    if not v.get('approved') or not v.get('basis'): return jsonify(error=_t('er_028', locale_now())),400
    if not re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+',recipient): return jsonify(error=_t('er_005', locale_now())),400
    if not l['subject'] or not l['body']: return jsonify(error=_t('er_105', locale_now())),400
    if any(not s[k] for k in ['sender_name','agency','reply_email','postal_address']): return jsonify(error=_t('er_027', locale_now())),400
    if '\n' in l['subject'] or '\r' in l['subject']: return jsonify(error=_t('er_058', locale_now())),400
    if not os.getenv('SMTP_HOST') or not os.getenv('SMTP_FROM'): return jsonify(error=_t('er_103', locale_now())),400
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT 1 FROM suppression WHERE email=?',(recipient,)).fetchone(): return jsonify(error=_t('er_139', locale_now())),400
        if c.execute("SELECT 1 FROM sends WHERE lead_id=? AND state IN ('sending','sent','unknown')",(lid,)).fetchone(): return jsonify(error=_t('er_002', locale_now())),409
        try:
            cap=max(1,int(os.getenv('SEND_DAILY_CAP') or '40'))
        except ValueError:
            cap=40
        day=now()[:10]
        owner=l.get('owner_user_id')
        if owner:
            used=c.execute("SELECT count(*) FROM sends s JOIN leads x ON x.id=s.lead_id WHERE s.created>=? AND s.state IN ('sending','sent','unknown') AND x.owner_user_id=?",(day,owner)).fetchone()[0]
        else:
            used=c.execute("SELECT count(*) FROM sends WHERE created>=? AND state IN ('sending','sent','unknown')",(day,)).fetchone()[0]
        if int(used)>=cap:
            return jsonify(error='Daily send cap reached. Approval still required tomorrow.'),429
        sid=uuid.uuid4().hex
        c.execute('INSERT INTO sends VALUES(?,?,?,?,?,?)',(sid,lid,recipient,'sending','',now()))
        c.execute('INSERT OR IGNORE INTO optout_links VALUES(?,?)',(l['token'],recipient))
    log('approval',f'User confirmed message review and contact basis for {l["name"]}')
    try:
        msg=EmailMessage(); msg['From']=from_header(s); msg['To']=recipient; msg['Reply-To']=s['reply_email']; msg['Subject']=l['subject']; msg['Message-ID']=f'<{sid}@{from_domain()}>'
        body=l['body']
        html=(l.get('html') or '').strip()
        unsub=(s.get('public_base_url') or '').rstrip('/')
        if unsub:
            unsub=f"{unsub}/unsubscribe/{l['token']}"
            msg['List-Unsubscribe']=f'<{unsub}>'
            if html and '/unsubscribe/' not in html:
                html+=f'<p style="font-size:12px;color:#8a9976"><a href="{unsub}">Unsubscribe</a></p>'
        if not html:
            # Plain-text fallback: keep sender identification and opt-out instructions
            # even if the draft was edited.
            body+=f"\n\n—\n{s['sender_name']} | {s['agency']}\n{s['postal_address']}\nContact: {s['reply_email']}\nTo stop receiving emails, reply ‘no thanks’."
            if s['public_base_url']: body+=f"\nOpt out: {s['public_base_url'].rstrip('/')}/unsubscribe/{l['token']}"
        msg.set_content(body)
        if html:
            # The branded proposal e-mail: Reachmark logo, the write-up, the finished
            # one-page website link, and the single question with one-tap answers.
            msg.add_alternative(html, subtype='html')
        host=os.environ['SMTP_HOST']; port=int(os.getenv('SMTP_PORT','587')); mode=os.getenv('SMTP_SECURITY','starttls')
        if mode not in ('ssl','starttls'): raise ValueError(_t('er_117', locale_now()))
        cls=smtplib.SMTP_SSL if mode=='ssl' else smtplib.SMTP
        with cls(host,port,timeout=25) as smtp:
            if mode=='starttls': smtp.starttls(context=ssl.create_default_context())
            if os.getenv('SMTP_USER'): smtp.login(os.environ['SMTP_USER'], os.getenv('SMTP_PASSWORD','').replace(' ',''))
            smtp.send_message(msg)
        with db() as c:
            c.execute("UPDATE sends SET state='sent' WHERE id=?",(sid,)); c.execute("UPDATE leads SET stage='Contacted',updated=? WHERE id=?",(now(),lid))
        try:
            from web.funnel import record as funnel_record
            funnel_record(db, now, 'first_send_approved', {'lead_id': lid})
        except Exception:
            pass
        log('sent',f'Mail server accepted email for {l["name"]}'); return jsonify(ok=True)
    except Exception as e:
        # Explicit rejection is retryable; dropped connections may leave acceptance uncertain.
        rejected=isinstance(e,(smtplib.SMTPAuthenticationError,smtplib.SMTPRecipientsRefused,smtplib.SMTPSenderRefused,smtplib.SMTPDataError,smtplib.SMTPNotSupportedError,ValueError))
        with db() as c: c.execute("UPDATE sends SET state=?,error=? WHERE id=?",('failed' if rejected else 'unknown',type(e).__name__,sid))
        log('error',f'SMTP needs review for {l["name"]}: {type(e).__name__}')
        return jsonify(error=('SMTP rejected the message. Check your provider configuration and credentials before retrying.' if rejected else 'SMTP did not confirm success. Check credentials and your provider’s sent logs. Resending is blocked to avoid duplicates.')),502

from web.readiness import register_readiness
register_readiness(app)
from web.workflow import register_workflow
register_workflow(app,db,now,log)
from web.invoices import register_invoices
register_invoices(app,db,now,log)
from web.documents import register_documents
register_documents(app,db,now,settings)
from web.maps import register_maps
register_maps(app, db, now, add_lead, CATEGORIES)
from web.enquiries import register_enquiries
register_enquiries(app, db, now, log)
from web.operations import register_operations
register_operations(app, db, now, log)
from web.standard import register_standard
register_standard(app, db, log, settings)

# --- Reachmark AI crew: agents, quick review links and the AI receptionist ---
from crew.crew import register_crew
crew = register_crew(app, db, now, log, settings, add_lead, CATEGORIES)
from web.review_links import register_review_links
register_review_links(app, db, now, log, settings)
from web.receptionist import register_receptionist
register_receptionist(app, db, now, log, settings)
from web.billing import register_billing
register_billing(app, db, now, log)
from web.console import register_console
register_console(app, db, now, log)
from web.crypto import register_crypto
register_crypto(app, db, now, log)
from web.network import register_network
register_network(app, db, now, log, settings)
from web.oauth import register_oauth
register_oauth(app, db, now, log)
from web.intelligence import register_intelligence
register_intelligence(app, db, now)
from web.opportunity import register_opportunity
register_opportunity(app, db, now, log)
from web.platform import register_platform
register_platform(app, db, now, log)
from web.funnel import register_funnel
register_funnel(app, db, now, log)
from web.admin_activity import register_admin_activity
register_admin_activity(app, db)
from web.public_audit import register_public_audit
register_public_audit(app, db, now, log)
from web.review_offer import register_review_offer
register_review_offer(app, db, now, log)
from web.tickets import register_tickets
register_tickets(app, db, now, log)
from web.portal import register_portal
register_portal(app, db, now, log)
from web.onboard import register_onboard
register_onboard(app, db, now, log, search_save, CATEGORIES)
from web.revenue_os import register_revenue_os
register_revenue_os(app, db, now, log)
from web.outreach import register_outreach
register_outreach(app, db, now, log)
from web.google_business import register_google_business
register_google_business(app, db, now, log)


# Client reviews — leave a review for good job done
@app.route('/api/client-reviews', methods=['GET'])
def list_client_reviews():
    with db() as c:
        rows = [dict(r) for r in c.execute('SELECT * FROM client_reviews WHERE approved=1 ORDER BY created DESC LIMIT 50')]
    return jsonify(rows)

@app.route('/api/client-reviews', methods=['POST'])
def create_client_review():
    d = request.get_json() or {}
    name = str(d.get('name','')).strip()[:80]
    business = str(d.get('business','')).strip()[:120]
    rating = d.get('rating')
    text = str(d.get('text','')).strip()[:800]
    if not name or not text or not isinstance(rating, int) or rating not in (1,2,3,4,5):
        return jsonify(error=_t('er_074', locale_now())), 400
    if len(text) < 12:
        return jsonify(error=_t('er_101', locale_now())), 400
    rid = __import__('uuid').uuid4().hex
    created = now()
    stamp = time.time()
    fingerprint = hashlib.sha256((request.remote_addr or 'unknown').encode()).hexdigest()
    with db() as c:
        c.execute('DELETE FROM review_requests WHERE created < ?', (stamp - 86400,))
        recent = c.execute('SELECT COUNT(*) FROM review_requests WHERE client_hash=? AND created>?',
                           (fingerprint, stamp - 3600)).fetchone()[0]
        if recent >= 3 and not session.get('owner'):
            return jsonify(error=_t('er_143', locale_now())), 429
        c.execute('INSERT INTO review_requests(client_hash,created) VALUES(?,?)', (fingerprint, stamp))
        c.execute('INSERT INTO client_reviews VALUES(?,?,?,?,?,?,1)', (rid, name, business, rating, text, created))
    log('review', f'New client review from {name} ({rating}★)')
    return jsonify(ok=True, id=rid), 201

@app.route('/reviews')
def reviews_page():
    base=settings()['public_base_url'].rstrip('/')
    structured={'@context':'https://schema.org','@type':'CollectionPage','name':'Client Reviews — Reachmark'}
    if base: structured['url']=base+'/reviews'
    with db() as c:
        revs=[dict(r) for r in c.execute('SELECT * FROM client_reviews WHERE approved=1 ORDER BY created DESC LIMIT 50')]
    seo = {
        'title': 'Client reviews — Reachmark',
        'description': 'Published reviews from people Reachmark has worked with. Empty means none yet — we do not invent testimonials.',
        'canonical': (base + '/reviews') if base else None,
        'og_image': (base + '/static/social-card-v2.png') if base else '/static/social-card-v2.png',
    }
    google = google_places_reviews.public_data(db)
    return render_template('reviews.html', base=base, structured=structured,
                           client_reviews=google_places_reviews.site_only(revs, google),
                           google=google, pulse=public_pulse(db, SAMPLES), seo=seo)


# Apply all legacy SQLite column upgrades once every feature table exists.
from web.migrations import run_migrations
run_migrations(db)


if __name__=='__main__': app.run(host='0.0.0.0',port=int(os.getenv('PORT','8000')),debug=False)
