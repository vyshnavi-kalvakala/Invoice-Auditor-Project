
"""Watch incoming files and process stable invoice/sidecar pairs
concurrently, invoking LangGraph only for new checksums.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import time
import threading

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from app.connections.checkpointer import (
    is_checksum_processed,
)
from app.orchestrator_agent.orchestrator_client import build_orchestrator_a2a_client
from app.ingestion.files import SUPPORTED, sha256_file

log = logging.getLogger(__name__)


class InvoicePairHandler(FileSystemEventHandler):
    def __init__(
        self,
        graph,
        incoming: Path,
        processed: Path,
        pair_timeout: int = 180,
        stable_checks: int = 3,
        stable_interval: float = 1.0,
        max_workers: int = 4,
    ):
        self.graph = graph
        self.incoming = incoming.resolve()
        self.processed = processed.resolve()

        if self.processed == self.incoming:
            raise ValueError(
                "PROCESSED_DIR must be different from the incoming directory"
            )

        self.processed.mkdir(parents=True, exist_ok=True)
        self.pair_timeout = pair_timeout
        self.stable_checks = stable_checks
        self.stable_interval = stable_interval

        # Paths currently queued or being processed.
        self.processing: set[str] = set()
        self.processing_lock = threading.Lock()
        self.archive_lock = threading.Lock()

        # Each worker processes a different invoice pair.
        self.executor = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="invoice-worker",
        )

    # ---------------------------------------------------------
    # Watchdog callbacks: dispatch quickly; do not block here.
    # ---------------------------------------------------------

    def on_created(self, event):
        if not event.is_directory:
            self._consider(Path(event.src_path))

    def on_moved(self, event):
        if not event.is_directory:
            self._consider(Path(event.dest_path))

    def on_modified(self, event):
        if not event.is_directory:
            self._consider(Path(event.src_path))

    # ---------------------------------------------------------
    # Resolve invoice and matching sidecar.
    # ---------------------------------------------------------

    def _resolve_invoice(self, changed: Path) -> Path | None:
        if (
            changed.name.endswith(".meta.json")
            and changed.suffix.lower() == ".json"
        ):
            invoice = changed.with_name(
                changed.name[:-len(".meta.json")]
            )
        elif changed.suffix.lower() in SUPPORTED:
            invoice = changed
        else:
            return None

        if invoice.suffix.lower() not in SUPPORTED:
            return None

        return invoice

    def _consider(self, changed: Path):
        # Ignore move events whose destination is outside the watched inbox.
        # This prevents archived files from being submitted again.
        if changed.resolve().parent != self.incoming:
            return

        invoice = self._resolve_invoice(changed)

        if invoice is None:
            return

        key = str(invoice.resolve())

        # Atomically reserve the path before submitting it.
        # Duplicate filesystem events cannot queue it twice.
        with self.processing_lock:
            if key in self.processing:
                return

            self.processing.add(key)

        try:
            self.executor.submit(self._process_pair, invoice, key)
        except Exception:
            # Do not permanently reserve the path if submission fails.
            with self.processing_lock:
                self.processing.discard(key)
            log.exception(
                "Failed to submit invoice for processing: %s",
                invoice,
            )

    # ---------------------------------------------------------
    # Wait until a file's size and modification time stabilize.
    # ---------------------------------------------------------

    def _stable(self, path: Path) -> bool:
        previous = None
        stable = 0

        for _ in range(self.stable_checks + 12):
            try:
                stat = path.stat()
                current = (stat.st_size, stat.st_mtime_ns)
            except FileNotFoundError:
                return False

            if current == previous and current[0] > 0:
                stable += 1
            else:
                stable = 0

            if stable >= self.stable_checks:
                return True

            previous = current
            time.sleep(self.stable_interval)

        return False

    # ---------------------------------------------------------
    # Move a completed invoice and its sidecar out of the inbox.
    # ---------------------------------------------------------

    def _archive_pair(
        self,
        invoice: Path,
        meta: Path,
        checksum: str,
        reason: str,
    ) -> tuple[Path, Path]:
        """Move a pair to processed without overwriting prior files."""
        with self.archive_lock:
            target_invoice = self.processed / invoice.name
            target_meta = self.processed / meta.name

            if target_invoice.exists() or target_meta.exists():
                checksum_tag = checksum[:12]
                counter = 0

                while True:
                    suffix = (
                        checksum_tag
                        if counter == 0
                        else f"{checksum_tag}-{counter}"
                    )
                    target_invoice = self.processed / (
                        f"{invoice.stem}.{suffix}{invoice.suffix}"
                    )
                    target_meta = self.processed / (
                        f"{invoice.stem}.{suffix}.meta.json"
                    )

                    if (
                        not target_invoice.exists()
                        and not target_meta.exists()
                    ):
                        break

                    counter += 1

            moved_invoice = Path(
                shutil.move(str(invoice), str(target_invoice))
            )

            try:
                moved_meta = Path(
                    shutil.move(str(meta), str(target_meta))
                )
            except Exception:
                # Best-effort rollback keeps the pair together for retry.
                if moved_invoice.exists() and not invoice.exists():
                    shutil.move(str(moved_invoice), str(invoice))
                raise

        log.info(
            "Archived invoice pair after %s: invoice=%s metadata=%s",
            reason,
            moved_invoice,
            moved_meta,
        )
        return moved_invoice, moved_meta

    # ---------------------------------------------------------
    # Worker: stabilize, validate, checksum, deduplicate, invoke.
    # ---------------------------------------------------------

    def _process_pair(self, invoice: Path, key: str):
        try:
            deadline = time.monotonic() + self.pair_timeout

            meta = invoice.with_name(invoice.stem + ".meta.json")

            log.info(
                "[%s] Waiting for invoice and sidecar",
                threading.current_thread().name,
            )

            while time.monotonic() < deadline:
                if (
                    invoice.is_file()
                    and meta.is_file()
                    and self._stable(invoice)
                    and self._stable(meta)
                ):
                    break

                time.sleep(1)
            else:
                log.warning(
                    "Pair timeout: invoice=%s sidecar=%s",
                    invoice.name,
                    meta.name,
                )
                return

            # Validate sidecar JSON before processing.
            try:
                with meta.open("r", encoding="utf-8-sig") as f:
                    json.load(f)
            except (OSError, json.JSONDecodeError):
                log.exception(
                    "Invalid or unreadable sidecar: %s",
                    meta,
                )
                return

            # Compute checksum only after stabilization.
            checksum = sha256_file(invoice)

            # Persistent idempotency check.
            # Redis is checked first; PostgreSQL is the fallback.
            if is_checksum_processed(checksum):
                log.info(
                    "Skipping previously processed invoice: %s "
                    "(sha256=%s)",
                    invoice.name,
                    checksum,
                )
                self._archive_pair(
                    invoice,
                    meta,
                    checksum,
                    reason="checksum duplicate",
                )
                return

            log.info(
                "[%s] Starting invoice workflow: %s (sha256=%s)",
                threading.current_thread().name,
                invoice.name,
                checksum,
            )

            result = self.graph.invoke({
                "file_path": str(invoice.resolve()),
                "metadata_path": str(meta.resolve()),
                "file_checksum": checksum,
            })

            log.info(
                "Processed %s: status=%s recommendation=%s report=%s",
                invoice.name,
                result.get("validation_status"),
                result.get("recommendation"),
                result.get("report_json_path"),
            )
            self._archive_pair(
                invoice,
                meta,
                checksum,
                reason="successful processing",
            )

        except Exception:
            log.exception("Invoice processing failed: %s", invoice)

        finally:
            # Always release the reservation, including on errors.
            with self.processing_lock:
                self.processing.discard(key)

    def shutdown(self):
        """Stop accepting work and wait for submitted tasks."""
        self.executor.shutdown(wait=True)


def run_monitor(incoming_dir: str | Path | None = None):
    data_root = Path(
        incoming_dir
        or os.getenv(
            "INCOMING_DIR",
            str(Path(__file__).resolve().parents[3] / "data"),
        )
    ).resolve()

    path = data_root / "incoming"
    path.mkdir(parents=True, exist_ok=True)
    processed_path = Path(
        os.getenv(
            "PROCESSED_DIR",
            str(data_root / "processed"),
        )
    ).resolve()
    processed_path.mkdir(parents=True, exist_ok=True)

    max_workers = int(os.getenv("MONITOR_MAX_WORKERS", "4"))

    if max_workers < 1:
        raise ValueError("MONITOR_MAX_WORKERS must be at least 1")

    graph = build_orchestrator_a2a_client()

    handler = InvoicePairHandler(
        graph=graph,
        incoming=path,
        processed=processed_path,
        pair_timeout=int(
            os.getenv("PAIR_TIMEOUT_SECONDS", "180")
        ),
        max_workers=max_workers,
    )

    observer = Observer()
    observer.schedule(handler, str(path), recursive=False)
    observer.start()

    log.info(
        "Watching %s with %d invoice workers; processed pairs move to %s",
        path,
        max_workers,
        processed_path,
    )

    try:
        # Existing invoices are also submitted to the worker pool.
        for invoice in path.iterdir():
            if (
                invoice.is_file()
                and invoice.suffix.lower() in SUPPORTED
            ):
                handler._consider(invoice)

        while True:
            time.sleep(1)

    except KeyboardInterrupt:
        log.info("Stopping invoice monitor")

    finally:
        observer.stop()
        observer.join()
        handler.shutdown()
