"""Social sign-in (Google / Microsoft) for client accounts.

Providers need:
  GOOGLE_CLIENT_ID + GOOGLE_CLIENT_SECRET
  MICROSOFT_CLIENT_ID + MICROSOFT_CLIENT_SECRET
The client callback is always /api/auth/oauth/<provider>/callback under
PUBLIC_BASE_URL (or the request host). GOOGLE_OAUTH_REDIRECT_URI is used
only when it already contains that client path — never the Business Profile
callback. Owner workspace sign-in stays password-only by design.
"""
import json
import os
import secrets
import time
import urllib.parse
import urllib.request
import uuid

from flask import jsonify, redirect, request, session

from .i18n import t as _t, locale_now

PROVIDERS = {
    'google': {
        'name': 'Google',
        'auth': 'https://accounts.google.com/o/oauth2/v2/auth',
        'token': 'https://oauth2.googleapis.com/token',
        'userinfo': 'https://openidconnect.googleapis.com/v1/userinfo',
        'scope': 'openid email profile',
        'id_key': 'GOOGLE_CLIENT_ID', 'secret_key': 'GOOGLE_CLIENT_SECRET',
    },
    'microsoft': {
        'name': 'Microsoft',
        'auth': 'https://login.microsoftonline.com/common/oauth2/v2.0/authorize',
        'token': 'https://login.microsoftonline.com/common/oauth2/v2.0/token',
        'userinfo': 'https://graph.microsoft.com/v1.0/me',
        'scope': 'openid email profile User.Read',
        'id_key': 'MICROSOFT_CLIENT_ID', 'secret_key': 'MICROSOFT_CLIENT_SECRET',
    },
}


def configured(p):
    return bool(os.environ.get(p['id_key'], '').strip() and os.environ.get(p['secret_key'], '').strip())


def _redirect_uri(provider):
    suffix = f'/api/auth/oauth/{provider}/callback'
    env_key = 'GOOGLE_OAUTH_REDIRECT_URI' if provider == 'google' else 'MICROSOFT_OAUTH_REDIRECT_URI'
    override = os.environ.get(env_key, '').strip().rstrip('/')
    from web.public_url import is_ephemeral_public_url, resolve_public_base_url
    # Ignore a Business Profile callback, a Railway preview host, or any other mismatch.
    if override and suffix in override and not is_ephemeral_public_url(override):
        return override
    root = (os.getenv('PUBLIC_BASE_URL') or '').strip().rstrip('/')
    if root and is_ephemeral_public_url(root):
        root = resolve_public_base_url()
    elif not root:
        root = request.url_root.rstrip('/')
    host = (urllib.parse.urlparse(root).hostname or '').lower()
    local = host in ('localhost', '127.0.0.1', '::1') or host.startswith(('10.', '192.168.')) or host.endswith('.localhost')
    if root.startswith('http://') and not local:
        # Some proxies swallow X-Forwarded-Proto; never hand Google an http URI for a public host.
        root = 'https://' + root[len('http://'):]
    return root + suffix


def _http_json(url, data=None, headers=None, timeout=8):
    body = urllib.parse.urlencode(data).encode() if isinstance(data, dict) else data
    req = urllib.request.Request(url, data=body, headers=headers or {}, method='POST' if body else 'GET')
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def register_oauth(app, db, now, log):
    @app.get('/api/auth/oauth')
    def oauth_status():
        payload = {'providers': [
            {'id': pid, 'name': p['name'], 'configured': configured(p)}
            for pid, p in PROVIDERS.items()]}
        if configured(PROVIDERS['google']):
            payload['google_redirect_uri'] = _redirect_uri('google')
        return jsonify(payload)

    @app.get('/api/auth/oauth/<provider>')
    def oauth_start(provider):
        p = PROVIDERS.get(provider)
        if not p:
            return jsonify(error=_t('au.e_oauth_unknown', locale_now())), 404
        if not configured(p):
            accept = (request.headers.get('Accept') or '')
            if 'text/html' in accept:
                page = '/signup' if request.args.get('mode') == 'signup' else '/signin'
                return redirect(f'{page}?oauth=error', 302)
            return jsonify(error=_t('au.e_oauth_off', locale_now())), 400
        mode = request.args.get('mode', 'signin')
        if mode not in ('signin', 'signup'):
            mode = 'signin'
        state = secrets.token_urlsafe(24)
        pending = session.get('oauth_pending') or {}
        # Only live, unreplayed states are kept. Without this prune an attacker
        # could grow the signed session cookie without limit by starting and
        # abandoning sign-in flows.
        now_ts = time.time()
        pending = {key: value for key, value in pending.items()
                   if isinstance(value, dict) and now_ts - value.get('ts', 0) <= 600}
        pending[state] = {'provider': provider, 'mode': mode, 'ts': now_ts}
        if len(pending) > 4:
            pending = dict(sorted(pending.items(), key=lambda item: item[1].get('ts', 0))[-4:])
        session['oauth_pending'] = pending
        q = urllib.parse.urlencode({
            'client_id': os.environ[p['id_key']].strip(),
            'redirect_uri': _redirect_uri(provider),
            'response_type': 'code', 'scope': p['scope'], 'state': state,
            'prompt': 'select_account',
        })
        return redirect(p['auth'] + '?' + q, 302)

    @app.get('/api/auth/oauth/<provider>/callback')
    def oauth_callback(provider):
        p = PROVIDERS.get(provider)
        state = request.args.get('state', '')
        pending = session.get('oauth_pending') or {}
        slot = pending.pop(state, None)
        session['oauth_pending'] = pending
        mode = slot.get('mode', 'signin') if slot else 'signin'
        target_page = '/signup' if mode == 'signup' else '/signin'
        if not p or not slot or slot.get('provider') != provider or time.time() - slot.get('ts', 0) > 600:
            log('auth', f'OAuth callback rejected (bad state) provider={provider}')
            return redirect(f'{target_page}?oauth=invalid', 302)
        code = request.args.get('code', '')
        if not code:
            err = request.args.get('error', '')
            reason = 'denied' if err in ('access_denied', 'user_cancelled_login') else ('error' if err else 'denied')
            return redirect(f'{target_page}?oauth={reason}', 302)
        try:
            tok = _http_json(p['token'], {
                'client_id': os.environ[p['id_key']].strip(),
                'client_secret': os.environ[p['secret_key']].strip(),
                'grant_type': 'authorization_code', 'code': code,
                'redirect_uri': _redirect_uri(provider)})
            access = tok.get('access_token', '')
            me = _http_json(p['userinfo'], headers={'Authorization': 'Bearer ' + access})
        except Exception as e:
            log('auth', f'OAuth provider error provider={provider} error={e}')
            return redirect(f'{target_page}?oauth=error', 302)
        # Never link or create an account from a provider address the provider
        # has not verified. Otherwise anyone who can set an unverified e-mail at
        # Google/Microsoft could sign in as an existing Reachmark account.
        if provider == 'google' and me.get('email_verified') is not True:
            log('auth', 'OAuth callback rejected (unverified Google email)')
            return redirect(f'{target_page}?oauth=noemail', 302)
        if me.get('email_verified') is False:
            log('auth', f'OAuth callback rejected (unverified {p["name"]} email)')
            return redirect(f'{target_page}?oauth=noemail', 302)
        email = str(me.get('email') or me.get('mail') or me.get('userPrincipalName') or '').strip().lower()
        name = str(me.get('name') or me.get('displayName') or '').strip()[:120]
        if '@' not in email:
            return redirect(f'{target_page}?oauth=noemail', 302)
        with db() as c:
            user = c.execute('SELECT * FROM users WHERE lower(email)=lower(?)', (email,)).fetchone()
            if user and not user['is_active']:
                # A suspended or closed account must not be revived by OAuth,
                # and its address must not be reused to create a fresh account.
                log('auth', f'OAuth callback rejected (inactive account) provider={provider}')
                return redirect(f'{target_page}?oauth=error', 302)
            if user:
                uid = user['id']
                c.execute('UPDATE users SET email_verified=1, updated=? WHERE id=?', (now(), uid))
                fresh = False
            else:
                uid = uuid.uuid4().hex
                stamp = now()
                c.execute(
                    'INSERT INTO users(id,email,name,password_hash,role,created,updated,is_active,email_verified)'
                    ' VALUES(?,?,?,?,?,?,?,1,1)',
                    (uid, email, name, '!oauth!' + secrets.token_hex(16), 'client', stamp, stamp))
                fresh = True
        session.clear()
        session.permanent = True
        session['client_id'] = uid
        session['role'] = 'client'
        session['csrf'] = secrets.token_urlsafe(32)
        log('account', f"Client {'created' if fresh else 'signed in'} via {p['name']}: {email}")
        return redirect('/dashboard' + ('?new=1' if fresh and slot.get('mode') == 'signup' else ''), 302)
