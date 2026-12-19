"""Test databases are per checkout, strictly named and never the operational database. Pure unit tests: no PostgreSQL needed."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import dev_db  # noqa: E402


def _checkout(tmp_path: Path, name: str, linked: bool) -> Path:
    root = tmp_path / name
    root.mkdir()
    if linked:
        (root / ".git").write_text("gitdir: /elsewhere/.git/worktrees/x\n")   # a linked worktree has a .git file
    else:
        (root / ".git").mkdir()
    return root


def test_primary_checkout_keeps_the_established_name(tmp_path):
    assert dev_db.test_database_name(_checkout(tmp_path, "main", linked=False), {}) == "pharmacortex_test"


def test_linked_worktrees_get_stable_distinct_names(tmp_path):
    a, b = _checkout(tmp_path, "wt-a", True), _checkout(tmp_path, "wt-b", True)
    na, nb = dev_db.test_database_name(a, {}), dev_db.test_database_name(b, {})
    assert na != nb and na == dev_db.test_database_name(a, {})
    assert dev_db.is_test_database(na) and dev_db.is_test_database(nb) and na != "pharmacortex_test"


def test_an_explicit_name_is_accepted_only_if_it_is_a_test_database(tmp_path):
    root = _checkout(tmp_path, "main", False)
    assert dev_db.test_database_name(root, {"PHARMACORTEX_TEST_DB_NAME": "pharmacortex_test_mine"}) == "pharmacortex_test_mine"
    for bad in ("pharmacortex", "postgres", "template1", "pharmacortex_test; drop database pharmacortex", "pharmacortex_test_UPPER", "other_test", ""):
        if bad == "":
            continue   # empty means "not set"
        with pytest.raises(SystemExit):
            dev_db.test_database_name(root, {"PHARMACORTEX_TEST_DB_NAME": bad})


@pytest.mark.parametrize("name,ok", [("pharmacortex_test", True), ("pharmacortex_test_reg", True), ("pharmacortex_test_0a1b2c3d", True),
                                     ("pharmacortex", False), ("postgres", False), ("template0", False), ("pharmacortex_testing", False),
                                     ("pharmacortex_test_", False), ("x_pharmacortex_test", False), ("pharmacortex_test_" + "a" * 40, False)])
def test_only_pharmacortex_test_names_count_as_test_databases(name, ok):
    assert dev_db.is_test_database(name) is ok


@pytest.mark.parametrize("url", ["postgresql://u:p@127.0.0.1:5432/pharmacortex", "postgresql://u:p@127.0.0.1:5432/postgres", "postgresql://u:p@h/prod"])
def test_an_operational_url_is_refused_as_a_test_database(url):
    with pytest.raises(SystemExit):
        dev_db.assert_test_database_url(url)


def test_a_test_url_is_accepted():
    dev_db.assert_test_database_url("postgresql://u:p@127.0.0.1:5432/pharmacortex_test")
    dev_db.assert_test_database_url("postgresql+psycopg://u:p@127.0.0.1:54329/pharmacortex_test_reg")


@pytest.mark.parametrize("name", ["pharmacortex", "postgres", "template1", "other", "pharmacortex_test; drop database x"])
def test_drop_test_database_refuses_anything_that_is_not_a_test_database(name):
    with pytest.raises(SystemExit):      # refused before any connection is attempted
        dev_db.drop_test_database(name)


def test_the_suite_never_defaults_to_the_operational_database():
    """conftest points PHARMACORTEX_DATABASE_URL at an unreachable sentinel until a database fixture replaces it."""
    import os
    url = os.environ.get("PHARMACORTEX_DATABASE_URL", "")
    assert url.endswith("/pharmacortex_test_unconfigured") or "pharmacortex_test" in url
