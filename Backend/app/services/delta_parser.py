from codecs import escape_decode
import re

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
    """Decode a Git path, whose quotes and escapes follow C conventions."""
    if value.startswith('"') and value.endswith('"'):
        return escape_decode(value[1:-1].encode("utf-8"))[0].decode("utf-8", "replace")
    return value


def _path_from_same_name_header(header: str) -> str:
    # Sections without ---/+++ or rename metadata use the same path on both sides.
    midpoint = len(header) // 2
    if header[midpoint] != " ":
        raise ValueError(f"Invalid diff file paths: {header}")
    old_path = _parse_git_path(header[:midpoint])
    new_path = _parse_git_path(header[midpoint + 1:])
    if not old_path.startswith("a/") or not new_path.startswith("b/") or old_path[2:] != new_path[2:]:
        raise ValueError(f"Invalid diff file paths: {header}")
    return new_path[2:]


def parse_diff(diff: str) -> list[ParsedFile]:
    if not isinstance(diff, str):
        raise TypeError("diff must be a string")

    files: list[ParsedFile] = []

    current_file: ParsedFile | None = None
    current_hunk: ParsedHunk | None = None
    file_header = ""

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
        if not current_file.path:
            current_file.path = _path_from_same_name_header(file_header)
        files.append(current_file)
        current_file = None

    for line in diff.split("\n"):

        # Start of another file
        if line.startswith("diff --git "):
            save_current_file()

            file_header = line.removeprefix("diff --git ")
            current_file = ParsedFile(
                path="",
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

        if line.startswith("copy to "):
            current_file.change_type = "added"
            current_file.path = _parse_git_path(line.removeprefix("copy to "))
            continue

        # /dev/null as the old path means the file was added
        if line.startswith("--- "):
            old_path = line.removeprefix("--- ").removesuffix("\t")

            if old_path == "/dev/null":
                current_file.change_type = "added"
            else:
                current_file.path = _remove_git_prefix(_parse_git_path(old_path))

            continue

        # /dev/null as the new path means the file was deleted
        if line.startswith("+++ "):
            new_path = line.removeprefix("+++ ").removesuffix("\t")

            if new_path == "/dev/null":
                current_file.change_type = "removed"
            else:
                current_file.path = _remove_git_prefix(_parse_git_path(new_path))

            continue

        # Other metadata such as index and similarity index is ignored

    save_current_file()

    return files
