"""Executed by GitHub CI when Streamlit is installed; skipped in engine-only runtime."""
import pytest
pytest.importorskip('streamlit')
from streamlit.testing.v1 import AppTest
from pathlib import Path

def test_overview_and_assessment():
    at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py'),default_timeout=20).run()
    assert not at.exception
    at.sidebar.radio[0].set_value('Project assessment').run()
    assert not at.exception
    next(b for b in at.button if b.label=='Run engineering assessment').click().run()
    assert not at.exception
    assert any('171.00' in str(m.value) for m in at.metric)
    at.sidebar.radio[0].set_value('Market scanner').run()
    assert not at.exception

def test_new_knowledge_workspace():
    at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py'),default_timeout=20).run()
    assert not at.exception
    at.sidebar.radio[0].set_value('Knowledge & review').run()
    assert not at.exception
    assert any('research catalog' in str(x.value).lower() for x in at.subheader)
