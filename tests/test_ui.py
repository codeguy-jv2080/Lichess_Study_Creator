import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import json
import threading
import time
from types import SimpleNamespace
import httpx
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QThread, QTimer, Qt, QPersistentModelIndex
from PySide6.QtWidgets import QApplication, QMessageBox, QInputDialog
from lichess_study_creator.lichess import Lichess
from lichess_study_creator.pgn import one_game
from lichess_study_creator.storage import Store
from lichess_study_creator.ui import MainWindow
from test_uploads import FakeApi, PGN, EMPTY


@pytest.fixture(scope="module", autouse=True)
def qt_application():
    # Keep Qt alive until every offscreen test window has been destroyed.
    application = QApplication.instance() or QApplication([])
    yield application


@pytest.fixture(autouse=True)
def release_offscreen_windows(qt_application):
    yield
    for window in qt_application.topLevelWidgets():
        window.close()
        window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def run_task_inline(fn, done, message):
    worker = SimpleNamespace(cancel=threading.Event(), ask=lambda *_: False,
                             progress=SimpleNamespace(emit=lambda *_: None),
                             waiting=SimpleNamespace(emit=lambda *_: None))
    done(fn(worker))


def pump_until(application, condition, timeout=20):
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        application.processEvents()
        time.sleep(.001)
    assert condition(), "Timed out waiting for the offscreen worker/UI"


def test_first_use_and_themes_do_not_open_a_window_or_network(tmp_path):
    app = QApplication.instance() or QApplication([])
    store = Store(tmp_path / "app.sqlite3")
    window = MainWindow(store)
    assert window.windowTitle() == "Lichess Study Creator"
    assert not window.isVisible()
    assert window.game_model.rowCount() == 0
    assert not window.upload_button.isEnabled()
    assert "Start here" in window.guide.text()
    for mode, color in [("dark", "#202020"), ("light", "#F2F2F2")]:
        window.set_theme(mode)
        assert color in window.styleSheet()
    assert window.api is None and window.worker is None
    window.close()


def test_clear_list_confirmation_and_uploaded_label(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Store(tmp_path / "app.sqlite3")
    key = store.add("1. e4 *", "Test", "hash")
    store.update(key, status="success", selected=0)
    window = MainWindow(store)
    assert window.game_model.index(0, 6).data() == "Uploaded"
    assert "1 uploaded" in window.count_label.text()
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
    window.clear_list()
    assert window.game_model.rowCount() == 1
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    window.clear_list()
    assert window.game_model.rowCount() == 0
    window.set_busy(True)
    assert not window.reset_button.isEnabled()
    window.set_busy(False)
    window.close()


def test_bulk_selection_and_choosing_a_few_from_1000_games(tmp_path):
    store = Store(tmp_path / "app.sqlite3")
    hidden = store.add(PGN, "Earlier cleared game", "hidden")
    store.clear_list()
    with store.connect() as db:
        db.executemany("INSERT INTO games(id,pgn,name,fingerprint,status,selected) VALUES (?,?,?,?,?,?)",
            [(f"row{index:04d}", PGN, f"Game {index}", str(index),
              {0: "success", 1: "failed", 2: "pending", 3: "skipped", 999: "invalid"}.get(index, "ready"), 0)
             for index in range(1000)])
    window = MainWindow(store)
    window.select_all_button.click()
    assert "999 selected" in window.count_label.text()
    assert not store.games()[-1]["selected"]
    window.select_button.click()
    assert "997 selected" in window.count_label.text()
    window.unselect_all_button.click()
    assert "0 selected" in window.count_label.text()
    assert window.game_model.rowCount() == 1000
    for index in (10, 18):
        window.game_model.setData(window.game_model.index(index, 0), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    assert "2 selected" in window.count_label.text()
    assert [row["id"] for row in Store(store.path).games() if row["selected"]] == ["row0010", "row0018"]
    with store.connect() as db:
        assert tuple(db.execute("SELECT listed,selected FROM games WHERE id=?", (hidden,)).fetchone()) == (0, 0)
        assert db.execute("SELECT count(*) FROM games WHERE pgn=?", (PGN,)).fetchone()[0] == 1001
    window.set_busy(True)
    assert not window.select_all_button.isEnabled()
    assert not window.unselect_all_button.isEnabled()
    window.close()


def test_progress_updates_one_row_without_rebuilding_or_reading_all_pgns(tmp_path, monkeypatch):
    store = Store(tmp_path / "app.sqlite3")
    with store.connect() as db:
        db.executemany("INSERT INTO games(id,pgn,name,fingerprint) VALUES (?,?,?,?)",
            [(f"row{index:04d}", PGN, f"Game {index}", str(index)) for index in range(1000)])
    window = MainWindow(store)
    rows = list(window.game_model.rows)
    persistent = QPersistentModelIndex(window.game_model.index(42, 6))
    monkeypatch.setattr(window, "reload_table", lambda: pytest.fail("Progress rebuilt the whole table"))
    monkeypatch.setattr(store, "games", lambda: pytest.fail("Progress reread the whole PGN queue"))
    store.update("row0042", status="pending")
    window.on_progress("row0042", "uploading", "Sending one chapter…")
    assert window.game_model.index(42, 6).data().startswith("Uploading:")
    store.update("row0042", status="success", message="Uploaded.", selected=0)
    window.on_progress("row0042", "success", "Uploaded.")
    assert window.game_model.index(42, 6).data() == "Uploaded: Uploaded."
    assert window.game_model.index(42, 0).data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Unchecked
    assert "999 selected" in window.count_label.text() and "1 uploaded" in window.count_label.text()
    assert all(window.game_model.rows[index] is row for index, row in enumerate(rows))
    assert persistent.isValid() and persistent.data() == "Uploaded: Uploaded."
    assert not window.table.signalsBlocked()
    window.close()


def test_select_n_from_large_list_without_reloading_or_uploading(tmp_path, monkeypatch):
    store = Store(tmp_path / "app.sqlite3")
    with store.connect() as db:
        db.executemany("INSERT INTO games(id,pgn,name,fingerprint) VALUES (?,?,?,?)",
            [(f"row{index:04d}", PGN, f"Game {index}", str(index)) for index in range(3238)])
    window = MainWindow(store)
    original_rows = list(window.game_model.rows)
    changes, resets = [], []
    window.game_model.dataChanged.connect(lambda first, last, roles: changes.append((first.column(), last.column())))
    window.game_model.modelReset.connect(lambda: resets.append(True))
    monkeypatch.setattr(store, "games", lambda: pytest.fail("Selection reread all PGNs"))
    monkeypatch.setattr(window, "reload_table", lambda: pytest.fail("Selection reset the list"))
    monkeypatch.setattr(QInputDialog, "getInt", lambda *_: (300, True))
    window.select_n_button.click()
    assert "300 selected" in window.count_label.text()
    assert sum(bool(row["selected"]) for row in window.game_model.rows) == 300
    assert window.game_model.rowCount() == 3238
    assert all(row is original_rows[index] for index, row in enumerate(window.game_model.rows))
    assert changes == [(0, 0)] and resets == []
    assert window.api is None and window.worker is None
    window.select_all_button.click()
    assert "3238 selected" in window.count_label.text()
    window.unselect_all_button.click()
    assert "0 selected" in window.count_label.text()
    assert resets == []
    monkeypatch.setattr(QInputDialog, "getInt", lambda *_: (300, False))
    window.select_n_button.click()
    assert "0 selected" in window.count_label.text()
    window.close()


def test_model_keeps_name_editing_and_invalid_game_rules(tmp_path):
    store = Store(tmp_path / "app.sqlite3")
    valid = store.add(PGN, "Original chapter", "valid")
    store.add("bad pgn", "Invalid game", "invalid", "Cannot parse")
    window = MainWindow(store)
    model = window.game_model
    errors = []
    model.edit_error.disconnect(window.error)
    model.edit_error.connect(errors.append)
    assert model.setData(model.index(0, 5), " New chapter ")
    assert store.game_state(valid)["name"] == "New chapter"
    assert not model.setData(model.index(0, 5), " ")
    assert len(errors) == 1 and model.index(0, 5).data() == "New chapter"
    assert not (model.flags(model.index(1, 0)) & Qt.ItemFlag.ItemIsUserCheckable)
    assert not model.setData(model.index(1, 0), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
    assert model.index(0, 1).data() == "Alice"
    store.update(valid, status="success")
    window.on_progress(valid, "success", "Uploaded")
    assert not model.setData(model.index(0, 5), "Another name")
    window.close()


@pytest.mark.parametrize("count", [0, 20])
def test_refresh_lists_studies_with_one_request_and_no_privacy_checks(tmp_path, monkeypatch, count):
    app = QApplication.instance() or QApplication([])
    store = Store(tmp_path / "app.sqlite3")
    pending = store.begin_creation("Study 0", [], "tester")
    store.set("last_study", "list0019")
    entries = [{"id": f"list{i:04d}", "name": f"Study {i}",
                "visibility": ["private", "public", "unlisted"][i % 3]} for i in range(count)]
    requests = []
    def handler(request):
        requests.append(request.url.path)
        assert request.url.path == "/api/study/by/tester"
        return httpx.Response(200, text="\n".join(json.dumps(entry) for entry in entries))
    window = MainWindow(store)
    window.api = Lichess("synthetic-test-value", transport=httpx.MockTransport(handler), interval=0)
    window.account = "tester"
    monkeypatch.setattr(window, "task", run_task_inline)
    window.refresh_studies()
    assert requests == ["/api/study/by/tester"]
    assert window.destination.count() == count + 1
    assert f"Loaded {count} studies" in window.status.text()
    if count:
        assert window.destination.currentData() == "list0019"
        assert window.destination.itemText(2) == "Study 1"
        assert store.creations("tester")[0]["study"] == "list0000"
    else:
        assert store.creations("tester")[0]["id"] == pending
        assert store.creations("tester")[0]["state"] == "pending"
    window.close()


def test_upload_uses_connected_account_without_rechecking_visibility(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = Store(tmp_path / "app.sqlite3")
    game = one_game('[White "Alice"]\n[Black "Bob"]\n[Result "*"]\n\n1. e4 e5 *')
    store.add(game.raw, game.name, game.fingerprint)
    requests = []
    def handler(request):
        requests.append((request.method, request.url.path))
        if request.url.path == "/study/study001":
            return httpx.Response(200, json={"study": {"id": "study001", "name": "Chosen study",
                "visibility": "public", "ownerId": "tester", "chapters": [{"id": "chap0001", "name": "Existing"}]}})
        if request.url.path == "/api/study/study001.pgn":
            return httpx.Response(200, text='[Result "*"]\n\n*')
        assert request.method == "POST" and request.url.path == "/api/study/study001/import-pgn"
        return httpx.Response(200, json={"chapters": [{"id": "sent0001", "name": game.name, "status": "*"}]})
    window = MainWindow(store)
    window.api = Lichess("synthetic-test-value", transport=httpx.MockTransport(handler), interval=0)
    window.account = "tester"
    window.study_link.setText("https://lichess.org/study/study001")
    window.study_mode.setCurrentIndex(2)
    monkeypatch.setattr(window, "task", run_task_inline)
    window.upload(False)
    assert requests == [("GET", "/study/study001"), ("GET", "/api/study/study001.pgn"),
                        ("POST", "/api/study/study001/import-pgn")]
    assert store.games()[0]["status"] == "success"
    assert store.attempt(store.games()[0]["id"])["account"] == "tester"
    window.close()


def test_threaded_118_game_rollover_finishes_without_confirmation(tmp_path, monkeypatch, qt_application):
    store = Store(tmp_path / "app.sqlite3")
    for index in range(118):
        game = one_game(PGN.replace("Alice", f"Player {index}"))
        store.add(game.raw, game.name, game.fingerprint)
    window = MainWindow(store)
    api = FakeApi()
    api.close = lambda: None
    window.api, window.account = api, "tester"
    window.new_name.setText("Batch")
    monkeypatch.setattr(QMessageBox, "question", lambda *_: pytest.fail("Unexpected rollover prompt"))
    questions = []
    ticks = []
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: ticks.append(True))
    timer.start()
    try:
        window.upload(False)
        window.worker.question.connect(lambda kind, message: questions.append(kind))
        pump_until(qt_application, lambda: window.worker is None)
        assert questions == [] and window.question_dialog is None
        assert len(ticks) >= 3
        assert api.upload_calls == 118
        created = [value for key, value in api.studies.items() if key != "study001"]
        assert [study["name"] for study in created] == ["Batch pt 1", "Batch pt 2"]
        assert [len(study["chapters"]) for study in created] == [64, 54]
        assert "Upload pass finished" in window.status.text()
        assert all(row["status"] == "success" for row in store.games())
    finally:
        timer.stop()
        if window.worker is not None:
            window.stop()
            pump_until(qt_application, lambda: window.worker is None)
        window.close()


def test_stop_releases_worker_waiting_for_duplicate_choice(tmp_path, qt_application):
    store = Store(tmp_path / "app.sqlite3")
    game = one_game(PGN)
    store.add(game.raw, game.name, game.fingerprint)
    store.add(game.raw, game.name, game.fingerprint)
    window = MainWindow(store)
    api = FakeApi()
    api.close = lambda: None
    window.api, window.account = api, "tester"
    window.study_link.setText("study001")
    window.study_mode.setCurrentIndex(2)
    try:
        window.upload(False)
        pump_until(qt_application, lambda: window.question_dialog is not None)
        window.stop()
        pump_until(qt_application, lambda: window.worker is None)
        assert window.question_dialog is None
        assert api.create_calls == api.upload_calls == 0
        assert all(row["status"] == "ready" for row in store.games())
    finally:
        if window.worker is not None:
            window.stop()
            pump_until(qt_application, lambda: window.worker is None)
        window.close()


def test_study_modes_show_only_relevant_fields_and_ignore_hidden_values(tmp_path, monkeypatch):
    store = Store(tmp_path / "app.sqlite3")
    game = one_game(PGN)
    store.add(game.raw, game.name, game.fingerprint)
    window = MainWindow(store)
    api = FakeApi()
    api.close = lambda: None
    window.api, window.account = api, "tester"
    monkeypatch.setattr(window, "task", run_task_inline)
    window.new_name.setText("New batch")
    window.study_link.setText("stale hidden link")
    window.destination.addItem("Existing", "study001")
    window.destination.setCurrentIndex(1)
    assert window.study_fields.currentWidget() is window.new_name
    window.study_mode.setCurrentIndex(1)
    assert window.study_fields.currentIndex() == 1
    assert window.new_name.isHidden() and window.study_link.isHidden()
    window.study_mode.setCurrentIndex(2)
    assert window.study_fields.currentWidget() is window.study_link
    window.study_mode.setCurrentIndex(0)
    window.upload(False)
    assert api.create_calls == 1
    assert api.studies[store.get("last_study")]["name"] == "New batch"
    assert window.study_mode.currentData() == "link"
    assert window.study_link.text().endswith(store.get("last_study"))
    window.close()


def test_countdown_stays_responsive_and_stop_cancels_without_network(tmp_path, qt_application):
    from lichess_study_creator.lichess import RequestCancelled
    store = Store(tmp_path / "app.sqlite3")
    key = store.add(PGN, "Test", "synthetic")
    window = MainWindow(store)
    calls = []
    api = Lichess("synthetic-test-value", transport=httpx.MockTransport(
        lambda request: calls.append(request) or httpx.Response(429)))
    window.api = api
    window.upload_ids = {key}
    outcomes, ticks = [], []
    def run(worker):
        with api.upload_session(worker.cancel, worker.waiting.emit):
            try:
                api.request("POST", "/synthetic")
            except RequestCancelled:
                return "stopped"
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: ticks.append(True))
    timer.start()
    try:
        window.task(run, outcomes.append, "Uploading…")
        pump_until(qt_application, lambda: "Resumes in" in window.progress_bar.format())
        assert "automatically" in window.status.text() and window.question_dialog is None
        assert window.details_button.isEnabled() and window.request_details[-1]["status"] == 429
        window.details_button.click()
        assert window.details_dialog is not None and not window.details_dialog.isModal()
        assert "Server Retry-After header: Not provided" in window.details_text.toPlainText()
        assert "Wait chosen by app: 60 seconds" in window.details_text.toPlainText()
        assert len(calls) == 1
        pump_until(qt_application, lambda: len(ticks) >= 3)
        window.stop_button.click()
        pump_until(qt_application, lambda: window.worker is None, timeout=2)
        assert outcomes == ["stopped"] and len(calls) == 1
        assert "Resumes in" not in window.progress_bar.format()
        assert window.details_button.isEnabled()
    finally:
        timer.stop()
        if window.worker is not None:
            window.stop()
            pump_until(qt_application, lambda: window.worker is None)
        window.close()
