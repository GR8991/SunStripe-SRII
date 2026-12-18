"""CI smoke test for new workspace and synthetic replay."""
import pytest
pytest.importorskip("streamlit")
from pathlib import Path
from streamlit.testing.v1 import AppTest

def test_price_workspace_and_demo_replay():
    at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py'),default_timeout=45).run()
    at.sidebar.radio[0].set_value('Price & congestion intelligence').run()
    assert not at.exception
    assert any('Price & congestion' in x.value for x in at.header)
    next(r for r in at.radio if r.label=='Price data input').set_value('Synthetic demonstration').run()
    assert not at.exception
    assert any('SYNTHETIC DEMONSTRATION' in w.value for w in at.warning)
    assert any(m.label=='Coverage %' and m.value=='100.00' for m in at.metric)
    next(b for b in at.button if b.label=='Run illustrative replay').click().run()
    assert not at.exception
    assert any('constraint checks passed' in x.value for x in at.success)
