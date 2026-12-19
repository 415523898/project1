import type { JSONContent } from '@tiptap/core';
import { providerSettings, type ProviderConfig } from '@/services/agent';
import { ApiBase } from '@/utils/api-base';
export interface NoteScope {
    owner: string;
    backend: string;
}
export interface NoteContent {
    title: string;
    body: JSONContent;
    tags: string[];
    pinned: boolean;
    references: NoteReference[];
}
export interface NoteReference {
    sessionId: string;
    number: number;
    title: string;
}
export interface NoteSummary {
    id: string;
    title: string;
    preview: string;
    tags: string[];
    pinned: boolean;
    deleted: boolean;
    thumbnail: string | null;
    revision: number;
    updatedAt: number;
}
export interface Note extends NoteSummary, NoteContent {
}
export interface MemorySource {
    session?: string;
    experiment?: string;
    number?: number;
    version?: number;
    event?: string;
    paragraph?: number;
    reference?: number;
}
export interface MemoryMethod {
    method: string;
    label?: string;
    dataset?: string;
    dataset_label?: string;
    target?: string;
    task?: string;
    evaluation?: string;
    split: Record<string, unknown>;
    params: Record<string, unknown>;
    metrics: Record<string, unknown>;
}
export type MemoryStatus = 'pending' | 'accepted' | 'rejected' | 'revoked';
export interface MemoryItem {
    id: string;
    noteId: string;
    kind: 'constraint' | 'plan' | 'question' | 'judgment' | 'fact' | 'note';
    label: string;
    text: string;
    source: MemorySource;
    status?: MemoryStatus;
    valid?: boolean;
    methods?: MemoryMethod[];
    comparison?: string;
    requires?: string[];
}
export interface SessionMemory {
    note: NoteSummary | null;
    related?: Pick<NoteSummary, 'id' | 'title'>[];
    suggestions?: NoteSuggestion[];
    available: MemoryItem[];
}
export interface MemorySelection {
    noteId: string;
    include: string[];
}
export interface NoteSelection {
    paragraph: number;
    start: number;
    before: string;
    revision: number;
}
export interface NoteSuggestion {
    id: string;
    kind: string;
    location: string;
    original: string;
    content: string;
    sources: string[];
    auto?: boolean;
}
export interface NoteQuote {
    noteId: string;
    session: string;
    revision: number;
    title: string;
    text: string;
}
export interface SelectionEdit extends NoteSelection {
    session: string;
    evidence: string[];
    replacement: string;
}
export type NoteRevisionAssist = (text: string) => Promise<void>;
export class NoteRequestError extends Error {
    constructor(message: string, readonly status: number, readonly code?: string) {
        super(message);
    }
}
async function request<T>(scope: NoteScope, path = '', options?: RequestInit): Promise<T> {
    if (ApiBase.get() !== scope.backend) {
        throw new NoteRequestError('后端地址已变化，草稿仍保存在原站点下。', 409, 'backend_changed');
    }
    const headers = new Headers(options?.headers);
    headers.set('X-Notes-Owner', encodeURIComponent(scope.owner));
    const response = await ApiBase.request('/api/notes' + path, { ...options, headers });
    if (response.ok)
        return (await response.json()) as T;
    const details = (await response.json().catch(() => ({}))) as {
        error?: string;
        code?: string;
    };
    throw new NoteRequestError(details.error ||
        (response.status === 413 ? '内容过大，请缩小后重试。' : '笔记服务暂时无法响应。'), response.status, details.code);
}
export function listNotes(scope: NoteScope, query: string, trash: boolean, signal?: AbortSignal) {
    const params = new URLSearchParams({ q: query, trash: trash ? '1' : '0' });
    return request<NoteSummary[]>(scope, '?' + params.toString(), { signal });
}
export function readNote(scope: NoteScope, id: string) {
    return request<Note>(scope, '/' + id);
}
function writeJson<T>(scope: NoteScope, path: string, method: 'PUT' | 'POST', data: unknown) {
    return request<T>(scope, path, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
    });
}
export type NoteVersion = Pick<NoteSummary, 'revision' | 'updatedAt' | 'title'>;
export type PreviousNote = Pick<NoteContent, 'body' | 'title' | 'references'>;
export function noteHistory(scope: NoteScope, id: string) {
    return request<NoteVersion[]>(scope, '/' + id + '/history');
}
export function previousNote(scope: NoteScope, id: string, revision: number) {
    return request<PreviousNote>(scope, '/' + id + '/history/' + revision);
}
type NoteChange = {
    id?: string;
    session?: string;
    revision?: number;
    removed?: string[];
};
function channelName(scope: NoteScope) {
    return JSON.stringify(['notes', scope.backend, scope.owner]);
}
function openNoteChannel(scope: NoteScope) {
    try {
        return new BroadcastChannel(channelName(scope));
    }
    catch {
        return undefined;
    }
}
function notifyChange(scope: NoteScope, change: NoteChange) {
    const channel = openNoteChannel(scope);
    if (!channel)
        return;
    channel.postMessage(change);
    channel.close();
}
export function subscribeNotes(scope: NoteScope, handler: (change: NoteChange) => void) {
    if (!scope.owner)
        return;
    const channel = openNoteChannel(scope);
    if (!channel)
        return;
    channel.onmessage = (event) => handler(event.data);
    return () => channel.close();
}
export async function writeNote(
    scope: NoteScope,
    id: string,
    revision: number,
    content: NoteContent,
    selectionEdit?: SelectionEdit,
    detachSession?: string,
) {
    const saved = await writeJson<Note>(scope, '/' + id, 'PUT', {
        ...content,
        revision,
        selectionEdit,
        ...(detachSession ? { detachSession } : {}),
    });
    notifyChange(scope, { id, revision: saved.revision });
    return saved;
}
export async function moveNote(scope: NoteScope, id: string, revision: number, deleted: boolean) {
    const saved = await writeJson<Note>(scope, '/' + id + '/trash', 'POST', { revision, deleted });
    notifyChange(scope, { id, revision: saved.revision });
    return saved;
}
export async function purgeTrash(scope: NoteScope, notes: NoteSummary[], all: boolean) {
    const targets = notes.map(({ id, revision }) => ({ id, revision }));
    await writeJson<{
        deleted: number;
    }>(scope, '/trash/purge', 'POST', { targets, all });
    notifyChange(scope, { removed: targets.map((item) => item.id) });
}
function imagePath(noteId: string, imageId: string) {
    return ['/api/notes', noteId, 'images', imageId].join('/');
}
export function noteImageUrl(scope: NoteScope, noteId: string, imageId: string) {
    return scope.backend + imagePath(noteId, imageId);
}
export function uploadNoteImage(scope: NoteScope, noteId: string, imageId: string, file: File) {
    return request<{
        id: string;
    }>(scope, '/' + noteId + '/images/' + imageId, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/octet-stream' },
        body: file,
    });
}
export function sessionMemory(scope: NoteScope, session: string, signal?: AbortSignal) {
    return request<SessionMemory>(scope, '/memory/session/' + session, { signal });
}
export interface BindNoteOptions {
    onlyIfUnbound?: boolean;
}
export async function bindNote(
    scope: NoteScope,
    session: string,
    noteId: string | null,
    options: BindNoteOptions = {},
) {
    const result = await writeJson<SessionMemory>(scope, '/memory/session/' + session, 'PUT', {
        noteId,
        enabled: !!noteId,
        ...(options.onlyIfUnbound === true ? { onlyIfUnbound: true } : {}),
    });
    notifyChange(scope, { session, id: result.note?.id, revision: result.note?.revision });
    return result;
}
export async function ignoreSuggestion(scope: NoteScope, id: string, suggestion: string) {
    const result = await writeJson<{
        ok: boolean;
    }>(scope, '/' + id + '/suggestions/ignore', 'POST', {
        suggestion,
    });
    notifyChange(scope, { id });
    return result;
}
export interface AutoSuggestionResult {
    noteId: string | null;
    created: number;
    pending: number;
    reason: string;
}
export function autoNoteSuggestions(scope: NoteScope, session: string, provider: Omit<ProviderConfig, 'allow_tools'>) {
    return writeJson<AutoSuggestionResult>(scope, '/suggestions/auto', 'POST', {
        session,
        provider: providerSettings(provider),
    });
}
export interface OrganizeNotePayload {
    title: string;
    markdown: string;
}
export interface OrganizeNoteHooks {
    onToken: (text: string) => void;
}
export async function organizeNote(scope: NoteScope, id: string, payload: OrganizeNotePayload, provider: ProviderConfig, signal: AbortSignal, hooks: OrganizeNoteHooks): Promise<void> {
    if (ApiBase.get() !== scope.backend)
        throw new NoteRequestError('后端地址已变化，草稿仍保存在原站点下。', 409, 'backend_changed');
    const headers = new Headers({ 'Content-Type': 'application/json' });
    headers.set('X-Notes-Owner', encodeURIComponent(scope.owner));
    const response = await ApiBase.request('/api/notes/' + id + '/organize', {
        method: 'POST',
        headers,
        signal,
        body: JSON.stringify({ ...payload, provider: providerSettings(provider) }),
    });
    if (!response.ok) {
        const details = (await response.json().catch(() => ({}))) as {
            error?: string;
            code?: string;
        };
        throw new NoteRequestError(details.error || '整理笔记暂时无法响应。', response.status, details.code);
    }
    const contentType = response.headers.get('Content-Type') ?? '';
    if (!contentType.includes('text/event-stream')) {
        const data = (await response.json()) as {
            text?: string;
            error?: string;
        };
        if (data.error)
            throw new NoteRequestError(data.error, response.status);
        if (data.text)
            hooks.onToken(data.text);
        return;
    }
    const body = response.body;
    if (!body)
        throw new NoteRequestError('接口没有返回整理结果。', 502);
    const reader = body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let failure: Error | null = null;
    const abort = () => void reader.cancel().catch(() => undefined);
    signal.addEventListener('abort', abort, { once: true });
    try {
        while (true) {
            const next = await reader.read();
            if (next.done)
                break;
            buffer += decoder.decode(next.value, { stream: true }).replace(/\r/g, '');
            let split = buffer.indexOf('\n\n');
            while (split >= 0) {
                const block = buffer.slice(0, split);
                buffer = buffer.slice(split + 2);
                split = buffer.indexOf('\n\n');
                const line = block.split('\n').find((item) => item.startsWith('data:'));
                if (!line)
                    continue;
                try {
                    const event = JSON.parse(line.slice(5).trim()) as {
                        type?: string;
                        text?: string;
                        message?: string;
                    };
                    if (event.type === 'token' && event.text)
                        hooks.onToken(event.text);
                    else if (event.type === 'error')
                        failure = new Error(event.message || '整理中断。');
                }
                catch {
                    continue;
                }
            }
            if (failure)
                break;
        }
    }
    finally {
        signal.removeEventListener('abort', abort);
    }
    if (failure)
        throw failure;
}
export function suggestionCount(scope: NoteScope, session: string) {
    return request<{
        noteId: string | null;
        count: number;
    }>(scope, '/memory/session/' + session + '/suggestions');
}
export async function applySuggestion(scope: NoteScope, id: string, suggestion: string) {
    const result = await writeJson<{
        note: Note;
        pending: number;
    }>(scope, '/' + id + '/suggestions/apply', 'POST', { suggestion });
    notifyChange(scope, { id, revision: result.note.revision });
    return result;
}
export function memorySourceRoute(item: MemoryItem | {
    source: MemorySource;
    noteId?: string;
}) {
    const source = item.source;
    if (source.session) {
        return {
            name: 'chat',
            force: true,
            query: {
                session: source.session,
                experiment: source.experiment,
                version: source.version?.toString(),
                message: source.event,
            },
        };
    }
    return {
        name: 'notes',
        params: { noteId: item.noteId ?? '' },
        query: { paragraph: source.paragraph?.toString() },
    };
}
export function memoryLabel(item: MemoryItem) {
    if (item.kind !== 'fact')
        return item.label + ' · ' + item.text;
    return item.source.reference ? '会话 [' + item.source.reference + '] · ' + item.text : item.text;
}
