"""Regression checks for shared HiveFlow text and button color pairs."""
from pathlib import Path
import re

import pytest


def luminance(value):
    values = [int(value[i:i+2], 16) / 255 for i in (1, 3, 5)]
    linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in values]
    return sum(a*b for a, b in zip(linear, (.2126, .7152, .0722)))


@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_workspace_contrast(theme):
    css = (Path(__file__).parents[2] / 'app/static/css/tokens.css').read_text(encoding='utf8')
    selector = ':root' if theme == 'dark' else 'html[data-theme="light"]'
    block = css.split(selector + ' {', 1)[1].split('}', 1)[0]
    tokens = dict(re.findall(r'--([\w-]+):\s*([^;]+);', block))

    def check(fg, bg):
        low, high = sorted((luminance(fg), luminance(bg)))
        assert (high + .05) / (low + .05) >= 4.5, (theme, fg, bg)

    for fg in ('text', 'text-secondary', 'text-muted', 'accent'):
        for bg in ('bg', 'surface', 'surface-hover', 'surface-elev'):
            check(tokens[fg], tokens[bg])
    for name in ('accent-grad', 'accent-grad-hover'):
        colors = re.findall(r'#[0-9a-fA-F]{6}', tokens[name])
        assert len(colors) == 2
        for color in colors:
            check(tokens['on-accent'], color)
