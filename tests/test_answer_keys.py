import asyncio
import copy
import json
import uuid

import pytest
from aiohttp.test_utils import TestClient, TestServer
from pydantic import ValidationError

from scripts.database.db import get_db_connection, init_db
from services import platform_service as platform, catalog_service as catalog, practice_service as practice
from services.answer_key_service import AnswerKey, create_answer_key
from services.scoring_service import run_test_analytics_and_scoring
from services.telegram_auth import make_session
from services.web_app import create_web_app
from test_mini_app import platform_db, published_test


def key_data(visibility='public'):
    return dict(title='Qog‘ozdagi ona tili testi', visibility=visibility, questions=[
        dict(number=1, kind='choice', answer='A'),
        dict(number=2, kind='choice', answer='B', option_count=6),
        dict(number=3, kind='choice', answer='C'),
        dict(number=4, kind='open', accepted_answers=['qo‘shimcha', 'affiks']),
        dict(number=5, kind='parts', parts=[dict(id='a', accepted_answers=['suv']), dict(id='b', accepted_answers=['havo'])]),
    ])


async def created(visibility='public'):
    tid = await create_answer_key(111, key_data(visibility), uuid.uuid4().hex)
    return await platform.load_test((await catalog.summary(tid, 111))['public_id'])


@pytest.mark.asyncio
async def test_key_creation_retry_migration_and_separate_discovery(platform_db):
    request = uuid.uuid4().hex
    ids = await asyncio.gather(*(create_answer_key(111, key_data(), request) for _ in range(3)))
    assert len(set(ids)) == 1
    with pytest.raises(platform.PlatformError):
        await create_answer_key(111, dict(key_data(), title='Other'), request)
    normal = await published_test()
    await catalog.update_listing(normal['id'], 111, 'public', '')
    hidden = await created('unlisted')
    keys = await catalog.list_tests(999, assessment_kind='answer_key')
    assert [item['id'] for item in keys['items']] == [ids[0]]
    assert keys['items'][0]['publisher_name'] == 'Dilnoza Karimova'
    assert [t['id'] for t in (await catalog.list_tests(999))['items']] == [normal['id']]
    await init_db()
    test = await platform.load_test(hidden['public_id'])
    assert test['assessment_kind'] == 'answer_key' and test['scoring_method'] == 'rasch_v1'
    with pytest.raises(platform.PlatformError):
        await practice.set_source(test['id'], 111, True)
    session = await catalog.new_session(test['id'], 111, uuid.uuid4().hex)
    assert (await catalog.summary(session, 111))['assessment_kind'] == 'answer_key'
    assert (await catalog.summary(session, 111))['submission_id'] is None


@pytest.mark.asyncio
async def test_key_only_instant_grading_drafts_privacy_and_frozen_pcm_results(platform_db):
    test = await created()
    student = await platform.test_for_student(test['public_id'], 999)
    assert student['assessment_kind'] == 'answer_key'
    serialized = json.dumps(student['document'])
    for secret in ('accepted_answers', 'rubric', 'affiks', 'suv', 'havo'):
        assert secret not in serialized
    answers = {'1': 'A', '2': 'B', '3': 'D', '4': "  QO'SHIMCHA  ", '5': {'a': 'SUV', 'b': 'xato'}}
    revision = await platform.save_draft(test['id'], 999, answers, 0)
    assert revision == 1
    assert (await platform.test_for_student(test['public_id'], 999))['draft'] == dict(answers, **{'4': "QO'SHIMCHA"})
    sub = await platform.submit_answers(test['id'], dict(id=999, first_name='Aziza'), answers)
    assert await platform.submit_answers(test['id'], dict(id=999), {'1': 'B'}) == sub
    feedback = await platform.submission_result(test['id'], 999)
    assert all(a['status'] == 'done' for a in feedback['answers'])
    assert [a['credit'] for a in feedback['answers']] == [1, 1, 0, 1, .5]
    assert 'score' not in feedback and 'rank' not in feedback and 'raw_credit' not in feedback
    with pytest.raises(platform.PlatformError):
        await platform.save_draft(test['id'], 999, {'1': 'B'}, 1)
    async def submit(i):
        responses = {'1': 'A' if i % 2 else 'D', '2': 'B' if i % 3 else 'F',
            '3': 'C' if i % 4 else 'B', '4': 'affiks' if i % 2 else '',
            '5': {'a': 'suv' if i % 3 else '', 'b': 'havo' if i % 4 else 'xato'}}
        await platform.submit_answers(test['id'], dict(id=1000 + i, first_name=f'Talaba{i}'), responses)
    await asyncio.gather(*(submit(i) for i in range(20)))
    with pytest.raises(platform.PlatformError):
        await run_test_analytics_and_scoring(test['id'], finish=True, owner_id=222)
    await run_test_analytics_and_scoring(test['id'], finish=True, owner_id=111)
    final = await platform.submission_result(test['id'], 999)
    assert final['raw_credit'] == 3.5
    assert final['score'] is not None and final['rank'] >= 1
    assert final['scoring']['version'] == 'rasch-pcm-map-eap-1'
    frozen = await platform.load_test(test['public_id'])
    await run_test_analytics_and_scoring(test['id'], finish=True, owner_id=111)
    assert (await platform.load_test(test['public_id']))['scoring_json'] == frozen['scoring_json']
    with pytest.raises(platform.PlatformError):
        await platform.submit_answers(test['id'], dict(id=9876), answers)
    async with get_db_connection() as db:
        assert (await platform.one(db, "SELECT COUNT(*) AS n FROM jobs WHERE kind='grade'"))['n'] == 0
        assert (await platform.one(db, "SELECT COUNT(*) AS n FROM jobs WHERE kind='notify' AND target LIKE 'final:%'"))['n'] == 21


@pytest.mark.asyncio
async def test_key_validation_and_publisher_requirement(platform_db):
    with pytest.raises(platform.PlatformError):
        await create_answer_key(222, key_data(), uuid.uuid4().hex)
    await catalog.save_profile(222, 'Tashqi Ustoz')
    assert await create_answer_key(222, key_data(), uuid.uuid4().hex)
    for edit in (
        lambda d: d['questions'][0].update(answer='F'),
        lambda d: d['questions'][1].update(number=1),
        lambda d: d['questions'][3].update(accepted_answers=[]),
        lambda d: d['questions'][4]['parts'][1].update(id='a'),
        lambda d: d['questions'][4]['parts'][0].update(accepted_answers=['  ']),
        lambda d: d.update(title=' '),
        lambda d: d['questions'][0].update(rubric='AI may guess'),
    ):
        bad = copy.deepcopy(key_data()); edit(bad)
        with pytest.raises((platform.PlatformError, ValidationError)):
            AnswerKey.model_validate(bad).document()


@pytest.mark.asyncio
async def test_key_http_auth_discovery_link_submit_close_and_owner_isolation(platform_db):
    client = TestClient(TestServer(create_web_app())); await client.start_server()
    try:
        assert (await client.post('/api/teacher/answer-keys', json={})).status == 401
        client.session.cookie_jar.update_cookies({'ayam_session': make_session(dict(id=111))})
        response = await client.post('/api/teacher/answer-keys', json=dict(key=key_data('unlisted'), request_key=uuid.uuid4().hex))
        assert response.status == 201
        tid = (await response.json())['test_id']
        test = await catalog.summary(tid, 111)
        client.session.cookie_jar.update_cookies({'ayam_session': make_session(dict(id=999, first_name='Ali'))})
        assert (await (await client.get('/api/catalog?kind=answer_key')).json())['items'] == []
        intro = await (await client.get(f"/api/tests/{test['public_id']}/intro")).json()
        assert intro['assessment_kind'] == 'answer_key'
        assert 'document_json' not in intro
        opened = await (await client.post(f"/api/tests/{test['public_id']}/start", json={})).json()
        assert opened['document']['questions'][0]['text'] == '1-savol'
        submitted = await client.post(f"/api/tests/{test['public_id']}/submit", json={'answers': {'1': 'A'}})
        assert submitted.status == 200
        assert 'score' not in await submitted.json()
        results = await (await client.get('/api/catalog?scope=results')).json()
        assert results['items'][0]['assessment_kind'] == 'answer_key'
        assert (await client.get(f'/api/teacher/tests/{tid}/results')).status == 404
        assert (await client.post(f'/api/teacher/tests/{tid}/finish', json={})).status == 404
        client.session.cookie_jar.update_cookies({'ayam_session': make_session(dict(id=111))})
        assert (await client.post(f'/api/teacher/tests/{tid}/finish', json={})).status == 200
        assert (await client.get(f'/api/teacher/tests/{tid}/report')).status == 200
    finally:
        await client.close()


def draft_data():
    return dict(title='', visibility='unlisted', request_key=uuid.uuid4().hex,
                paste_text='A\nB\nC', paste_start='1',
                rows=[dict(kind='choice', answer='', optionCount=4, accepted='', a='', b='') for _ in range(5)])


@pytest.mark.asyncio
async def test_teacher_key_draft_survives_reopen_conflicts_and_atomic_publication(platform_db):
    from services.answer_key_service import load_key_draft, save_key_draft
    assert await load_key_draft(111) == dict(revision=0, draft=None)
    draft = dict(draft_data(), price_uzs=0)
    assert await save_key_draft(111, draft, 0) == dict(revision=1)
    await init_db()
    assert (await load_key_draft(111))['draft'] == draft
    assert await load_key_draft(222) == dict(revision=0, draft=None)
    # A dropped response retries safely. Two distinct edits cannot overwrite each other.
    assert await save_key_draft(111, draft, 0) == dict(revision=1)
    changed = dict(draft, title='Saqlangan kalit')
    races = await asyncio.gather(save_key_draft(111, changed, 1), save_key_draft(111, dict(draft, title='Boshqa oyna'), 1), return_exceptions=True)
    assert sum(isinstance(result, platform.PlatformError) and result.status == 409 for result in races) == 1
    assert (await load_key_draft(111))['revision'] == 2
    payload = key_data()
    with pytest.raises(platform.PlatformError):
        await create_answer_key(111, payload, draft['request_key'], 1)
    tid = await create_answer_key(111, payload, draft['request_key'], 2)
    assert await load_key_draft(111) == dict(revision=3, draft=None)
    assert await create_answer_key(111, payload, draft['request_key'], 2) == tid
    # An old tab cannot resurrect a published draft (revision is retained as a tombstone).
    with pytest.raises(platform.PlatformError):
        await save_key_draft(111, draft, 2)
    assert await save_key_draft(111, draft_data(), 3) == dict(revision=4)
    for invalid in (-1, True, '4'):
        with pytest.raises(platform.PlatformError):
            await save_key_draft(111, draft, invalid)


@pytest.mark.asyncio
async def test_teacher_draft_http_identity_csrf_and_invalid_data(platform_db):
    client = TestClient(TestServer(create_web_app()))
    await client.start_server()
    try:
        assert (await client.get('/api/teacher/answer-key-draft')).status == 401
        client.session.cookie_jar.update_cookies({'ayam_session': make_session(dict(id=111))})
        draft = dict(draft_data(), price_uzs=0)
        assert (await client.put('/api/teacher/answer-key-draft', json=dict(draft=draft, revision=0), headers={'Origin': 'https://attacker.invalid'})).status == 403
        assert (await client.put('/api/teacher/answer-key-draft', json=dict(draft=dict(draft, rows=[]), revision=0))).status == 400
        assert (await client.put('/api/teacher/answer-key-draft', json=dict(draft=draft, revision=0))).status == 200
        assert (await (await client.get('/api/teacher/answer-key-draft')).json())['draft'] == draft
        client.session.cookie_jar.update_cookies({'ayam_session': make_session(dict(id=222))})
        assert await (await client.get('/api/teacher/answer-key-draft')).json() == dict(revision=0, draft=None)
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_explicit_alternatives_match_each_variant_and_preserve_literal_punctuation(platform_db):
    data = key_data()
    data['questions'][3]['accepted_answers'] = ['ichra', 'da', 'ICHRA', '1/2', 'ega, kesim']
    data['questions'][4]['parts'][0]['accepted_answers'] = ['va', 'hamda', 'VA']
    tid = await create_answer_key(111, data, uuid.uuid4().hex)
    test = await platform.load_test((await catalog.summary(tid, 111))['public_id'])
    document = json.loads(test['document_json'])
    assert document['questions'][3]['accepted_answers'] == ['ichra', 'da', '1/2', 'ega, kesim']
    assert document['questions'][4]['parts'][0]['accepted_answers'] == ['va', 'hamda']
    cases = [('ICHRA', 'HAMDA', 1, 0.5), (' da ', 'va', 1, 0.5),
             ('1/2', 'xato', 1, 0), ('ega, kesim', 'hamda', 1, 0.5),
             ('1', 'xato', 0, 0), ('ega', 'hamda', 0, 0.5)]
    for index, (answer, part, expected, credit) in enumerate(cases):
        uid = 2000 + index
        await platform.submit_answers(tid, dict(id=uid), {'4': answer, '5': {'a': part, 'b': ''}})
        result = await platform.submission_result(tid, uid)
        assert result['answers'][3]['credit'] == expected
        assert result['answers'][4]['credit'] == credit
        assert 'score' not in result and 'rank' not in result


@pytest.mark.asyncio
async def test_copy_published_key_to_draft_is_owner_only_and_preserves_results(platform_db):
    from services.answer_key_service import copy_key_to_draft, load_key_draft
    test = await created()
    await platform.submit_answers(test['id'], dict(id=999), {'4': 'affiks'})
    await run_test_analytics_and_scoring(test['id'], finish=True, owner_id=111)
    before = await platform.submission_result(test['id'], 999)
    with pytest.raises(platform.PlatformError):
        await copy_key_to_draft(test['id'], 222)
    assert (await load_key_draft(222))['draft'] is None
    await copy_key_to_draft(test['id'], 111)
    draft = (await load_key_draft(111))['draft']
    assert draft['rows'][3]['accepted'] == 'qo‘shimcha\naffiks'
    assert draft['rows'][4]['kind'] == 'parts' and draft['rows'][4]['a'] == 'suv'
    with pytest.raises(platform.PlatformError) as error:
        await copy_key_to_draft(test['id'], 111)
    assert error.value.status == 409
    assert (await load_key_draft(111))['draft'] == draft
    assert await platform.submission_result(test['id'], 999) == before
    assert (await platform.load_test(test['public_id']))['status'] == 'finished'


@pytest.mark.asyncio
async def test_copy_key_http_requires_owner(platform_db):
    test = await created()
    client = TestClient(TestServer(create_web_app())); await client.start_server()
    try:
        path = f"/api/teacher/tests/{test['id']}/answer-key-copy"
        assert (await client.post(path)).status == 401
        client.session.cookie_jar.update_cookies({'ayam_session': make_session(dict(id=222))})
        assert (await client.post(path)).status == 404
        client.session.cookie_jar.update_cookies({'ayam_session': make_session(dict(id=111))})
        assert (await client.post(path)).status == 200
        assert (await (await client.get('/api/teacher/answer-key-draft')).json())['draft']['title'] == test['title']
        assert (await client.post(path)).status == 409
    finally:
        await client.close()
