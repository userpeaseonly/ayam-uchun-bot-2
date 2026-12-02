import pytest

from services.test_document import TestDocument as Document
from services.transcription import check_transcription, repair_text


@pytest.mark.parametrize('native', ["qo‘shimcha qo‘llash bog‘liq", "qoʻshimcha qoʻllash bogʻliq", "qo'shimcha qo'llash bog'liq"])
def test_source_backed_apostrophe_repair_without_spelling_correction(native):
    text = 'Qaysi qo_shimcha qo_llash bilan bog_liq? Azalda insoniyat kulrangli.'
    repaired, changes = repair_text(text, native)
    assert repaired == 'Qaysi qo‘shimcha qo‘llash bilan bog‘liq? Azalda insoniyat kulrangli.'
    assert len(changes) == 3


@pytest.mark.parametrize('text,native', [('o_index = 4; g_n = 5; ______', ''),
    ('qo_shimcha', 'qo_shimcha qo‘shimcha'), ('qo_shimcha', ''),
    ('noto‘g‘ri qo‘shimcha', 'to‘g‘ri qo‘shimcha'), ('g_1', 'g‘1')])
def test_no_guessing_blanks_math_intentional_errors_or_photos(text, native):
    assert repair_text(text, native) == (text, [])


def test_transcription_checks_passages_options_and_parts_with_page_scoping():
    doc = Document.model_validate({'title': 'Ona tili', 'passages': [{'id': 'p', 'text': 'bog_liq', 'source_pages': [1]}],
        'questions': [{'number': 1, 'kind': 'choice', 'text': 'qo_shimcha', 'source_pages': [2],
                       'options': [{'label': 'A', 'text': 'qo_llash'}, {'label': 'B', 'text': 'o_index'}]},
                      {'number': 2, 'kind': 'open', 'text': 'Izoh', 'source_pages': [1], 'parts': [{'id': 'a', 'prompt': 'qo_llash'}]},
                      {'number': 3, 'kind': 'open', 'text': 'qo_shimcha \ufffd', 'source_pages': [3]}]})
    pages = [{'page': 1, 'text_content': 'bog‘liq qo‘llash'}, {'page': 2, 'text_content': 'qo‘shimcha qo‘llash'}, {'page': 3, 'text_content': ''}]
    checked = check_transcription(doc, pages)
    assert checked.passages[0].text == 'bog‘liq'
    assert checked.questions[0].text == 'qo‘shimcha'
    assert checked.questions[0].options[0].text == 'qo‘llash'
    assert checked.questions[0].options[1].text == 'o_index'
    assert checked.questions[1].parts[0].prompt == 'qo‘llash'
    assert checked.questions[2].text == 'qo_shimcha \ufffd'  # Never borrow evidence from another page.
    assert 'shubhali' in checked.questions[2].warnings[0]
    old = checked.model_dump()
    assert check_transcription(checked, pages).model_dump() == old


@pytest.mark.asyncio
async def test_fresh_and_resumed_imports_repair_text_and_never_trust_ai_part_keys(platform_db, monkeypatch):
    import json
    from unittest.mock import AsyncMock
    from services import import_service, platform_service as platform
    from scripts.database.db import get_db_connection
    from test_mini_app import document_data
    from PIL import Image
    document = document_data()
    document['questions'][0].update(text='Qaysi qo_shimcha qo_llash bilan bog_liq?', source_pages=[1])
    document['questions'][-1]['parts'][0].update(rubric='AI invented key', accepted_answers=['AI invented answer'])
    root = platform_db / 'media'; root.mkdir(exist_ok=True)
    filename = 'd' * 32 + '.jpg'
    Image.new('RGB', (20, 20), 'white').save(root / filename)
    pages = [{'page': 1, 'filename': filename, 'text_content': 'qo‘shimcha qo‘llash bog‘liq'}]
    complete = AsyncMock(return_value=(document, {}))
    monkeypatch.setattr(import_service, 'complete_json', complete)
    monkeypatch.setattr(import_service, 'prepare_pages', AsyncMock(return_value=pages))
    iid = await platform.create_import(111, 'Test', [])
    await import_service.process_import(iid)
    result = await platform.get_import(iid, 111)
    first = result['document']
    assert first['questions'][0]['text'] == 'Qaysi qo‘shimcha qo‘llash bilan bog‘liq?'
    assert first['questions'][0]['warnings']
    assert all(not p['rubric'] and not p['accepted_answers'] for p in first['questions'][-1]['parts'])
    await import_service.process_import(iid)
    assert (await platform.get_import(iid, 111))['document'] == first
    complete.assert_awaited_once()
    # The repair is persisted in the reviewed document, not only a display filter.
    async with get_db_connection() as db:
        stored = await platform.one(db, 'SELECT document_json FROM imports WHERE id=?', (iid,))
    assert json.loads(stored['document_json']) == first


from test_mini_app import platform_db


@pytest.mark.parametrize('quote', ['“', '”', '„', '"'])
def test_double_quote_inside_a_word_requires_source_apostrophe_evidence(quote):
    text = f'ma{quote}naviy ta{quote}lim'
    assert repair_text(text, 'ma’naviy ta’lim')[0] == 'ma‘naviy ta‘lim'
    assert repair_text(text, '') == (text, [])
    assert repair_text('"kitob"', '"kitob"') == ('"kitob"', [])
