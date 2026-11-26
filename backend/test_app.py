import os, tempfile, hashlib, time
os.environ['DATABASE_URL'] = 'sqlite:///' + tempfile.mktemp(suffix='.db')
os.environ['JWT_SECRET'] = 'test-only-secret-' * 4
os.environ['SEED_DATA'] = 'true'
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from main import app, hits, actor_hash
from models import Session, User, PasswordReset, Profile, Consent, History, HistoryKey, Audit, Dataset
from services import adjusted_risk

@pytest.fixture
def client():
    hits.clear()
    with TestClient(app) as c:
        yield c

def signup(c, suffix='a'):
    import uuid
    email=f'{suffix}-{uuid.uuid4().hex[:8]}@example.com'
    response=c.post('/api/auth/register',json={'name':'Pessoa Teste','email':email,'password':'Senha-segura-123','consent':True})
    assert response.status_code==201,response.text
    return response.json(), email

def pair(c):
    d=c.get('/api/catalog/drugs?q=sinvastatina').json()[0]['id']
    f=c.get('/api/catalog/foods?q=toranja').json()[0]['id']
    return {'drug_id':d,'food_id':f}

def test_account_profile_query_history_export_delete(client):
    u,email=signup(client)
    assert client.get('/api/me').json()['email']==email
    r=client.put('/api/profile',json={'age':67,'weight':80,'height':180,'medications':['A','B','C'],'hepatic_insufficiency':True})
    assert r.json()['bmi']==24.69
    r=client.post('/api/check',json=pair(client))
    assert r.status_code==200,r.text
    result=r.json()
    assert result['found'] and result['risk'] is None
    assert result['evidence'][0]['modifiers']==[]
    assert client.get('/api/history').json()[0]['result']['drug']=='Sinvastatina'
    data=client.get('/api/privacy/export').json()
    assert data['consent']['version']=='1.0'
    assert 'password' not in data['user']
    assert client.request('DELETE','/api/privacy/account',json={'password':'wrong'}).status_code==403
    assert client.request('DELETE','/api/privacy/account',json={'password':'Senha-segura-123'}).status_code==200
    assert client.get('/api/me').status_code==401
    with Session() as db:
        assert db.get(User,u['id']) is None
        assert db.get(Profile,u['id']) is None
        assert db.get(Consent,u['id']) is None
        assert db.scalar(select(HistoryKey).where(HistoryKey.user_id==u['id'])) is None
        assert db.scalar(select(Audit).where(Audit.actor==actor_hash(u['id']))) is None

def test_consent_password_validation(client):
    body={'name':'Pessoa','email':'teste@example.com','password':'Senha-segura-123','consent':False}
    assert client.post('/api/auth/register',json=body).status_code==422
    body.update(consent=True,password='curta')
    assert client.post('/api/auth/register',json=body).status_code==422
    body['password']='ç'*40  # 80 bytes in UTF-8, over the bcrypt limit
    assert client.post('/api/auth/register',json=body).status_code==422

def test_authorization_isolation_logout(client):
    assert client.get('/api/history').status_code==401
    u,email=signup(client)
    assert client.get('/api/admin/overview').status_code==403
    client.post('/api/check',json=pair(client))
    cookie=client.cookies.get('dfc_session')
    client.post('/api/auth/logout',json={})
    client.cookies.set('dfc_session',cookie)
    assert client.get('/api/me').status_code==401
    client.cookies.clear()
    signup(client,'b')
    assert client.get('/api/history').json()==[]

def test_unknown_pair_is_not_safe(client):
    signup(client)
    body=pair(client)
    body['food_id']=client.get('/api/catalog/foods?q=suco de laranja').json()[0]['id']
    result=client.post('/api/check',json=body).json()
    assert result['found'] is False and result['risk'] is None
    assert 'segurança' in result['notice']
    assert client.post('/api/check',json={'drug_id':'invalid','food_id':'invalid'}).status_code==422

@pytest.mark.parametrize('base,profile,flags,expected,count',[
 (0,{'hepatic_insufficiency':True},{'cyp450':True},1,1),
 (1,{'renal_stage':3},{'renal_excretion':True},2,1),
 (0,{'age':65,'medications':['a','b','c']},{},1,1),
 (0,{'age':65,'medications':['a','a','a']},{},0,0),
 (1,{'alcohol_frequency':4},{'hepatotoxic':True},2,1),
 (2,{'hepatic_insufficiency':True,'renal_stage':4},{'cyp450':True,'renal_excretion':True},2,2),
 (None,{'hepatic_insufficiency':True},{'cyp450':True},None,0),
 (0,{'age':64,'medications':['a','b','c'],'renal_stage':2},{'renal_excretion':True},0,0),
])
def test_rules(base,profile,flags,expected,count):
    level,reasons=adjusted_risk(base,profile,flags)
    assert level==expected and len(reasons)==count

def test_reset_single_use_revokes_sessions(client):
    u,email=signup(client)
    with Session() as db:
        db.add(PasswordReset(token_hash=hashlib.sha256(b'token-de-teste-muito-longo').hexdigest(),user_id=u['id'],expires=int(time.time())+100))
        db.commit()
    data={'token':'token-de-teste-muito-longo','password':'Nova-senha-12345'}
    assert client.post('/api/auth/reset',json=data).status_code==200
    assert client.get('/api/me').status_code==401
    assert client.post('/api/auth/reset',json=data).status_code==400
    assert client.post('/api/auth/login',json={'email':email,'password':'Senha-segura-123'}).status_code==401
    assert client.post('/api/auth/login',json={'email':email,'password':'Nova-senha-12345'}).status_code==200

def test_csrf_and_rate_limit(client):
    signup(client)
    assert client.put('/api/profile',json={},headers={'Origin':'https://evil.example'}).status_code==403
    assert client.put('/api/profile',content='{}',headers={'Content-Type':'text/plain'}).status_code==415
    for _ in range(121):
        last=client.get('/api/health')
    assert last.status_code==429

def test_admin_import_version_snapshot_and_management(client):
    u,_=signup(client,'admin')
    with Session() as db:
        db.get(User,u['id']).role='admin'
        db.commit()
    old=client.post('/api/check',json=pair(client)).json()
    from pathlib import Path
    import json
    data=json.loads((Path(__file__).parent.parent/'data/starter.json').read_text(encoding='utf-8'))
    data['version']='test-reviewed'
    data['rows'][0].update(reviewed=True,base_risk=1,risk_basis='Fictício: exclusivamente teste automatizado')
    assert client.post('/api/admin/import',json=data).status_code==200
    assert client.post('/api/admin/import',json=data).status_code==409
    new=client.post('/api/check',json=pair(client)).json()
    assert new['risk']==1
    historical=client.get('/api/history').json()
    assert next(h for h in historical if h['id']==old['history_id'])['result']['risk'] is None
    assert len([d for d in client.get('/api/admin/overview').json()['datasets'] if d['active']])==1
    assert client.put('/api/admin/users/'+u['id'],json={'active':False}).status_code==409
    data['version']='test-unreviewed'
    data['rows'][0]['reviewed']=False
    assert client.post('/api/admin/import',json=data).status_code==200
    assert client.post('/api/check',json=pair(client)).json()['risk'] is None

def test_active_catalog_and_alias_update(client):
    from services import import_dataset, search_catalog
    from schemas import ImportDataset
    from models import Drug, Food
    from pathlib import Path
    import json
    payload=json.loads((Path(__file__).parent.parent/'data/starter.json').read_text(encoding='utf-8'))
    payload['version']='catalog-regression'
    payload['rows']=payload['rows'][:1]
    payload['rows'][0]['drug_aliases']=['Alias exclusivo atualizado']
    with Session() as db:
        import_dataset(db,ImportDataset.model_validate(payload))
        assert [x['name'] for x in search_catalog(db,Drug,'')]==['Sinvastatina']
        assert [x['name'] for x in search_catalog(db,Food,'')]==['Toranja']
        assert search_catalog(db,Drug,'Alias exclusivo atualizado')[0]['name']=='Sinvastatina'
        db.rollback()

def test_profile_without_matching_rules_is_not_personalized(client):
    signup(client,'profile-flags')
    client.put('/api/profile',json={'weight':80,'height':180})
    result=client.post('/api/check',json=pair(client)).json()
    assert result['personalized'] is False

def test_medication_case_variations_do_not_count_as_polypharmacy():
    assert adjusted_risk(0,{'age':70,'medications':['A','a',' A ']},{})==(0,[])

def test_whitespace_name_is_rejected(client):
    assert client.post('/api/auth/register',json={'name':'   ','email':'spaces@example.com','password':'Senha-forte-123','consent':True}).status_code==422

def test_import_blank_names_rejected():
    from schemas import ImportRow
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ImportRow(drug=' ',food='Toranja',mechanism='M',explanation='E',reference_title='Fonte',reference_url='https://example.com')


def test_admin_can_restore_dataset_without_rewriting_history(client):
    u,_=signup(client,'restore')
    with Session() as db:
        db.get(User,u['id']).role='admin'
        db.commit()
    snapshot=client.post('/api/check',json=pair(client)).json()
    versions=client.get('/api/admin/overview').json()['datasets']
    original=next(d for d in versions if d['version']=='fontes-oficiais-2026-10-08')
    assert client.put('/api/admin/datasets/'+original['id']+'/activate',json={}).status_code==200
    assert client.get('/api/health').json()['datasets'][0]['version']==original['version']
    saved=next(h for h in client.get('/api/history').json() if h['id']==snapshot['history_id'])
    assert saved['result']['evidence'][0]['version']==snapshot['evidence'][0]['version']
    assert client.put('/api/admin/datasets/missing/activate',json={}).status_code==404

def test_library_search_pagination_and_guidance(client):
    assert client.get('/api/library').status_code==401
    signup(client,'library')
    first=client.get('/api/library').json()
    assert first['counts']=={'drugs':25,'foods':19,'associations':49,'sources':23}
    pages=[client.get('/api/library',params={'offset':n}).json()['items'] for n in (0,12,24)]
    ids=[d['id'] for page in pages for d in page]
    assert len(ids)==len(set(ids))==25
    result=client.get('/api/library?q=LEITE').json()
    assert any(d['name']=='Ciprofloxacino' for d in result['items'])
    assert client.get('/api/library?q=termo-inexistente-zzzz').json()['total']==0
    drug=client.get('/api/library?q=ciprofloxacina').json()['items'][0]
    assert drug['name']=='Ciprofloxacino'
    food=next(f for f in drug['foods'] if f['name']=='Leite')
    checked=client.post('/api/check',json={'drug_id':drug['id'],'food_id':food['id'],'personalize':False}).json()
    assert checked['risk'] is None and not checked['personalized']
    evidence=checked['evidence'][0]
    assert 'refeição' in evidence['recommendation']
    assert evidence['source_checked_at']=='2026-10-08'
    assert evidence['reference_url']=='https://medlineplus.gov/druginfo/meds/a688016.html'
    assert client.get('/api/library?limit=1000').status_code==422

def test_library_excludes_archived_records(client):
    from schemas import ImportDataset
    from services import import_dataset, library
    from pathlib import Path
    payload=ImportDataset.model_validate_json((Path(__file__).parent.parent/'data/starter.json').read_text(encoding='utf-8'))
    with Session() as db:
        import_dataset(db,payload)
        assert library(db)['counts']=={'drugs':3,'foods':3,'associations':5,'sources':1}
        assert library(db,'levotiroxina')['total']==0
        db.rollback()

def test_demo_mode_blocks_signup_admin_recovery_and_deletion(client, monkeypatch):
    import main
    user, email = signup(client, 'visitante')
    admin_user, admin_email = signup(client, 'admindemo')
    with Session() as db:
        db.get(User, admin_user['id']).role = 'admin'
        db.commit()
    client.post('/api/auth/logout', json={})
    monkeypatch.setattr(main, 'DEMO', True)
    monkeypatch.setattr(main, 'DEMO_EMAIL', email)
    assert client.get('/api/health').json()['demo'] is True
    assert client.post('/api/auth/register', json={'name': 'Nova Pessoa', 'email': 'nova@example.com', 'password': 'Senha-segura-123', 'consent': True}).status_code == 403
    assert client.post('/api/auth/forgot', json={'email': email}).status_code == 403
    assert client.post('/api/auth/login', json={'email': admin_email, 'password': 'Senha-segura-123'}).status_code == 403
    logged = client.post('/api/auth/demo', json={})
    assert logged.status_code == 200 and logged.json()['email'] == email and logged.json()['demo'] is True
    assert client.get('/api/admin/overview').status_code == 403
    assert client.request('DELETE', '/api/privacy/account', json={'password': 'Senha-segura-123'}).status_code == 403
    assert client.post('/api/check', json=pair(client)).status_code == 200

def test_demo_login_is_disabled_outside_demo_mode(client):
    assert client.post('/api/auth/demo', json={}).status_code == 404

def test_my_drugs_list_check_and_profile_preservation(client, monkeypatch):
    signup(client, 'meds')
    assert client.post('/api/my-drugs/check', json={'food_id': 'x'}).status_code == 422
    ids = pair(client)
    r = client.post('/api/my-drugs', json={'drug_id': ids['drug_id']})
    assert r.status_code == 200, r.text
    assert [i['name'] for i in r.json()['items']] == ['Sinvastatina']
    assert len(client.post('/api/my-drugs', json={'drug_id': ids['drug_id']}).json()['items']) == 1  # idempotent
    assert client.post('/api/my-drugs', json={'drug_id': 'nao-existe'}).status_code == 422
    # Editing the clinical profile keeps the saved list, and the list counts for the polypharmacy rule.
    client.put('/api/profile', json={'age': 70, 'medications': ['A', 'B']})
    assert client.get('/api/profile').json()['my_drugs'][0]['name'] == 'Sinvastatina'
    assert adjusted_risk(1, client.get('/api/profile').json(), {})[1]
    r = client.post('/api/my-drugs/check', json={'food_id': ids['food_id']})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['food'] and body['results'][0]['drug'] == 'Sinvastatina' and body['results'][0]['found']
    assert client.get('/api/history').json() == []  # the multi-check is not stored as consultations
    assert client.get('/api/privacy/export').json()['profile']['my_drugs']
    monkeypatch.setattr('main.MAX_MY_DRUGS', 1)
    other = client.get('/api/catalog/drugs?q=varfarina').json()[0]['id']
    assert client.post('/api/my-drugs', json={'drug_id': other}).status_code == 409
    r = client.delete('/api/my-drugs?drug_id=' + ids['drug_id'], headers={'Content-Type': 'application/json'})
    assert r.status_code == 200 and r.json()['items'] == []

def test_my_drugs_requires_login(client):
    assert client.get('/api/my-drugs').status_code == 401
    assert client.post('/api/my-drugs', json={'drug_id': 'x'}).status_code == 401
