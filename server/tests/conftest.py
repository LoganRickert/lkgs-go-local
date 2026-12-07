import os
import tempfile

_root = tempfile.mkdtemp(prefix="lkgs-test-")
os.environ["LKGS_DATA_DIR"] = _root
os.environ["LKGS_DISABLE_SCAN"] = "true"
os.environ["LKGS_DISABLE_WORKER"] = "true"
