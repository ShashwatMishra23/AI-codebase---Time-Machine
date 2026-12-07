import {
  ArrowDownRight, ArrowUp, ArrowUpRight, Braces, CircleAlert, FileCode2, GitBranch,
  GitCommitHorizontal, GitPullRequest, History, ListFilter, LoaderCircle, MessageSquare,
  Search, Sparkles,
} from 'lucide-react';

const suggestions = [
  { icon: History, label: 'Explore recent changes', question: 'What changed recently in this repository?' },
  { icon: GitPullRequest, label: 'Trace a code change', question: 'Which commit introduced the main feature, and what files changed?' },
  { icon: Braces, label: 'Understand a decision', question: 'What reasons for recent changes are documented in the commit history?' },
];

export function Welcome({ hasChat, onSuggestion }) {
  return (
    <section className="welcome" aria-label="Start a chat">
      <div className="hero-art" aria-hidden="true">
        <span className="hero-cross hero-cross-top">+</span>
        <span className="hero-cross hero-cross-bottom">+</span>
        <div className="hero-tile">
          <GitBranch size={36} strokeWidth={1.55} />
        </div>
        <span className="hero-dot" />
      </div>
      <h1>{hasChat ? 'New chat' : <>Ask your <em>repository.</em></>}</h1>
      <p>Follow the changes in your codebase and see the commits behind every answer.</p>
      <div className="suggestions" aria-label="Suggested questions">
        {suggestions.map(({ icon: Icon, label, question }) => (
          <button key={label} className="suggestion" type="button" onClick={() => onSuggestion(question)}>
            <Icon size={17} />
            <span>{label}</span>
            <ArrowUpRight className="suggestion-arrow" size={15} />
          </button>
        ))}
      </div>
    </section>
  );
}

function rangeLabel(ranges = []) {
  return ranges.map(({ start, end }) => start === end ? String(start) : start + '–' + end).join(', ');
}

function safeLink(value) {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.origin === 'https://github.com' ? url.href : null;
  } catch {
    return null;
  }
}

function Citation({ citation, messageId }) {
  const url = safeLink(citation.commit_url);
  const old = rangeLabel(citation.old_lines);
  const next = rangeLabel(citation.new_lines);
  const path = citation.file_path.split('/').at(-1);
  return (
    <article className="citation" id={messageId + '-' + citation.id} tabIndex={-1}>
      <div className="citation-main">
        <span className="source-id">{citation.id}</span>
        <div className="citation-name">
          <strong title={citation.file_path}>{path}</strong>
          <span>{citation.file_path}</span>
        </div>
        {url && (
          <a className="icon-button citation-link" href={url} target="_blank" rel="noreferrer" aria-label={'Open ' + path + ' commit on GitHub'}>
            <ArrowUpRight size={16} />
          </a>
        )}
      </div>
      <div className="citation-meta">
        <span className="hash"><GitCommitHorizontal size={14} />{citation.commit_hash.slice(0, 7)}</span>
        {old && <span className="line-old">Old {old}</span>}
        {next && <span className="line-new">New {next}</span>}
      </div>
    </article>
  );
}

function AnswerText({ text, citations, messageId }) {
  const ids = new Set(citations.map((citation) => citation.id));
  return (
    <p className="prose">
      {text.split(/(\[E\d+\]|\x60[^\x60\n]+\x60|\*\*[^*\n]+\*\*)/g).map((fragment, index) => {
        if (fragment.startsWith('\x60')) return <code key={index}>{fragment.slice(1, -1)}</code>;
        if (/^\*\*[^*\n]+\*\*$/.test(fragment)) return <strong key={index}>{fragment.slice(2, -2)}</strong>;
        const id = fragment.slice(1, -1);
        if (/^\[E\d+\]$/.test(fragment) && ids.has(id)) {
          return <a className="inline-source" key={index} href={'#' + messageId + '-' + id}>{id}</a>;
        }
        return fragment;
      })}
    </p>
  );
}

function DiffResult({ result }) {
  const { chunk } = result;
  const range = chunk.new_count
    ? rangeLabel([{ start: chunk.new_start, end: chunk.new_start + chunk.new_count - 1 }])
    : rangeLabel([{ start: chunk.old_start, end: chunk.old_start + chunk.old_count - 1 }]);
  return (
    <details className="diff-result">
      <summary>
        <FileCode2 size={16} />
        <span className="diff-title" title={chunk.file_path}>{chunk.file_path}</span>
        <span className="diff-range" title={chunk.new_count ? 'New line range' : 'Old line range'}>{range}</span>
        <ArrowDownRight className="diff-expand" size={15} />
      </summary>
      <div className="diff-meta">
        <span className="hash"><GitCommitHorizontal size={14} />{chunk.commit_hash.slice(0, 7)}</span>
        <span>{chunk.commit_message}</span>
      </div>
      <pre className="diff-content">
        {chunk.content.split('\n').map((line, index) => (
          <span key={index} className={line[0] === '+' ? 'diff-added' : line[0] === '-' ? 'diff-deleted' : ''}>
            {line + '\n'}
          </span>
        ))}
      </pre>
    </details>
  );
}

export function Message({ message, onSearch }) {
  if (message.role === 'user') {
    return <article className="message user-message"><p>{message.text}</p></article>;
  }

  const citations = message.citations ?? [];
  return (
    <article className="message assistant-message">
      <div className="assistant-icon"><GitBranch size={17} /></div>
      <div className="assistant-content">
        <span className="speaker">Git Summariser</span>
        {message.kind === 'error' ? (
          <div className="message-error">
            <CircleAlert size={17} />
            <div>
              <p>{message.text}</p>
              {message.searchQuery && (
                <button className="text-button" type="button" onClick={() => onSearch(message.searchQuery)}>
                  <Search size={14} /> Search diffs instead
                </button>
              )}
            </div>
          </div>
        ) : (
          <AnswerText text={message.text} citations={citations} messageId={message.id} />
        )}
        {citations.length > 0 && (
          <section className="sources" aria-label="Cited sources">
            <h3>Sources <span>{citations.length}</span></h3>
            <div className="citation-list">
              {citations.map((citation) => <Citation key={citation.id} citation={citation} messageId={message.id} />)}
            </div>
          </section>
        )}
        {message.results?.length > 0 && (
          <div className="diff-list">
            {message.results.map((result, index) => <DiffResult key={index} result={result} />)}
          </div>
        )}
      </div>
    </article>
  );
}

export function Thinking({ mode }) {
  return (
    <div className="message assistant-message pending-message" role="status">
      <div className="assistant-icon"><GitBranch size={17} /></div>
      <span><LoaderCircle className="spin" size={15} />{mode === 'search' ? 'Finding related diffs…' : 'Reading the commit history…'}</span>
    </div>
  );
}

export function Composer({
  draft, onDraftChange, mode, onMode, filters, onFilters, showFilters, onToggleFilters,
  onSubmit, busy, textareaRef, notice,
}) {
  const hasFilters = filters.file_path || filters.commit_hash;
  return (
    <div className="composer-area">
      <form className="composer" onSubmit={onSubmit} aria-label="Chat composer">
        {mode === 'ask' && showFilters && (
          <div className="filter-form">
            <label>
              File path
              <input value={filters.file_path} maxLength={4096}
                onChange={(event) => onFilters({ ...filters, file_path: event.target.value })}
                placeholder="e.g. src/login.py" />
            </label>
            <label>
              Commit hash
              <input value={filters.commit_hash} maxLength={64} pattern="[0-9a-fA-F]{7,64}"
                title="Use 7–64 hexadecimal characters"
                onChange={(event) => onFilters({ ...filters, commit_hash: event.target.value })}
                placeholder="e.g. 894d10f" />
            </label>
          </div>
        )}
        <textarea
          aria-label={mode === 'search' ? 'Search query' : 'Your question'}
          ref={textareaRef}
          placeholder={mode === 'search' ? 'Search for changes in the repository…' : 'Ask about a file, change, or commit…'}
          value={draft}
          onChange={(event) => onDraftChange(event.target.value)}
          maxLength={4096}
          rows={2}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              event.currentTarget.form.requestSubmit();
            }
          }}
        />
        <div className="composer-toolbar">
          <div className="composer-modes" aria-label="Query mode">
            <button type="button" aria-pressed={mode === 'ask'} onClick={() => onMode('ask')}>
              <Sparkles size={15} /> Ask
            </button>
            <button type="button" aria-pressed={mode === 'search'} onClick={() => onMode('search')}>
              <Search size={15} /> Search diffs
            </button>
          </div>
          <div className="composer-actions">
            {mode === 'ask' && (
              <button type="button" className={'icon-button filter-button' + (hasFilters ? ' has-filters' : '')}
                aria-label="Filter by file or commit" title="Filter by file or commit"
                aria-expanded={showFilters} onClick={onToggleFilters}>
                <ListFilter size={19} />
              </button>
            )}
            <button type="submit" className="send-button" disabled={!draft.trim() || busy} aria-label="Send" title="Send">
              {busy ? <LoaderCircle className="spin" size={19} /> : <ArrowUp size={20} strokeWidth={2.15} />}
            </button>
          </div>
        </div>
      </form>
      <div className="composer-caption">
        {notice ? <span role="status">{notice}</span> : <span><MessageSquare size={12} /> Answers are grounded in indexed commits.</span>}
        <span className="keyboard-hint">Enter to send <span>·</span> Shift + Enter for a new line</span>
      </div>
    </div>
  );
}
