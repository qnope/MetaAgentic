import os
import tempfile

# Runs launched by the tests register themselves (metaagentic/runs.py): keep that registry out
# of the user's home.
os.environ["METAAGENTIC_HOME"] = tempfile.mkdtemp(prefix="metaagentic-tests-")
