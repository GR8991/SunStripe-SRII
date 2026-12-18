"""CI smoke test with synthetic full-year data, including long-window chart path."""
import pytest
pytest.importorskip('streamlit')
from datetime import datetime, timedelta, timezone
from pathlib import Path
from streamlit.testing.v1 import AppTest

def test_full_year_seasonal_workspace(monkeypatch):
    import srii.market_history as mh
    end=datetime(2026,2,1,0,tzinfo=timezone.utc)
    first=end-timedelta(hours=8759)
    history={r:[] for r in mh.REGIONS}
    history['MISO']=[{'region':'MISO','period':(first+timedelta(hours=i)).strftime('%Y-%m-%dT%H'),
                      'demand_mwh':100.0,'retrieved_at_utc':'2026-02-02T00:00:00+00:00',
                      'revision':1} for i in range(8760)]
    monkeypatch.setattr(mh,'read_history',lambda data:history)
    at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py'),default_timeout=45).run()
    at.sidebar.radio[0].set_value('Historical market intelligence').run()
    assert not at.exception
    next(x for x in at.selectbox if x.label=='Common comparison window (days)').set_value(365).run()
    assert not at.exception
    assert any(m.label=='Coverage %' and m.value=='100.00' for m in at.metric)
    assert any(s.value=='Calendar and seasonal demand' for s in at.subheader)
