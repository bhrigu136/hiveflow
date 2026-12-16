"""Shared controls for untrusted values crossing into URLs or spreadsheets."""
from urllib.parse import urlsplit

from flask import request


def local_path(value):
    """Accept a root-relative path or same-origin referrer. Return a path only."""
    if not value or value != value.strip() or "\\" in value or any(ord(c) < 32 for c in value):
        return None
    try:
        target = urlsplit(value)
    except ValueError:
        return None
    if target.scheme or target.netloc:
        if (target.scheme, target.netloc) != (request.scheme, request.host):
            return None
    if not target.path.startswith("/") or target.path.startswith("//") or value.startswith("//"):
        return None
    return target._replace(scheme="", netloc="").geturl()


def csv_text(value):
    """Keep user-supplied spreadsheet cells literal, including leading whitespace."""
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value
