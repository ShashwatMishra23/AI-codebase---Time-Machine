from __future__ import annotations

import re
from collections.abc import Callable
from itertools import zip_longest
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from app.schemas.answer_schema import Citation, LineRange, ModelAnswer, RepositoryAnswer, RepositoryQuestion
from app.schemas.chunkschema import Chunk
from app.services import answer_model
from app.services.chunk_parser import split_chunk

if TYPE_CHECKING:
    from app.services.demo_history import DemoIndex
    from app.services.repository_indexer import RepositoryIndexer

    AnswerIndex = RepositoryIndexer | DemoIndex

MAX_SOURCES = 8
RETRIEVAL_LIMIT = 12
MAX_DIFF_LENGTH = 6000
COMMIT_REFERENCE = re.compile(r"(?<![\w/.-])[0-9a-fA-F]{7,64}(?![\w/-]|\.[\w])")
COMMIT_SUMMARY = re.compile(
    r"(?:what did (?:the )?(?:commit )?[0-9a-f]{7,64} (?:add|change|do)"
    r"|summari[sz]e (?:the )?(?:commit )?[0-9a-f]{7,64})[?.!]*", re.IGNORECASE
)
QUOTED_REFERENCE = re.compile(r"\x60([^\x60\r\n]+)\x60")
FILE_REFERENCE = re.compile(r"(?<![\w./-])(?:[\w.-]+/)*[\w-][\w.-]*\.[A-Za-z0-9][\w-]*(?![\w/-])")
GITHUB_SOURCE = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+)/?", re.IGNORECASE | re.ASCII)
CITATION_MARKER = re.compile(r"\[(E[0-9]+)\]")
DIRECT_QUOTE = re.compile(r'"([^"\n]+)"|“([^”\n]+)”')
PATH_ADDED_QUESTIONS = (
    re.compile(r"when\s+(?:was|were)\s+(?:the\s+)?(.+?)\s+(?:first\s+)?(?:added|introduced)"
               r"(?: in (?:this|the) repo(?:sitory)?)?[?.!]*", re.IGNORECASE),
    re.compile(r"(?:when|what date)\s+did\s+(?:the\s+)?(.+?)\s+(?:first\s+)?appear(?: in (?:this|the) repo(?:sitory)?)?[?.!]*", re.IGNORECASE),
    re.compile(r"which\s+commit\s+(?:introduced|added)\s+(?:the\s+)?(.+?),?\s+and\s+(?:on\s+)?what\s+date[?.!]*", re.IGNORECASE),
)
ROUTE_FILE_QUESTION = re.compile(
    r"which file (?:defines|declares|contains|adds) (?:the )?`?(/?[\w-]+(?:/[\w-]+)*/?)`? (?:route|endpoint)"
    r"(?: (?:added|introduced) in (?:commit )?([0-9a-f]{7,64}))?[?.!]*", re.IGNORECASE
)
ROUTE_DECLARATION = re.compile(
    r"^\s*(?:@[\w.]+|app|router)\.(?:get|post|put|patch|delete|head|options|route|api_route)\s*\(\s*['\"]([^'\"]+)['\"]"
)
SOURCE_EXTENSIONS = {".c", ".cpp", ".cs", ".go", ".java", ".js", ".jsx", ".kt", ".py", ".rb", ".rs", ".ts", ".tsx", ".vue", ".svelte"}
ENTRY_POINTS = {"main": 0, "index": 1, "app": 2}
REACT_IMPORT = re.compile(r"\bfrom\s+['\"]react(?:-dom)?(?:/[^'\"]+)?['\"]")
REACT_MOUNT_FOLLOWUP = re.compile(
    r"(?:[.!?]\s+|,?\s+and\s+)(?:cite|show|include)\s+[^.!?]*"
    r"\b(?:mount\w*|render\w*)\b[^.!?]*[.!?]*$", re.IGNORECASE,
)
REACT_MOUNT_CALL = re.compile(
    r"^\s*(?:ReactDOM\.(?:render|hydrate)|(?:ReactDOM\.)?createRoot\(.*\)\.render|"
    r"(?:ReactDOM\.)?hydrateRoot)\s*\("
)
DIFF_PREFIX_QUESTION = re.compile(r"\b(?:mark\w*|prefix\w*|represent\w*|label\w*)\b", re.IGNORECASE)
PYTHON_DIFF_PREFIXES = re.compile(
    r"""^\+(?P<indent>[ \t]*)if[ \t]+(?P<kind>[\w.]+)[ \t]*==[ \t]*["']added["']:[ \t]*\n
        ^\+(?P<body>[ \t]+)(?P<output>[\w.]+)\.append\(["'](?P<added>[^"'\n])["']\s*\+\s*(?P<value>[\w.]+)\)[ \t]*\n
        (?:^\+[ \t]*(?:\#[^\n]*)?\n)*
        ^\+(?P=indent)elif[ \t]+(?P=kind)[ \t]*==[ \t]*["']removed["']:[ \t]*\n
        ^\+(?P=body)(?P=output)\.append\(["'](?P<removed>[^"'\n])["']\s*\+\s*(?P=value)\)[ \t]*\n
        (?:^\+[ \t]*(?:\#[^\n]*)?\n)*
        ^\+(?P=indent)else:[ \t]*\n
        (?:^\+[ \t]*(?:\#[^\n]*)?\n)*
        ^\+(?P=body)(?P=output)\.append\(["'](?P<context>[^"'\n])["']\s*\+\s*(?P=value)\)[ \t]*$""",
    re.MULTILINE | re.VERBOSE,
)


def _insufficient(reason: str = "") -> RepositoryAnswer:
    message = "There isn't enough evidence in this repository's indexed history to answer that question."
    return RepositoryAnswer(
        status="insufficient_evidence",
        answer=f"{message} {reason}" if reason else message,
        citations=[],
    )


def _indexed_commit_summary(citations: dict[str, Citation]) -> RepositoryAnswer:
    first = next(iter(citations.values()))
    file_sources = {}
    for citation in citations.values():
        file_sources.setdefault(citation.file_path, citation)
    sources = list(file_sources.values())
    files = "\n".join(f"- {source.file_path} [{source.id}]" for source in sources)
    subject = first.commit_message.strip().partition("\n")[0]
    return RepositoryAnswer(
        status="answered",
        answer=f"Commit `{first.commit_hash[:7]}` has the message “{subject}”. "
        f"Its indexed changes include:\n{files}",
        citations=sources,
    )


def _quotes_cited_evidence(answer: str, evidence: list[dict], source_ids: list[str]) -> bool:
    quotes = [straight or curly for straight, curly in DIRECT_QUOTE.findall(answer)]
    return any(
        quote.strip() and quote in source[field]
        for source in evidence if source["id"] in source_ids
        for field in ("commit_message", "diff")
        for quote in quotes
    )


def _covers_named_files(answer: str, indexed_paths: list[str], cited_paths: set[str]) -> bool:
    for filename in set(FILE_REFERENCE.findall(answer)):
        candidates = {path for path in indexed_paths if path == filename or path.endswith("/" + filename)}
        if candidates and not candidates.intersection(cited_paths):
            return False
    return True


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


def _changed_lines(
    chunk: Chunk, matches: Callable[[str], bool] | None = None, *, added_lines: set[int] | None = None,
) -> tuple[list[LineRange], list[LineRange]]:
    old_line = chunk.old_start + (chunk.old_count == 0)
    new_line = chunk.new_start + (chunk.new_count == 0)
    removed, added = [], []
    for line in chunk.content.split("\n"):
        match line[:1]:
            case "-":
                if added_lines is None and (matches is None or matches(line[1:])):
                    removed.append(old_line)
                old_line += 1
            case "+":
                if (added_lines is None or new_line in added_lines) and (matches is None or matches(line[1:])):
                    added.append(new_line)
                new_line += 1
            case " ":
                old_line += 1
                new_line += 1
    return _ranges(removed), _ranges(added)


def _prepare_evidence(
    chunks: list[Chunk], repo_source: str, *, matches: Callable[[str], bool] | None = None,
    added_lines: set[int] | None = None,
) -> tuple[dict[str, Citation], list[dict]]:
    citations: dict[str, Citation] = {}
    evidence: list[dict] = []
    github = GITHUB_SOURCE.fullmatch(repo_source)
    for chunk in chunks:
        for part in split_chunk(chunk, lambda item: len(item.content) <= MAX_DIFF_LENGTH):
            old_lines, new_lines = _changed_lines(part, matches, added_lines=added_lines)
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


def _path_addition_answer(
    repo_id: str, target: str, indexed_paths: list[str], indexer: AnswerIndex, *, show_mount: bool = False,
) -> RepositoryAnswer | None:
    target = target.strip("`").removeprefix("./").rstrip("/")
    react = target.casefold() in {"react ui", "react frontend"}
    target = target[6:] if react else target
    paths = set(indexed_paths)
    paths.update(str(parent) for path in indexed_paths for parent in PurePosixPath(path).parents if str(parent) != ".")
    matching = {path for path in paths if path.casefold() == target.casefold()}
    if not matching:
        matching = {path for path in paths if path.rsplit("/", 1)[-1].casefold() == target.casefold()}
    if not matching and react and target.casefold() == "ui":
        matching = {path for path in paths if PurePosixPath(path).name.casefold() in {"frontend", "client", "web"}}
    if not matching:
        return None
    if target in matching:
        matching = {target}
    if len(matching) != 1:
        return _insufficient("That name matches several paths. Use the full file or directory path.")
    path, = matching
    additions = indexer.store.path_additions(repo_id, path)
    dates = indexer.commit_dates(repo_id, list(additions))
    if not dates:
        return _insufficient("The index does not contain a dated addition for that path.")
    for commit in sorted(dates, key=lambda sha: (dates[sha], sha)):
        found_react_source = False
        for file in sorted(map(PurePosixPath, additions[commit]), key=_addition_source_rank):
            if (react or show_mount) and file.suffix not in SOURCE_EXTENSIONS:
                continue
            chunks = [
                Chunk.model_validate(payload) for payload in indexer.store.commit_chunks(
                    repo_id, commit, (file.as_posix(),), limit=None if react or show_mount else 1,
                    content_contains="react" if react and not show_mount else None,
                ) if payload["change_type"] == "added"
            ]
            if react or show_mount:
                imports_react = [chunk for chunk in chunks if any(
                    line.startswith("+") and REACT_IMPORT.search(line[1:]) for line in chunk.content.splitlines()
                )]
                if not imports_react:
                    continue
                found_react_source = True
                if not show_mount:
                    chunks = imports_react
            for chunk in chunks:
                mount_lines = _react_mount_lines(chunk) if show_mount else None
                if show_mount and not mount_lines:
                    continue
                citations, _ = _prepare_evidence(
                    [chunk], indexer.repository_source(repo_id), added_lines=mount_lines,
                )
                if citations:
                    subject = f"React source addition in `{path}`" if react or show_mount else f"addition for `{path}`"
                    date_answer = (f"The earliest indexed {subject} was committed on {dates[commit].date().isoformat()} "
                                   f"in commit `{commit[:7]}`.")
                    sources = list(citations.values()) if show_mount else [citations["E1"]]
                    markers = " ".join(f"[{source.id}]" for source in sources)
                    if show_mount:
                        date_answer += f" The added mount call is in `{file.as_posix()}`."
                    return RepositoryAnswer(
                        status="answered",
                        answer=f"{date_answer} {markers}",
                        citations=sources,
                    )
        if show_mount and found_react_source:
            return _insufficient("The earliest indexed React addition does not show a changed mount call.")
    return _insufficient()


def _added_line_numbers(chunk: Chunk, indices: range | set[int]) -> set[int]:
    new_line = chunk.new_start + (chunk.new_count == 0)
    numbers = set()
    for index, line in enumerate(chunk.content.split("\n")):
        if index in indices and line.startswith("+"):
            numbers.add(new_line)
        if line.startswith(("+", " ")):
            new_line += 1
    return numbers


def _react_mount_lines(chunk: Chunk) -> set[int]:
    diff_lines = chunk.content.splitlines()
    for start, line in enumerate(diff_lines):
        if not line.startswith("+") or not REACT_MOUNT_CALL.match(line[1:]):
            continue
        if line.rstrip().endswith("("):
            for end in range(start + 1, len(diff_lines)):
                closing = diff_lines[end]
                if not closing.startswith("+"):
                    break
                if closing[1:].strip() in {")", ");"}:
                    return _added_line_numbers(chunk, range(start, end + 1))
        return _added_line_numbers(chunk, {start})
    return set()


def _diff_prefix_answer(chunks: list[Chunk], repo_source: str) -> RepositoryAnswer | None:
    for chunk in chunks:
        if PurePosixPath(chunk.file_path).suffix != ".py" or not (match := PYTHON_DIFF_PREFIXES.search(chunk.content)):
            continue
        start = chunk.content.count("\n", 0, match.start())
        indices = {index for index, line in enumerate(match[0].splitlines(), start) if line[1:].strip()}
        citations, _ = _prepare_evidence([chunk], repo_source, added_lines=_added_line_numbers(chunk, indices))
        if citations:
            prefixes = [f"`{value}`" if value != " " else "a space" for value in match.group("added", "removed", "context")]
            added, removed, context = prefixes
            sources = list(citations.values())
            markers = " ".join(f"[{source.id}]" for source in sources)
            return RepositoryAnswer(
                status="answered",
                answer=f"The code prefixes added lines with {added}, removed lines with {removed}, "
                f"and unchanged lines with {context}. {markers}",
                citations=sources,
            )
    return None


def _addition_source_rank(file: PurePosixPath) -> tuple[int, int, str]:
    is_code = file.suffix in SOURCE_EXTENSIONS
    entry_rank = ENTRY_POINTS.get(file.stem, len(ENTRY_POINTS)) if is_code else len(ENTRY_POINTS)
    return (0 if is_code else 1, entry_rank, file.as_posix())


def _python_package_date(
    repo_id: str, target: str, indexed_paths: list[str], indexer: AnswerIndex,
) -> RepositoryAnswer | None:
    label = target.strip("`")
    package = label.lower()
    if not re.fullmatch(r"[a-z][a-z0-9_-]{1,79}", package):
        return None
    package_parts = re.split(r"[-_]+", package)
    requirement = re.compile(r"^" + r"[-_.]+".join(map(re.escape, package_parts)) + r"(?=\s*(?:[<>=!~;@\[#]|$))", re.I)
    module = re.escape("_".join(package_parts))
    import_from = re.compile(rf"^from\s+{module}(?:\.\w+)*\s+import\b", re.I)
    import_name = re.compile(rf"^{module}(?:\.\w+)*(?:\s+as\s+\w+)?$", re.I)

    requirements = {
        path for path in indexed_paths
        if PurePosixPath(path).match("requirements*.txt") or PurePosixPath(path).match("requirements/*.txt")
    }
    files = tuple(path for path in indexed_paths if path in requirements or path.endswith(".py"))
    if not files:
        return None

    def matches(line: str, path: str) -> bool:
        code = line.strip()
        if path in requirements:
            return bool(requirement.match(code))
        if import_from.match(code):
            return True
        return code.startswith("import ") and any(
            import_name.fullmatch(name.strip()) for name in code[7:].partition("#")[0].split(",")
        )

    candidates = []
    for chunk in indexer.store.chunks_mentioning(repo_id, files, package_parts[0]):
        if any(line.startswith("+") and matches(line[1:], chunk.file_path) for line in chunk.content.splitlines()):
            candidates.append(chunk)
    dates = indexer.commit_dates(repo_id, list(dict.fromkeys(chunk.commit_hash for chunk in candidates)))
    ordered = sorted(
        (chunk for chunk in candidates if chunk.commit_hash in dates),
        key=lambda chunk: (dates[chunk.commit_hash], chunk.commit_hash, chunk.file_path not in requirements,
                           chunk.file_path, chunk.new_start),
    )
    for chunk in ordered:
        citations, _ = _prepare_evidence(
            [chunk], indexer.repository_source(repo_id), matches=lambda line: matches(line, chunk.file_path),
        )
        source = next((citation for citation in citations.values() if citation.new_lines), None)
        if source:
            kind = "a dependency declaration" if chunk.file_path in requirements else "a Python import"
            date = dates[chunk.commit_hash].date().isoformat()
            return RepositoryAnswer(
                status="answered",
                answer=f"The earliest indexed evidence for `{label}` is {kind} in "
                       f"`{source.file_path}` on {date}, in commit `{source.commit_hash[:7]}`. [{source.id}]",
                citations=[source],
            )
    return None


def _route_file_answer(
    repo_id: str, route: str, reference: str, paths: tuple[str, ...], indexer: AnswerIndex
) -> RepositoryAnswer | None:
    commits = indexer.store.matching_commits(repo_id, reference)
    if len(commits) != 1:
        return None
    commit, = commits
    route = route.strip("/")

    def matches(line: str) -> bool:
        declaration = ROUTE_DECLARATION.match(line)
        if not declaration:
            return False
        path = declaration[1].strip("/")
        return path == route if "/" in route else path.rsplit("/", 1)[-1] == route

    chunks = indexer.store.commit_chunks(repo_id, commit, paths, limit=None, content_contains=route)
    declarations = [Chunk.model_validate(chunk) for chunk in chunks]
    declarations = [chunk for chunk in declarations if any(
        line.startswith("+") and matches(line[1:]) for line in chunk.content.splitlines()
    )]
    if not declarations:
        return None
    citations, _ = _prepare_evidence(declarations, indexer.repository_source(repo_id), matches=matches)
    added = [citation for citation in citations.values() if citation.new_lines]
    if not added:
        return None
    files = ", ".join(f"`{citation.file_path}` [{citation.id}]" for citation in added)
    return RepositoryAnswer(
        status="answered",
        answer=f"Commit `{commit[:7]}` adds the `{route}` route declaration in {files}.",
        citations=added,
    )


def _commit_evidence(
    indexer: AnswerIndex, repo_id: str, references: list[str], paths: tuple[str, ...]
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
    repo_id: str, request: RepositoryQuestion, indexer: AnswerIndex,
    *, generate: Callable[[str, list[dict]], ModelAnswer] | None = None,
) -> RepositoryAnswer | None:
    if not indexer.status(repo_id).search_available:
        return None

    indexed_paths = indexer.store.file_paths(repo_id)
    if not request.commit_hash and not request.file_path:
        mount_followup = REACT_MOUNT_FOLLOWUP.search(request.question)
        date_question = request.question[:mount_followup.start()] if mount_followup else request.question
        for pattern in PATH_ADDED_QUESTIONS:
            if match := pattern.fullmatch(date_question):
                if answer := _path_addition_answer(
                    repo_id, match[1], indexed_paths, indexer, show_mount=bool(mount_followup),
                ):
                    return answer
                if not mount_followup and (answer := _python_package_date(repo_id, match[1], indexed_paths, indexer)):
                    return answer
                break
    paths = _file_paths(request, indexed_paths)
    if paths is None:
        return _insufficient("The file reference did not match a unique indexed path.")

    # Ignore hashes embedded in file references and respect an explicitly supplied filter.
    requested = [request.commit_hash] if request.commit_hash else COMMIT_REFERENCE.findall(request.question)
    references = list(dict.fromkeys(reference.lower() for reference in requested))
    if len(references) > MAX_SOURCES:
        return _insufficient(f"Ask about at most {MAX_SOURCES} commits at a time.")
    if len(references) == 1 and (route := ROUTE_FILE_QUESTION.fullmatch(request.question)):
        if not route[2] or route[2].lower() == references[0]:
            return _route_file_answer(repo_id, route[1], references[0], paths, indexer) or _insufficient(
                "No changed route declaration matched the specified commit and file filters."
            )
    if references:
        chunks = _commit_evidence(indexer, repo_id, references, paths)
    else:
        results = indexer.search(repo_id, request.question, RETRIEVAL_LIMIT, file_paths=paths)
        chunks = [result["chunk"] for result in results or []]

    if not chunks:
        if references:
            return _insufficient("No changed lines matched that commit and the current filters in the selected repository.")
        return _insufficient()
    repo_source = indexer.repository_source(repo_id)
    if (
        len(references) == len(paths) == 1
        and re.search(r"\badded\b", request.question, re.IGNORECASE)
        and re.search(r"\bremoved\b", request.question, re.IGNORECASE)
        and re.search(r"\b(?:unchanged|context)\b", request.question, re.IGNORECASE)
        and DIFF_PREFIX_QUESTION.search(request.question)
        and (prefix_answer := _diff_prefix_answer(chunks, repo_source))
    ):
        return prefix_answer
    citations, evidence = _prepare_evidence(chunks, repo_source)
    if not evidence:
        return _insufficient()

    question = request.question
    if not references and not paths and question.isalnum():
        # Keep direct matches ahead of loosely related semantic results for keyword queries.
        keyword = question.casefold()
        matches = [item for item in evidence if any(
            keyword in item[field].casefold() for field in ("file_path", "commit_message", "diff")
        )]
        evidence = matches or evidence
        citations = {item["id"]: citations[item["id"]] for item in evidence}
        question = f"In one sentence, what changes related to {question!r} does the evidence show?"

    dates = indexer.commit_dates(repo_id, list(dict.fromkeys(item["commit_hash"] for item in evidence)))
    for item in evidence:
        if date := dates.get(item["commit_hash"]):
            item["commit_date"] = date.isoformat()

    summary_requested = (
        not paths and COMMIT_SUMMARY.fullmatch(request.question)
        and references == COMMIT_REFERENCE.findall(request.question.lower())
    )
    rationale_response = None
    if len(references) == 1 and re.match(r"(?:and\s+)?why\b", question, re.IGNORECASE):
        commit = next(iter(citations.values())).commit_hash[:7]
        rationale_response = RepositoryAnswer(
            status="insufficient_evidence",
            answer=f"I found commit `{commit}`, but couldn't verify why the author made the change.",
            citations=[],
        )
    try:
        generated = (generate or answer_model.generate_answer)(question, evidence)
    except answer_model.AnswerModelError:
        if summary_requested:
            return _indexed_commit_summary(citations)
        if rationale_response:
            return rationale_response
        raise
    answer = generated.answer.strip()
    declared_ids = list(dict.fromkeys(generated.citation_ids))
    inline_ids = CITATION_MARKER.findall(answer)
    if (
        generated.status == "insufficient_evidence" or not answer or not declared_ids
        or (inline_ids and set(inline_ids) != set(declared_ids))
        or any(source_id not in citations for source_id in declared_ids)
    ):
        if summary_requested:
            return _indexed_commit_summary(citations)
        return rationale_response or _insufficient()
    if rationale_response and not _quotes_cited_evidence(answer, evidence, declared_ids):
        return rationale_response
    if not _covers_named_files(answer, indexed_paths, {citations[source_id].file_path for source_id in declared_ids}):
        if summary_requested:
            return _indexed_commit_summary(citations)
        return rationale_response or _insufficient("The proposed citations did not cover the files named in the answer.")
    if not inline_ids:
        answer = " ".join([answer, *(f"[{source_id}]" for source_id in declared_ids)])
    used_ids = list(dict.fromkeys(inline_ids)) if inline_ids else declared_ids
    return RepositoryAnswer(
        status="answered", answer=answer, citations=[citations[source_id] for source_id in used_ids]
    )
