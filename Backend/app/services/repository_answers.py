import re
from itertools import zip_longest

from app.schemas.answer_schema import Citation, LineRange, RepositoryAnswer, RepositoryQuestion
from app.schemas.chunkschema import Chunk
from app.services import answer_model, git_parser
from app.services.chunk_parser import split_chunk
from app.services.repository_indexer import RepositoryIndexer

MAX_SOURCES = 8
RETRIEVAL_LIMIT = 12
MAX_DIFF_LENGTH = 6000
COMMIT_REFERENCE = re.compile(r"(?<![\w/.-])[0-9a-fA-F]{7,64}(?![\w/-]|\.[\w])")
QUOTED_REFERENCE = re.compile(r"\x60([^\x60\r\n]+)\x60")
FILE_REFERENCE = re.compile(r"(?<![\w./-])(?:[\w.-]+/)*[\w-][\w.-]*\.[A-Za-z0-9][\w-]*(?![\w/-])")
GITHUB_SOURCE = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+)/?", re.IGNORECASE | re.ASCII)
CITATION_MARKER = re.compile(r"\[(E[0-9]+)\]")


def _insufficient(reason: str = "") -> RepositoryAnswer:
    message = "There isn't enough evidence in this repository's indexed history to answer that question."
    return RepositoryAnswer(
        status="insufficient_evidence",
        answer=f"{message} {reason}" if reason else message,
        citations=[],
    )


def _file_paths(question: RepositoryQuestion, indexed_paths: list[str]) -> tuple[str, ...] | None:
    paths = set(indexed_paths)
    basenames: dict[str, list[str]] = {}
    for path in sorted(paths):
        basenames.setdefault(path.rsplit("/", 1)[-1], []).append(path)

    if question.file_path:
        references = [question.file_path]
    else:
        quoted = QUOTED_REFERENCE.findall(question.question)
        bare = FILE_REFERENCE.findall(QUOTED_REFERENCE.sub(" ", question.question))
        references = [
            value for value in quoted if value in paths or value in basenames
            or "/" in value or FILE_REFERENCE.fullmatch(value)
        ]
        references.extend(value for value in bare if value in paths or value in basenames or "/" in value)

    matches = []
    for reference in references:
        reference = reference.removeprefix("./")
        if reference in paths:
            matches.append(reference)
            continue
        candidates = basenames.get(reference, [])
        if len(candidates) != 1:
            return None
        matches.append(candidates[0])
    return tuple(dict.fromkeys(matches))


def _ranges(numbers: list[int]) -> list[LineRange]:
    ranges: list[LineRange] = []
    for number in numbers:
        if ranges and number == ranges[-1].end + 1:
            ranges[-1].end = number
        else:
            ranges.append(LineRange(start=number, end=number))
    return ranges


def _changed_lines(chunk: Chunk) -> tuple[list[LineRange], list[LineRange]]:
    old_line = chunk.old_start + (chunk.old_count == 0)
    new_line = chunk.new_start + (chunk.new_count == 0)
    removed, added = [], []
    for line in chunk.content.split("\n"):
        match line[:1]:
            case "-":
                removed.append(old_line)
                old_line += 1
            case "+":
                added.append(new_line)
                new_line += 1
            case " ":
                old_line += 1
                new_line += 1
    return _ranges(removed), _ranges(added)


def _prepare_evidence(chunks: list[Chunk], repo_source: str) -> tuple[dict[str, Citation], list[dict]]:
    citations: dict[str, Citation] = {}
    evidence: list[dict] = []
    github = GITHUB_SOURCE.fullmatch(repo_source)
    for chunk in chunks:
        for part in split_chunk(chunk, lambda item: len(item.content) <= MAX_DIFF_LENGTH):
            old_lines, new_lines = _changed_lines(part)
            if not (old_lines or new_lines):
                continue
            source_id = f"E{len(evidence) + 1}"
            commit_url = None
            if github:
                repo_path = github[1].removesuffix(".git")
                commit_url = f"https://github.com/{repo_path}/commit/{part.commit_hash}"
            citation = Citation(
                id=source_id,
                commit_hash=part.commit_hash,
                commit_message=part.commit_message,
                file_path=part.file_path,
                old_lines=old_lines,
                new_lines=new_lines,
                commit_url=commit_url,
            )
            citations[source_id] = citation
            evidence.append({
                **citation.model_dump(exclude={"commit_url"}),
                "commit_message": part.commit_message[:2000],
                "diff": part.content,
            })
            if len(evidence) == MAX_SOURCES:
                return citations, evidence
    return citations, evidence


def _commit_evidence(
    indexer: RepositoryIndexer, repo_id: str, references: list[str], paths: tuple[str, ...]
) -> list[Chunk]:
    groups = []
    for reference in references:
        matches = indexer.store.matching_commits(repo_id, reference)
        if len(matches) != 1:
            return []
        rows = indexer.store.commit_chunks(repo_id, matches[0], paths, RETRIEVAL_LIMIT)
        if not rows:
            return []
        groups.append(rows)

    # Give each requested commit room in the evidence budget.
    return [
        Chunk.model_validate(row)
        for column in zip_longest(*groups)
        for row in column
        if row is not None
    ]


def answer_repository_question(
    repo_id: str, request: RepositoryQuestion, indexer: RepositoryIndexer
) -> RepositoryAnswer | None:
    if not indexer.status(repo_id).search_available:
        return None

    paths = _file_paths(request, indexer.store.file_paths(repo_id))
    if paths is None:
        return _insufficient("The file reference did not match a unique indexed path.")

    # Ignore hashes embedded in file references and respect an explicitly supplied filter.
    requested = [request.commit_hash] if request.commit_hash else COMMIT_REFERENCE.findall(request.question)
    references = list(dict.fromkeys(reference.lower() for reference in requested))
    if len(references) > MAX_SOURCES:
        return _insufficient(f"Ask about at most {MAX_SOURCES} commits at a time.")
    if references:
        chunks = _commit_evidence(indexer, repo_id, references, paths)
    else:
        results = indexer.search(repo_id, request.question, RETRIEVAL_LIMIT, file_paths=paths)
        chunks = [result["chunk"] for result in results or []]

    if not chunks:
        return _insufficient()
    citations, evidence = _prepare_evidence(chunks, git_parser.get_repository_source(repo_id))
    if not evidence:
        return _insufficient()

    generated = answer_model.generate_answer(request.question, evidence)
    if generated.status == "insufficient_evidence":
        return _insufficient()
    used_ids = list(dict.fromkeys(CITATION_MARKER.findall(generated.answer)))
    if not used_ids or set(used_ids) != set(generated.citation_ids):
        return _insufficient()
    if any(source_id not in citations for source_id in used_ids):
        return _insufficient()
    return RepositoryAnswer(
        status="answered", answer=generated.answer, citations=[citations[source_id] for source_id in used_ids]
    )
