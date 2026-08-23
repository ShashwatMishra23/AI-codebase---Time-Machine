import re

from app.schemas.deltaschema import ParsedFile, ParsedHunk, ParsedLine

HUNK_REGEX = re.compile(
    r"@@ -(?P<old_start>\d+)(?:,(?P<old_count>\d+))? "
    r"\+(?P<new_start>\d+)(?:,(?P<new_count>\d+))? @@"
)


def parse_diff(diff: str) -> list[ParsedFile]:

    files: list[ParsedFile] = []

    current_file = None
    current_hunk = None

    old_line = 0
    new_line = 0

    for line in diff.splitlines():

        # -----------------------------
        # New file
        # -----------------------------
        if line.startswith("diff --git"):

            if current_hunk:
                current_file.hunks.append(current_hunk)
                current_hunk = None

            if current_file:
                files.append(current_file)

            path = line.split()[-1][2:]  # remove "b/"

            current_file = ParsedFile(
                path=path,
                change_type="modified",
                hunks=[]
            )

            continue

        # -----------------------------
        # Ignore metadata
        # -----------------------------
        if line.startswith(("index ",
                            "--- ",
                            "+++ ",
                            "new file mode",
                            "deleted file mode",
                            "similarity index",
                            "rename from",
                            "rename to")):
            continue

        # -----------------------------
        # New hunk
        # -----------------------------
        if line.startswith("@@"):

            if current_hunk:
                current_file.hunks.append(current_hunk)

            match = HUNK_REGEX.match(line)

            if not match:
                raise ValueError(f"Invalid hunk header: {line}")

            old_start = int(match.group("old_start"))
            new_start = int(match.group("new_start"))

            old_count = int(match.group("old_count") or 1)
            new_count = int(match.group("new_count") or 1)

            current_hunk = ParsedHunk(
                old_start=old_start,
                new_start=new_start,
                old_count=old_count,
                new_count=new_count,
                lines=[]
            )

            old_line = old_start
            new_line = new_start

            continue

        # Ignore everything outside hunks
        if current_hunk is None:
            continue

        # -----------------------------
        # Added
        # -----------------------------
        if line.startswith("+"):

            current_hunk.lines.append(
                ParsedLine(
                    change_type="added",
                    old_line=None,
                    new_line=new_line,
                    content=line[1:]
                )
            )

            new_line += 1
            continue

        # -----------------------------
        # Removed
        # -----------------------------
        if line.startswith("-"):

            current_hunk.lines.append(
                ParsedLine(
                    change_type="removed",
                    old_line=old_line,
                    new_line=None,
                    content=line[1:]
                )
            )

            old_line += 1
            continue

        # -----------------------------
        # Unchanged
        # -----------------------------
        if line.startswith(" "):

            current_hunk.lines.append(
                ParsedLine(
                    change_type="unchanged",
                    old_line=old_line,
                    new_line=new_line,
                    content=line[1:]
                )
            )

            old_line += 1
            new_line += 1

    # Save last hunk
    if current_hunk:
        current_file.hunks.append(current_hunk)

    # Save last file
    if current_file:
        files.append(current_file)

    return files

diff = """diff --git a/app.py b/app.py
index 1234567..89abcde 100644
--- a/app.py
+++ b/app.py
@@ -1,10 +1,12 @@
 def greet():
-    print("Hello")
+    print("Hello, world!")

 def add(a, b):
     return a + b

+def multiply(a, b):
+    return a * b
+
 def main():
     greet()
     print(add(2, 3))
diff --git a/utils.py b/utils.py
index abcdef1..1234567 100644
--- a/utils.py
+++ b/utils.py
@@ -1,8 +1,10 @@
 def calculate_average(numbers):
-    return sum(numbers) / len(numbers)
+    if not numbers:
+        return 0
+    return sum(numbers) / len(numbers)

 def maximum(numbers):
     return max(numbers)
diff --git a/config.py b/config.py
deleted file mode 100644
index 1234567..0000000
--- a/config.py
+++ /dev/null
@@ -1,5 +0,0 @@
-DEBUG = True
-PORT = 8000
-DATABASE_URL = "sqlite:///app.db"
-
-print("Configuration loaded")
diff --git a/logger.py b/logger.py
new file mode 100644
index 0000000..abcdef1
--- /dev/null
+++ b/logger.py
@@ -0,0 +1,8 @@
+import logging
+
+logger = logging.getLogger(__name__)
+
+def log_message(message):
+    logger.info(message)
+
+def log_error(error):
+    logger.error(error)"""

print(parse_diff(diff))

    