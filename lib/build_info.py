"""The short build label for the window header: version plus commit when both are known."""

import os


def version_text(root=None):
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    version = ""
    try:
        with open(os.path.join(root, "VERSION"), encoding="utf-8") as f:
            version = f.read().strip()
    except OSError:
        pass
    commit = os.environ.get("SEVENTHDROID_BUILD_COMMIT", "").strip()
    if not commit:
        try:
            with open(os.path.join(root, "BUILD_COMMIT"), encoding="utf-8") as f:
                commit = f.read().strip()
        except OSError:
            pass
    if not commit:
        try:
            with open(os.path.join(root, ".git", "HEAD"), encoding="utf-8") as f:
                head = f.read().strip()
            if head.startswith("ref: "):
                ref = os.path.join(root, ".git", *head[5:].split("/"))
                with open(ref, encoding="utf-8") as f:
                    commit = f.read().strip()
            else:
                commit = head
            commit = commit[:7]
        except OSError:
            pass
    if version and commit:
        return "v%s+%s" % (version, commit)
    return "v%s" % version if version else commit


def is_canary(root=None):
    """Whether this is a Canary, the pre-release build: a "-" in its version."""
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        with open(os.path.join(root, "VERSION"), encoding="utf-8") as f:
            return "-" in f.read()
    except OSError:
        return False


def is_stable_release(root=None):
    """Whether this is a stable release: not a Canary (a "-" in its version) and not a source checkout."""
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        with open(os.path.join(root, "VERSION"), encoding="utf-8") as f:
            version = f.read().strip()
    except OSError:
        return False
    return "-" not in version and not os.path.exists(os.path.join(root, ".git"))
