"""CI smoke test: no-BESS and configured project, synthetic-only."""
import pytest
pytest.importorskip("streamlit")
from pathlib import Path
from streamlit.testing.v1 import AppTest

def test_integrated_screening_workspace():
    at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"),default_timeout=60).run()
    assert not at.exception
    at.sidebar.radio[0].set_value("Integrated project screening").run()
    assert not at.exception
    assert any("SYNTHETIC DEMONSTRATION" in item.value for item in at.warning)
    next(c for c in at.checkbox if "confirm the displayed" in c.label).check()
    next(b for b in at.button if b.label=="Run integrated screening").click().run()
    assert not at.exception
    assert any("Independent interval power" in x.value for x in at.success)
    assert any("Evidence" in x.value or "evidence" in x.value for x in at.subheader)
