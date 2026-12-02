import json
import math
import uuid
from unittest.mock import AsyncMock

import pytest

from scripts.database.db import get_db_connection
from services import platform_service as platform, practice_service as practice
from services.answer_grading import unpack_answer
from services.deepseek_client import AIUnavailable
from services.job_worker import grade_answer, recover_jobs
from services.partial_credit import calibrate, probabilities
from services.scoring_service import run_test_analytics_and_scoring
from services.test_document import TestDocument as Document, student_document
from test_mini_app import platform_db, published_test, document_data, answers


def multipart_document():
    document = document_data()
    q = document['questions'][-1]
    q['rubric'] = ''
    q['parts'][0].update(accepted_answers=['suv', '   '])
    q['parts'][1].update(accepted_answers=['havo'])
    return document


def test_pcm_category_probabilities_and_monotonic_partial_estimates():
    # Masters PCM recurrence: P0:P1:P2 = 1:exp(theta-d1):exp(2theta-d1-d2).
    expected = [1, math.exp(.7 - .3), math.exp(1.4 - .3 + .2)]
    assert probabilities(.7, [.3, -.2]) == pytest.approx([x / sum(expected) for x in expected])
    result = calibrate([[0], [1], [2]] * 10, maxima=[2])
    assert result['converged'] and result['status'] == 'provisional'
    assert result['items'][0]['thresholds'][0] == pytest.approx(-result['items'][0]['thresholds'][1], abs=1e-5)
    persons = result['persons'][:3]
    assert persons[0]['theta'] < persons[1]['theta'] < persons[2]['theta']
    assert persons[1]['raw_credit'] == .5
    assert sum(p['score'] for p in persons) / 3 == pytest.approx(50)
    assert all(math.isfinite(x) for x in probabilities(1000, [-1000, 1000]))
    json.dumps(result, allow_nan=False)


def test_pcm_sufficiency_symmetry_sparse_categories_and_no_variation():
    matrix = [[0, 0, 1], [1, 0, 1], [0, 1, 1], [2, 1, 1], [2, 0, 1]]
    r = calibrate(matrix, maxima=[2, 1, 1])
    assert r['persons'][1]['score'] == r['persons'][2]['score']
    assert r['items'][2]['difficulty'] is None
    flipped = calibrate([[2-row[0], 1-row[1], 1-row[2]] for row in matrix], maxima=[2, 1, 1])
    assert [p['theta'] for p in flipped['persons']] == pytest.approx([-p['theta'] for p in r['persons']], abs=1e-5)
    sparse = calibrate([[0], [2]] * 10, maxima=[2])
    assert sparse['converged'] and 'sparse_categories' in sparse['warnings']
    assert calibrate([[1], [1]], maxima=[2])['status'] == 'unavailable'
    assert calibrate(matrix, maxima=[2, 1, 1], max_iterations=0)['status'] == 'unavailable'
    for invalid in ([[.5]], [[True]], [[3]], [[None]]):
        with pytest.raises(ValueError):
            calibrate(invalid, maxima=[2])


def test_part_keys_are_ready_and_never_leak_in_student_document():
    parsed = Document.model_validate(multipart_document())
    assert parsed.publication_errors() == []
    assert parsed.questions[-1].parts[0].accepted_answers == ['suv']
    safe = student_document(parsed.model_dump())['questions'][-1]['parts']
    assert safe == [{'id': 'a', 'prompt': 'Birinchi'}, {'id': 'b', 'prompt': 'Ikkinchi'}]
    assert unpack_answer({}, '', '""') == {}


@pytest.mark.asyncio
async def test_half_credit_reveal_pcm_finalization_and_frozen_history(platform_db):
    test = await published_test(multipart_document())
    for i, parts in enumerate([{'a': 'wrong', 'b': 'wrong'}, {'a': 'suv'}, {'a': 'suv', 'b': 'havo'}]):
        value = answers(); value['5'] = parts
        await platform.submit_answers(test['id'], {'id': 9001+i}, value)
    before = await platform.submission_result(test['id'], 9002)
    assert before['answers'][-1]['credit'] == .5
    assert [p['correct'] for p in before['answers'][-1]['parts']] == [True, False]
    assert 'score' not in before and 'raw_credit' not in before
    await run_test_analytics_and_scoring(test['id'], finish=True, owner_id=111)
    result = await platform.teacher_results(test['id'], 111)
    people = {s['user_id']: s for s in result['submissions']}
    assert people[9001]['total_score'] < people[9002]['total_score'] < people[9003]['total_score']
    assert people[9002]['total_correct'] == 3 and people[9002]['raw_credit'] == 3.5
    async with get_db_connection() as db:
        snapshot = json.loads((await platform.one(db, 'SELECT scoring_json FROM tests WHERE id=?', (test['id'],)))['scoring_json'])
    assert snapshot['category_maxima'] == [1, 1, 1, 1, 2]
    assert snapshot['version'] == 'rasch-pcm-map-eap-1'
    await recover_jobs()
    await run_test_analytics_and_scoring(test['id'], finish=True, owner_id=111)
    assert await platform.teacher_results(test['id'], 111) == result


@pytest.mark.asyncio
async def test_legacy_points_keep_half_credit(platform_db):
    test = await published_test(multipart_document())
    async with get_db_connection() as db:
        await db.execute("UPDATE tests SET scoring_method='legacy_tertile' WHERE id=?", (test['id'],))
        await db.commit()
    await platform.submit_answers(test['id'], {'id': 9001}, {'5': {'a': 'suv'}})
    await run_test_analytics_and_scoring(test['id'], finish=True, owner_id=111)
    async with get_db_connection() as db:
        last = await platform.one(db, 'SELECT a.* FROM answers a JOIN questions q ON q.id=a.question_id WHERE q.test_id=? AND q.question_num=5', (test['id'],))
    assert last['credit'] == .5 and last['points_awarded'] == 1.25


@pytest.mark.asyncio
async def test_per_part_ai_checkpoints_retry_and_teacher_override_race(platform_db, monkeypatch):
    from services.job_worker import ai_evaluator
    test = await published_test()
    await platform.submit_answers(test['id'], {'id': 9001}, answers())
    async with get_db_connection() as db:
        answer = await platform.one(db, "SELECT * FROM answers WHERE grading_status='pending'")
    model = AsyncMock(side_effect=[(True, 'a to‘g‘ri'), AIUnavailable('outage')])
    monkeypatch.setattr(ai_evaluator, 'evaluate_open_answer', model)
    with pytest.raises(AIUnavailable):
        await grade_answer(answer['id'])
    result = await platform.submission_result(test['id'], 9001)
    assert [p['correct'] for p in result['answers'][-1]['parts']] == [True, None]
    await recover_jobs()
    async def racing(*args):
        assert args[2] == 'havo'  # a is checkpointed and is never billed again.
        await platform.override_answer(test['id'], 111, answer['id'], False, 'Teacher a', part_id='a')
        return True, 'b to‘g‘ri'
    model.side_effect = racing
    await grade_answer(answer['id'])
    last = (await platform.submission_result(test['id'], 9001))['answers'][-1]
    assert last['credit'] == .5 and [p['correct'] for p in last['parts']] == [False, True]
    assert last['parts'][0]['feedback'] == 'Teacher a'
    assert model.await_count == 3


@pytest.mark.asyncio
async def test_practice_partial_answers_reference_privacy_and_zero_exam_side_effects(platform_db):
    test = await published_test(multipart_document())
    await practice.set_source(test['id'], 111, True)
    item = await practice.open_number(5, 9001)
    assert 'suv' not in json.dumps(item) and 'rubric' not in json.dumps(item)
    checked = await practice.check_answer(item['id'], 9001, {'a': 'suv'}, 0, uuid.uuid4().hex)
    assert checked['check']['credit'] == .5 and checked['check']['status'] == 'done'
    assert checked['solution']['parts'][1]['accepted_answers'] == ['havo']
    assert 'solution' not in await practice.question(item['id'], 9002)
    async with get_db_connection() as db:
        assert not await platform.one(db, 'SELECT id FROM submissions')


def test_pcm_fit_matches_independent_finer_quadrature_likelihood_gradient():
    # Independent marginal log-likelihood, with finer integration (1/16),
    # including the disclosed N(0,3) step prior. No estimator internals reused.
    matrix = [[0,0]]*6 + [[0,1]]*2 + [[1,0]]*3 + [[1,1]]*4 + [[2,0]]*2 + [[2,1]]*8
    result = calibrate(matrix, maxima=[2,1])
    params = [*result['items'][0]['thresholds'], *result['items'][1]['thresholds']]
    nodes = [-7 + i/16 for i in range(225)]
    weights = [math.exp(-t*t/2) for t in nodes]
    def objective(v):
        total = 0
        for a, b in matrix:
            terms = []
            for t, w in zip(nodes, weights):
                pcm = [1, math.exp(t-v[0]), math.exp(2*t-v[0]-v[1])]
                binary = [1, math.exp(t-v[2])]
                terms.append(w * pcm[a]/sum(pcm) * binary[b]/sum(binary))
            total += math.log(sum(terms)/sum(weights))
        return total - sum(x*x for x in v)/18
    for index in range(len(params)):
        plus, minus = params[:], params[:]
        plus[index] += 1e-4; minus[index] -= 1e-4
        assert abs((objective(plus) - objective(minus)) / 2e-4) < 1e-4
