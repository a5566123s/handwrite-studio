from contextlib import contextmanager
from pathlib import Path
import sys
import shutil
from uuid import uuid4

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
LIBRARY = PROJECT / 'assets/library'
if not __debug__:
    raise RuntimeError("Geometry checks require Python without -O")
sys.path.insert(0, str(PROJECT / 'engine'))

def native_modules():
    import native
    return (native,)

@contextmanager
def staging(work):
    folder = work / uuid4().hex
    folder.mkdir()
    try:
        yield folder
    finally:
        if folder.resolve().parent == work.resolve():
            shutil.rmtree(folder)
