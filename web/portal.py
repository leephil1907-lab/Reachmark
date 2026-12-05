"""Client portal and recorded proposal acceptance.

The owner console at ``/admin`` is deliberately not reused here. A client signs
in, sees only records tied to the workspace they own (``leads.owner_user_id``),
and can accept a proposal only through a form that records exactly what was
accepted: proposal version/hash, package, amount, currency, consent wording,
identity, timestamp, IP and user agent.

Acceptance is the only way a contract, project or invoice is opened. The public
proposal page can be read without signing in; accepting it cannot.
"""
from __future__ import annotations

import hashlib
import json
import secrets

from flask import abort, redirect, render_template, request, session

from web.operations import CURRENCIES

CONSENT_VERSION = 'portal-acceptance-v1-2026-12-05'
CONSENT_TEXT = (
    'I have read this proposal and the package I selected. I confirm that I am authorised to accept it '
    'for the business named above, and that I agree to the scope, amount and currency shown. I understand '
    'that this creates a draft contract, project and (where an amount is set) a draft invoice in the '
    'Reachmark workspace, and that signing the contract is a separate step.'
)


def ensure_tables(db):
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS acceptances(
            id TEXT PRIMARY KEY,
            proposal_id TEXT NOT NULL UNIQUE,
            token TEXT NOT NULL,
            lead_id TEXT NOT NULL,
            package_id TEXT,
            package_name TEXT,
            amount_minor INTEGER,
            currency TEXT,
            scope_hash TEXT NOT NULL,
            consent_version TEXT NOT NULL,
            consent_text TEXT NOT NULL,
            accepted_by TEXT,
            accepted_name TEXT,
            accepted_email TEXT,
            ip TEXT,
            user_agent TEXT,
            created TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS acceptances_lead ON acceptances(lead_id, created);
        ''')


def canonical_scope(proposal):
    body = proposal.get('body') if isinstance(proposal.get('body'), dict) else {}
    packages = proposal.get('packages') if isinstance(proposal.get('packages'), list) else []
    payload = {
        'proposal_id': proposal.get('id'),
        'body': body,
        'packages': packages,
        'status': proposal.get('status'),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def _json(value, fallback):
    try:
        parsed = json.loads(value or '')
        return parsed if isinstance(parsed, type(fallback)) else fallback
    except (TypeError, ValueError):
        return fallback


def money(value, currency):
    if value in (None, ''):
        return 'Not priced'
    try:
        decimals = CURRENCIES.get((currency or '').upper(), 2)
        return f'{currency or ""} {int(value) / (10 ** decimals):,.{decimals}f}'.strip()
    except (TypeError, ValueError):
        return f'{value} {currency or ""}'.strip()


def _ip():
    forwarded = (request.headers.get('X-Forwarded-For') or '').split(',')[0].strip()
    return (forwarded or request.remote_addr or '')[:64]


def register_portal(app, db, now, log):
    ensure_tables(db)

    def current_client():
        if session.get('owner'):
            return None
        cid = session.get('client_id')
        if not cid or session.get('role') != 'client':
            return None
        with db() as c:
            row = c.execute('SELECT * FROM users WHERE id=? AND is_active=1', (cid,)).fetchone()
        return dict(row) if row else None

    def lead_owned(cid, lead_id):
        with db() as c:
            row = c.execute('SELECT * FROM leads WHERE id=? AND owner_user_id=?', (lead_id, cid)).fetchone()
        return dict(row) if row else None

    def proposal_owned(cid, token):
        with db() as c:
            row = c.execute(
                'SELECT p.* FROM generated_proposals p JOIN leads l ON l.id=p.lead_id '
                'WHERE p.token=? AND l.owner_user_id=?', (token, cid)).fetchone()
        if not row:
            return None
        prop = dict(row)
        prop['body'] = _json(prop.get('body'), {})
        prop['packages'] = _json(prop.get('packages'), [])
        return prop

    def project_owned(cid, pid):
        with db() as c:
            row = c.execute(
                'SELECT p.* FROM projects p JOIN leads l ON l.id=p.lead_id '
                'WHERE p.id=? AND l.owner_user_id=?', (pid, cid)).fetchone()
        return dict(row) if row else None

    def nav_counts(cid):
        with db() as c:
            proposals = c.execute(
                'SELECT COUNT(*) FROM generated_proposals p JOIN leads l ON l.id=p.lead_id '
                "WHERE l.owner_user_id=? AND ifnull(p.status,'')!='accepted'", (cid,)).fetchone()[0]
            invoices = c.execute(
                'SELECT COUNT(*) FROM invoices i JOIN leads l ON l.id=i.lead_id '
                "WHERE l.owner_user_id=? AND ifnull(i.status,'')!='Paid'", (cid,)).fetchone()[0]
        return {'proposals': proposals or 0, 'invoices': invoices or 0}

    def shell(page, title, **context):
        cid = context['client']['id']
        return render_template(
            f'portal/{page}.html', page=page, page_title=title,
            nav=nav_counts(cid), consent_text=CONSENT_TEXT, consent_version=CONSENT_VERSION,
            money=money, **context,
        )

    @app.get('/portal')
    def portal_home():
        client = current_client()
        if not client:
            return redirect('/admin' if session.get('owner') else '/signin')
        cid = client['id']
        with db() as c:
            reports = [dict(r) for r in c.execute(
                'SELECT r.* FROM opportunity_reports r JOIN leads l ON l.id=r.lead_id '
                'WHERE l.owner_user_id=? ORDER BY r.created DESC LIMIT 3', (cid,))]
            proposals = [dict(r) for r in c.execute(
                'SELECT p.* FROM generated_proposals p JOIN leads l ON l.id=p.lead_id '
                'WHERE l.owner_user_id=? ORDER BY p.created DESC LIMIT 4', (cid,))]
            projects = [dict(r) for r in c.execute(
                'SELECT p.* FROM projects p JOIN leads l ON l.id=p.lead_id '
                'WHERE l.owner_user_id=? AND ifnull(p.stage,"")!="Cancelled" '
                'ORDER BY p.updated DESC LIMIT 3', (cid,))]
            invoices = [dict(r) for r in c.execute(
                'SELECT i.* FROM invoices i JOIN leads l ON l.id=i.lead_id '
                'WHERE l.owner_user_id=? ORDER BY i.created DESC LIMIT 4', (cid,))]
            acceptances = [dict(r) for r in c.execute(
                'SELECT * FROM acceptances WHERE accepted_by=? ORDER BY created DESC LIMIT 3', (cid,))]
        for prop in proposals:
            prop['packages'] = _json(prop.get('packages'), [])
            prop['body'] = _json(prop.get('body'), {})
        open_invoice = next((i for i in invoices if (i.get('status') or '') != 'Paid'), None)
        active_project = projects[0] if projects else None
        latest_report = reports[0] if reports else None
        return shell('dashboard', 'Overview', client=client, reports=reports, proposals=proposals,
                     projects=projects, invoices=invoices, acceptances=acceptances,
                     open_invoice=open_invoice, active_project=active_project, latest_report=latest_report)

    @app.get('/portal/reports')
    def portal_reports():
        client = current_client()
        if not client:
            return redirect('/admin' if session.get('owner') else '/signin')
        cid = client['id']
        with db() as c:
            rows = [dict(r) for r in c.execute(
                'SELECT r.*, l.name AS business FROM opportunity_reports r JOIN leads l ON l.id=r.lead_id '
                'WHERE l.owner_user_id=? ORDER BY r.created DESC', (cid,))]
        for row in rows:
            row['leaks'] = _json(row.get('leaks'), [])
        return shell('reports', 'Reports', client=client, reports=rows)

    @app.get('/portal/proposals')
    def portal_proposals():
        client = current_client()
        if not client:
            return redirect('/admin' if session.get('owner') else '/signin')
        cid = client['id']
        with db() as c:
            rows = [dict(r) for r in c.execute(
                'SELECT p.*, l.name AS business FROM generated_proposals p JOIN leads l ON l.id=p.lead_id '
                'WHERE l.owner_user_id=? ORDER BY p.created DESC', (cid,))]
            accepted = {r['proposal_id']: dict(r) for r in c.execute(
                'SELECT * FROM acceptances WHERE accepted_by=?', (cid,))}
        for row in rows:
            row['packages'] = _json(row.get('packages'), [])
            row['body'] = _json(row.get('body'), {})
            row['acceptance'] = accepted.get(row['id'])
        return shell('proposals', 'Proposals', client=client, proposals=rows,
                     accepted_token=request.args.get('accepted', ''))

    @app.get('/portal/proposals/<token>')
    def portal_proposal(token):
        client = current_client()
        if not client:
            return redirect('/signin')
        prop = proposal_owned(client['id'], token)
        if not prop:
            abort(404)
        with db() as c:
            lead = c.execute('SELECT * FROM leads WHERE id=?', (prop['lead_id'],)).fetchone()
            acceptance = c.execute('SELECT * FROM acceptances WHERE proposal_id=?', (prop['id'],)).fetchone()
        packages = prop['packages'] or (prop['body'].get('packages') if isinstance(prop['body'], dict) else []) or []
        from web.platform import price_book
        currency = (price_book(db).get('currency') or '')[:8]
        return shell('proposal', (prop['body'].get('title') if isinstance(prop['body'], dict) else '') or 'Proposal',
                     client=client, proposal=prop, lead=dict(lead) if lead else {},
                     packages=packages, acceptance=dict(acceptance) if acceptance else None,
                     currency=currency, error=request.args.get('error', ''))

    @app.post('/portal/proposals/<token>/accept')
    def portal_accept(token):
        client = current_client()
        if not client:
            return redirect('/signin')
        prop = proposal_owned(client['id'], token)
        if not prop:
            abort(404)
        if request.form.get('consent') != 'yes':
            return redirect(f'/portal/proposals/{token}?error=consent')
        with db() as c:
            existing = c.execute('SELECT * FROM acceptances WHERE proposal_id=?', (prop['id'],)).fetchone()
        if existing:
            return redirect('/portal/proposals?accepted=' + token)
        packages = prop['packages'] or (prop['body'].get('packages') if isinstance(prop['body'], dict) else []) or []
        if not packages:
            return redirect(f'/portal/proposals/{token}?error=package')
        package_id = (request.form.get('package_id') or '').strip()
        pack = next((p for p in packages if str(p.get('id')) == package_id), None)
        if not package_id and packages:
            pack = packages[0]
            package_id = str(pack.get('id') or '')
        if packages and not pack:
            return redirect(f'/portal/proposals/{token}?error=package')
        lead = lead_owned(client['id'], prop['lead_id'])
        if not lead:
            abort(404)
        from web.platform import price_book
        from web.revenue_os import accept_proposal
        currency = (price_book(db).get('currency') or '')[:8]
        result, code = accept_proposal(db, lead, now, package_id=package_id or 'growth',
                                       proposal_id=prop['id'], package=pack, currency=currency)
        if code != 200:
            return redirect(f'/portal/proposals/{token}?error=create')
        # Re-read the proposal after acceptance so the hash covers the exact stored version.
        fresh = proposal_owned(client['id'], token) or prop
        scope_hash = canonical_scope(fresh)
        stamp = now()
        with db() as c:
            c.execute(
                '''INSERT OR IGNORE INTO acceptances(
                    id,proposal_id,token,lead_id,package_id,package_name,amount_minor,currency,
                    scope_hash,consent_version,consent_text,accepted_by,accepted_name,accepted_email,
                    ip,user_agent,created
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (secrets.token_hex(16), prop['id'], token, prop['lead_id'],
                 result.get('package_id') or package_id,
                 result.get('package_name') or (pack or {}).get('name') or '',
                 result.get('amount'), result.get('currency') or '',
                 scope_hash, CONSENT_VERSION, CONSENT_TEXT,
                 client['id'], client.get('name') or '', client.get('email') or '',
                 _ip(), (request.headers.get('User-Agent') or '')[:500], stamp),
            )
        log('portal', f'Proposal accepted by {client.get("email") or client["id"]} · hash {scope_hash[:12]}')
        return redirect('/portal/proposals?accepted=' + token)

    @app.get('/portal/projects')
    def portal_projects():
        client = current_client()
        if not client:
            return redirect('/admin' if session.get('owner') else '/signin')
        with db() as c:
            rows = [dict(r) for r in c.execute(
                'SELECT p.*, l.name AS business FROM projects p JOIN leads l ON l.id=p.lead_id '
                'WHERE l.owner_user_id=? ORDER BY p.updated DESC', (client['id'],))]
            invoices = [dict(r) for r in c.execute(
                'SELECT i.* FROM invoices i JOIN leads l ON l.id=i.lead_id '
                'WHERE l.owner_user_id=? ORDER BY i.created DESC', (client['id'],))]
        open_by_project = {i['project_id']: i for i in invoices if i.get('project_id') and (i.get('status') or '') != 'Paid'}
        return shell('projects', 'Projects', client=client, projects=rows, open_by_project=open_by_project)

    @app.get('/portal/projects/<pid>')
    def portal_project(pid):
        client = current_client()
        if not client:
            return redirect('/admin' if session.get('owner') else '/signin')
        project = project_owned(client['id'], pid)
        if not project:
            abort(404)
        with db() as c:
            lead = c.execute('SELECT * FROM leads WHERE id=?', (project['lead_id'],)).fetchone()
            contract = c.execute('SELECT * FROM contracts WHERE id=?', (project.get('contract_id'),)).fetchone() if project.get('contract_id') else None
            invoices = [dict(r) for r in c.execute(
                'SELECT * FROM invoices WHERE project_id=? OR (lead_id=? AND project_id IS NULL) ORDER BY created DESC',
                (pid, project['lead_id']))]
            acceptance = c.execute(
                'SELECT a.* FROM acceptances a JOIN generated_proposals p ON p.id=a.proposal_id '
                'WHERE a.lead_id=? ORDER BY a.created DESC LIMIT 1', (project['lead_id'],)).fetchone()
        stages = ['Agreement', 'Build', 'Review', 'Delivered']
        stage = project.get('stage') or 'Agreement'
        current = stages.index(stage) if stage in stages else 0
        return shell('project', project.get('title') or 'Project', client=client, project=project,
                     lead=dict(lead) if lead else {}, contract=dict(contract) if contract else None,
                     invoices=invoices, acceptance=dict(acceptance) if acceptance else None,
                     stages=stages, stage_index=current)

    @app.get('/portal/invoices')
    def portal_invoices():
        client = current_client()
        if not client:
            return redirect('/admin' if session.get('owner') else '/signin')
        with db() as c:
            rows = [dict(r) for r in c.execute(
                'SELECT i.* FROM invoices i JOIN leads l ON l.id=i.lead_id '
                'WHERE l.owner_user_id=? ORDER BY i.created DESC', (client['id'],))]
        return shell('invoices', 'Invoices', client=client, invoices=rows)

    @app.get('/portal/verification')
    def portal_verification():
        client = current_client()
        if not client:
            return redirect('/admin' if session.get('owner') else '/signin')
        cid = client['id']
        try:
            from agents.agent_auditor import ensure_tables as ensure_audits
            ensure_audits(db)
            from web.audit_engine import ensure_tables as ensure_evidence
            ensure_evidence(db)
        except Exception:
            pass
        with db() as c:
            projects = [dict(r) for r in c.execute(
                'SELECT p.* FROM projects p JOIN leads l ON l.id=p.lead_id '
                'WHERE l.owner_user_id=? ORDER BY p.updated DESC', (cid,))]
            audits = [dict(r) for r in c.execute(
                'SELECT a.* FROM site_audits a JOIN leads l ON l.id=a.lead_id '
                'WHERE l.owner_user_id=? ORDER BY a.created DESC LIMIT 8', (cid,))]
            evidence = [dict(r) for r in c.execute(
                'SELECT e.* FROM audit_evidence e JOIN leads l ON l.id=e.lead_id '
                'WHERE l.owner_user_id=? ORDER BY e.created DESC LIMIT 8', (cid,))]
        for row in audits:
            row['gaps'] = _json(row.get('gaps'), {})
        for row in evidence:
            row['checks'] = _json(row.get('checks'), {})
            row['security'] = _json(row.get('security'), {})
        return shell('verification', 'Verification', client=client, projects=projects,
                     audits=audits, evidence=evidence)

    @app.get('/portal/support')
    def portal_support():
        client = current_client()
        if not client:
            return redirect('/admin' if session.get('owner') else '/signin')
        with db() as c:
            tickets = [dict(r) for r in c.execute(
                'SELECT * FROM support_tickets WHERE user_id=? ORDER BY created DESC LIMIT 50',
                (client['id'],))] if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='support_tickets'").fetchone() else []
        return shell('support', 'Messages', client=client, tickets=tickets,
                     sent=request.args.get('sent') == '1', error=request.args.get('error', ''))

    @app.post('/portal/support')
    def portal_support_send():
        client = current_client()
        if not client:
            return redirect('/signin')
        subject = (request.form.get('subject') or '').strip()[:160]
        body = (request.form.get('body') or '').strip()[:4000]
        if len(subject) < 3 or len(body) < 8:
            return redirect('/portal/support?error=short')
        ticket_id = secrets.token_hex(16)
        stamp = now()
        with db() as c:
            exists = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='support_tickets'").fetchone()
            if not exists:
                return redirect('/portal/support?error=unavailable')
            c.execute(
                'INSERT INTO support_tickets(id,user_id,email,name,subject,body,status,created) VALUES(?,?,?,?,?,?,?,?)',
                (ticket_id, client['id'], client.get('email') or '', client.get('name') or '',
                 subject, body, 'open', stamp),
            )
        try:
            from web.accounts import send_branded, support_email
            send_branded(support_email(), f'Client portal message: {subject}',
                         f"From: {client.get('name') or ''} <{client.get('email')}>\n\n{body}\n\n"
                         f'Ticket {ticket_id} · sent from the client portal', html_title='Client portal message', db=db)
        except Exception:
            pass
        log('portal', f'Message from {client.get("email") or client["id"]}: {subject}')
        return redirect('/portal/support?sent=1')
