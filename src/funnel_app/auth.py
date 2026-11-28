"""Authentication and role-based access for the dashboard.

Two modes, chosen with AUTH_MODE:

- local: users from APP_USERS log in with a password on /login. Good enough for a small team;
  passwords live in the environment, never in Git.
- header: single sign-on. A proxy in front of the app (for example oauth2-proxy with Google
  Workspace or Microsoft Entra ID) does the login and passes the user in trusted headers:
  X-Auth-Request-Email and X-Auth-Request-Groups. The app maps the group to a role. Only use this
  when the app is reachable through the proxy alone.

Roles decide which views a user sees. Finance data (the Revenue view and fee amounts) is limited
to finance and admin; the same rule is enforced again in the database (see docs/governance.md).
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass

from flask import Flask, Response, redirect, render_template_string, request, session, url_for

ROLES = ("admissions", "marketing", "finance", "admin")
VIEWS = {
    "funnel": set(ROLES),
    "marketing": set(ROLES),
    "revenue": {"finance", "admin"},
    "timing": set(ROLES),
    "quality": set(ROLES),
}
# SSO group name -> role, used in header mode
GROUP_ROLES = {"bi-finance": "finance", "bi-admin": "admin", "bi-marketing": "marketing"}

PUBLIC_PATHS = ("/login", "/healthz")


@dataclass(frozen=True)
class User:
    username: str
    role: str

    def can_view(self, view: str) -> bool:
        return self.role in VIEWS[view]


def parse_users(spec: str) -> dict[str, tuple[str, str]]:
    """'ann:finance:pw1,bob:admissions:pw2' -> {'ann': ('finance', 'pw1'), ...}."""
    users = {}
    for entry in filter(None, (e.strip() for e in spec.split(","))):
        username, role, password = entry.split(":", 2)
        if role not in ROLES:
            raise ValueError(f"unknown role {role!r} for user {username!r}")
        users[username] = (role, password)
    return users


def check_password(users: dict[str, tuple[str, str]], username: str, password: str) -> User | None:
    role, expected = users.get(username, ("", ""))
    # compare_digest takes the same time whether or not the user exists or the password matches
    ok = hmac.compare_digest(expected.encode(), password.encode()) and bool(expected)
    return User(username, role) if ok else None


def current_user() -> User | None:
    """The logged-in user for this request. The single place to change for another SSO."""
    mode = request.environ.get("funnel.auth_mode", "local")
    if mode == "header":
        email = request.headers.get("X-Auth-Request-Email")
        if not email:
            return None
        groups = request.headers.get("X-Auth-Request-Groups", "").split(",")
        role = next((GROUP_ROLES[g] for g in groups if g in GROUP_ROLES), "admissions")
        return User(email, role)
    if "username" in session:
        return User(session["username"], session["role"])
    return None


_LOGIN_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Sign in - Admissions dashboard</title>
<style>
 body{font-family:system-ui,sans-serif;background:#f5f6f8;display:grid;place-items:center;
      min-height:100vh;margin:0}
 form{background:#fff;padding:2rem;border-radius:8px;box-shadow:0 1px 4px #0002;width:300px}
 label{display:block;margin-top:1rem;font-size:.9rem} input{width:100%;padding:.5rem;
      margin-top:.25rem;box-sizing:border-box} button{margin-top:1.5rem;width:100%;padding:.6rem}
 .error{color:#b00020;margin-top:1rem}
</style></head><body>
<form method="post">
 <h1 style="font-size:1.2rem;margin:0">Admissions dashboard</h1>
 <label>Username<input name="username" autocomplete="username" required></label>
 <label>Password<input name="password" type="password" autocomplete="current-password" required>
 </label>
 {% if error %}<p class="error">{{ error }}</p>{% endif %}
 <button type="submit">Sign in</button>
</form></body></html>"""


def install(server: Flask, auth_mode: str, users_spec: str) -> None:
    """Add /login, /logout and a guard that requires a user on every other request."""
    users = parse_users(users_spec) if auth_mode == "local" else {}

    @server.before_request
    def require_login():
        request.environ["funnel.auth_mode"] = auth_mode
        if request.path in PUBLIC_PATHS or current_user() is not None:
            return None
        if request.path.startswith("/_dash-"):  # Dash API calls: no redirect, just refuse
            return Response("login required", status=401)
        return redirect(url_for("login"))

    @server.route("/login", methods=["GET", "POST"])
    def login():
        if auth_mode == "header":
            return Response("Sign-in is handled by the single sign-on proxy.", status=404)
        error = None
        if request.method == "POST":
            user = check_password(users, request.form["username"], request.form["password"])
            if user:
                session.clear()
                session["username"], session["role"] = user.username, user.role
                return redirect("/")
            error = "Wrong username or password."
        return render_template_string(_LOGIN_PAGE, error=error)

    @server.route("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @server.route("/healthz")
    def healthz():
        return {"status": "ok"}
