from collections.abc import Callable, Iterator

from app.schemas.chunkschema import Chunk
from app.schemas.deltaschema import ParsedCommit


def parsed_commit_to_chunks(parsed_commit: ParsedCommit) -> list[Chunk]:
    chunks = []
    parsed_files = parsed_commit.files
    for parsed_file in parsed_files:

        for hunk in parsed_file.hunks:

            lines = []

            for line in hunk.lines:

                if line.change_type == "added":
                    lines.append("+" + line.content)

                elif line.change_type == "removed":
                    lines.append("-" + line.content)

                else:
                    # unchanged/context line
                    lines.append(" " + line.content)

            content = "\n".join(lines)

            chunk = Chunk(
                file_path=parsed_file.path,
                change_type=parsed_file.change_type,
                old_start=hunk.old_start,
                old_count=hunk.old_count,
                new_start=hunk.new_start,
                new_count=hunk.new_count,
                content=content,
                commit_message=parsed_commit.commit_message,
                commit_hash=parsed_commit.commit_hash
            )

            chunks.append(chunk)

    return chunks


def _chunk_part(chunk: Chunk, lines: list[str], old_line: int, new_line: int) -> Chunk:
    old_count = sum(line[0] != "+" for line in lines)
    new_count = sum(line[0] != "-" for line in lines)
    return chunk.model_copy(update={
        "content": "\n".join(lines),
        "old_start": old_line if old_count else old_line - 1,
        "old_count": old_count,
        "new_start": new_line if new_count else new_line - 1,
        "new_count": new_count,
    })


def split_chunk(chunk: Chunk, fits: Callable[[Chunk], bool]) -> Iterator[Chunk]:
    """Split on diff line boundaries and recalculate the Git hunk ranges."""
    if fits(chunk):
        yield chunk
        return

    old_line = chunk.old_start + (chunk.old_count == 0)
    new_line = chunk.new_start + (chunk.new_count == 0)
    pending: list[str] = []
    for line in chunk.content.split("\n"):
        if fits(_chunk_part(chunk, [*pending, line], old_line, new_line)):
            pending.append(line)
            continue

        if pending:
            part = _chunk_part(chunk, pending, old_line, new_line)
            yield part
            old_line += part.old_count
            new_line += part.new_count
            pending = []

        whole_line = _chunk_part(chunk, [line], old_line, new_line)
        if fits(whole_line):
            pending.append(line)
        else:
            yield from _split_long_line(whole_line, fits)
            old_line += whole_line.old_count
            new_line += whole_line.new_count

    if pending:
        yield _chunk_part(chunk, pending, old_line, new_line)


def _split_long_line(chunk: Chunk, fits: Callable[[Chunk], bool]) -> Iterator[Chunk]:
    """Keep every fragment of one long source line anchored to that same line."""
    prefix, remaining = chunk.content[0], chunk.content[1:]
    if not remaining:
        raise ValueError("The embedding budget is too small for one diff line")
    while remaining:
        low, high = 1, len(remaining)
        best = 0
        while low <= high:
            length = (low + high) // 2
            candidate = chunk.model_copy(update={"content": prefix + remaining[:length]})
            if fits(candidate):
                best = length
                low = length + 1
            else:
                high = length - 1
        if not best:
            raise ValueError("The embedding budget is too small for one diff line")
        yield chunk.model_copy(update={"content": prefix + remaining[:best]})
        remaining = remaining[best:]


