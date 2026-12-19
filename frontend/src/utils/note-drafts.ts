import type { NoteContent, NoteScope, SelectionEdit } from '@/services/notes';
export interface NoteDraft {
    id: string;
    revision: number;
    content: NoteContent;
    updatedAt: number;
    selectionEdit?: SelectionEdit;
}
export interface StoredDraft {
    key: string;
    raw: string;
    value: NoteDraft;
}
const prefix = (scope: NoteScope) => ['forest-notes-v1', scope.backend, scope.owner].map(encodeURIComponent).join('/') + '/';
export function newNoteId() {
    if (typeof crypto.randomUUID === 'function')
        return crypto.randomUUID();
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = ((bytes[6] ?? 0) & 15) | 64;
    bytes[8] = ((bytes[8] ?? 0) & 63) | 128;
    const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
    return [
        hex.slice(0, 8),
        hex.slice(8, 12),
        hex.slice(12, 16),
        hex.slice(16, 20),
        hex.slice(20),
    ].join('-');
}
export function noteDraftKey(scope: NoteScope, noteId: string) {
    return prefix(scope) + noteId + '/' + newNoteId();
}
export function readNoteDrafts(scope: NoteScope, noteId = ''): StoredDraft[] {
    const start = prefix(scope) + (noteId ? noteId + '/' : '');
    const drafts: StoredDraft[] = [];
    try {
        for (let index = 0; index < localStorage.length; index += 1) {
            const key = localStorage.key(index);
            if (!key?.startsWith(start))
                continue;
            const raw = localStorage.getItem(key);
            if (raw === null)
                continue;
            try {
                const value = JSON.parse(raw) as NoteDraft;
                if (value.content?.body?.type === 'doc' &&
                    key.startsWith(prefix(scope) + value.id + '/') &&
                    Number.isInteger(value.revision) &&
                    Number.isFinite(value.updatedAt)) {
                    drafts.push({ key, raw, value });
                }
            }
            catch {
                continue;
            }
        }
    }
    catch {
        return drafts;
    }
    return drafts.sort((left, right) => right.value.updatedAt - left.value.updatedAt);
}
export function persistNoteDraft(key: string, value: NoteDraft): StoredDraft | null {
    try {
        const raw = JSON.stringify(value);
        localStorage.setItem(key, raw);
        return { key, raw, value };
    }
    catch {
        return null;
    }
}
export function clearNoteDraft(stored: StoredDraft | null) {
    if (!stored)
        return;
    try {
        if (localStorage.getItem(stored.key) === stored.raw)
            localStorage.removeItem(stored.key);
    }
    catch {
        return;
    }
}
