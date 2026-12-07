export const demoMode = import.meta.env?.MODE === 'demo';
export const demoRepository = {
  id: 'demo-timemachine',
  name: 'Codebase Time Machine',
  url: 'https://github.com/ShashwatMishra23/AI-codebase---Time-Machine',
};

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

async function request(path, { signal, method = 'GET', data } = {}) {
  let response;
  try {
    response = await fetch(path, {
      method,
      signal,
      headers: data ? { 'Content-Type': 'application/json' } : undefined,
      body: data ? JSON.stringify(data) : undefined,
    });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new ApiError('The API is unreachable. Check that FastAPI is running.');
  }

  if (!response.headers.get('content-type')?.includes('application/json')) {
    throw new ApiError('The API is unreachable. Check that FastAPI is running.', response.status);
  }
  const body = await response.json();
  if (!response.ok) {
    const detail = typeof body.detail === 'string' ? body.detail : 'The API could not complete this request.';
    throw new ApiError(detail, response.status);
  }
  return body;
}

const repoPath = (id) => '/repo/' + encodeURIComponent(id);
const usesDemoApi = (id) => demoMode || id === demoRepository.id;

function demoPath(id, query = {}) {
  return '/api/demo?' + new URLSearchParams({ project: id, ...query });
}

export function askPayload(question, filters, messages) {
  const file = filters.file_path.trim();
  let commit = filters.commit_hash.trim();
  const followUp = /^(?:and\s+)?(?:why|how|what|when|where|who)\b.*\b(?:it|(?:this|that) (?:change|commit)|(?:these|those) changes)\b/i;
  if (!commit && followUp.test(question) && !/\b[0-9a-f]{7,64}\b/i.test(question)) {
    const previous = messages.findLast((message) => message.role === 'assistant' && message.kind !== 'error');
    const commits = new Set(previous?.citations?.map((citation) => citation.commit_hash));
    if (commits.size === 1) [commit] = commits;
  }
  return { question, ...(file && { file_path: file }), ...(commit && { commit_hash: commit }) };
}

export const api = {
  async check(signal) {
    if (demoMode) {
      await request('/api/demo', { signal });
      return;
    }
    const schema = await request('/openapi.json', { signal });
    if (!schema.paths?.['/repo/upload']) throw new ApiError('The Git Summariser API is unavailable.');
  },
  upload: (url) => request('/repo/upload?' + new URLSearchParams({ url }), { method: 'POST' }),
  status: (id, signal) => request(usesDemoApi(id) ? demoPath(id) : repoPath(id) + '/index', { signal }),
  index: (id, refresh = false) => request(repoPath(id) + '/index' + (refresh ? '/refresh' : ''), { method: 'POST' }),
  ask: (id, question) => request(usesDemoApi(id) ? demoPath(id) : repoPath(id) + '/ask', { method: 'POST', data: question }),
  search: (id, q) => request(usesDemoApi(id)
    ? demoPath(id, { q })
    : repoPath(id) + '/search?' + new URLSearchParams({ q, limit: '5' })),
};

export function repositoryFromInput(input) {
  const source = input.trim();
  if (!demoMode && /^repo-[0-9a-f]{64}$/.test(source)) {
    return { id: source, name: source.slice(0, 17) + '…' };
  }
  try {
    const url = new URL(source);
    const slug = url.pathname.match(/^\/([a-z\d](?:[a-z\d-]{0,37}[a-z\d])?)\/([a-z\d_.-]{1,104})\/?$/i);
    if (url.origin === 'https://github.com' && slug && !url.search && !url.hash && !url.username && !url.password) {
      const name = slug[1] + '/' + slug[2].replace(/\.git$/i, '');
      const canonical = 'https://github.com/' + name.toLowerCase();
      if (canonical === demoRepository.url.toLowerCase()) return demoRepository;
      if (demoMode) return { id: name.toLowerCase(), url: canonical, name };
      return { url: source, name };
    }
  } catch {
    // A malformed URL gets the same actionable message as an unsupported source.
  }
  throw new Error(demoMode ? 'Enter a public GitHub repository URL.' : 'Enter a GitHub repository URL or a repository ID returned by the API.');
}
