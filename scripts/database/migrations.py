"""Additive, transactional migrations preserve existing bot assessments."""

MIGRATIONS = [
    [
        "ALTER TABLE tests ADD COLUMN document_json TEXT",
        "ALTER TABLE tests ADD COLUMN source_import_id TEXT",
        "ALTER TABLE questions ADD COLUMN content_json TEXT",
        "ALTER TABLE answers ADD COLUMN grading_status TEXT NOT NULL DEFAULT 'done'",
        """CREATE TABLE imports (
            id TEXT PRIMARY KEY, owner_id INTEGER NOT NULL, title TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued', progress INTEGER NOT NULL DEFAULT 0,
            document_json TEXT, error TEXT, revision INTEGER NOT NULL DEFAULT 0,
            published_test_id INTEGER REFERENCES tests(id),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE assets (
            id TEXT PRIMARY KEY, import_id TEXT NOT NULL REFERENCES imports(id),
            kind TEXT NOT NULL, filename TEXT NOT NULL, mime TEXT NOT NULL,
            page INTEGER, text_content TEXT, original_name TEXT
        )""",
        """CREATE TABLE jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
            target TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
            attempts INTEGER NOT NULL DEFAULT 0, available_at REAL NOT NULL DEFAULT 0,
            error TEXT, UNIQUE(kind, target)
        )""",
        "CREATE INDEX idx_jobs_ready ON jobs(status, available_at)",
        "CREATE INDEX idx_assets_import ON assets(import_id, kind, page)",
        """CREATE TABLE answer_drafts (
            test_id INTEGER NOT NULL REFERENCES tests(id), user_id INTEGER NOT NULL,
            answers_json TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(test_id, user_id)
        )""",
        """CREATE TABLE import_chunks (
            import_id TEXT NOT NULL REFERENCES imports(id), chunk INTEGER NOT NULL,
            result_json TEXT NOT NULL, PRIMARY KEY(import_id, chunk)
        )""",
    ],
    [
        "ALTER TABLE assets ADD COLUMN source_size INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE assets ADD COLUMN source_order INTEGER",
        """CREATE TABLE telegram_uploads (
            chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL,
            owner_id INTEGER NOT NULL, import_id TEXT NOT NULL REFERENCES imports(id),
            PRIMARY KEY(chat_id, message_id)
        )""",
        """CREATE TABLE telegram_collections (
            chat_id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL,
            import_id TEXT NOT NULL UNIQUE REFERENCES imports(id)
        )""",
    ],
    [
        """CREATE TABLE profiles (
            user_id INTEGER PRIMARY KEY, full_name TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE test_templates (
            id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL,
            title TEXT NOT NULL, document_json TEXT NOT NULL,
            source_import_id TEXT, price_uzs INTEGER NOT NULL DEFAULT 5000 CHECK(price_uzs >= 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        "ALTER TABLE tests ADD COLUMN template_id INTEGER REFERENCES test_templates(id)",
        "ALTER TABLE tests ADD COLUMN public_id TEXT",
        "ALTER TABLE tests ADD COLUMN visibility TEXT NOT NULL DEFAULT 'unlisted' CHECK(visibility IN ('public', 'unlisted'))",
        "ALTER TABLE tests ADD COLUMN subject TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE tests ADD COLUMN publisher_name TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE imports ADD COLUMN visibility TEXT NOT NULL DEFAULT 'public' CHECK(visibility IN ('public', 'unlisted'))",
        "ALTER TABLE imports ADD COLUMN subject TEXT NOT NULL DEFAULT ''",
        "INSERT INTO test_templates(id, owner_id, title, document_json, source_import_id) SELECT id, created_by, title, document_json, source_import_id FROM tests WHERE document_json IS NOT NULL",
        "UPDATE tests SET template_id = id WHERE document_json IS NOT NULL",
        "UPDATE tests SET public_id = lower(hex(randomblob(16)))",
        "CREATE UNIQUE INDEX idx_test_public_id ON tests(public_id)",
        "CREATE INDEX idx_test_catalog ON tests(visibility, status, id)",
        "CREATE INDEX idx_test_owner ON tests(created_by, id)",
        "CREATE INDEX idx_submissions_user ON submissions(user_id, test_id)",
        "CREATE INDEX idx_drafts_user ON answer_drafts(user_id, test_id)",
        """CREATE TABLE session_requests (
            owner_id INTEGER NOT NULL, request_key TEXT NOT NULL,
            test_id INTEGER NOT NULL REFERENCES tests(id),
            PRIMARY KEY(owner_id, request_key)
        )""",
    ],
    [
        "ALTER TABLE imports ADD COLUMN duration_minutes INTEGER CHECK(duration_minutes BETWEEN 1 AND 1440)",
        "ALTER TABLE tests ADD COLUMN duration_minutes INTEGER CHECK(duration_minutes BETWEEN 1 AND 1440)",
        "ALTER TABLE submissions ADD COLUMN auto_submitted INTEGER NOT NULL DEFAULT 0",
        """CREATE TABLE timed_attempts (
            test_id INTEGER NOT NULL REFERENCES tests(id), user_id INTEGER NOT NULL,
            started_at REAL NOT NULL, deadline_at REAL,
            first_name TEXT, last_name TEXT, username TEXT,
            PRIMARY KEY(test_id, user_id)
        )""",
        "CREATE INDEX idx_attempt_deadline ON timed_attempts(deadline_at)",
    ],
    [
        """CREATE TABLE payment_orders (
            id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, bot_id INTEGER NOT NULL,
            environment TEXT NOT NULL CHECK(environment IN ('test','live')),
            request_key TEXT NOT NULL, purpose TEXT NOT NULL,
            amount INTEGER NOT NULL CHECK(amount > 0), currency TEXT NOT NULL CHECK(currency='XTR'),
            status TEXT NOT NULL DEFAULT 'created' CHECK(status IN ('created','invoice_ready','invoice_failed','checkout','paid','refund_pending','refunded')),
            terms_version TEXT NOT NULL, accepted_at REAL NOT NULL,
            created_at REAL NOT NULL, expires_at REAL NOT NULL, invoice_url TEXT,
            pre_checkout_id TEXT, charge_id TEXT,
            UNIQUE(user_id,bot_id,environment,request_key), UNIQUE(bot_id,environment,charge_id)
        )""",
        "CREATE INDEX idx_payment_owner ON payment_orders(user_id,bot_id,environment,created_at)",
        """CREATE TABLE star_receipts (
            charge_id TEXT NOT NULL, bot_id INTEGER NOT NULL, environment TEXT NOT NULL,
            order_id TEXT REFERENCES payment_orders(id), user_id INTEGER NOT NULL,
            payload TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount > 0),
            status TEXT NOT NULL CHECK(status IN ('paid','refund_pending','refunded')),
            issue TEXT, received_at REAL NOT NULL, refunded_at REAL,
            refund_attempts INTEGER NOT NULL DEFAULT 0, next_refund_at REAL NOT NULL DEFAULT 0,
            PRIMARY KEY(bot_id,environment,charge_id)
        )""",
        "CREATE INDEX idx_star_refunds ON star_receipts(bot_id,environment,status,next_refund_at)",
    ],
    [
        """CREATE TABLE browser_logins (
            id TEXT PRIMARY KEY, poll_hash TEXT NOT NULL, expires_at REAL NOT NULL,
            code TEXT NOT NULL, identity_json TEXT, consumed INTEGER NOT NULL DEFAULT 0
        )""",
        "CREATE INDEX idx_browser_login_expiry ON browser_logins(expires_at)",
        """CREATE TABLE web_payment_orders (
            id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, bot_id INTEGER NOT NULL,
            provider TEXT NOT NULL CHECK(provider IN ('click','payme')),
            environment TEXT NOT NULL CHECK(environment IN ('test','live')),
            merchant TEXT NOT NULL, request_key TEXT NOT NULL,
            purpose TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount>0),
            status TEXT NOT NULL DEFAULT 'created' CHECK(status IN ('created','pending','paid','cancelled','refunded')),
            terms_version TEXT NOT NULL, accepted_at INTEGER NOT NULL,
            created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
            UNIQUE(user_id,bot_id,provider,environment,merchant,request_key)
        )""",
        "CREATE INDEX idx_web_payment_owner ON web_payment_orders(user_id,bot_id,created_at)",
        """CREATE TABLE provider_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT NOT NULL REFERENCES web_payment_orders(id),
            provider TEXT NOT NULL, environment TEXT NOT NULL, bot_id INTEGER NOT NULL,
            merchant TEXT NOT NULL, external_id TEXT NOT NULL,
            provider_time INTEGER NOT NULL, create_time INTEGER NOT NULL,
            perform_time INTEGER NOT NULL DEFAULT 0, cancel_time INTEGER NOT NULL DEFAULT 0,
            state INTEGER NOT NULL CHECK(state IN (1,2,-1,-2)), reason INTEGER,
            UNIQUE(provider,environment,bot_id,merchant,external_id)
        )""",
        "CREATE UNIQUE INDEX idx_one_active_payment ON provider_transactions(order_id) WHERE state IN (1,2)",
        """CREATE TABLE payment_fiscal_data (
            transaction_id INTEGER NOT NULL REFERENCES provider_transactions(id),
            kind TEXT NOT NULL, data_json TEXT NOT NULL,
            PRIMARY KEY(transaction_id,kind)
        )""",
    ],
    [
        # Existing assessments keep their original scoring contract. Only new
        # creation paths explicitly opt into Rasch; never rescore old results.
        "ALTER TABLE tests ADD COLUMN scoring_method TEXT NOT NULL DEFAULT 'legacy_tertile' CHECK(scoring_method IN ('legacy_tertile','rasch_v1'))",
        "ALTER TABLE tests ADD COLUMN scoring_json TEXT",
        "ALTER TABLE questions ADD COLUMN difficulty_logit REAL",
        "ALTER TABLE questions ADD COLUMN infit REAL",
        "ALTER TABLE submissions ADD COLUMN rasch_theta REAL",
        "ALTER TABLE submissions ADD COLUMN rasch_se REAL",
    ],
    [
        """CREATE TABLE practice_banks (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('brand','teacher')),
            owner_id INTEGER
        )""",
        "INSERT INTO practice_banks(id,title,kind) VALUES ('basirat','Mavzulashtirilgan','brand')",
        """CREATE TABLE practice_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT, bank_id TEXT NOT NULL REFERENCES practice_banks(id),
            template_id INTEGER NOT NULL REFERENCES test_templates(id), source_test_id INTEGER NOT NULL REFERENCES tests(id),
            title TEXT NOT NULL, publisher_name TEXT NOT NULL, document_json TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)), created_by INTEGER NOT NULL,
            UNIQUE(bank_id,template_id)
        )""",
        """CREATE TABLE practice_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT, source_id INTEGER NOT NULL REFERENCES practice_sources(id),
            number INTEGER NOT NULL, question_json TEXT NOT NULL, passage_json TEXT,
            UNIQUE(source_id,number)
        )""",
        "CREATE INDEX idx_practice_number ON practice_items(number,id)",
        """CREATE TABLE practice_progress (
            user_id INTEGER NOT NULL, item_id INTEGER NOT NULL REFERENCES practice_items(id),
            answer_json TEXT NOT NULL DEFAULT '\"\"', revision INTEGER NOT NULL DEFAULT 0,
            last_check_id INTEGER,
            PRIMARY KEY(user_id,item_id)
        )""",
        """CREATE TABLE practice_checks (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            item_id INTEGER NOT NULL REFERENCES practice_items(id), request_key TEXT NOT NULL,
            answer_json TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','done')),
            is_correct INTEGER, feedback TEXT, created_at REAL NOT NULL,
            UNIQUE(user_id,request_key)
        )""",
        "CREATE INDEX idx_practice_checks_user ON practice_checks(user_id,item_id,id)",
        """CREATE TABLE practice_positions (
            user_id INTEGER NOT NULL, bank_id TEXT NOT NULL REFERENCES practice_banks(id), number INTEGER NOT NULL,
            item_id INTEGER NOT NULL REFERENCES practice_items(id), updated_at REAL NOT NULL,
            PRIMARY KEY(user_id,bank_id,number)
        )""",
    ],
    [
        "ALTER TABLE answers ADD COLUMN answer_json TEXT",
        "ALTER TABLE answers ADD COLUMN part_grades_json TEXT",
        "ALTER TABLE answers ADD COLUMN credit REAL",
        "UPDATE answers SET credit=is_correct WHERE grading_status='done'",
        "ALTER TABLE submissions ADD COLUMN raw_credit REAL",
        "ALTER TABLE practice_checks ADD COLUMN part_grades_json TEXT",
        "ALTER TABLE practice_checks ADD COLUMN credit REAL",
        "UPDATE practice_checks SET credit=is_correct WHERE status='done'",
    ],
    [
        "ALTER TABLE tests ADD COLUMN assessment_kind TEXT NOT NULL DEFAULT 'questions' CHECK(assessment_kind IN ('questions','answer_key'))",
        "ALTER TABLE test_templates ADD COLUMN assessment_kind TEXT NOT NULL DEFAULT 'questions' CHECK(assessment_kind IN ('questions','answer_key'))",
        "CREATE INDEX idx_test_kind_catalog ON tests(assessment_kind,visibility,status,id)",
        """CREATE TABLE answer_key_requests (
            owner_id INTEGER NOT NULL, request_key TEXT NOT NULL,
            payload_hash TEXT NOT NULL, test_id INTEGER NOT NULL REFERENCES tests(id),
            PRIMARY KEY(owner_id,request_key)
        )""",
    ],
    [
        """CREATE TABLE teacher_key_drafts (
            owner_id INTEGER PRIMARY KEY, revision INTEGER NOT NULL,
            payload_json TEXT, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
    ],
    [
        # No card number, expiry, SMS code or reusable card token is persisted.
        """CREATE TABLE payme_subscribe_orders (
            id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, bot_id INTEGER NOT NULL,
            merchant TEXT NOT NULL, environment TEXT NOT NULL DEFAULT 'test' CHECK(environment='test'),
            request_key TEXT NOT NULL, purpose TEXT NOT NULL DEFAULT 'integration_test' CHECK(purpose='integration_test'),
            amount INTEGER NOT NULL CHECK(amount=100000),
            status TEXT NOT NULL CHECK(status IN ('creating','ready','pending','paid','cancelling','cancelled','refunded','review')),
            terms_version TEXT NOT NULL, accepted_at INTEGER NOT NULL,
            created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
            receipt_id TEXT UNIQUE, receipt_state INTEGER, pay_time INTEGER NOT NULL DEFAULT 0,
            pay_attempted INTEGER NOT NULL DEFAULT 0, token_hash TEXT,
            cancel_requested INTEGER NOT NULL DEFAULT 0, lease_until INTEGER NOT NULL DEFAULT 0,
            next_check INTEGER NOT NULL DEFAULT 0, issue TEXT,
            UNIQUE(user_id,bot_id,merchant,request_key), UNIQUE(bot_id,merchant,token_hash)
        )""",
        "CREATE INDEX idx_subscribe_owner ON payme_subscribe_orders(user_id,bot_id,created_at)",
        "CREATE INDEX idx_subscribe_pending ON payme_subscribe_orders(next_check,lease_until)",
    ],
    [
        # Preserve sandbox rows, but isolate receipt IDs, tokens and request keys
        # even when a provider uses the same identifiers in test and live.
        "ALTER TABLE payme_subscribe_orders RENAME TO payme_subscribe_orders_old",
        """CREATE TABLE payme_subscribe_orders (
            id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, bot_id INTEGER NOT NULL,
            merchant TEXT NOT NULL, environment TEXT NOT NULL DEFAULT 'test' CHECK(environment IN ('test','live')),
            request_key TEXT NOT NULL, purpose TEXT NOT NULL DEFAULT 'integration_test' CHECK(purpose='integration_test'),
            amount INTEGER NOT NULL CHECK(amount=100000),
            status TEXT NOT NULL CHECK(status IN ('creating','ready','pending','paid','cancelling','cancelled','refunded','review')),
            terms_version TEXT NOT NULL, accepted_at INTEGER NOT NULL,
            created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
            receipt_id TEXT, receipt_state INTEGER, pay_time INTEGER NOT NULL DEFAULT 0,
            pay_attempted INTEGER NOT NULL DEFAULT 0, token_hash TEXT,
            cancel_requested INTEGER NOT NULL DEFAULT 0, lease_until INTEGER NOT NULL DEFAULT 0,
            next_check INTEGER NOT NULL DEFAULT 0, issue TEXT,
            UNIQUE(user_id,bot_id,merchant,environment,request_key),
            UNIQUE(bot_id,merchant,environment,token_hash), UNIQUE(environment,receipt_id)
        )""",
        "INSERT INTO payme_subscribe_orders SELECT * FROM payme_subscribe_orders_old",
        "DROP TABLE payme_subscribe_orders_old",
        "CREATE INDEX idx_subscribe_owner ON payme_subscribe_orders(user_id,bot_id,created_at)",
        "CREATE INDEX idx_subscribe_pending ON payme_subscribe_orders(next_check,lease_until)",
    ],
    [
        # Existing sessions remain free; the old template price was metadata only.
        "ALTER TABLE tests ADD COLUMN price_uzs INTEGER NOT NULL DEFAULT 0 CHECK(price_uzs BETWEEN 0 AND 100000000)",
        "ALTER TABLE imports ADD COLUMN price_uzs INTEGER NOT NULL DEFAULT 0 CHECK(price_uzs BETWEEN 0 AND 100000000)",
        "ALTER TABLE payme_subscribe_orders RENAME TO payme_subscribe_orders_old",
        """CREATE TABLE payme_subscribe_orders (
            id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, bot_id INTEGER NOT NULL,
            merchant TEXT NOT NULL, environment TEXT NOT NULL DEFAULT 'test' CHECK(environment IN ('test','live')),
            request_key TEXT NOT NULL, purpose TEXT NOT NULL DEFAULT 'integration_test' CHECK(purpose IN ('integration_test','test_purchase')),
            amount INTEGER NOT NULL CHECK(amount > 0 AND amount <= 10000000000 AND amount % 100 = 0),
            status TEXT NOT NULL CHECK(status IN ('creating','ready','pending','paid','cancelling','cancelled','refunded','review')),
            terms_version TEXT NOT NULL, accepted_at INTEGER NOT NULL,
            created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
            receipt_id TEXT, receipt_state INTEGER, pay_time INTEGER NOT NULL DEFAULT 0,
            pay_attempted INTEGER NOT NULL DEFAULT 0, token_hash TEXT,
            cancel_requested INTEGER NOT NULL DEFAULT 0, lease_until INTEGER NOT NULL DEFAULT 0,
            next_check INTEGER NOT NULL DEFAULT 0, issue TEXT,
            test_id INTEGER REFERENCES tests(id),
            CHECK((purpose='integration_test' AND test_id IS NULL AND amount=100000) OR (purpose='test_purchase' AND test_id IS NOT NULL)),
            UNIQUE(user_id,bot_id,merchant,environment,request_key),
            UNIQUE(bot_id,merchant,environment,token_hash), UNIQUE(environment,receipt_id)
        )""",
        "INSERT INTO payme_subscribe_orders SELECT *, NULL FROM payme_subscribe_orders_old",
        "DROP TABLE payme_subscribe_orders_old",
        "CREATE INDEX idx_subscribe_owner ON payme_subscribe_orders(user_id,bot_id,created_at)",
        "CREATE INDEX idx_subscribe_pending ON payme_subscribe_orders(next_check,lease_until)",
        "CREATE INDEX idx_subscribe_access ON payme_subscribe_orders(test_id,user_id,bot_id,environment,status)",
        "CREATE UNIQUE INDEX idx_subscribe_purchase_open ON payme_subscribe_orders(test_id,user_id,bot_id,environment) WHERE purpose='test_purchase' AND status IN ('creating','ready','pending','paid','cancelling','review')",
    ],
]


async def migrate(db):
    await db.execute("BEGIN IMMEDIATE")
    try:
        await db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY)")
        cursor = await db.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations")
        version = (await cursor.fetchone())[0]
        if version > len(MIGRATIONS):
            raise RuntimeError("Database schema is newer than this application")
        for index, statements in enumerate(MIGRATIONS, 1):
            if index > version:
                for statement in statements:
                    await db.execute(statement)
                await db.execute("INSERT INTO schema_migrations VALUES (?)", (index,))
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
