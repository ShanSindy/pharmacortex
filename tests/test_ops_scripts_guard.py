"""The operational drill and the performance script may only ever touch disposable test databases."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "experiments" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("script", ["operational_drill", "performance_measure"])
def test_scratch_names_are_validated_and_the_operational_database_is_refused(script):
    mod = load(script)
    for bad in ("pharmacortex", "postgres", "template1", "pharmacortex_prod", "pharmacortex_test-x", "other_db", "pharmacortex_test_" + "x" * 30):
        with pytest.raises(SystemExit, match="refusing"):
            mod.require_scratch(bad)
    assert mod.require_scratch("pharmacortex_test_drillab12cd34") == "pharmacortex_test_drillab12cd34"


@pytest.mark.parametrize("script", ["operational_drill", "performance_measure"])
def test_destructive_cleanup_uses_the_test_only_drop(script):
    text = (ROOT / "experiments" / f"{script}.py").read_text(encoding="utf-8")
    code = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
    assert "drop_test_database(" in code
    assert code.count("drop_database(") <= (1 if script == "operational_drill" else 0)     # the one allowed use is the drill's probe that the operational database cannot be dropped
