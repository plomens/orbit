# PyInstaller runtime hook for the Orbit WebEngine build.
import os

os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox --disable-gpu --disable-software-rasterizer")
os.environ.setdefault("QT_OPENGL", "software")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
