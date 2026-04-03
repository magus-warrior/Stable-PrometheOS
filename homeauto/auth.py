from __future__ import annotations

"""Authentication view functions."""

from flask import flash, render_template, redirect, url_for
from flask_login import login_user, logout_user, login_required

from homeauto.forms import LoginForm
from homeauto.extensions import bcrypt
from homeauto.models import User
from homeauto.metrics import LOGIN_ATTEMPTS


def login():
    """Render the login page and authenticate users."""
    admin = User.query.filter_by(username="admin").first()
    if admin and (
        not admin.password_bootstrap_complete
        or not str(getattr(admin, "password_hash", "") or "").strip()
    ):
        flash("Initial admin password must be set.")
        return redirect(url_for("auth.setup_password"))

    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(username=form.username.data).first()
        try:
            if user and bcrypt.check_password_hash(user.password_hash, form.password.data):
                login_user(user, remember=form.remember_me.data)
                LOGIN_ATTEMPTS.labels(result="success").inc()
                return redirect(url_for("index"))
        except ValueError:
            # handle invalid password hash gracefully
            pass
        LOGIN_ATTEMPTS.labels(result="failure").inc()
    return render_template("login.html", form=form)


@login_required
def logout():
    """Log out the current user and redirect to login."""
    logout_user()
    return redirect(url_for("auth.login"))


__all__ = ["login", "logout"]
