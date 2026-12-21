# PyInstaller recipe. Leaves out big libraries the app never uses, and packs the rest with LZMA
# (much smaller than PyInstaller's own zlib), so the .exe fits in Telegram's 50 MB bot limit.
import lzma
import os
import tarfile
from PyInstaller.utils.hooks import collect_all
data, bins, hidden = collect_all("dxcam")
SKIP = ("opengl32sw", "d3dcompiler", "qt5quick", "qt5qml", "qt5svg", "qt5network", "qt5websockets", "qt5dbus",
        "libglesv2", "libegl", "translations", "imageformats", "opencv")
a = Analysis([os.path.join(SPECPATH, "app.py")], binaries=bins, hiddenimports=hidden,
             datas=data + [(os.path.join(SPECPATH, "icon.png"), ".")],
             runtime_hooks=[os.path.join(SPECPATH, "unpack.py")],
             excludes=["cv2", "tkinter", "PIL", "matplotlib", "scipy", "pandas"])
keep = lambda t: [x for x in t if not any(s in x[0].lower() for s in SKIP)]
a.binaries, a.datas = keep(a.binaries), keep(a.datas)
# Python itself and what unpack.py needs must stay outside the pack.
BOOT = ("python3", "vcruntime", "ucrtbase", "api-ms", "_lzma", "_bz2", "liblzma", "zlib", "base_library")
boot = lambda n: "/" not in n.replace("\\", "/") and n.lower().startswith(BOOT)
packed = [x for x in a.binaries + a.datas if not boot(x[0]) and x[2] != "SYMLINK"]
os.makedirs(workpath, exist_ok=True)
pack = os.path.join(workpath, "libs.tar.xz")
filters = [{"id": lzma.FILTER_X86}, {"id": lzma.FILTER_LZMA2, "preset": 7, "dict_size": 64 << 20}]
with lzma.open(pack, "wb", filters=filters) as z, tarfile.open(fileobj=z, mode="w") as t:
    for name, src, _ in packed:
        t.add(src, name.replace("\\", "/"), recursive=False)
names = {x[0] for x in packed}
a.binaries = [x for x in a.binaries if x[0] not in names]
a.datas = [x for x in a.datas if x[0] not in names] + [("libs.tar.xz", pack, "DATA")]
exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, name="PCRemote", console=False,
          icon=os.path.join(SPECPATH, "icon.ico"))
