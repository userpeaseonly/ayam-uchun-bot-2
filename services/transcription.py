"""Conservative OCR diagnostics: repair only source-supported character damage.

Never spell-check language exam text: deliberate errors are assessment content.
"""

import re

APOSTROPHES = str.maketrans({'‘': "'", '’': "'", 'ʻ': "'", 'ʼ': "'", '`': "'", '´': "'"})
BROKEN = re.compile(r'\b[A-Za-zÀ-ž]*(?:[oOgG]_|[“”„"])[A-Za-zÀ-ž_“”„"]+\b')


def repair_text(text, native):
    canonical = native.translate(APOSTROPHES).casefold()
    changes = []
    def replace(match):
        token = match[0]
        # Interpret only apostrophe-like underscores after o/g, never blanks,
        # arbitrary math underscores, word endings or spelling differences.
        fixed = re.sub(r'(?<=[oOgG])_(?=[A-Za-zÀ-ž])', '‘', token)
        fixed = re.sub(r'(?<=[A-Za-zÀ-ž])[“”„"](?=[A-Za-zÀ-ž])', '‘', fixed)
        candidate = fixed.translate(APOSTROPHES).casefold()
        original = token.casefold()
        if fixed != token and not any(c in fixed for c in '_“”„"') and re.search(r'(?<!\w)' + re.escape(candidate) + r'(?!\w)', canonical) and not re.search(r'(?<!\w)' + re.escape(original) + r'(?!\w)', canonical):
            changes.append(f'{token} → {fixed}')
            return fixed
        return token
    return BROKEN.sub(replace, text), changes


def check_transcription(document, pages):
    """Apply to fresh or cached extraction, with scoped native-text evidence."""
    for item in [*document.passages, *document.questions]:
        source = '\n'.join(p.get('text_content') or '' for p in pages if not item.source_pages or p['page'] in item.source_pages)
        changes, suspicious = [], False
        def field(obj, name):
            nonlocal suspicious
            value, fixes = repair_text(getattr(obj, name), source)
            setattr(obj, name, value)
            changes.extend(fixes)
            suspicious |= bool(BROKEN.search(value) or '\ufffd' in value)
        field(item, 'text')
        for option in getattr(item, 'options', []):
            field(option, 'text')
        for part in getattr(item, 'parts', []):
            field(part, 'prompt')
        notes = []
        if changes:
            notes.append('Manba matni bilan tasdiqlangan belgi tuzatildi: ' + '; '.join(dict.fromkeys(changes))[:500])
        if suspicious:
            notes.append('Ajratilgan matnda shubhali belgi bor. Asl sahifadagi apostrof va so‘zlarni tekshiring; imlo xatosi ataylab berilgan bo‘lishi mumkin.')
        target = item.warnings if hasattr(item, 'warnings') else document.warnings
        for note in notes:
            if note not in target:
                target.append(note)
        del target[30 if hasattr(item, 'warnings') else 100:]
    return document
