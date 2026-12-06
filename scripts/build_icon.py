"""Render the approved SVG into Windows icon sizes without opening a window."""
from pathlib import Path
import struct

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer


ROOT = Path(__file__).resolve().parents[1]
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def build_icon():
    renderer = QSvgRenderer(str(ROOT / "assets/app-icon.svg"))
    if not renderer.isValid():
        raise RuntimeError("The app icon SVG could not be loaded")
    frames = []
    for size in SIZES:
        image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        renderer.render(painter)
        painter.end()
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not image.save(buffer, "PNG"):
            raise RuntimeError(f"Could not render the {size}-pixel icon")
        frames.append(bytes(buffer.data()))
    offset = 6 + 16 * len(SIZES)
    directory = bytearray(struct.pack("<HHH", 0, 1, len(SIZES)))
    for size, frame in zip(SIZES, frames):
        dimension = 0 if size == 256 else size
        directory.extend(struct.pack("<BBBBHHII", dimension, dimension, 0, 0,
                                     1, 32, len(frame), offset))
        offset += len(frame)
    target = ROOT / "src/lichess_study_creator/resources/app-icon.ico"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(bytes(directory) + b"".join(frames))
    print(f"App icon ready: {len(SIZES)} sizes, 16 through 256 pixels")


if __name__ == "__main__":
    build_icon()
