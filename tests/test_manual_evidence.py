import json
import hashlib
import pytest
from srii.manual_evidence import register

@pytest.fixture
def files(tmp_path):
    data=tmp_path/'data'; data.mkdir(); (data/'sources.json').write_text('[{"id":"nerc-standards"}]'); (data/'scan_state.json').write_text('{}'); (data/'rules.json').write_text('{}')
    doc=tmp_path/'document.txt'; doc.write_text('Sample manual evidence')
    return data,doc,tmp_path/'private'

def test_manual_register_and_duplicate(files):
    data,doc,root=files
    args=('nerc-standards',doc,'https://example.com/document','Test document','2026-12-17')
    row,created=register(*args,data_dir=data,root=root); assert created
    assert row['sha256']==hashlib.sha256(doc.read_bytes()).hexdigest()
    assert row['status']=='Manual evidence - pending engineering review'
    assert (root/row['stored_file']).read_bytes()==doc.read_bytes()
    assert register(*args,data_dir=data,root=root)==(row,False)
    assert len(json.loads((root/'register.json').read_text()))==1
    assert (data/'scan_state.json').read_text()=='{}' and (data/'rules.json').read_text()=='{}'

@pytest.mark.parametrize('source,url',[('unknown','https://example.com/doc'),('nerc-standards','http://example.com/doc'),('nerc-standards','https://example.com/doc?token=secret')])
def test_reject_bad_metadata(files,source,url):
    data,doc,root=files
    with pytest.raises(ValueError): register(source,doc,url,'Test',data_dir=data,root=root)
    assert not root.exists()

def test_corrupted_stored_evidence(files):
    data,doc,root=files
    args=('nerc-standards',doc,'https://example.com/doc','Test')
    row,_=register(*args,data_dir=data,root=root); (root/row['stored_file']).write_text('corrupted')
    with pytest.raises(ValueError,match='corrupt'): register(*args,data_dir=data,root=root)
