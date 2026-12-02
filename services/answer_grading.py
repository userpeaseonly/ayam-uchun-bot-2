"""Per-part grading shared by timed exams, practice and teacher overrides."""

import json
import re
from services.test_document import normalize_answer


def unpack_answer(content, text, encoded=None):
    if encoded:
        value = json.loads(encoded)
        return value if isinstance(value, dict) else {}
    # Compatibility with historical submissions formatted as a) ...\nb) ... .
    parts = {p['id']: '' for p in content.get('parts', [])}
    current = None
    for line in text.splitlines():
        match = re.match(r'^([a-z])\)\s?(.*)', line)
        if match and match[1] in parts:
            current = match[1]
            parts[current] = match[2]
        elif current:
            parts[current] += '\n' + line
    return parts


def initial_parts(content, values):
    grades = []
    for part in content.get('parts', []):
        value = values.get(part['id'], '').strip()
        accepted = part.get('accepted_answers', [])
        if not value:
            correct, feedback = False, 'Javob berilmagan.'
        elif accepted and normalize_answer(value) in {normalize_answer(a) for a in accepted}:
            correct, feedback = True, 'To‘g‘ri javob.'
        elif not part.get('rubric') and not content.get('rubric'):
            correct, feedback = False, 'Javob mezonga mos emas.'
        else:
            correct, feedback = None, ''
        grades.append({'id': part['id'], 'correct': correct, 'feedback': feedback})
    return grades


def outcome(grades):
    settled = all(g['correct'] is not None for g in grades)
    credit = sum(g['correct'] is True for g in grades) / len(grades) if settled else None
    return int(settled and credit == 1), 'done' if settled else 'pending', credit


async def evaluate_part(evaluator, content, part_id, value, passage=None):
    part = next(p for p in content['parts'] if p['id'] == part_id)
    rubric = (f"Savol: {content['text']}\nTekshirilayotgan qism: {part_id}) {part['prompt']}\n"
              f"Qism mezoni: {part.get('rubric', '')}\nUmumiy mezon: {content.get('rubric', '')}\n"
              "Faqat tekshirilayotgan qismning javobini baholang. Boshqa qismlarning natijasi yoki "
              "bo‘shligi bu qism bahosiga ta’sir qilmasin. Har bir qism mustaqil baholanadi.")
    if passage:
        rubric += '\nSavol uchun umumiy matn: ' + passage['text']
    return await evaluator.evaluate_open_answer(content['number'], rubric, value)


async def seed_active_parts(db):
    """Upgrade active multipart answers once; finalized results remain frozen."""
    from services.platform_service import rows
    records = await rows(db, '''SELECT a.*,q.content_json FROM answers a JOIN questions q ON q.id=a.question_id
        JOIN tests t ON t.id=q.test_id WHERE t.status='active' AND a.part_grades_json IS NULL AND q.content_json IS NOT NULL''')
    updates, jobs = [], []
    for record in records:
        content = json.loads(record['content_json'])
        if not content.get('parts'):
            continue
        value = unpack_answer(content, record['user_answer'], record['answer_json'])
        grades = initial_parts(content, value)
        correct, status, credit = outcome(grades)
        updates.append((json.dumps(value), json.dumps(grades), correct, status, credit, record['id']))
        if status == 'pending':
            jobs.append((str(record['id']),))
    await db.executemany('UPDATE answers SET answer_json=?,part_grades_json=?,is_correct=?,grading_status=?,credit=? WHERE id=?', updates)
    await db.executemany("INSERT INTO jobs(kind,target) VALUES ('grade',?) ON CONFLICT(kind,target) DO UPDATE SET status='queued',attempts=0,available_at=0,error=NULL", jobs)
    if updates:
        await db.execute('''UPDATE submissions SET total_correct=(SELECT COUNT(*) FROM answers WHERE submission_id=submissions.id AND is_correct=1),
            raw_credit=(SELECT SUM(COALESCE(credit,0)) FROM answers WHERE submission_id=submissions.id)
            WHERE test_id IN (SELECT id FROM tests WHERE status='active')''')
