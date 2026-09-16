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




