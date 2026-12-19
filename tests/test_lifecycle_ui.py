from pathlib import Path
from streamlit.testing.v1 import AppTest

def test_lifecycle_default_demo():
    at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"),default_timeout=30).run()
    assert not at.exception
    at.sidebar.radio[0].set_value("BESS lifecycle sizing & augmentation").run()
    assert not at.exception
    at.checkbox(key="life_confirm").check()
    next(x for x in at.button if x.label=="Run lifecycle assessment").click().run(timeout=45)
    assert not at.exception
    assert any("Feasible single-augmentation screening plan" in x.value for x in at.success)
    assert any(x.label=="Selected installation boundary" and x.value=="Year 8" for x in at.metric)
    assert any(x.label=="Additional nominal DC MWh" and x.value=="60.635" for x in at.metric)
