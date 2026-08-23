from app.schemas.chunkschema import Chunk
from app.schemas.deltaschema import ParsedFile, ParsedHunk, ParsedLine


def parsed_files_to_chunks(parsed_files: list[ParsedFile]) -> list[Chunk]:
    chunks = []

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
                content=content
            )

            chunks.append(chunk)

    return chunks

parsed_file = [ParsedFile(path='app.py', change_type='modified', hunks=[ParsedHunk(old_start=1, new_start=1, old_count=10, new_count=12, lines=[ParsedLine(change_type='unchanged', old_line=1, new_line=1, content='def greet():'), ParsedLine(change_type='removed', old_line=2, new_line=None, content='    print("Hello")'), ParsedLine(change_type='added', old_line=None, new_line=2, content='    print("Hello, world!")'), ParsedLine(change_type='unchanged', old_line=3, new_line=3, content='def add(a, b):'), ParsedLine(change_type='unchanged', old_line=4, new_line=4, content='    return a + b'), ParsedLine(change_type='added', old_line=None, new_line=5, content='def multiply(a, b):'), ParsedLine(change_type='added', old_line=None, new_line=6, content='    return a * b'), ParsedLine(change_type='added', old_line=None, new_line=7, content=''), ParsedLine(change_type='unchanged', old_line=5, new_line=8, content='def main():'), ParsedLine(change_type='unchanged', old_line=6, new_line=9, content='    greet()'), ParsedLine(change_type='unchanged', old_line=7, new_line=10, content='    print(add(2, 3))')])]), ParsedFile(path='utils.py', change_type='modified', hunks=[ParsedHunk(old_start=1, new_start=1, old_count=8, new_count=10, lines=[ParsedLine(change_type='unchanged', old_line=1, new_line=1, content='def calculate_average(numbers):'), ParsedLine(change_type='removed', old_line=2, new_line=None, content='    return sum(numbers) / len(numbers)'), ParsedLine(change_type='added', old_line=None, new_line=2, content='    if not numbers:'), ParsedLine(change_type='added', old_line=None, new_line=3, content='        return 0'), ParsedLine(change_type='added', old_line=None, new_line=4, content='    return sum(numbers) / len(numbers)'), ParsedLine(change_type='unchanged', old_line=3, new_line=5, content='def maximum(numbers):'), ParsedLine(change_type='unchanged', old_line=4, new_line=6, content='    return max(numbers)')])]), ParsedFile(path='config.py', change_type='modified', hunks=[ParsedHunk(old_start=1, new_start=0, old_count=5, new_count=0, lines=[ParsedLine(change_type='removed', old_line=1, new_line=None, content='DEBUG = True'), ParsedLine(change_type='removed', old_line=2, new_line=None, content='PORT = 8000'), ParsedLine(change_type='removed', old_line=3, new_line=None, content='DATABASE_URL = "sqlite:///app.db"'), ParsedLine(change_type='removed', old_line=4, new_line=None, content=''), ParsedLine(change_type='removed', old_line=5, new_line=None, content='print("Configuration loaded")')])]), ParsedFile(path='logger.py', change_type='modified', hunks=[ParsedHunk(old_start=0, new_start=1, old_count=0, new_count=8, lines=[ParsedLine(change_type='added', old_line=None, new_line=1, content='import logging'), ParsedLine(change_type='added', old_line=None, new_line=2, content=''), ParsedLine(change_type='added', old_line=None, new_line=3, content='logger = logging.getLogger(__name__)'), ParsedLine(change_type='added', old_line=None, new_line=4, content=''), ParsedLine(change_type='added', old_line=None, new_line=5, content='def log_message(message):'), ParsedLine(change_type='added', old_line=None, new_line=6, content='    logger.info(message)'), ParsedLine(change_type='added', old_line=None, new_line=7, content=''), ParsedLine(change_type='added', old_line=None, new_line=8, content='def log_error(error):'), ParsedLine(change_type='added', old_line=None, new_line=9, content='    logger.error(error)')])])]
chunks = parsed_files_to_chunks(parsed_file)
for chunk in chunks:
    print(f"File: {chunk.file_path}")
    print(f"Change type: {chunk.change_type}")
    print(f"Old location: {chunk.old_start}, {chunk.old_count}")
    print(f"New location: {chunk.new_start}, {chunk.new_count}")
    print()
    print(chunk.content)
    print("=" * 60)