import os
import tempfile

# keep console.py's saved state (shared-reverb snapshot) out of the real home directory
os.environ.setdefault("ORION_STATE_DIR", tempfile.mkdtemp(prefix="orion-test-"))
