"""Normal windowed launch, or explicit offscreen package diagnostics."""
import json
import os
from pathlib import Path
import sys
import tempfile
import sqlite3
import time


def self_test(report):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    result = {"ok": False}
    try:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps({"ok": False, "stage": "loading runtime"}), encoding="utf-8")
        from PySide6.QtCore import QCoreApplication, QEvent, QThread
        from PySide6.QtWidgets import QApplication, QMessageBox
        from lichess_study_creator.storage import Store
        from lichess_study_creator.credentials import protect, unprotect
        from lichess_study_creator.pgn import one_game
        from lichess_study_creator.ui import MainWindow
        from lichess_study_creator.lichess import Lichess, RequestCancelled
        from lichess_study_creator.branding import configure_application
        from lichess_study_creator.taskbar import verify_hidden_window
        import httpx
        report.write_text(json.dumps({"ok": False, "stage": "HTTPS certificate loading"}), encoding="utf-8")
        network_client = Lichess("synthetic-diagnostic-value")
        network_client.close()  # Construction only: no network request or account access.
        with tempfile.TemporaryDirectory(dir=report.parent) as temporary:
            store = Store(Path(temporary) / "test.sqlite3")
            assert store.games() == [] and store.get("connection") is None
            game = one_game('[White "Test A"]\n[Black "Test B"]\n[Result "*"]\n\n1. e4 e5 *')
            store.add(game.raw, game.name, game.fingerprint)
            assert unprotect(protect("synthetic-diagnostic-value")) == "synthetic-diagnostic-value"
            app = QApplication.instance() or QApplication([])
            configure_application(app)
            verify_hidden_window()
            window = MainWindow(store)
            assert window.windowTitle() == "Lichess Study Creator"
            for size in (16, 32, 48, 256):
                assert not app.windowIcon().pixmap(size, size).isNull()
                assert not window.windowIcon().pixmap(size, size).isNull()
            assert window.light.text() == "Light" and window.dark.text() == "Dark"
            assert window.game_model.rowCount() == 1
            original_row = window.game_model.rows[0]
            row_id = store.games()[0]["id"]
            store.update(row_id, status="success", selected=0)
            window.on_progress(row_id, "success", "Uploaded.")
            assert window.game_model.rows[0] is original_row
            assert window.game_model.index(0, 6).data() == "Uploaded"
            window.select_random_games(1)
            assert "1 selected" in window.count_label.text()
            window.select_games("none")
            assert "0 selected" in window.count_label.text()
            for mode in ("light", "dark"):
                window.set_theme(mode)
                app.processEvents()
            outcomes = []
            window.task(lambda worker: worker.ask("duplicate", "Diagnostic duplicate-game confirmation."),
                        lambda answer: outcomes.append((answer, QThread.currentThread() == app.thread())),
                        "Testing the offscreen worker dialog.")
            deadline = time.monotonic() + 5
            while window.worker is not None and time.monotonic() < deadline:
                app.processEvents()
                if window.question_dialog is not None:
                    window.question_dialog.button(QMessageBox.StandardButton.Yes).click()
                time.sleep(.001)
            if window.worker is not None:
                window.stop()
                deadline = time.monotonic() + 5
                while window.worker is not None and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(.001)
                raise RuntimeError("The offscreen worker confirmation did not finish.")
            assert outcomes == [(True, True)]
            requests, cancelled = [], []
            rate_api = Lichess("synthetic-diagnostic-value", transport=httpx.MockTransport(
                lambda request: requests.append(request) or httpx.Response(429)))
            def rate_wait(worker):
                rate_api.on_diagnostic = worker.diagnostic.emit
                with rate_api.upload_session(worker.cancel, worker.waiting.emit):
                    try:
                        rate_api.request("POST", "/synthetic")
                    except RequestCancelled:
                        return "cancelled"
            window.task(rate_wait, cancelled.append, "Testing the offscreen countdown.")
            deadline = time.monotonic() + 5
            saw_countdown = False
            while window.worker is not None and time.monotonic() < deadline:
                app.processEvents()
                if "Resumes in" in window.progress_bar.format():
                    saw_countdown = True
                    window.stop()
                time.sleep(.001)
            if window.worker is not None:
                window.stop()
                window.worker.wait(5000)
                app.processEvents()
            rate_api.close()
            assert saw_countdown and cancelled == ["cancelled"] and len(requests) == 1
            assert window.details_button.isEnabled()
            assert window.request_details[-1]["status"] == 429
            assert window.request_details[-1]["retry_after"] == "Not provided"
            window.show_request_details()
            assert "Wait chosen by app: 60 seconds" in window.details_text.toPlainText()
            window.details_dialog.close()
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            result = {"ok": True, "checks": ["HTTPS certificate loading", "SQLite fresh storage", "PGN parsing", "Windows DPAPI", "Qt offscreen interface", "Rebranded window and Light/Dark buttons", "Packaged application and window icons", "Windows pinning properties read back and cleared on a hidden window", "Light and Dark", "Incremental upload progress", "Model-based bulk and N-game selection", "Threaded nonblocking duplicate prompt", "Mocked rate-limit countdown and immediate Stop", "Sanitized request details without additional requests"]}
    except Exception as exc:
        import traceback
        result = {"ok": False, "error": type(exc).__name__ + ": " + str(exc),
                  "diagnostic_traceback": traceback.format_exc()}
    report.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return 0 if result["ok"] else 1


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        return self_test(Path(sys.argv[2]).resolve())
    from PySide6.QtCore import QLockFile
    from PySide6.QtWidgets import QApplication, QMessageBox
    from lichess_study_creator.paths import data_dir
    from lichess_study_creator.storage import Store
    from lichess_study_creator.ui import MainWindow
    from lichess_study_creator.branding import configure_application
    app = QApplication(sys.argv)
    configure_application(app)
    try:
        root = data_dir()
        root.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(root / "app.lock"))
        lock.setStaleLockTime(0)
        if not lock.tryLock(100):
            QMessageBox.information(None, "Already running", "Lichess Study Creator is already open, or its data folder is locked. Use the existing window.")
            return 1
        store = Store(root / "app.sqlite3")
        window = MainWindow(store)
        window.show()
        return app.exec()
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        QMessageBox.critical(None, "Could not start", "The app could not open its local data. Keep the complete app folder in a writable location, such as Documents.\n\n" + str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
