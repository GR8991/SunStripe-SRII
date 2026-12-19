from pathlib import Path
from streamlit.testing.v1 import AppTest


def test_grid_workspace_demo():
    at=AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"),default_timeout=30).run()
    assert not at.exception
    at.sidebar.radio[0].set_value("Grid & renewable intelligence").run()
    assert not at.exception
    assert any("Grid & renewable intelligence" in item.value for item in at.header)
    at.radio(key="grid_source").set_value("Synthetic demonstration").run()
    assert not at.exception
    assert any("SYNTHETIC DEMONSTRATION" in item.value for item in at.warning)
    assert at.metric[0].value=="100.00%"
    at.selectbox(key="grid_region").set_value("PJM").run()
    assert not at.exception
