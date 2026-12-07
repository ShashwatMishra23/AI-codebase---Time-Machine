import { useEffect, useRef, useState } from 'react';
import {
  ArrowLeft, ArrowUpRight, BookOpen, Check, CircleAlert, FolderGit2,
  GitBranch, Github, LoaderCircle, Menu, MessageSquare, Plus, RefreshCw, X,
} from 'lucide-react';
import { api, askPayload, demoMode, demoRepository, repositoryFromInput } from './api.js';
import { Composer, Message, Thinking, Welcome } from './Chat.jsx';

const initialWorkspace = {
  repos: [demoRepository],
  chats: [],
  repoId: demoRepository.id,
  chatId: null,
};
const emptyFilters = { file_path: '', commit_hash: '' };

function activateRepository(workspace, repoId) {
  if (workspace.repoId === repoId) return workspace;
  return {
    ...workspace,
    repoId,
    chatId: workspace.chats.find((chat) => chat.repoId === repoId)?.id ?? null,
  };
}

function Login({ onGuest }) {
  return (
    <main className="login-page">
      <section className="login-card" aria-labelledby="login-title">
        <span className="brand-mark"><GitBranch size={24} strokeWidth={1.9} aria-hidden="true" /></span>
        <h1 id="login-title">Welcome to Git Summariser</h1>
        <p>Both options open a guest session. Added projects and chats reset on refresh.</p>
        <div className="login-actions">
          <button className="primary-button" type="button" onClick={() => onGuest('demo')}>
            Try the demo repo <ArrowUpRight size={16} aria-hidden="true" />
          </button>
          <button className="login-repository" type="button" onClick={() => onGuest('repository')}>
            Add your own repo <Plus size={16} aria-hidden="true" />
          </button>
        </div>
      </section>
    </main>
  );
}

function statusLabel(status) {
  if (status?.error && status.status === 'unavailable') return 'Unavailable';
  if (status?.status === 'indexing' || status?.status === 'queued') return 'Indexing';
  if (status?.status === 'ready') return 'Indexed';
  if (status?.status === 'failed') return status.search_available ? 'Refresh failed' : 'Index failed';
  if (status?.status === 'not_indexed') return 'Index needed';
  return 'Checking';
}

function isIndexing(status) {
  return ['indexing', 'queued'].includes(status?.status);
}

function RepoBadge({ status }) {
  return (
    <span className={'status-badge status-' + (status?.status ?? 'checking')}>
      {isIndexing(status) ? <LoaderCircle size={12} className="spin" /> : <span className="status-dot" />}
      {statusLabel(status)}
    </span>
  );
}

function ConnectDialog({ onClose, onConnect }) {
  const dialog = useRef(null);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const element = dialog.current;
    element.showModal();
    return () => element.close();
  }, []);

  async function submit(event) {
    event.preventDefault();
    if (busy || !input.trim()) return;
    setBusy(true);
    setError('');
    try {
      await onConnect(input);
    } catch (problem) {
      setError(problem.message);
      setBusy(false);
    }
  }

  function dismiss(event) {
    event?.preventDefault();
    if (!busy) onClose();
  }

  return (
    <dialog ref={dialog} className="connect-dialog" aria-labelledby="connect-title" onCancel={dismiss}>
      <form onSubmit={submit} noValidate>
        <div className="dialog-heading">
          <span className="dialog-icon"><FolderGit2 size={22} /></span>
          <button type="button" className="icon-button" aria-label="Close" disabled={busy} onClick={dismiss}><X size={20} /></button>
        </div>
        <h2 id="connect-title">Add a repository project</h2>
        <p>{demoMode
          ? 'Paste a public GitHub URL to explore the latest six commits.'
          : 'Paste a public GitHub URL to index its history, or reuse a repository ID from Swagger.'}</p>
        <label className="dialog-input">
          {demoMode ? 'Repository URL' : 'Repository URL or ID'}
          <input autoFocus type="text" autoComplete="off" value={input} disabled={busy}
            placeholder="https://github.com/owner/repository"
            onChange={(event) => { setInput(event.target.value); setError(''); }} />
        </label>
        {error && <p className="form-error" role="alert"><CircleAlert size={16} />{error}</p>}
        <div className="dialog-actions">
          <button type="submit" className="primary-button" disabled={busy || !input.trim()}>
            {busy ? <><LoaderCircle className="spin" size={16} /> Connecting…</> : <>Connect <ArrowUpRight size={16} /></>}
          </button>
        </div>
      </form>
    </dialog>
  );
}

function Sidebar({
  workspace, repo, status, indexError, connection, onCheck, onNew, onConnect, onRepo, onChat,
  onIndex, indexRequested, mobileOpen, onClose,
}) {
  const filtered = workspace.chats.filter((chat) => chat.repoId === workspace.repoId);
  return (
    <>
      {mobileOpen && <button className="sidebar-overlay" aria-label="Close sidebar" onClick={onClose} />}
      <aside className={'sidebar' + (mobileOpen ? ' sidebar-open' : '')} aria-label="Workspace sidebar">
        <div className="sidebar-top">
          <div className="brand">
            <span className="brand-mark"><GitBranch size={21} strokeWidth={1.9} /></span>
            <span><strong>Git Summariser</strong><small>Repository chat</small></span>
          </div>
          <button type="button" className="icon-button sidebar-close" onClick={onClose} aria-label="Close sidebar"><ArrowLeft size={18} /></button>
        </div>

        <button type="button" className="new-chat" onClick={onNew}><Plus size={18} /> New chat</button>

        <section className="side-section" aria-labelledby="repos-title">
          <div className="section-label">
            <h2 id="repos-title">Projects</h2>
            <button type="button" className="icon-button small-icon" aria-label="Add repository project" onClick={onConnect}><Plus size={16} /></button>
          </div>
          <div className="repo-list">
            {workspace.repos.map((item) => (
              <button type="button" key={item.id} className={'repo-row' + (item.id === repo?.id ? ' selected' : '')}
                aria-pressed={item.id === repo?.id} onClick={() => onRepo(item.id)}>
                <Github size={16} />
                <span title={item.name}>{item.name}</span>
                {item.id === repo?.id && <Check size={15} />}
              </button>
            ))}
          </div>
          {repo && (
            <div className="repo-info">
              {status?.search_available && <span>{status.commits_indexed} commits · {status.chunk_count} chunks</span>}
              {(indexError || status?.error) && <p role="status">{indexError || status.error}</p>}
              {!demoMode && repo.id !== demoRepository.id && status && status.status !== 'unavailable' && (
                <button type="button" className="text-button"
                  disabled={isIndexing(status) || indexRequested}
                  onClick={() => onIndex(repo, status.search_available)}>
                  <RefreshCw size={14} className={isIndexing(status) || indexRequested ? 'spin' : ''} />
                  {isIndexing(status) ? 'Indexing…' : status.search_available ? 'Refresh index' : 'Build index'}
                </button>
              )}
            </div>
          )}
        </section>

        <section className="side-section recent-section" aria-labelledby="chats-title">
          <div className="section-label"><h2 id="chats-title">Project chats</h2></div>
          {filtered.length ? (
            <div className="chat-list">
              {filtered.map((chat) => (
                <button key={chat.id} type="button" className={'chat-row' + (chat.id === workspace.chatId ? ' selected' : '')}
                  aria-current={chat.id === workspace.chatId ? 'true' : undefined} onClick={() => onChat(chat)}>
                  <MessageSquare size={16} /><span title={chat.title}>{chat.title}</span>
                </button>
              ))}
            </div>
          ) : <p className="empty-chats">No chats yet.</p>}
        </section>

        <div className="sidebar-footer">
          <a className="docs-link" href={demoMode ? demoRepository.url : '/docs'} target="_blank" rel="noreferrer">
            <BookOpen size={16} /> {demoMode ? 'Source on GitHub' : 'API documentation'} <ArrowUpRight size={14} />
          </a>
          <button type="button" className="connection" onClick={onCheck} title="Check API connection">
            <span className={'connection-dot connection-' + connection} />
            {connection === 'online' ? 'API online' : connection === 'offline' ? 'API offline · retry' : 'Checking API'}
          </button>
        </div>
      </aside>
    </>
  );
}

export default function App() {
  const [guestEntry, setGuestEntry] = useState(null);
  return guestEntry ? <Workspace startWithConnect={guestEntry === 'repository'} /> : <Login onGuest={setGuestEntry} />;
}

function Workspace({ startWithConnect }) {
  const [workspace, setWorkspace] = useState(initialWorkspace);
  const [connection, setConnection] = useState('checking');
  const [connectOpen, setConnectOpen] = useState(startWithConnect);
  const [statuses, setStatuses] = useState({});
  const [pollVersion, setPollVersion] = useState(0);
  const [indexRequests, setIndexRequests] = useState({});
  const [indexErrors, setIndexErrors] = useState({});
  const [mobileOpen, setMobileOpen] = useState(false);
  const [draft, setDraft] = useState('');
  const [mode, setMode] = useState('ask');
  const [filters, setFilters] = useState(emptyFilters);
  const [showFilters, setShowFilters] = useState(false);
  const [pending, setPending] = useState(null);
  const [notice, setNotice] = useState('');
  const questionRef = useRef(null);
  const conversationRef = useRef(null);
  const endRef = useRef(null);
  const submitting = useRef(false);
  const repo = workspace.repos.find((item) => item.id === workspace.repoId);
  const chat = workspace.chats.find((item) => item.id === workspace.chatId && item.repoId === workspace.repoId);
  const status = statuses[repo?.id];
  const messages = chat?.messages ?? [];

  async function checkConnection(signal) {
    setConnection('checking');
    try {
      await api.check(signal);
      setConnection('online');
    } catch (error) {
      if (error.name !== 'AbortError') setConnection('offline');
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    checkConnection(controller.signal);
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!workspace.repoId) return;
    const id = workspace.repoId;
    const controller = new AbortController();
    let timer;
    async function poll() {
      try {
        const result = await api.status(id, controller.signal);
        if (controller.signal.aborted) return;
        setStatuses((previous) => ({ ...previous, [id]: result }));
        setConnection('online');
        if (isIndexing(result)) timer = window.setTimeout(poll, 1600);
      } catch (error) {
        if (!controller.signal.aborted) {
          setStatuses((previous) => ({ ...previous, [id]: { status: 'unavailable', error: error.message } }));
        }
      }
    }
    poll();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [workspace.repoId, pollVersion]);

  useEffect(() => {
    if (endRef.current) {
      endRef.current.scrollIntoView({ block: 'end' });
    } else if (conversationRef.current) {
      conversationRef.current.scrollTop = 0;
    }
  }, [chat?.id, messages.length, pending?.chatId]);

  function resetComposer() {
    setDraft('');
    setNotice('');
    setFilters(emptyFilters);
    setShowFilters(false);
  }

  function selectRepo(id) {
    if (id !== repo?.id) {
      setWorkspace((previous) => activateRepository(previous, id));
      resetComposer();
    }
    setMobileOpen(false);
  }

  function selectChat(item) {
    setWorkspace((previous) => ({ ...previous, repoId: item.repoId, chatId: item.id }));
    resetComposer();
    setMobileOpen(false);
  }

  function newChat() {
    const id = crypto.randomUUID();
    setWorkspace((previous) => {
      const emptyChat = previous.chats.find((item) => item.repoId === previous.repoId && !item.messages.length);
      if (emptyChat) return { ...previous, chatId: emptyChat.id };
      const thread = { id, repoId: previous.repoId, title: 'New chat', messages: [] };
      return { ...previous, chatId: id, chats: [thread, ...previous.chats] };
    });
    resetComposer();
    setMode('ask');
    setMobileOpen(false);
    questionRef.current?.focus();
  }

  function openConnect() {
    setMobileOpen(false);
    setConnectOpen(true);
  }

  async function runIndex(item, refresh = false) {
    setIndexRequests((previous) => ({ ...previous, [item.id]: true }));
    setIndexErrors((previous) => ({ ...previous, [item.id]: '' }));
    try {
      const result = await api.index(item.id, refresh);
      setStatuses((previous) => ({ ...previous, [item.id]: result }));
      setPollVersion((version) => version + 1);
    } catch (error) {
      setIndexErrors((previous) => ({ ...previous, [item.id]: error.message }));
    } finally {
      setIndexRequests((previous) => ({ ...previous, [item.id]: false }));
    }
  }

  async function connect(input) {
    const source = repositoryFromInput(input);
    const id = source.id ?? await api.upload(source.url);
    if (source.id) {
      const currentStatus = await api.status(id);
      setStatuses((previous) => ({ ...previous, [id]: currentStatus }));
    }
    const item = { id, name: source.name, url: source.url };
    setWorkspace((previous) => {
      const existing = previous.repos.find((entry) => entry.id === id);
      const connected = item.url || !existing ? item : existing;
      return activateRepository({
        ...previous,
        repos: existing ? previous.repos.map((entry) => entry.id === id ? connected : entry) : [...previous.repos, connected],
      }, id);
    });
    if (repo?.id !== id) resetComposer();
    setConnectOpen(false);
    setNotice('');
    if (!demoMode && id !== demoRepository.id) await runIndex(item);
  }

  async function send(question, selectedMode = mode) {
    const text = question.trim();
    if (!text || submitting.current) return;
    if (!repo) {
      openConnect();
      return;
    }
    if (!status?.search_available) {
      setNotice(isIndexing(status) ? 'Wait for indexing to finish before sending.' : 'Build the repository index before sending.');
      return;
    }
    const commit = filters.commit_hash.trim();
    if (selectedMode === 'ask' && commit && !/^[0-9a-fA-F]{7,64}$/.test(commit)) {
      setShowFilters(true);
      setNotice('Use 7–64 hexadecimal characters for the commit hash.');
      return;
    }

    submitting.current = true;
    const chatId = chat?.id ?? crypto.randomUUID();
    const userMessage = { id: crypto.randomUUID(), role: 'user', text };
    setWorkspace((previous) => {
      const existing = previous.chats.find((item) => item.id === chatId);
      const thread = existing
        ? { ...existing, title: existing.messages.length ? existing.title : text, messages: [...existing.messages, userMessage] }
        : { id: chatId, repoId: repo.id, title: text, messages: [userMessage] };
      return { ...previous, chatId, chats: [thread, ...previous.chats.filter((item) => item.id !== chatId)] };
    });
    setDraft('');
    setNotice('');
    setPending({ chatId, mode: selectedMode });

    let reply;
    try {
      if (selectedMode === 'search') {
        const results = await api.search(repo.id, text);
        reply = {
          text: results.length ? 'Here are the closest matching diffs.' : 'No matching diffs were found.',
          results,
        };
      } else {
        const answer = await api.ask(repo.id, askPayload(text, filters, messages));
        reply = { text: answer.answer, citations: answer.citations };
      }
    } catch (error) {
      reply = {
        kind: 'error',
        text: error.message,
        searchQuery: selectedMode === 'ask' && [429, 502, 503, 504].includes(error.status) ? text : undefined,
      };
    } finally {
      const message = { id: crypto.randomUUID(), role: 'assistant', ...reply };
      setWorkspace((previous) => ({
        ...previous,
        chats: previous.chats.map((item) => item.id === chatId
          ? { ...item, messages: [...item.messages, message] } : item),
      }));
      setPending(null);
      submitting.current = false;
    }
  }

  function searchInstead(question) {
    setMode('search');
    setDraft(question);
    send(question, 'search');
  }

  return (
    <div className="app-shell">
      <Sidebar workspace={workspace} repo={repo} status={status} indexRequested={indexRequests[repo?.id]}
        indexError={indexErrors[repo?.id]} connection={connection}
        onCheck={() => { checkConnection(); setPollVersion((version) => version + 1); }}
        onNew={newChat} onConnect={openConnect} onRepo={selectRepo} onChat={selectChat} onIndex={runIndex}
        mobileOpen={mobileOpen} onClose={() => setMobileOpen(false)}
      />
      <main className="main-area">
        <header className="topbar">
          <div className="topbar-title">
            <button className="icon-button menu-button" type="button" aria-label="Open sidebar"
              aria-expanded={mobileOpen} onClick={() => setMobileOpen(true)}><Menu size={21} /></button>
            <span className="topbar-icon"><GitBranch size={16} /></span>
            <span className="topbar-name" title={repo?.name}>{repo?.name ?? 'Repository chat'}</span>
            {repo && <RepoBadge status={status} />}
          </div>
          <button className="topbar-connect" type="button" onClick={openConnect}>
            <Plus size={16} />
            <span>Add repo</span>
          </button>
        </header>
        <div ref={conversationRef} className={'conversation' + (!messages.length ? ' empty-conversation' : '')}>
          {messages.length ? (
            <section className="messages" aria-label="Chat messages" aria-live="polite">
              {messages.map((message) => <Message key={message.id} message={message} onSearch={searchInstead} />)}
              {pending?.chatId === chat.id && <Thinking mode={pending.mode} />}
              <div ref={endRef} />
            </section>
          ) : (
            <Welcome hasChat={Boolean(chat)} onSuggestion={(question) => { setMode('ask'); setDraft(question); setNotice(''); questionRef.current?.focus(); }} />
          )}
        </div>
        <Composer
          draft={draft} onDraftChange={setDraft} mode={mode} onMode={(next) => { setMode(next); setNotice(''); }}
          filters={filters} onFilters={setFilters} showFilters={showFilters} onToggleFilters={() => setShowFilters((open) => !open)}
          onSubmit={(event) => { event.preventDefault(); send(draft); }} busy={Boolean(pending)} textareaRef={questionRef}
          notice={notice || (isIndexing(status) && !status.search_available ? 'Indexing repository history…' : '')}
        />
      </main>
      {connectOpen && (
        <ConnectDialog onClose={() => setConnectOpen(false)} onConnect={connect} />
      )}
    </div>
  );
}
