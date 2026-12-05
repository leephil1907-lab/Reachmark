import os, sqlite3, time
from pathlib import Path
from flask import jsonify, session


def _backup_state():
    path = Path(os.getenv('BACKUP_DIR', '/backups')) / 'last-success'
    try:
        age = (time.time() - float(path.read_text())) / 3600
        return {'age_hours': round(age, 1), 'stale': age > 26}
    except (OSError, ValueError):
        return {'age_hours': None, 'stale': True}


def register_readiness(app):
    @app.get('/api/operations/readiness')
    def readiness():
        backup = 'Not configured / no successful backup recorded'
        state = _backup_state()
        if state['age_hours'] is not None:
            backup = f"Last successful backup {state['age_hours']:.1f} hours ago" + (' — STALE: investigate now' if state['stale'] else '')
        return jsonify({'Runtime mode': os.getenv('APP_ENV', 'development — do not expose publicly without owner credentials'), 'Owner authentication': 'Configured' if os.getenv('OWNER_PASSWORD_HASH') or os.getenv('DASHBOARD_PASSWORD') else 'NOT CONFIGURED — local preview only', 'Release': os.getenv('RELEASE_SHA', 'local / not deployed'), 'Database': 'Persistent volume required in production; SQLite WAL enabled', 'Backups': backup, 'Error monitoring': 'Sentry configured; verify with a controlled test' if os.getenv('SENTRY_DSN') else 'Not connected', 'Uptime alerts': 'External monitor must be configured and tested separately', 'Map provider': 'Custom endpoints configured' if os.getenv('OVERPASS_URLS') else 'Community endpoints — no uptime SLA'})

    @app.get('/admin/health')
    def admin_health():
        """Operational detail for the owner only; /healthz stays path-free."""
        if not session.get('owner'):
            return jsonify(error='Owner access required.'), 403
        db_path = os.getenv('DATABASE_PATH', '')
        parent = os.path.dirname(os.path.abspath(db_path)) if db_path else ''
        version = None
        if db_path and os.path.exists(db_path):
            try:
                with sqlite3.connect(db_path) as c:
                    version = c.execute('PRAGMA user_version').fetchone()[0]
            except sqlite3.Error:
                version = None
        return jsonify(
            status='ok',
            release=os.getenv('RELEASE_SHA', 'local'),
            persist_path=parent,
            persist_writable=os.access(parent, os.W_OK) if parent else False,
            schema_version=version,
            backup=_backup_state(),
        )
