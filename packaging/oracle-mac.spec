# PyInstaller spec for Oracle.app (macOS, Apple silicon).
# Build from the repository root:  pyinstaller packaging/oracle-mac.spec --noconfirm --clean
# Output: dist/Oracle.app. CI then puts whisper-server (built with Metal) into
# Oracle.app/Contents/Resources/whisper/, signs the app ad hoc and zips it with ditto.
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).parent  # noqa: F821 (SPECPATH is provided by PyInstaller)
VERSION = re.search(r'__version__\s*=\s*"([^"]+)"', (ROOT / "oracle" / "__init__.py").read_text()).group(1)
ICNS = ROOT / "packaging" / "oracle.icns"  # made by make_icons.py --icns (CI)

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "oracle" / "web"), "oracle/web")],
    binaries=collect_dynamic_libs("sherpa_onnx"),
    hiddenimports=["pystray._darwin", "oracle.main", "oracle.app", "oracle.gateway", "oracle.remote",
                   "oracle.extract", "oracle.projects", "oracle.tools.files", "oracle.screen",
                   "oracle.macscreen", "oracle.macsys", "oracle.speech", "oracle.seal",
                   *collect_submodules("sherpa_onnx"), *collect_submodules("pypdf"),
                   "pi_heif", *collect_submodules("pi_heif"),
                   *collect_submodules("truststore")],
    excludes=["tkinter", "unittest", "pydoc", "test", "lib2to3", "IPython", "numpy"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Oracle",
    console=False,
    argv_emulation=False,
    target_arch="arm64",
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Oracle", upx=False)  # noqa: F821
app = BUNDLE(  # noqa: F821
    coll,
    name="Oracle.app",
    icon=str(ICNS) if ICNS.is_file() else None,
    bundle_identifier="com.exnihilo34.oracle",
    version=VERSION,
    info_plist={
        "CFBundleName": "Oracle",
        "CFBundleDisplayName": "Oracle",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSMinimumSystemVersion": "13.0",
        # A menu bar app: an icon at the top of the screen, no Dock icon (like the Windows tray).
        "LSUIElement": True,
        "NSHighResolutionCapable": True,
        "NSMicrophoneUsageDescription": "Oracle listens only while you hold the microphone button, "
                                        "to turn your speech into text on this Mac.",
        "NSAppleEventsUsageDescription": "Oracle shows its questions and messages in standard Mac dialogs.",
        "NSLocalNetworkUsageDescription": "Oracle talks to your other computers running Oracle, "
                                          "to share their memory for big AI models.",
    },
)
