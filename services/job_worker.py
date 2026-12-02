"""Durable, bounded background processing for a single application instance."""

import asyncio
import html
import logging
import time

from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter

from scripts.database.db import get_db_connection
from services.ai_service import ai_evaluator
from services.import_service import process_import
from services.platform_service import one

logger = logging.getLogger(__name__)


async def recover_jobs():
    # Deployment runs one application instance; no second polling/worker replica.
    async with get_db_connection() as db:
        from services.answer_grading import seed_active_parts
        await seed_active_parts(db)
        await db.execute("UPDATE jobs SET status = 'queued' WHERE status = 'running'")
        # Expiry must survive old retry exhaustion, even if the student never returns.
        await db.execute("UPDATE jobs SET status = 'queued', attempts = 0, available_at = 0 WHERE kind = 'expire' AND status = 'failed'")
        await db.commit()


async def claim_job(*, imports=False, timers=False):
    async with get_db_connection() as db:
        await db.execute("BEGIN IMMEDIATE")
        job = await one(db, "SELECT * FROM jobs WHERE status = 'queued' AND available_at <= ? AND "
                            + ("kind = 'import'" if imports else "kind = 'expire'" if timers else "kind NOT IN ('import', 'expire')") + " ORDER BY id LIMIT 1", (time.time(),))
        if job:
            await db.execute("UPDATE jobs SET status = 'running', attempts = attempts + 1 WHERE id = ?", (job["id"],))
            job["attempts"] += 1
        await db.commit()
    return job


async def grade_answer(answer_id):
    async with get_db_connection() as db:
        answer = await one(db, "SELECT a.*, q.question_num, q.ai_instructions, q.content_json, t.document_json FROM answers a JOIN questions q ON q.id = a.question_id JOIN tests t ON t.id = q.test_id WHERE a.id = ?", (answer_id,))
    if not answer or answer["grading_status"] == "done":
        return
    import json
    content = json.loads(answer["content_json"]) if answer["content_json"] else {}
    if content.get('parts'):
        from services.answer_grading import evaluate_part, outcome, unpack_answer, initial_parts
        values = unpack_answer(content, answer['user_answer'], answer.get('answer_json'))
        if not answer['part_grades_json']:
            async with get_db_connection() as db:
                await db.execute('UPDATE answers SET part_grades_json=? WHERE id=? AND part_grades_json IS NULL', (json.dumps(initial_parts(content, values)), answer_id))
                await db.commit()
        passage = next((p for p in json.loads(answer['document_json'] or '{}').get('passages', []) if p['id'] == content.get('passage_id')), None)
        for part in content['parts']:
            async with get_db_connection() as db:
                current = await one(db, 'SELECT * FROM answers WHERE id=?', (answer_id,))
            grades = json.loads(current['part_grades_json'])
            target = next(g for g in grades if g['id'] == part['id'])
            if current['grading_status'] != 'pending' or target['correct'] is not None:
                continue
            correct, feedback = await evaluate_part(ai_evaluator, content, part['id'], values[part['id']], passage)
            async with get_db_connection() as db:
                await db.execute('BEGIN IMMEDIATE')
                current = await one(db, 'SELECT * FROM answers WHERE id=?', (answer_id,))
                grades = json.loads(current['part_grades_json'])
                target = next(g for g in grades if g['id'] == part['id'])
                if current['grading_status'] == 'pending' and target['correct'] is None:
                    target.update(correct=bool(correct), feedback=feedback)
                    full, status, credit = outcome(grades)
                    await db.execute('UPDATE answers SET part_grades_json=?,is_correct=?,grading_status=?,credit=? WHERE id=?',
                        (json.dumps(grades), full, status, credit, answer_id))
                    await db.execute('''UPDATE submissions SET total_correct=(SELECT COUNT(*) FROM answers WHERE submission_id=? AND is_correct=1),
                        raw_credit=(SELECT SUM(COALESCE(credit,0)) FROM answers WHERE submission_id=?) WHERE id=?''', (answer['submission_id'], answer['submission_id'], answer['submission_id']))
                await db.commit()
        return
    rubric = answer["ai_instructions"] or ""
    if content:
        rubric = "Savol: " + content["text"] + "\nQismlar: " + json.dumps(content.get("parts", []), ensure_ascii=False) + "\nO'qituvchi mezoni: " + rubric
        if content.get("passage_id") and answer["document_json"]:
            document = json.loads(answer["document_json"])
            passage = next((p for p in document["passages"] if p["id"] == content["passage_id"]), None)
            if passage:
                rubric += "\nSavol uchun umumiy matn: " + passage["text"]
    correct, explanation = await ai_evaluator.evaluate_open_answer(answer["question_num"], rubric, answer["user_answer"])
    async with get_db_connection() as db:
        await db.execute("BEGIN IMMEDIATE")
        # A teacher override during the network call takes precedence.
        await db.execute("UPDATE answers SET is_correct = ?, credit=?, ai_feedback = ?, grading_status = 'done' WHERE id = ? AND grading_status = 'pending'", (int(correct), float(correct), explanation, answer_id))
        await db.execute("UPDATE submissions SET total_correct = (SELECT COUNT(*) FROM answers WHERE submission_id = ? AND is_correct = 1), raw_credit = (SELECT SUM(COALESCE(credit,is_correct,0)) FROM answers WHERE submission_id = ?) WHERE id = ?", (answer["submission_id"], answer["submission_id"], answer["submission_id"]))
        await db.commit()


async def notify(target, bot):
    if bot is None:
        return
    kind, sub_id = target.split(":", 1)
    if kind in ("import", "import_failed"):
        async with get_db_connection() as db:
            imported = await one(db, "SELECT * FROM imports WHERE id = ?", (sub_id,))
        if not imported or (kind == "import_failed" and imported["status"] != "failed"):
            return
        from keyboards.inline import get_mini_app_keyboard
        if kind == "import":
            text = f"✅ <b>{html.escape(imported['title'])}</b>\nSavollar ajratildi. Mini App'da tekshiring, javoblarni kiriting va tasdiqlang."
        else:
            text = "⚠️ Testni ajratib bo'lmadi. Mini App'da importni ochib, xatoni tekshiring va qayta urinib ko'ring."
        try:
            await bot.send_message(imported["owner_id"], text, parse_mode="HTML", reply_markup=get_mini_app_keyboard(import_id=sub_id))
        except TelegramForbiddenError:
            pass
        return
    async with get_db_connection() as db:
        sub = await one(db, "SELECT s.*, t.code, t.title, t.status, t.scoring_method FROM submissions s JOIN tests t ON t.id = s.test_id WHERE s.id = ?", (sub_id,))
    if not sub:
        return
    if kind == "final":
        if sub["scoring_method"] == "rasch_v1":
            outcome = (f"⭐ Mashq natijasi: {sub['total_score']} T-ball\n🏆 O'rin: {sub['rank']}\n"
                       "Rash modeli bo‘yicha taxmin. Rasmiy sertifikat bali emas."
                       if sub["total_score"] is not None else
                       "Rash bahosi uchun ma’lumot yetarli emas. To‘g‘ri javoblaringiz saqlandi.")
        else:
            outcome = f"⭐ Ball: {sub['total_score']}\n🏆 O'rin: {sub['rank']}"
        text = (f"🏁 <b>{html.escape(sub['code'])}: {html.escape(sub['title'])}</b>\n"
                f"✅ To'g'ri javoblar: {sub['total_correct']}\n"
                + outcome)
    else:
        from services.platform_service import submission_result
        result = await submission_result(sub["test_id"], sub["user_id"])
        lines = []
        for answer in result['answers']:
            credit = answer.get('credit')
            label = ('⏳ Tekshirilmoqda' if answer['correct'] is None else
                     f'◐ Qisman ({credit} / 1)' if credit is not None and 0 < credit < 1 else
                     '✅' if answer['correct'] else '❌')
            parts = ' · '.join(f"{p['id']}) " + ('⏳' if p['correct'] is None else '✅' if p['correct'] else '❌') for p in answer.get('parts', []))
            lines.append(f"{answer['number']}. {label}" + (f" — {parts}" if parts else ''))
        text = f"✅ <b>{html.escape(sub['code'])}: javoblaringiz qabul qilindi.</b>\n" + "\n".join(lines) + "\nBall va o'rin test yakunlangach e'lon qilinadi."
    try:
        await bot.send_message(sub["user_id"], text, parse_mode="HTML")
    except TelegramForbiddenError:
        # A student who blocked the bot must not block grading/finalization.
        return


async def execute_job(job, bot=None):
    try:
        if job["kind"] == "import":
            await process_import(job["target"])
        elif job["kind"] == "expire":
            from services.timer_service import expire_attempt
            test_id, user_id = map(int, job["target"].split(":"))
            retry_at = await expire_attempt(test_id, user_id)
            if retry_at is not None:
                # Clock adjustment between claiming and executing must not lose expiry.
                async with get_db_connection() as db:
                    await db.execute("UPDATE jobs SET status = 'queued', available_at = ? WHERE id = ?", (retry_at, job["id"]))
                    await db.commit()
                return
        elif job["kind"] == "grade":
            await grade_answer(int(job["target"]))
        elif job["kind"] == "practice_grade":
            from services.practice_service import grade_check
            await grade_check(int(job["target"]))
        elif job["kind"] == "notify":
            await notify(job["target"], bot)
        async with get_db_connection() as db:
            await db.execute("UPDATE jobs SET status = 'done', error = NULL WHERE id = ?", (job["id"],))
            if job["kind"] == "grade":
                answer = await one(db, "SELECT submission_id FROM answers WHERE id = ?", (job["target"],))
                if answer and not await one(db, "SELECT id FROM answers WHERE submission_id = ? AND grading_status != 'done' LIMIT 1", (answer["submission_id"],)):
                    await db.execute("INSERT OR IGNORE INTO jobs(kind, target) VALUES ('notify', ?)", (f"feedback:{answer['submission_id']}",))
            await db.commit()
    except asyncio.CancelledError:
        raise  # Startup recovers the claimed job.
    except Exception as error:
        from services.deepseek_client import AIUnavailable
        from services.platform_service import PlatformError
        message = str(error)[:500] if isinstance(error, (AIUnavailable, PlatformError)) else "Amal bajarilmadi. Qayta urinib ko'ring yoki administratorga murojaat qiling."
        logger.warning("Job %s (%s) failed: %s", job["id"], job["kind"], type(error).__name__)
        rate_limited = isinstance(error, TelegramRetryAfter)
        failed = job["attempts"] >= 3 and not rate_limited and job["kind"] != "expire"
        delay = error.retry_after + 1 if rate_limited else min(300, 10 ** min(job["attempts"], 3))
        async with get_db_connection() as db:
            await db.execute("UPDATE jobs SET status = ?, error = ?, available_at = ? WHERE id = ? AND status != 'done'",
                             ("failed" if failed else "queued", message, time.time() + delay, job["id"]))
            if job["kind"] == "import":
                await db.execute("UPDATE imports SET status = ?, error = ? WHERE id = ?", ("failed" if failed else "queued", message, job["target"]))
                if failed:
                    await db.execute("INSERT OR IGNORE INTO jobs(kind, target) SELECT 'notify', ? WHERE EXISTS (SELECT 1 FROM telegram_uploads WHERE import_id = ?)", (f"import_failed:{job['target']}", job["target"]))
            await db.commit()


async def worker_loop(bot=None, *, imports=False, timers=False):
    while True:
        try:
            job = await claim_job(imports=imports, timers=timers)
            if job:
                await execute_job(job, bot)
            else:
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Background worker iteration failed")
            await asyncio.sleep(3)
