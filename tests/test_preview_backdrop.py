"""Behaviour of ui/preview-backdrop.js under node."""
import json
import os
import shutil
import subprocess

import pytest

from html_drop_server import ui as ui_mod


NODE = shutil.which("node")
SCRIPT = os.path.join(ui_mod._UI_DIR, "preview-backdrop.js")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def _call(fn, **overrides):
    opts = {
        "docBg": "rgba(0, 0, 0, 0)",
        "docColor": "rgb(0, 0, 0)",
        "docScheme": None,
        "theme": "dark",
        "mode": "theme",
        "lightCanvas": "#ffffff",
        "darkCanvas": "#1a1d24",
    }
    opts.update(overrides)
    code = (
        "var m = require(process.env.HTML_DROP_BACKDROP);"
        "process.stdout.write(JSON.stringify("
        "m[process.env.HTML_DROP_FN](JSON.parse(process.env.HTML_DROP_OPTS))));"
    )
    env = dict(
        os.environ,
        HTML_DROP_BACKDROP=SCRIPT,
        HTML_DROP_OPTS=json.dumps(opts),
        HTML_DROP_FN=fn,
    )
    result = subprocess.run(
        [NODE, "-e", code], capture_output=True, text=True, env=env, timeout=10
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _choose(**kwargs):
    return _call("chooseBackdrop", **kwargs)


def _preview(**kwargs):
    return _call("choosePreviewStyle", **kwargs)


def test_canvas_choice_matrix():
    # goal: painted documents keep their canvas; transparent ones stay readable
    # case: opaque, declared scheme, contrast-safe, low-contrast, unparseable
    # checks: backdrop follows document intent, then theme readability
    assert _choose(docBg="rgb(255, 255, 255)") is None
    assert _choose(docBg="#0d1117", docColor="rgb(255, 255, 255)") is None
    assert _choose(docScheme="dark", theme="light") == "dark"
    assert _choose(docScheme="light", theme="dark") == "light"
    assert _choose(docColor="rgb(255, 255, 255)", theme="dark") == "dark"
    assert _choose(docColor="rgb(30, 30, 30)", theme="light") == "light"
    assert _choose(docColor="rgb(0, 0, 0)", theme="dark") == "light"
    assert _choose(docColor="rgb(255, 255, 255)", theme="light") == "dark"
    assert _choose(
        docBg="color(srgb 0 0 0)", docColor="oklch(0.4 0 0)"
    ) == "light"


def test_recolor_decision_matrix():
    # goal: invert only documents that would otherwise be unreadable
    # case: light/dark/transparent documents, declared schemes and light theme
    # checks: each combination yields the expected invert/backdrop pair
    assert _preview(theme="light")["invert"] is False

    light = _preview(docBg="rgb(255, 255, 255)")
    assert (light["invert"], light["backdrop"]) == (True, "dark")

    dark = _preview(docBg="rgb(13, 17, 23)", docColor="rgb(230, 237, 243)")
    assert (dark["invert"], dark["backdrop"]) == (False, None)

    transparent_black = _preview(
        docBg="rgba(0, 0, 0, 0)", docColor="rgb(0, 0, 0)"
    )
    assert (transparent_black["invert"], transparent_black["backdrop"]) == (
        True,
        "dark",
    )

    transparent_light = _preview(
        docBg="rgba(0, 0, 0, 0)", docColor="rgb(240, 240, 240)"
    )
    assert (transparent_light["invert"], transparent_light["backdrop"]) == (
        False,
        "dark",
    )

    declared = _preview(docScheme="dark", docBg="rgb(255, 255, 255)")
    assert declared["invert"] is False