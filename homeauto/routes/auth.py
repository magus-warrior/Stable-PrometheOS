from __future__ import annotations

from functools import wraps

from flask import Blueprint, abort, redirect, render_template, url_for
from flask_login import current_user, login_required, login_user

from homeauto.extensions import bcrypt, db, login_manager
from homeauto.forms import PasswordSetupForm
from homeauto.models import User
from homeauto.auth import login as auth_login, logout as auth_logout

bp = Blueprint("auth", __name__)


@bp.route("/login", methods=["GET", "POST"])
def login():
    """Delegate login handling to :mod:`homeauto.auth`."""
    return auth_login()


@bp.route("/setup_password", methods=["GET", "POST"])
def setup_password():
    """Allow the admin user to set an initial password."""
    user = User.query.filter_by(username="admin").first()
    if not user or user.password_bootstrap_complete:
        return redirect(url_for("auth.login"))
    form = PasswordSetupForm()
    if form.validate_on_submit():
        user.password_hash = bcrypt.generate_password_hash(form.password.data).decode("utf-8")
        user.password_bootstrap_complete = True
        db.session.commit()
        login_user(user)
        return redirect(url_for("index"))
    return render_template("setup_password.html", form=form)


@bp.route("/logout")
@login_required
def logout():
    """Delegate logout handling to :mod:`homeauto.auth`."""
    return auth_logout()


def admin_required(func):
    """Ensure the current user is authenticated and has the admin role."""

    @wraps(func)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        role = getattr(current_user, "role", None)
        if role and role.name == "admin":
            return func(*args, **kwargs)
        abort(403)

    return wrapper


__all__ = ["bp", "admin_required"]
