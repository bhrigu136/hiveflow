"""Tracker feature handlers share one public Flask blueprint."""

from flask import Blueprint

tracker_bp = Blueprint("tracker", __name__, url_prefix="/tracker")
