import re
import shlex

from app.schemas.deltaschema import ParsedFile, ParsedHunk, ParsedLine


HUNK_REGEX = re.compile(
    r"^@@ -(?P<old_start>\d+)(?:,(?P<old_count>\d+))? "
    r"\+(?P<new_start>\d+)(?:,(?P<new_count>\d+))? @@"
)


def _remove_git_prefix(path: str) -> str:
    """Remove Git's a/ or b/ path prefix."""
    if path.startswith(("a/", "b/")):
        return path[2:]

    return path


def _parse_git_path(value: str) -> str:
    """Parse paths safely, including paths containing spaces."""
    parts = shlex.split(value.strip())

    if not parts:
        raise ValueError(f"Invalid Git path: {value!r}")

    return _remove_git_prefix(parts[0])


def parse_diff(diff: str) -> list[ParsedFile]:
    if not isinstance(diff, str):
        raise TypeError("diff must be a string")

    files: list[ParsedFile] = []

    current_file: ParsedFile | None = None
    current_hunk: ParsedHunk | None = None

    old_line = 0
    new_line = 0

    def save_current_hunk() -> None:
        nonlocal current_hunk

        if current_hunk is None:
            return

        if current_file is None:
            raise ValueError("Found a diff hunk without a file")

        current_file.hunks.append(current_hunk)
        current_hunk = None

    def save_current_file() -> None:
        nonlocal current_file

        if current_file is None:
            return

        save_current_hunk()
        files.append(current_file)
        current_file = None

    for line in diff.splitlines():

        # Start of another file
        if line.startswith("diff --git "):
            save_current_file()

            parts = shlex.split(line)

            if len(parts) < 4:
                raise ValueError(f"Invalid diff header: {line}")

            new_path = _remove_git_prefix(parts[3])

            current_file = ParsedFile(
                path=new_path,
                change_type="modified",
                hunks=[],
            )

            continue

        # Start of another hunk
        if line.startswith("@@"):
            if current_file is None:
                raise ValueError(
                    "Found a hunk before a 'diff --git' file header"
                )

            save_current_hunk()

            match = HUNK_REGEX.match(line)

            if match is None:
                raise ValueError(f"Invalid hunk header: {line}")

            old_start = int(match.group("old_start"))
            new_start = int(match.group("new_start"))

            old_count = int(match.group("old_count") or 1)
            new_count = int(match.group("new_count") or 1)

            current_hunk = ParsedHunk(
                old_start=old_start,
                old_count=old_count,
                new_start=new_start,
                new_count=new_count,
                lines=[],
            )

            old_line = old_start
            new_line = new_start

            continue

        # Parse lines inside the current hunk
        if current_hunk is not None:

            # Git marker; it is not an actual source-code line
            if line.startswith("\\ No newline at end of file"):
                continue

            if line.startswith("+"):
                current_hunk.lines.append(
                    ParsedLine(
                        change_type="added",
                        old_line=None,
                        new_line=new_line,
                        content=line[1:],
                    )
                )

                new_line += 1
                continue

            if line.startswith("-"):
                current_hunk.lines.append(
                    ParsedLine(
                        change_type="removed",
                        old_line=old_line,
                        new_line=None,
                        content=line[1:],
                    )
                )

                old_line += 1
                continue

            if line.startswith(" "):
                current_hunk.lines.append(
                    ParsedLine(
                        change_type="unchanged",
                        old_line=old_line,
                        new_line=new_line,
                        content=line[1:],
                    )
                )

                old_line += 1
                new_line += 1
                continue

        # Remaining lines are file-level metadata
        if current_file is None:
            continue

        if line.startswith("new file mode"):
            current_file.change_type = "added"
            continue

        if line.startswith("deleted file mode"):
            current_file.change_type = "removed"
            continue

        if line.startswith("rename from "):
            current_file.change_type = "renamed"
            continue

        if line.startswith("rename to "):
            current_file.change_type = "renamed"
            current_file.path = _parse_git_path(
                line.removeprefix("rename to ")
            )
            continue

        # /dev/null as the old path means the file was added
        if line.startswith("--- "):
            old_path = line.removeprefix("--- ").strip()

            if old_path == "/dev/null":
                current_file.change_type = "added"

            continue

        # /dev/null as the new path means the file was deleted
        if line.startswith("+++ "):
            new_path = line.removeprefix("+++ ").strip()

            if new_path == "/dev/null":
                current_file.change_type = "removed"
            else:
                current_file.path = _parse_git_path(new_path)

            continue

        # Other metadata such as index and similarity index is ignored

    save_current_file()

    return files