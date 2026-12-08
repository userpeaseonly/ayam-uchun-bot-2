"""Paper-test answer keys use the existing immutable sessions and Rasch pipeline."""

import hashlib
import json
import uuid
from typing import Literal

from pydantic import Field, field_validator

from scripts.database.db import get_db_connection
from services.platform_service import PlatformError, one
from services.test_document import ContentModel, TestDocument, Question, Option, Part, normalize_answer


class KeyPart(ContentModel):
    id: Literal['a', 'b']
    accepted_answers: list[str] = Field(min_length=1, max_length=50)

    @field_validator('accepted_answers')
    @classmethod
    def valid_answers(cls, values):
        if any(not value.strip() or len(value) > 1000 for value in values):
            raise ValueError('Har bir qabul qilinadigan javob 1–1000 belgidan iborat bo‘lsin.')
        result, seen = [], set()
        for value in values:
            value = value.strip()
            normalized = normalize_answer(value)
            if normalized not in seen:
                result.append(value)
                seen.add(normalized)
        return result


class KeyQuestion(ContentModel):
    number: int = Field(ge=1, le=44, strict=True)
    kind: Literal['choice', 'open', 'parts'] = 'choice'
    answer: str = Field(default='', max_length=1)
    option_count: int = Field(default=4, ge=2, le=6, strict=True)
    accepted_answers: list[str] = Field(default_factory=list, max_length=50)
    parts: list[KeyPart] = Field(default_factory=list, max_length=2)

    @field_validator('accepted_answers')
    @classmethod
    def valid_answers(cls, values):
        return KeyPart.valid_answers(values)


class AnswerKey(ContentModel):
    title: str = Field(min_length=1, max_length=300)
    visibility: Literal['public', 'unlisted'] = 'public'
    price_uzs: int = Field(default=0, ge=0, le=100_000_000, strict=True)
    questions: list[KeyQuestion] = Field(min_length=5, max_length=44)

    def document(self):
        questions = []
        for key in self.questions:
            common = dict(number=key.number, text=f'{key.number}-savol', reviewed=True)
            if key.kind == 'choice':
                labels = 'ABCDEF'[:key.option_count]
                answer = key.answer.strip().upper()
                if answer not in labels or key.accepted_answers or key.parts:
                    raise PlatformError(f'{key.number}-savolning to‘g‘ri variantini tanlang.')
                questions.append(Question(**common, kind='choice', answer=answer,
                    options=[Option(label=label, text=label) for label in labels]))
            elif key.kind == 'open':
                if not key.accepted_answers or key.answer or key.parts:
                    raise PlatformError(f'{key.number}-savol uchun qabul qilinadigan javoblarni kiriting.')
                questions.append(Question(**common, kind='open', accepted_answers=key.accepted_answers))
            else:
                if sorted(p.id for p in key.parts) != ['a', 'b'] or key.answer or key.accepted_answers:
                    raise PlatformError(f'{key.number}-savolning a va b javoblarini alohida kiriting.')
                questions.append(Question(**common, kind='open', parts=[Part(id=p.id, prompt=f'{p.id}) javob', accepted_answers=p.accepted_answers)
                    for p in sorted(key.parts, key=lambda p: p.id)]))
        document = TestDocument(title=self.title.strip(), questions=questions)
        errors = document.publication_errors()
        if errors:
            raise PlatformError('\n'.join(errors))
        return document


class DraftRow(ContentModel):
    kind: Literal['choice', 'open', 'parts'] = 'choice'
    answer: str = Field(default='', max_length=1)
    optionCount: int = Field(default=4, ge=2, le=6, strict=True)
    accepted: str = Field(default='', max_length=50000)
    a: str = Field(default='', max_length=50000)
    b: str = Field(default='', max_length=50000)


class KeyDraft(ContentModel):
    title: str = Field(default='', max_length=300)
    visibility: Literal['public', 'unlisted'] = 'public'
    price_uzs: int = Field(default=0, ge=0, le=100_000_000, strict=True)
    rows: list[DraftRow] = Field(min_length=5, max_length=44)
    request_key: str = Field(pattern=r'^[a-f0-9]{32}$')
    paste_text: str = Field(default='', max_length=100000)
    paste_start: str = Field(default='', max_length=10)


async def load_key_draft(owner_id):
    async with get_db_connection() as db:
        row = await one(db, 'SELECT * FROM teacher_key_drafts WHERE owner_id=?', (owner_id,))
    return dict(revision=row['revision'] if row else 0,
                draft=json.loads(row['payload_json']) if row and row['payload_json'] else None)


async def save_key_draft(owner_id, payload, revision):
    if type(revision) is not int or revision < 0:
        raise PlatformError('Qoralama versiyasi noto‘g‘ri.')
    draft = KeyDraft.model_validate(payload)
    serialized = draft.model_dump_json()
    async with get_db_connection() as db:
        await db.execute('BEGIN IMMEDIATE')
        row = await one(db, 'SELECT * FROM teacher_key_drafts WHERE owner_id=?', (owner_id,))
        current = row['revision'] if row else 0
        if current != revision:
            # A lost response can be retried safely, without replacing newer work.
            if row and row['payload_json'] == serialized:
                return dict(revision=current)
            raise PlatformError('Qoralama boshqa oynada o‘zgargan. Uni qayta oching; bu oynadagi javoblar saqlanmadi.', 409)
        await db.execute('''INSERT INTO teacher_key_drafts(owner_id,revision,payload_json) VALUES (?,?,?)
            ON CONFLICT(owner_id) DO UPDATE SET revision=excluded.revision,
            payload_json=excluded.payload_json,updated_at=CURRENT_TIMESTAMP''', (owner_id, current + 1, serialized))
        await db.commit()
    return dict(revision=current + 1)


async def copy_key_to_draft(test_id, owner_id):
    """Create a separate editable draft without modifying the source session."""
    from services.catalog_service import require_owner
    async with get_db_connection() as db:
        await db.execute('BEGIN IMMEDIATE')
        source = await one(db, 'SELECT * FROM tests WHERE id=?', (test_id,))
        require_owner(source, owner_id)
        if source['assessment_kind'] != 'answer_key' or not source['document_json']:
            raise PlatformError('Ushbu test javob kaliti emas.', 409)
        existing = await one(db, 'SELECT * FROM teacher_key_drafts WHERE owner_id=?', (owner_id,))
        if existing and existing['payload_json']:
            raise PlatformError('Avval mavjud javob kaliti qoralamasini tugating.', 409)
        document = TestDocument.model_validate_json(source['document_json'])
        copied = []
        for q in sorted(document.questions, key=lambda item: item.number):
            parts = {part.id: '\n'.join(part.accepted_answers) for part in q.parts}
            copied.append(dict(kind='parts' if q.parts else 'open' if q.kind == 'open' else 'choice',
                answer=q.answer or '', optionCount=len(q.options) if q.options else 4,
                accepted='\n'.join(q.accepted_answers), a=parts.get('a', ''), b=parts.get('b', '')))
        draft = KeyDraft.model_validate(dict(title=document.title, visibility=source['visibility'], price_uzs=source['price_uzs'],
            request_key=uuid.uuid4().hex, paste_text='', paste_start='', rows=copied))
        revision = (existing['revision'] if existing else 0) + 1
        await db.execute('''INSERT INTO teacher_key_drafts(owner_id,revision,payload_json) VALUES (?,?,?)
            ON CONFLICT(owner_id) DO UPDATE SET revision=excluded.revision,
            payload_json=excluded.payload_json,updated_at=CURRENT_TIMESTAMP''', (owner_id, revision, draft.model_dump_json()))
        await db.commit()
    return dict(revision=revision)


async def create_answer_key(owner_id, payload, request_key, draft_revision=None):
    if not isinstance(request_key, str) or len(request_key) != 32 or any(c not in '0123456789abcdef' for c in request_key):
        raise PlatformError('So‘rov identifikatori noto‘g‘ri.')
    parsed = AnswerKey.model_validate(payload)
    document = parsed.document()
    digest = hashlib.sha256(parsed.model_dump_json().encode()).hexdigest()
    from services.catalog_service import publisher_name, create_session
    async with get_db_connection() as db:
        await db.execute('BEGIN IMMEDIATE')
        prior = await one(db, 'SELECT * FROM answer_key_requests WHERE owner_id=? AND request_key=?', (owner_id, request_key))
        if prior:
            if prior['payload_hash'] != digest:
                raise PlatformError('Bu so‘rov boshqa javob kaliti uchun ishlatilgan. Yangidan yarating.', 409)
            return prior['test_id']
        if draft_revision is not None:
            draft = await one(db, 'SELECT * FROM teacher_key_drafts WHERE owner_id=?', (owner_id,))
            if type(draft_revision) is not int or not draft or draft['revision'] != draft_revision or not draft['payload_json'] or json.loads(draft['payload_json'])['request_key'] != request_key:
                raise PlatformError('Qoralama o‘zgargan. Nashrdan oldin uni qayta oching.', 409)
        name = await publisher_name(db, owner_id)
        serialized = document.model_dump_json()
        cursor = await db.execute("INSERT INTO test_templates(owner_id,title,document_json,assessment_kind) VALUES (?,?,?,'answer_key')",
                                  (owner_id, document.title, serialized))
        template = dict(id=cursor.lastrowid, document_json=serialized, source_import_id=None, assessment_kind='answer_key')
        test_id = await create_session(db, owner_id, template, name, parsed.visibility, '', None, parsed.price_uzs)
        await db.execute('INSERT INTO answer_key_requests VALUES (?,?,?,?)', (owner_id, request_key, digest, test_id))
        if draft_revision is not None:
            await db.execute('UPDATE teacher_key_drafts SET payload_json=NULL,revision=revision+1,updated_at=CURRENT_TIMESTAMP WHERE owner_id=?', (owner_id,))
        await db.commit()
    return test_id
