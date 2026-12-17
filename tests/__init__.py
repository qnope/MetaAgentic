import os
import tempfile

# Runs launched by the tests register themselves (metaagentic/runs.py): keep that registry out
# of the user's home.
os.environ["METAAGENTIC_HOME"] = tempfile.mkdtemp(prefix="metaagentic-tests-")
# Scripts ask the user in a browser page by default (ask_user.py); tests answer in the terminal
# through injected `ask` functions, so no page is opened.
os.environ["METAAGENTIC_ASK_MODE"] = "terminal"
