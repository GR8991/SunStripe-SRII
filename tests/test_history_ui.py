"""Streamlit regression check, run in CI."""
import pytest
pytest.importorskip('streamlit')
from streamlit.testing.v1 import AppTest
from pathlib import Path

def test_history_workspace():
    at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py'),default_timeout=20).run()
    assert not at.exception
    at.sidebar.radio[0].set_value('Historical market intelligence').run()
    assert not at.exception
    assert any('historical market intelligence' in str(x.value).lower() for x in at.header)

def test_history_populated(monkeypatch):
    import srii.market_history as mh
    history={region:[] for region in mh.REGIONS}
    history['MISO']=[{'region':'MISO','period':'2026-02-01T00','demand_mwh':100,
                      'retrieved_at_utc':'2026-02-02T00:00:00+00:00','revision':1},
                     {'region':'MISO','period':'2026-02-01T02','demand_mwh':120,
                      'retrieved_at_utc':'2026-02-02T00:00:00+00:00','revision':1}]
    monkeypatch.setattr(mh,'read_history',lambda data:history)
    at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py'),default_timeout=20).run()
    at.sidebar.radio[0].set_value('Historical market intelligence').run()
    assert not at.exception
    assert any(m.label=='Peak MW' and m.value=='120.00' for m in at.metric)
    assert any('missing hours' in w.value.lower() for w in at.warning)
