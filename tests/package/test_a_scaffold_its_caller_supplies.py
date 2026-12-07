"""`init`'s scaffold as its caller supplies it: the caller's own templates and any of the
engine's, each written as the file it's named after, the README naming the package and its
mocks, and nothing written over."""
from __future__ import annotations

import pytest

from evenwhen.core.refusal import RefusedValue
from evenwhen.package import skeleton


def _scaffold(tmp_path):
    own = tmp_path / "templates"
    own.mkdir()
    (own / "agent.py-tpl").write_text("AGENT_NAME = 'the agent'\n", encoding="utf-8")
    (own / "README.md-tpl").write_text("# $name\n\nThe mocks are in `$mocks/`.\n",
                                       encoding="utf-8")
    return skeleton.Scaffold(
        package=(own / "agent.py-tpl", *skeleton.templates("package/ruff.toml"),
                 own / "README.md-tpl"),
        mocks=skeleton.templates("mocks/staging.py"))


def test_the_callers_templates_and_the_engines_are_written_in_order(tmp_path):
    scaffold = _scaffold(tmp_path)
    engine = skeleton.files("shop")

    given = skeleton.files("shop", scaffold)

    assert list(given) == ["shop/agent.py", "shop/ruff.toml", "shop/README.md",
                           "shop-mocks/staging.py"]
    assert given["shop/agent.py"] == "AGENT_NAME = 'the agent'\n"
    assert given["shop/README.md"] == "# shop\n\nThe mocks are in `shop-mocks/`.\n"
    assert given["shop/ruff.toml"] == engine["shop/ruff.toml"]
    assert given["shop-mocks/staging.py"] == engine["shop-mocks/staging.py"]


def test_writing_a_supplied_scaffold_overwrites_nothing(tmp_path):
    scaffold = _scaffold(tmp_path)
    written = skeleton.write(tmp_path / "shop", scaffold)

    assert [path.relative_to(tmp_path).as_posix() for path in written] == [
        "shop/agent.py", "shop/ruff.toml", "shop/README.md", "shop-mocks/staging.py"]
    with pytest.raises(RefusedValue, match="already exist"):
        skeleton.write(tmp_path / "shop", scaffold)
