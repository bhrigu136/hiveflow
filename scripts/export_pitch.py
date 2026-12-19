"""Build a portable sales demo from static assets without loading Flask or secrets."""
import argparse
from base64 import b64encode
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

APP = Path(__file__).resolve().parents[1] / "app"
STATIC = APP / "static"


def svg(name):
    data = (STATIC / "img" / name).read_bytes()
    return "data:image/svg+xml;base64," + b64encode(data).decode("ascii")


def offline_url(endpoint, **kwargs):
    if endpoint == "tasks.landing":
        return "#examples"
    if endpoint == "static" and kwargs.get("filename") == "img/hiveflow-mark.svg":
        return svg("hiveflow-mark.svg")
    raise ValueError(f"Unexpected online dependency {endpoint}")


def render_pitch():
    env = Environment(loader=FileSystemLoader(APP / "templates"),
                      autoescape=select_autoescape())
    styles = (STATIC / "css/landing.css").read_text(encoding="utf-8")
    script = (STATIC / "js/demo.js").read_text(encoding="utf-8")
    return env.get_template("landing.html").render(
        offline=True, pitch=True, demo_only=True, url_for=offline_url,
        styles=styles.replace("../img/ridges.svg", svg("ridges.svg")), script=script
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    target = parser.parse_args().destination
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_pitch(), encoding="utf-8")
