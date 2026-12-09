"""Credential policy for production startup; desktop defaults stay separate."""


def validate_production_credentials(secret: str, password: str, admin_password: str, *, allow_legacy_lan: bool) -> None:
    if len(secret) < 32 or len(password) != 6 or not admin_password or password == admin_password:
        raise RuntimeError(
            'Production requires a 32+ character session key, a six-character site password, and a distinct admin password'
        )
    # The browser's six-character input limit counts UTF-16 code units.
    if len(password.encode('utf-16-le')) != 12:
        raise RuntimeError('Production requires a site password that fits the browser login field')
    if any('\r' in value or '\n' in value for value in (password, admin_password)):
        raise RuntimeError('Production requires single-line passwords')
    if not allow_legacy_lan:
        blocked = {'password', 'admin123', 'changeme', 'ats123'}
        if len(admin_password) < 12 or password in blocked or admin_password in blocked:
            raise RuntimeError('Production requires non-default passwords and an admin password of at least 12 characters')
