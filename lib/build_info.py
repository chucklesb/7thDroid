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
