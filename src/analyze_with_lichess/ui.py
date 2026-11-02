"""Native Qt interface. All file parsing and HTTP work runs off the UI thread."""
from pathlib import Path
import threading
import time
import re
from PySide6.QtCore import Qt, QThread, Signal, Slot, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QFileDialog, QMessageBox, QTableView, QInputDialog,
    QHeaderView, QLineEdit, QComboBox, QGroupBox, QPlainTextEdit, QDialog, QDialogButtonBox,
    QProgressBar, QAbstractItemView)
from . import credentials, oauth
from .lichess import Lichess, ApiError
from .pgn import parse_games, one_game
from .theme import stylesheet
from .uploads import Uploader
from .game_table import GameTableModel


class Worker(QThread):
    completed = Signal(object)
    failed = Signal(str)
    progress = Signal(str, str, str)
    question = Signal(str, str)
    browser = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn
        self.cancel = threading.Event()
        self.answer_ready = threading.Event()
        self.answer = False

    def ask(self, kind, message):
        self.answer = False
        self.answer_ready.clear()
        self.question.emit(kind, message)
        while not self.answer_ready.wait(.1):
            if self.cancel.is_set():
                return False
        return self.answer and not self.cancel.is_set()

    def run(self):
        try:
            self.completed.emit(self.fn(self))
        except (ApiError, ValueError, OSError, RuntimeError) as exc:
            self.failed.emit(str(exc))
        except Exception:
            # Never put raw HTTP objects, OAuth responses, or PGNs into logs.
            self.failed.emit("An unexpected error interrupted this operation. Your queue is saved. Pending uploads will be checked before a retry.")


class MainWindow(QMainWindow):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.api = None
        self.account = ""
        self.worker = None
        self.task_done = None
        self.question_dialog = None
        self.setWindowTitle("Analyze with Lichess")
        self.resize(1160, 820)
        self.setMinimumSize(860, 650)
        self.setAcceptDrops(True)
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        title_row = QHBoxLayout()
        title = QLabel("Analyze with Lichess")
        title.setObjectName("title")
        title_row.addWidget(title)
        title_row.addStretch()
        self.light = QPushButton("Light")
        self.dark = QPushButton("Dark")
        for button, mode in ((self.light, "light"), (self.dark, "dark")):
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, m=mode: self.set_theme(m))
            title_row.addWidget(button)
        layout.addLayout(title_row)
        subtitle = QLabel("Upload PGN games to your Lichess studies.")
        subtitle.setObjectName("subtitle")
        layout.addWidget(subtitle)
        self.guide = QLabel("Start here: 1. Connect to Lichess   →   2. Add your PGN games   →   3. Choose a study and upload")
        self.guide.setWordWrap(True)
        layout.addWidget(self.guide)

        connection = QGroupBox("1 · Connect")
        line = QHBoxLayout(connection)
        self.connection_label = QLabel("Not connected. Sign in securely in your browser.")
        line.addWidget(self.connection_label, 1)
        self.connect_button = QPushButton("Connect to Lichess")
        self.disconnect_button = QPushButton("Disconnect")
        self.connect_button.clicked.connect(self.connect_account)
        self.disconnect_button.clicked.connect(self.disconnect_account)
        line.addWidget(self.connect_button)
        line.addWidget(self.disconnect_button)
        layout.addWidget(connection)

        inputs = QHBoxLayout()
        self.file_button = QPushButton("2 · Open PGN files…")
        self.paste_button = QPushButton("Paste PGN…")
        self.export_button = QPushButton("Export selected…")
        self.select_all_button = QPushButton("Select all")
        self.unselect_all_button = QPushButton("Unselect all")
        self.select_n_button = QPushButton("Select N games…")
        self.select_n_button.setToolTip("Enter a number. Check that many valid games at random and uncheck the rest.")
        self.select_all_button.setToolTip("Check all valid games in the list.")
        self.unselect_all_button.setToolTip("Uncheck every game. Keep all games in the list.")
        self.select_button = QPushButton("Select all ready")
        self.clear_button = QPushButton("Clear finished rows")
        self.reset_button = QPushButton("Clear list")
        self.reset_button.setToolTip("Reset the loaded game list. Keep your connection, appearance, upload records, and Lichess studies.")
        for b in (self.file_button, self.paste_button, self.export_button, self.clear_button, self.reset_button):
            inputs.addWidget(b)
        inputs.addStretch()
        self.file_button.clicked.connect(self.open_files)
        self.paste_button.clicked.connect(self.paste)
        self.export_button.clicked.connect(self.export_selected)
        self.select_all_button.clicked.connect(lambda: self.select_games("all"))
        self.unselect_all_button.clicked.connect(lambda: self.select_games("none"))
        self.select_n_button.clicked.connect(self.choose_game_count)
        self.select_button.clicked.connect(self.select_ready)
        self.clear_button.clicked.connect(self.clear_finished)
        self.reset_button.clicked.connect(self.clear_list)
        layout.addLayout(inputs)
        hint = QLabel("You can also drag PGN files here. Double-click a chapter name to edit it. Source files are never changed.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.game_model = GameTableModel(store, self)
        self.game_model.selection_changed.connect(self.update_counts)
        self.game_model.edit_error.connect(self.error)
        self.table = QTableView()
        self.table.setModel(self.game_model)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column, width in enumerate((48, 135, 135, 100, 65)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)
        selection = QHBoxLayout()
        for button in (self.select_all_button, self.unselect_all_button, self.select_button, self.select_n_button):
            selection.addWidget(button)
        self.count_label = QLabel()
        self.count_label.setWordWrap(True)
        selection.addWidget(self.count_label, 1)
        layout.addLayout(selection)

        target = QGroupBox("3 · Choose a study")
        target_layout = QVBoxLayout(target)
        target_row = QHBoxLayout()
        self.destination = QComboBox()
        self.destination.addItem("Create a new private study", "")
        self.destination.currentIndexChanged.connect(self.destination_changed)
        self.refresh_button = QPushButton("Refresh studies")
        self.refresh_button.clicked.connect(self.refresh_studies)
        target_row.addWidget(self.destination, 1)
        target_row.addWidget(self.refresh_button)
        target_layout.addLayout(target_row)
        self.new_name = QLineEdit()
        self.new_name.setPlaceholderText("Name for your new private study")
        self.new_name.setMaxLength(100)
        target_layout.addWidget(self.new_name)
        self.study_link = QLineEdit()
        self.study_link.setPlaceholderText("Or paste an existing study link / 8-character ID")
        target_layout.addWidget(self.study_link)
        study_hint = QLabel("New studies are private. Existing studies keep their current settings. Uploads add new chapters.")
        study_hint.setWordWrap(True)
        study_hint.setObjectName("hint")
        target_layout.addWidget(study_hint)
        layout.addWidget(target)

        actions = QHBoxLayout()
        self.upload_button = QPushButton("Upload selected games")
        self.upload_button.setObjectName("primary")
        self.retry_button = QPushButton("Retry / check unfinished")
        self.open_button = QPushButton("Open study")
        self.stop_button = QPushButton("Stop")
        self.upload_button.clicked.connect(lambda: self.upload(False))
        self.retry_button.clicked.connect(lambda: self.upload(True))
        self.open_button.clicked.connect(self.open_study)
        self.stop_button.clicked.connect(self.stop)
        for b in (self.upload_button, self.retry_button, self.open_button):
            actions.addWidget(b)
        actions.addStretch()
        actions.addWidget(self.stop_button)
        layout.addLayout(actions)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)
        self.status = QLabel("Ready. Add PGN files or paste your games to begin.")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status)
        self.busy_controls = [self.connect_button, self.disconnect_button, self.file_button, self.paste_button,
            self.export_button, self.select_button, self.select_all_button, self.unselect_all_button, self.select_n_button,
            self.clear_button, self.reset_button, self.destination, self.new_name,
            self.study_link, self.refresh_button, self.upload_button, self.retry_button, self.table]
        self.set_theme(store.get("theme", "light"), save=False)
        self.reload_table()
        self.set_busy(False)
        self.restore_connection()

    def set_theme(self, mode, save=True):
        self.setStyleSheet(stylesheet(mode == "dark"))
        self.light.setChecked(mode != "dark")
        self.dark.setChecked(mode == "dark")
        if save:
            self.store.set("theme", mode)

    def set_busy(self, busy):
        for widget in self.busy_controls:
            widget.setEnabled(not busy)
        self.stop_button.setEnabled(busy)
        self.progress_bar.setRange(0, 0 if busy else 1)
        if not busy:
            self.progress_bar.setValue(0)
            self.disconnect_button.setEnabled(self.api is not None)
            self.refresh_button.setEnabled(self.api is not None)
            self.upload_button.setEnabled(self.api is not None)
            self.retry_button.setEnabled(self.api is not None)
            self.destination_changed()
        self.open_button.setEnabled(bool(self.store.get("last_study")))

    def task(self, fn, done, message):
        if self.worker is not None:
            return
        self.status.setText(message)
        self.set_busy(True)
        self.worker = Worker(fn, self)
        self.task_done = done
        queued = Qt.ConnectionType.QueuedConnection
        self.worker.completed.connect(self.task_completed, queued)
        self.worker.failed.connect(self.error, queued)
        self.worker.progress.connect(self.on_progress, queued)
        self.worker.question.connect(self.answer_question, queued)
        self.worker.browser.connect(self.open_url, queued)
        self.worker.finished.connect(self.task_finished, queued)
        self.worker.start()

    @Slot(object)
    def task_completed(self, result):
        # Completion closures also touch widgets: run them on the UI thread.
        if self.task_done is not None:
            self.task_done(result)

    @Slot()
    def task_finished(self):
        worker = self.worker
        if self.question_dialog is not None:
            self.question_dialog.reject()
        self.worker = None
        self.task_done = None
        self.reload_table()
        self.set_busy(False)
        worker.deleteLater()

    @Slot(str)
    def error(self, message):
        self.status.setText(message)
        QMessageBox.warning(self, "Operation needs attention", message)

    @Slot(str, str)
    def answer_question(self, kind, message):
        worker = self.worker
        if worker is None or worker.cancel.is_set():
            return
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Duplicate game" if kind == "duplicate" else "Confirm upload")
        dialog.setIcon(QMessageBox.Icon.Question)
        dialog.setText(message)
        dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        self.question_dialog = dialog
        self.status.setText("Waiting for your choice: " + message)

        def answered(_):
            if self.question_dialog is dialog:
                self.question_dialog = None
            worker.answer = dialog.standardButton(dialog.clickedButton()) == QMessageBox.StandardButton.Yes
            worker.answer_ready.set()
            dialog.deleteLater()

        dialog.finished.connect(answered)
        # Return to the main event loop. Only the upload worker waits for input.
        dialog.open()

    def stop(self):
        if self.worker:
            self.worker.cancel.set()
            self.worker.answer_ready.set()
            if self.question_dialog is not None:
                self.question_dialog.reject()
            self.status.setText("Stopping after the current request is checked. Completed uploads will not be repeated.")

    @Slot(str, str, str)
    def on_progress(self, game_id, state, message):
        self.status.setText(f"{state.capitalize()}: {message}")
        row = self.store.game_state(game_id)
        if row is not None:
            self.game_model.update_state(row, state, message)
        self.update_counts()

    def restore_connection(self):
        saved = self.store.get("connection")
        if not saved:
            return
        if saved.get("expires", 0) <= time.time():
            self.status.setText("Saved connection expired. Click Connect to sign in again.")
            return
        try:
            self.api = Lichess(credentials.unprotect(saved["token"]))
            self.account = saved["account"]
            self.connection_label.setText(f'Saved connection: {saved["username"]}')
        except (RuntimeError, ValueError, KeyError):
            self.status.setText("Could not unlock the saved connection. Click Connect on this Windows account.")
        self.set_busy(False)

    def connect_account(self):
        def run(worker):
            token = oauth.connect(worker.browser.emit, worker.cancel)
            api = Lichess(token["access_token"])
            try:
                account = api.account()
                encrypted = credentials.protect(token["access_token"])
                self.store.set("connection", {"token": encrypted, "account": account["id"], "username": account["username"],
                    "expires": time.time() + token.get("expires_in", 0)})
                return api, account
            except Exception:
                api.close()
                raise
        def done(result):
            if self.api:
                self.api.close()
            self.api, account = result
            self.account = account["id"]
            self.connection_label.setText(f'Connected as {account["username"]}')
            self.status.setText("Connected. Add games, then name a new study or click Refresh studies.")
        self.task(run, done, "Your browser will open for Lichess sign-in. Passwords and authenticator codes stay on Lichess.")

    def disconnect_account(self):
        def run(worker):
            message = "Disconnected. The saved token was removed."
            try:
                self.api.revoke()
            except ApiError:
                message = "Disconnected locally. Lichess could not confirm token revocation; revoke it in Lichess account settings if needed."
            self.store.set("connection", None)
            self.api.close()
            return message
        def done(message):
            self.api = None
            self.account = ""
            self.connection_label.setText("Not connected.")
            self.status.setText(message)
            self.destination.clear()
            self.destination.addItem("Create a new private study", "")
        if self.api:
            self.task(run, done, "Disconnecting…")

    def refresh_studies(self):
        def run(worker):
            studies = self.api.list_studies(self.account)
            uploader = Uploader(self.api, self.store, self.account, worker.ask, worker.progress.emit, worker.cancel)
            uploader.recover_creations(studies)
            return studies
        def done(studies):
            last = self.store.get("last_study", "")
            self.destination.clear()
            self.destination.addItem("Create a new private study", "")
            for study in studies:
                self.destination.addItem(study["name"], study["id"])
                if study["id"] == last:
                    self.destination.setCurrentIndex(self.destination.count() - 1)
            self.status.setText(f"Loaded {len(studies)} studies. Choose one or create a new private study.")
        if self.api:
            self.task(run, done, "Loading your studies…")

    def destination_changed(self):
        self.new_name.setEnabled(self.worker is None and not self.destination.currentData())

    def open_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose PGN files", "", "PGN files (*.pgn);;All files (*)")
        if paths:
            self.import_paths(paths)

    def import_paths(self, paths):
        def run(worker):
            imported = 0
            for path in paths:
                if worker.cancel.is_set():
                    break
                p = Path(path)
                if p.stat().st_size > 50 * 1024 * 1024:
                    raise ValueError("A file exceeds 50 MB. Split it into smaller PGN files first.")
                try:
                    text = p.read_text(encoding="utf-8-sig")
                except UnicodeError:
                    raise ValueError("A PGN file is not UTF-8. Save it as UTF-8 in your editor and try again; no text was guessed or changed.") from None
                imported += self.add_text(text, worker)
            return imported
        self.task(run, lambda count: self.status.setText(f"Added {count} game rows. Invalid games are flagged and cannot be uploaded."), "Reading and validating PGN files…")

    def add_text(self, text, worker):
        games = parse_games(text)
        if not games:
            raise ValueError("No games found. Paste complete PGN text including its result marker.")
        count = 0
        for game in games:
            if worker.cancel.is_set():
                break
            self.store.add(game.raw, game.name, game.fingerprint, game.error)
            count += 1
        return count

    def paste(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Paste PGN games")
        dialog.resize(720, 500)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Paste one or more complete games below."))
        text = QPlainTextEdit()
        text.setPlaceholderText('[White "Player A"]\n[Black "Player B"]\n[Result "*"]\n\n1. e4 e5 *')
        layout.addWidget(text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Add games")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            value = text.toPlainText()
            self.task(lambda w: self.add_text(value, w), lambda count: self.status.setText(f"Added {count} game rows."), "Validating pasted PGN…")

    def reload_table(self):
        self.game_model.load_rows(self.store.games())
        self.update_counts()

    def update_counts(self):
        groups = self.store.game_counts()
        counts = {row["status"]: row["total"] for row in groups}
        total = sum(row["total"] for row in groups)
        selected = sum(row["selected"] for row in groups)
        self.count_label.setText(f'{total} games · {selected} selected · {counts.get("success", 0)} uploaded · {counts.get("failed", 0)} failed · {counts.get("invalid", 0)} invalid · {counts.get("uncertain", 0) + counts.get("discrepancy", 0)} need attention')

    def select_ready(self):
        self.select_games("ready")

    def select_games(self, mode):
        if self.worker is not None:
            return
        self.game_model.apply_selection(self.store.select_games(mode))

    def choose_game_count(self):
        if self.worker is not None:
            return
        available = sum(row["status"] != "invalid" for row in self.game_model.rows)
        if not available:
            self.status.setText("Load valid games before choosing a number.")
            return
        count, accepted = QInputDialog.getInt(self, "Select N games",
            "How many games should be checked at random?\nThis replaces the current checks and keeps the list order.",
            min(100, available), 1, available)
        if accepted:
            self.select_random_games(count)

    def select_random_games(self, count):
        if self.worker is not None:
            return
        self.game_model.apply_selection(self.store.select_random_games(count))
        self.status.setText(f"{count} games checked at random. Review the checks, then upload or export selected games.")

    def clear_finished(self):
        self.store.clear_finished()
        self.reload_table()

    def clear_list(self):
        if self.worker is not None or not self.store.games():
            return
        answer = QMessageBox.question(self, "Clear list",
            "Clear all loaded games from this list? Your connection, appearance, upload records, and Lichess studies will be kept.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.store.clear_list()
        self.reload_table()
        self.progress_bar.setValue(0)
        self.status.setText("List cleared. Open PGN files or paste games to start again.")

    def export_selected(self):
        rows = [r for r in self.store.games() if r["selected"] and r["status"] != "invalid"]
        if not rows:
            self.error("Select valid games to export first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export selected games", "selected-games.pgn", "PGN files (*.pgn)")
        if path:
            def run(worker):
                Path(path).write_text("\n\n".join(one_game(r["pgn"]).export() for r in rows) + "\n", encoding="utf-8")
            self.task(run, lambda _: self.status.setText("Selected games exported."), "Exporting selected games…")

    def upload(self, retry):
        if not self.api:
            return
        rows = [r for r in self.store.games() if r["selected"] and r["status"] not in {"invalid", "success", "skipped"}]
        if retry:
            rows = [r for r in rows if r["status"] in {"failed", "pending", "uncertain", "discrepancy"}]
        if not rows:
            self.error("Select at least one valid unfinished game first.")
            return
        destination = self.destination.currentData() or ""
        link = self.study_link.text().strip()
        if link:
            match = re.fullmatch(r"(?:https://lichess\.org/study/)?([A-Za-z0-9]{8})(?:/[A-Za-z0-9]{8})?/?", link)
            if not match:
                self.error("Enter a Lichess study URL or its 8-character study ID.")
                return
            destination = match.group(1)
        name = self.new_name.text().strip()
        has_fresh = any(not self.store.attempt(r["id"]) or self.store.attempt(r["id"])["state"] == "failed" for r in rows)
        if not destination and has_fresh and not 2 <= len(name) <= 100:
            self.error("Enter a name for your new private study, or select an existing study.")
            return
        def run(worker):
            uploader = Uploader(self.api, self.store, self.account, worker.ask, worker.progress.emit, worker.cancel)
            return uploader.run(rows, destination, name)
        def done(study_id):
            self.status.setText("Upload pass finished. Use Open study to review your games on Lichess; use Retry / check unfinished for pending work.")
            if study_id:
                self.study_link.setText(f"https://lichess.org/study/{study_id}")
        self.task(run, done, "Preparing selected games for upload…")

    def open_study(self):
        study_id = self.store.get("last_study")
        if study_id and re.fullmatch(r"[A-Za-z0-9]{8}", study_id):
            self.open_url(f"https://lichess.org/study/{study_id}")

    @Slot(str)
    def open_url(self, url):
        # Only deliberate Connect / Open study actions reach this method.
        if url.startswith("https://lichess.org/") and not QDesktopServices.openUrl(QUrl(url)):
            self.error("Windows could not open your default browser. Check your default browser settings.")

    def dragEnterEvent(self, event):
        if self.worker is None and event.mimeData().hasUrls() and all(u.isLocalFile() and u.toLocalFile().lower().endswith(".pgn") for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self.worker is None:
            self.import_paths([u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()])
            event.acceptProposedAction()

    def closeEvent(self, event):
        if self.worker is not None:
            self.stop()
            self.status.setText("Please wait for the current operation to stop, then close the app again.")
            event.ignore()
            return
        if self.api:
            self.api.close()
        event.accept()
