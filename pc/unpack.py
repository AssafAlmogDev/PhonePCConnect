"""Runs before everything else in the .exe: unpacks the libraries (see PrivacyScreen.spec) into the
program's own temporary folder, which is deleted again when the program ends."""
import importlib
import os
import sys
import tarfile

with tarfile.open(os.path.join(sys._MEIPASS, "libs.tar.xz"), "r:xz") as t:
    t.extractall(sys._MEIPASS)
importlib.invalidate_caches()
