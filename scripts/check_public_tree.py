"""Flag tracked paths that could expose private contest or runtime files."""

import subprocess
from pathlib import PurePosixPath


def git(*args):
    return subprocess.check_output(["git", *args]).decode("utf-8", errors="surrogateescape")


def private_path(name):
    path = PurePosixPath(name.lower())
    basename = path.name
    return (
        any(part.startswith("bytecity_aihackathon_ruet_csefest_2k27") for part in path.parts)
        or path.parts[:1] in {("data",), ("backups",)}
        or basename == "night_watch_night_0.json"
        or ((basename == ".env" or basename.startswith(".env.")) and basename != ".env.example")
        or basename.endswith((".pdf", ".pem", ".key", ".ppk", ".db", ".db-wal", ".db-shm",
                              ".db-journal", ".sqlite", ".sqlite3", ".sqlite-wal",
                              ".sqlite-shm", ".sqlite-journal", ".sqlite3-wal", ".sqlite3-shm",
                              ".sqlite3-journal", ".sqlite3.lock"))
    )


def main():
    if git("rev-parse", "--is-shallow-repository").strip() != "false":
        raise SystemExit("Use a full Git checkout to review publication paths in history.")
    names = set(git("ls-files", "-z").split("\0"))
    names.update(git("log", "--all", "--format=", "--name-only", "-z").split("\0"))
    flagged = sorted(name for name in names if name and private_path(name))
    if flagged:
        for name in flagged:
            print(f"Review tracked path: {name!r}")
        return 1
    print("No private fixture, runtime database or key paths found in the tracked files and refs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
