import os
import subprocess
import tempfile

STARTER = os.path.join(os.path.dirname(__file__), "..", "examples", "starter-app")


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.email=test@example.com", "-c", "user.name=test", *args],
                   cwd=cwd, check=True, capture_output=True)


def make_repo(prefix="pw-"):
    root = tempfile.mkdtemp(prefix=prefix)
    git(root, "init", "-q", "-b", "main")
    with open(os.path.join(root, "notes.txt"), "w") as f:
        f.write("original\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "init")
    return os.path.realpath(root)
