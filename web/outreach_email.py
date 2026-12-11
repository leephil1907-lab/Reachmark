"""The branded proposal e-mail that carries the website link.

The website a business opens (``/r/<token>``) is a clean, finished one-page site for
that business — nothing on it asks a question or pitches. The proposal and the single
question live *here*, in the e-mail that carries the link:

* a **Reachmark-branded** HTML message (the logo, the studio line, the lime CTA),
* the **write-up** — what we noticed, what the concept is, what it would give them,
* the **website link** (one clear button to open the finished concept),
* the **one question** with three answer buttons, each a plain link to
  ``/r/<token>/answer/<choice>`` so a tap is all it takes.

When the business taps an answer, ``notify_owner_of_response`` e-mails the owner
straight away, so the reply arrives in the owner's inbox like any other e-mail.

Nothing here invents a fact: the write-up is built from the business's own saved
fields and the measured audit, exactly like the website itself.
"""
import html
import os
import re

from web.i18n import t as _t, locale_now

# The three answers, in the order they are offered. Keys match review_links.RESPONSES.
CHOICES = ('want', 'later', 'have')
EMAIL_RE = re.compile(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+')


def _base(settings):
    """Public base URL for links and the logo, from env first, then settings."""
    base = (os.getenv('PUBLIC_BASE_URL') or (settings or {}).get('public_base_url') or '').strip()
    return base.rstrip('/')


def site_url(base, token):
    return f'{base}/r/{token}' if base else f'/r/{token}'


def answer_url(base, token, choice):
    return f'{base}/r/{token}/answer/{choice}' if base else f'/r/{token}/answer/{choice}'


def _observations(lead, audit):
    """The measured, checkable things we can honestly say about the business online.

    Only ever quotes what an audit actually recorded (the gaps list) or a plain fact
    about the listing. Never a verdict, never invented.
    """
    lines = []
    gaps = ((audit or {}).get('gaps') or {}).get('gaps') or []
    for gap in gaps[:4]:
        reason = (gap.get('reason') or '').strip()
        if reason:
            lines.append(reason)
    if not lines:
        status = ((audit or {}).get('status') or lead.get('audit_status') or '').upper()
        if not (lead.get('website') or '').strip():
            lines.append('Your public listing does not show a website, so people searching '
                         'for you land on directories instead of your own page.')
        elif status in ('SOCIAL_ONLY',):
            lines.append('The only link on your listing is a social profile, which is hard '
                         'for a new customer to read.')
        elif status in ('DNS_UNRESOLVED', 'UNREACHABLE'):
            lines.append('The website on your listing did not load when we checked it.')
        elif status in ('HTTP_ERROR', 'BLOCKED', 'PARKED', 'FAILED'):
            lines.append('The website on your listing returned an error when we checked it.')
    return lines


def _write_up(lead, site, audit, settings, locale):
    """The proposal paragraphs, built only from saved fields and measured facts."""
    name = (lead.get('name') or 'your business').strip()
    studio = ((settings or {}).get('agency') or 'Reachmark').strip()
    sender = ((settings or {}).get('sender_name') or studio).strip()
    category = (lead.get('category') or _t('rv.cat', locale)).lower()
    city = (lead.get('city') or '').strip()
    where = f' in {city}' if city else ''
    tag = ((site or {}).get('copy') or {}).get('tag') or ''

    greeting = _t('oe.greet', locale, n=name)
    # "Refreshed" only when the current site was seen working; a dead or missing site gets a new one.
    has_site = (lead.get('audit_status') or '').upper() == 'LIVE' or (
        not lead.get('audit_status') and bool((lead.get('website') or '').strip()) and (lead.get('status') or '') == 'HAS_WEBSITE')
    if sender.lower() == studio.lower():
        # No personal sender name: introduce the studio once, never "Reachmark from Reachmark".
        intro = _t('oe.intro_studio_refresh' if has_site else 'oe.intro_studio', locale, a=studio, c=category, w=where)
    else:
        intro = _t('oe.intro_refresh' if has_site else 'oe.intro', locale, s=sender, a=studio, c=category, w=where)
    observations = _observations(lead, audit)
    concept = _t('oe.concept', locale, n=name)
    if tag:
        concept += ' ' + _t('oe.concept_tag', locale, t=tag.strip().rstrip('.!;:,'))
    # The concept page carries the longer write-up; the e-mail stays short (the
    # cold-email guardrail caps it at 150 words), so the generic 'about' copy is left out.
    give = _t('oe.give', locale)
    give_items = [_t(f'oe.give_{i}', locale) for i in (1, 2, 3)]
    signature = sender if sender.lower() == studio.lower() else f'{sender}\n{studio}'
    return {'greeting': greeting, 'intro': intro, 'observations': observations,
            'concept': concept, 'give': give, 'give_items': give_items, 'name': name, 'studio': studio,
            'sender': sender, 'signature': signature}


def _text_body(lead, link, site, settings, audit, locale):
    """Plain-text alternative — same facts, same links, readable anywhere."""
    base = _base(settings)
    token = link.get('token', '')
    w = _write_up(lead, site, audit, settings, locale)
    lines = [w['greeting'], '', w['intro']]
    if w['observations']:
        lines += ['', _t('oe.noticed', locale)]
        lines += [f'  \u2022 {line}' for line in w['observations']]
    lines += ['', w['concept'], '', w['give']]
    lines += [f'  \u2022 {item}' for item in w['give_items']]
    lines += ['', _t('oe.see', locale) + ': ' + site_url(base, token)]
    lines += ['', _t('oe.question', locale, n=w['name'])]
    for choice in CHOICES:
        lines.append(f'  \u2022 {_t("rv." + choice, locale)}: ' + answer_url(base, token, choice))
    lines += ['', _t('oe.optout', locale)]
    lead_token = (lead or {}).get('token') or ''
    if base and lead_token:
        lines.append(_t('oc.opturl', locale, u=f'{base}/unsubscribe/{lead_token}'))
    lines += ['', w['signature']]
    reply = (settings or {}).get('reply_email')
    if reply:
        lines.append(reply)
    return '\n'.join(lines)


def _button(url, label, primary=False):
    """A full-width, stacked CTA that wraps safely in narrow email clients."""
    bg = '#20251F' if primary else '#F5F5EF'
    fg = '#D5F268' if primary else '#20251F'
    border = '#20251F' if primary else '#D8DDCF'
    return (
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" '
        'style="width:100%;max-width:340px;border-collapse:separate;margin:0 0 10px">'
        '<tr><td align="center" bgcolor="' + bg + '" style="border:1px solid ' + border +
        ';border-radius:9px">'
        '<a href="' + html.escape(url, quote=True) + '" style="display:block;box-sizing:border-box;'
        'width:100%;padding:13px 16px;font-family:Arial,Helvetica,sans-serif;font-size:14px;'
        'line-height:20px;font-weight:700;text-align:center;text-decoration:none;color:' + fg +
        ';white-space:normal;overflow-wrap:anywhere;word-break:normal">'
        + html.escape(label) + '</a></td></tr></table>'
    )


def _html_body(lead, link, site, settings, audit, locale):
    """Reachmark proposal email using a responsive, table-based email layout."""
    base = _base(settings)
    token = link.get('token', '')
    w = _write_up(lead, site, audit, settings, locale)
    logo = f'{base}/static/logo-primary.png' if base else '/static/logo-primary.png'
    host = base.replace('https://', '').replace('http://', '') or 'reachmarkdigital.xyz'
    reply = (settings or {}).get('reply_email') or ''

    obs_html = ''
    if w['observations']:
        items = ''.join(
            '<tr><td valign="top" style="padding:0 8px 8px 0;color:#8CA650;font-size:16px;line-height:1.4">&#8226;</td>'
            '<td style="padding:0 0 8px;color:#424A3D;font-size:14px;line-height:1.65">'
            + html.escape(line) + '</td></tr>' for line in w['observations'])
        obs_html = (
            '<p style="margin:18px 0 8px;font-weight:700;color:#20251F;font-size:14px">'
            + html.escape(_t('oe.noticed', locale)) + '</p>'
            '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" '
            'style="border-collapse:collapse">' + items + '</table>'
        )

    # Each action gets its own row and full-width table cell. This prevents answer
    # buttons from sitting beside one another or colliding in narrow inbox panes.
    answers = ''.join(
        '<tr><td align="left" style="padding:0 0 8px">'
        + _button(answer_url(base, token, choice), _t('rv.' + choice, locale),
                  primary=(choice == 'want'))
        + '</td></tr>' for choice in CHOICES
    )
    unsub_html = ''
    if base and lead.get('token'):
        unsub_html = ('<a href="' + html.escape(base + '/unsubscribe/' + (lead.get('token') or ''), quote=True)
                      + '" style="color:#69715F;text-decoration:underline">Unsubscribe</a><br>')

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="x-apple-disable-message-reformatting"><title>Reachmark</title></head>
<body style="margin:0;padding:0;background:#F5F5EF;color:#20251F;font-family:Arial,Helvetica,sans-serif">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" bgcolor="#F5F5EF" style="border-collapse:collapse">
<tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="600" cellspacing="0" cellpadding="0" border="0" style="width:100%;max-width:600px;border-collapse:separate">
<tr><td bgcolor="#FFFFFF" style="padding:28px 26px;border:1px solid #E5E8DD;border-radius:16px">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0"><tr><td style="padding:0 0 20px">
<img src="{logo}" width="156" alt="Reachmark" style="display:block;width:156px;max-width:100%;height:auto;border:0;outline:none;text-decoration:none">
</td></tr></table>
<div style="height:1px;background:#E9EDE2;line-height:1px;font-size:1px">&nbsp;</div>
<p style="margin:22px 0 12px;font-size:15px;line-height:1.5;color:#20251F;font-weight:700">{html.escape(w['greeting'])}</p>
<div style="font-size:14px;line-height:1.75;color:#424A3D;overflow-wrap:anywhere">
<p style="margin:0 0 12px">{html.escape(w['intro'])}</p>
{obs_html}
<p style="margin:16px 0 12px">{html.escape(w['concept'])}</p>
<p style="margin:0 0 8px;font-weight:700;color:#20251F">{html.escape(w['give'])}</p>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="border-collapse:collapse">
{''.join('<tr><td valign="top" style="padding:0 8px 7px 0;color:#8CA650;font-size:16px;line-height:1.4">&#8226;</td><td style="padding:0 0 7px;color:#424A3D;font-size:14px;line-height:1.65">' + html.escape(item) + '</td></tr>' for item in w['give_items'])}
</table>
</div>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="border-collapse:collapse;margin:22px 0 8px">
<tr><td align="left">{_button(site_url(base, token), _t('oe.see', locale), primary=True)}</td></tr>
</table>
<div style="margin-top:20px;padding-top:18px;border-top:1px solid #E9EDE2">
<p style="margin:0 0 10px;font-size:15px;line-height:1.5;font-weight:800;color:#20251F">{html.escape(_t('oe.question', locale, n=w['name']))}</p>
<p style="margin:0 0 14px;color:#424A3D;font-size:13px;line-height:1.6">{html.escape(_t('oe.pick', locale))}</p>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="border-collapse:collapse">
{answers}
</table>
</div>
<div style="margin-top:18px;padding-top:16px;border-top:1px solid #E9EDE2;font-size:12px;line-height:1.7;color:#69715F">
{html.escape(_t('oe.optout', locale))}<br>{unsub_html}
{html.escape(w['signature']).replace(chr(10), ' &middot; ')}{(' &middot; ' + html.escape(reply)) if reply else ''}
</div>
</td></tr>
<tr><td align="center" style="padding:15px 10px 0;font-size:11px;line-height:1.6;color:#858B7D">
Reachmark &middot; Find potential. Make your mark.<br>{html.escape(host)}
</td></tr></table></td></tr></table></body></html>"""

def build_outreach_email(lead, link, site, settings, audit=None, locale=None):
    """Return {'subject', 'text', 'html', 'site_url', 'answer_urls'} for one business.

    Pure function: it needs the already-built website spec and the review link, so it
    never touches the database and never invents a fact.
    """
    locale = locale or locale_now()
    name = (lead.get('name') or 'your business').strip()
    subject = _t('oe.subject', locale, n=name)
    base = _base(settings)
    token = (link or {}).get('token', '')
    return {
        'subject': subject,
        'text': _text_body(lead, link, site, settings, audit, locale),
        'html': _html_body(lead, link, site, settings, audit, locale),
        'site_url': site_url(base, token),
        'answer_urls': {choice: answer_url(base, token, choice) for choice in CHOICES},
    }


def ensure_link(db, now, lead, settings, locale=None):
    """The newest live review link for a lead, or a freshly built one.

    The e-mail always points at ``/r/<token>`` — the finished website — so a link must
    exist before the message is composed. Reuses the newest ready/answered link so a
    business never gets two different URLs.
    """
    from web.review_links import get_link, create_link
    with db() as c:
        row = c.execute("SELECT token FROM review_links WHERE lead_id=? AND status IN ('ready','answered') "
                        "ORDER BY created DESC LIMIT 1", (lead['id'],)).fetchone()
    if row:
        return get_link(db, token=row['token'])
    try:
        from agents.agent_builder import compose_concept, compose_share_message
        concept = compose_concept(lead, settings)
    except Exception:
        concept = {'theme': 'charcoal', 'headline': lead.get('name', ''), 'intro': '', 'sections': []}
    link = create_link(db, now, lead, concept, '')
    base = _base(settings)
    url = site_url(base, link['token'])
    try:
        share = compose_share_message(lead, concept, (settings.get('agency') or 'Reachmark'), base, url,
                                      settings.get('sender_name') or '')
    except Exception:
        share = url
    with db() as c:
        c.execute('UPDATE review_links SET share_message=?,updated=? WHERE id=?', (share, now(), link['id']))
    link['share_message'] = share
    return link


def build_outreach_email_for(db, now, lead, settings, locale=None):
    """Convenience wrapper: find/create the link, build the site, build the e-mail."""
    from web.review_links import _build_site_for
    link = ensure_link(db, now, lead, settings, locale)
    audit = None
    try:
        from agents.agent_auditor import latest_audit, ensure_tables as ensure_audit_tables
        ensure_audit_tables(db)
        audit = latest_audit(db, lead.get('id'))
    except Exception:
        audit = None
    site = _build_site_for(db, lead, link)
    email = build_outreach_email(lead, link, site, settings, audit, locale)
    email['link'] = link
    email['site'] = site
    return email


def notify_owner_of_response(db, now, log, link, response, settings, lead=None):
    """E-mail the owner the moment a business answers, so the reply lands in their inbox.

    Uses the same branded sender as the rest of Reachmark. Returns (sent, outbox_id).
    """
    try:
        from web.accounts import send_branded, support_email
    except Exception:
        return False, ''
    if lead is None:
        try:
            with db() as c:
                row = c.execute('SELECT * FROM leads WHERE id=?', (link.get('lead_id'),)).fetchone()
            lead = dict(row) if row else {}
        except Exception:
            lead = {}
    owner = ((settings or {}).get('reply_email') or '').strip() or support_email()
    if not EMAIL_RE.fullmatch(owner):
        return False, ''
    name = (lead.get('name') or 'A business').strip()
    label = response.get('label') or response.get('choice') or ''
    note = (response.get('note') or '').strip()
    contact = ' / '.join(x for x in [lead.get('email'), lead.get('phone')] if x)
    base = _base(settings)
    token = link.get('token', '')
    dash = '\u2014'
    subject = f'Reply from {name} \u2014 {label}'
    lines = [
        f'{name} answered the website concept e-mail.',
        '',
        f'Answer: {label}',
        f'Message: {note or dash}',
        f'Contact on the listing: {contact or dash}',
        f'City: {lead.get("city") or dash}',
        '',
        f'Open the concept they saw: {site_url(base, token)}',
        f'Their answer is saved in your console under Review links.',
    ]
    text = '\n'.join(lines)
    try:
        sent, outbox_id = send_branded(owner, subject, text, html_title=f'Reply from {name}',
                                       cta_url=site_url(base, token) if base else None,
                                       cta_label='Open the concept', db=db)
        if log:
            log('review', f'Owner notified of {name}\u2019s answer: {label}')
        return sent, outbox_id
    except Exception:
        return False, ''
