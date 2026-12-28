"""Start the memory server with its data in the current folder.

It normally keeps one file inside its own package, so each case would see the changes
that earlier cases made. With this and --files, every case starts from a fresh copy.
"""

import os
import shutil
import subprocess
import sys

# Pinned, so the results can be repeated.
VERSION = "2.2.4"

npx = shutil.which("npx")
if npx is None:
    sys.exit("npx was not found; install Node.js")
os.environ["MEMORY_FILE_PATH"] = os.path.abspath("memory.jsonl")
command = [npx, "-y", f"@modelcontextprotocol/server-memory@{VERSION}"]
sys.exit(subprocess.run(command, check=False).returncode)
