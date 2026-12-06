"""Lightweight game metadata for a Qt table view; no per-cell widgets or PGNs."""
import re
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal


class GameTableModel(QAbstractTableModel):
    selection_changed = Signal()
    edit_error = Signal(str)
    HEADERS = ("Use", "White", "Black", "Date", "Result", "Chapter name", "Status")

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store = store
        self.rows = []
        self.positions = {}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            if orientation == Qt.Orientation.Horizontal and 0 <= section < len(self.HEADERS):
                return self.HEADERS[section]
            if orientation == Qt.Orientation.Vertical:
                return section + 1
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        row, column = self.rows[index.row()], index.column()
        if role == Qt.ItemDataRole.UserRole:
            return row["id"]
        if role == Qt.ItemDataRole.CheckStateRole and column == 0 and row["status"] != "invalid":
            return Qt.CheckState.Checked if row["selected"] else Qt.CheckState.Unchecked
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole, Qt.ItemDataRole.ToolTipRole):
            if column == 0:
                return ""
            if 1 <= column <= 4:
                return row["headers"][column - 1]
            if column == 5:
                return row["name"]
            if column == 6:
                if role == Qt.ItemDataRole.ToolTipRole:
                    return row["message"]
                return row["status_text"]
        return None

    def flags(self, index):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return Qt.ItemFlag.NoItemFlags
        row = self.rows[index.row()]
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() == 0 and row["status"] != "invalid":
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        if index.column() == 5 and row["status"] in {"ready", "failed"}:
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return False
        row = self.rows[index.row()]
        if index.column() == 0 and role == Qt.ItemDataRole.CheckStateRole and row["status"] != "invalid":
            selected = value in (Qt.CheckState.Checked, Qt.CheckState.Checked.value)
            self.store.update(row["id"], selected=selected)
            row["selected"] = selected
            self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
            self.selection_changed.emit()
            return True
        if index.column() == 5 and role == Qt.ItemDataRole.EditRole and row["status"] in {"ready", "failed"}:
            name = str(value).strip()
            if not 1 <= len(name) <= 100:
                self.edit_error.emit("Chapter names must contain 1–100 characters.")
                return False
            self.store.update(row["id"], name=name)
            row["name"] = name
            self.dataChanged.emit(index, index, [Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole, Qt.ItemDataRole.ToolTipRole])
            return True
        return False

    @staticmethod
    def status_text(row, progress_state="", progress_message=""):
        state, message = row["status"], row["message"]
        if progress_state == "uploading" and state == "pending":
            state, message = progress_state, progress_message
        label = "Uploaded" if state == "success" else state.capitalize()
        return label + (": " + message if message else "")

    def load_rows(self, source_rows):
        rows = []
        for source in source_rows:
            headers = dict(re.findall(r'^\[(White|Black|Date|Result)\s+"([^"\n]*)"\]', source["pgn"], re.MULTILINE))
            row = {key: source[key] for key in ("id", "name", "status", "message", "selected")}
            row["headers"] = tuple(headers.get(key, "?") for key in ("White", "Black", "Date", "Result"))
            row["status_text"] = self.status_text(row)
            rows.append(row)
        self.beginResetModel()
        self.rows = rows
        self.positions = {row["id"]: index for index, row in enumerate(rows)}
        self.endResetModel()

    def update_state(self, state, progress_state="", progress_message=""):
        position = self.positions.get(state["id"])
        if position is None:
            return
        row = self.rows[position]
        row.update(state)
        row["status_text"] = self.status_text(row, progress_state, progress_message)
        self.dataChanged.emit(self.index(position, 0), self.index(position, 6), [])

    def apply_selection(self, selected_ids):
        # One change notification for the checkbox column. Qt repaints the visible
        # cells; thousands of item objects and resize calculations are unnecessary.
        selected_ids = set(selected_ids)
        for row in self.rows:
            row["selected"] = row["id"] in selected_ids
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 0), [Qt.ItemDataRole.CheckStateRole])
        self.selection_changed.emit()
