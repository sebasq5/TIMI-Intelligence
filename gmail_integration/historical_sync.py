"""Paginated, resumable, batch-oriented 3-month historical Gmail sync (read-only)."""
from __future__ import annotations

import datetime as dt
import threading
import time
from typing import Any, Callable, Sequence
from zoneinfo import ZoneInfo

from gmail_integration.extractor import ExtractedTransaction, extract_from_email
from gmail_integration.sync_store import PersonalSyncStore, build_gmail_search_query

TZ_EC = ZoneInfo("America/Guayaquil")


def build_three_month_window(today: dt.date | None = None) -> tuple[str, str]:
    """Return (start_iso, end_exclusive_iso) covering the last 3 months in America/Guayaquil."""
    ref = today or dt.datetime.now(TZ_EC).date()
    start = ref - dt.timedelta(days=90)
    end_exclusive = ref + dt.timedelta(days=1)
    return start.isoformat(), end_exclusive.isoformat()


class HistoricalSyncJob:
    def __init__(
        self,
        owner_id: str,
        store: PersonalSyncStore,
        get_token: Callable[[], str],
        client: Any,
        sources: Sequence[str] = ("banco_pichincha", "deuna"),
        period_start: str | None = None,
        period_end: str | None = None,
        max_messages: int | None = None,
        batch_size: int = 15,
    ) -> None:
        self.owner_id = owner_id
        self.store = store
        self.get_token = get_token
        self.client = client
        self.sources = list(sources)
        default_start, default_end = build_three_month_window()
        self.period_start = period_start or default_start
        self.period_end = period_end or default_end
        self.max_messages = max_messages
        self.batch_size = max(1, min(batch_size, 50))
        self._pause_event = threading.Event()
        self._pause_event.set()
        self._cancel_event = threading.Event()
        self._lock = threading.Lock()
        self.state: dict[str, Any] = {
            "status": "idle",
            "period_start": self.period_start,
            "period_end": self.period_end,
            "found": 0,
            "skipped_existing": 0,
            "processed": 0,
            "extracted_financial": 0,
            "duplicates": 0,
            "notices_discarded": 0,
            "incomplete": 0,
            "errors": 0,
            "elapsed_s": 0.0,
            "error_detail": None,
        }

    def pause(self) -> None:
        self._pause_event.clear()
        with self._lock:
            if self.state["status"] == "running":
                self.state["status"] = "paused"

    def resume(self) -> None:
        with self._lock:
            if self.state["status"] == "paused":
                self.state["status"] = "running"
        self._pause_event.set()

    def cancel(self) -> None:
        self._cancel_event.set()
        self._pause_event.set()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self.state)

    def run(self) -> dict[str, Any]:
        started = time.monotonic()
        with self._lock:
            self.state["status"] = "running"
        query = build_gmail_search_query(self.sources, self.period_start, self.period_end)
        existing = self.store.existing_msg_ids(self.owner_id)
        all_ids: list[str] = []
        page_token: str | None = None
        try:
            while not self._cancel_event.is_set():
                token = self.get_token()
                page_ids, page_token = self.client.list_messages_page(token, query, max_results=100, page_token=page_token)
                all_ids.extend(page_ids)
                with self._lock:
                    self.state["found"] = len(all_ids)
                    self.state["elapsed_s"] = round(time.monotonic() - started, 2)
                if not page_token or (self.max_messages is not None and len(all_ids) >= self.max_messages):
                    break

            if self.max_messages is not None:
                all_ids = all_ids[: self.max_messages]

            to_fetch = [mid for mid in all_ids if mid not in existing]
            with self._lock:
                self.state["found"] = len(all_ids)
                self.state["skipped_existing"] = len(all_ids) - len(to_fetch)

            batch: list[ExtractedTransaction] = []
            consecutive_errors = 0
            for mid in to_fetch:
                if self._cancel_event.is_set():
                    break
                self._pause_event.wait()
                if self._cancel_event.is_set():
                    break
                try:
                    token = self.get_token()
                    msg = self.client.get_message(token, mid)
                    tx = extract_from_email(self.owner_id, msg["id"], msg["from"], msg["subject"], msg["body_text"])
                    batch.append(tx)
                    consecutive_errors = 0
                    with self._lock:
                        self.state["processed"] += 1
                        if tx.tx_type == "NON_FINANCIAL_NOTICE":
                            self.state["notices_discarded"] += 1
                        else:
                            self.state["extracted_financial"] += 1
                            if tx.verification_status == "INCOMPLETE":
                                self.state["incomplete"] += 1
                        self.state["elapsed_s"] = round(time.monotonic() - started, 2)
                except Exception as exc:
                    consecutive_errors += 1
                    with self._lock:
                        self.state["errors"] += 1
                        self.state["error_detail"] = str(exc)
                        self.state["elapsed_s"] = round(time.monotonic() - started, 2)
                    if consecutive_errors >= 5:
                        with self._lock:
                            self.state["status"] = "stopped_on_errors"
                        break
                    continue

                if len(batch) >= self.batch_size:
                    ing = self.store.ingest_extracted(batch)
                    with self._lock:
                        self.state["duplicates"] += ing.get("duplicates", 0)
                    batch.clear()

            if batch:
                ing = self.store.ingest_extracted(batch)
                with self._lock:
                    self.state["duplicates"] += ing.get("duplicates", 0)
                batch.clear()

            with self._lock:
                self.state["elapsed_s"] = round(time.monotonic() - started, 2)
                if self._cancel_event.is_set():
                    self.state["status"] = "cancelled"
                elif self.state["status"] == "running":
                    self.state["status"] = "completed"
        except Exception as exc:
            with self._lock:
                self.state["status"] = "error"
                self.state["error_detail"] = str(exc)
                self.state["elapsed_s"] = round(time.monotonic() - started, 2)
        return self.snapshot()
