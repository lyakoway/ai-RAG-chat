"""Stage 14.4: PRAGMA WAL/busy_timeout/foreign_keys и конкурентные записи.

Стоп-правило этапа: tests/test_migrate.py (backup при WAL) обязан остаться
зелёным — прогоняется отдельной командой приёмки.
"""
import sys
import threading
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))


class TestPragmas:
    def test_journal_mode_is_wal(self):
        from sqlalchemy import text

        from app.db.session import engine

        with engine.connect() as conn:
            mode = conn.execute(text("PRAGMA journal_mode")).scalar()
        assert str(mode).lower() == "wal"

    def test_foreign_keys_are_on(self):
        from sqlalchemy import text

        from app.db.session import engine

        with engine.connect() as conn:
            fk = conn.execute(text("PRAGMA foreign_keys")).scalar()
        assert fk == 1

    def test_busy_timeout_is_5000(self):
        from sqlalchemy import text

        from app.db.session import engine

        with engine.connect() as conn:
            timeout = conn.execute(text("PRAGMA busy_timeout")).scalar()
        assert timeout == 5000


class TestConcurrency:
    def test_eight_threads_write_without_lock_errors(self):
        """8 потоков × 5 вставок отдельными сессиями — без 'database is locked'.

        WAL + busy_timeout должны делать запись конкурентной; исключение в
        любом потоке — провал.
        """
        from sqlalchemy import select

        from app.db.models import Conversation
        from app.db.session import SessionLocal

        errors: list[Exception] = []
        marker = "concurrency-stage14"

        def worker(thread_id: int) -> None:
            try:
                for i in range(5):
                    db = SessionLocal()
                    try:
                        db.add(Conversation(
                            title=f"{marker}-{thread_id}-{i}",
                            workspace_id="default",
                        ))
                        db.commit()
                    finally:
                        db.close()
            except Exception as exc:  # noqa: BLE001 — собираем всё
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors, f"конкурентные вставки упали: {errors[:3]}"

        # уборка созданных рядов
        db = SessionLocal()
        try:
            rows = db.scalars(select(Conversation).where(
                Conversation.title.like(f"{marker}-%"))).all()
            for row in rows:
                db.delete(row)
            db.commit()
        finally:
            db.close()
