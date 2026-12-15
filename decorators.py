from functools import wraps
from flask import abort
from flask_login import current_user, login_required


def role_required(*roles):
    """Restrict access to authenticated, active users holding one of the given roles."""

    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(*args, **kwargs):
            if not current_user.is_active:
                abort(403)
            if current_user.role not in roles:
                abort(403)
            return view_func(*args, **kwargs)

        return wrapped

    return decorator
