from pathlib import Path
from streamlit.testing.v1 import AppTest


def test_optimization_default_demo():
    at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"),default_timeout=30).run()
    assert not at.exception
    at.sidebar.radio[0].set_value("BESS sizing & dispatch optimization").run()
    assert not at.exception
    assert any("BESS sizing & dispatch optimization" in x.value for x in at.header)
    at.checkbox(key="opt_confirm").check()
    next(x for x in at.button if x.label=="Run BESS optimization").click().run(timeout=45)
    assert not at.exception
    assert any("independent feasibility" in x.value for x in at.success)
    assert any(x.label=="Optimized AC rating" and x.value=="87.500 MW" for x in at.metric)
