"""Flask application with the Dash dashboard mounted inside it.

    flask --app "funnel_app.app:create_app()" run          # development
    gunicorn "funnel_app.app:create_app()"                  # production (see Dockerfile)

Flask owns the server, sessions and sign-in (auth.py); Dash renders the dashboard at "/".
"""

from __future__ import annotations

import dash
from flask import Flask
from flask_caching import Cache
from sqlalchemy import Engine

from funnel_app import auth
from funnel_app.data import DataAccess
from funnel_app.layout import build_layout, register_callbacks
from funnel_etl.db import make_engine
from funnel_etl.settings import Settings


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> Flask:
    settings = settings or Settings()
    secret = settings.flask_secret_key.get_secret_value()
    if not secret:
        raise RuntimeError("FLASK_SECRET_KEY must be set")

    server = Flask(__name__)
    server.config.update(
        SECRET_KEY=secret,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    auth.install(server, settings.auth_mode, settings.app_users.get_secret_value())

    cache = Cache(
        server,
        config={
            "CACHE_TYPE": "SimpleCache",
            "CACHE_DEFAULT_TIMEOUT": settings.cache_timeout_seconds,
        },
    )
    data = DataAccess(engine or make_engine(settings.database_url, work_mem="64MB"), cache)

    app = dash.Dash(
        __name__,
        server=server,
        url_base_pathname="/",
        title="Admissions dashboard",
        suppress_callback_exceptions=True,
    )
    app.layout = lambda: build_layout(data)
    register_callbacks(app, data)
    server.extensions["funnel_data"] = data
    return server
