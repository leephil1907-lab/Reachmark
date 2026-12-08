"""One source of truth for public-site analytics and tag IDs.

The site used to hard-code different GA4 properties, Google tag IDs and a GTM
container on different routes. That split reporting across properties and made
``GOOGLE_ANALYTICS_ID`` look configured while other pages ignored it.

Every route now reads the same values. The GA4 property is the only tag that is
on by default (it is the account the studio actually uses); additional Google
tags and Tag Manager containers load only when explicitly configured.
"""
import os

# Public GA4 property for reachmarkdigital.xyz.
DEFAULT_GA4_ID = 'G-3T3SXLG2XT'
# Google's second site tag (gtag) that belongs with the GA4 property.
DEFAULT_GT_ID = 'GT-KVHJTVJ2'


def _clean(name):
    return (os.getenv(name) or '').strip()


def disabled():
    """True when this deployment must not load GA4, Google tags or GTM.

    Staging and preview hosts set ``ANALYTICS_DISABLED=1`` so test traffic never
    lands in the production property.
    """
    return _clean('ANALYTICS_DISABLED').lower() in ('1', 'true', 'yes', 'on')


def ga_id():
    """GA4 measurement ID (``G-...``)."""
    return '' if disabled() else (_clean('GOOGLE_ANALYTICS_ID') or DEFAULT_GA4_ID)


def gt_id():
    """Google tag ID (``GT-...``) loaded alongside GA4."""
    return '' if disabled() else (_clean('GOOGLE_TAG_ID') or DEFAULT_GT_ID)


def gtm_id():
    """Tag Manager container. Empty unless an operator configures one."""
    return '' if disabled() else _clean('GOOGLE_TAG_MANAGER_ID')


def site_verification():
    return _clean('GOOGLE_SITE_VERIFICATION') or 'ClnMo7q76egyEoNRIagLZrMmf8G18w1zYFjTxS3QzQg'


def ids():
    """Template context: the IDs every public page renders."""
    return {'ga_id': ga_id(), 'gt_id': gt_id(), 'gtm_id': gtm_id(),
            'google_verification': site_verification()}
