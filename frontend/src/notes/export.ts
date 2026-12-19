import type { NoteContent, NoteScope } from '@/services/notes';
import { noteImageUrl } from '@/services/notes';
import { markdownBody } from '@/notes/markdown';
import { buildZip, safeArchiveName, type ZipEntry } from '@/notes/zip';
import { ApiBase } from '@/utils/api-base';
import type { JSONContent } from '@tiptap/core';
const IMAGE_EXTENSIONS: Record<string, string> = {
    'image/png': 'png',
    'image/jpeg': 'jpg',
    'image/webp': 'webp',
    'image/gif': 'gif',
};
function imageExtension(type: string) {
    return IMAGE_EXTENSIONS[type.split(';')[0]?.trim().toLowerCase() ?? ''] ?? 'png';
}
function imageName(asset: string, index: number, type: string) {
    const stem = asset.replace(/[^A-Za-z0-9._-]/g, '').slice(0, 48) || 'image';
    return `images/${String(index + 1).padStart(2, '0')}-${stem}.${imageExtension(type)}`;
}
export async function downloadMarkdown(scope: NoteScope, id: string, note: NoteContent) {
    const assets = new Set<string>();
    function visit(node: JSONContent) {
        if (node.type === 'noteImage' && node.attrs?.assetId)
            assets.add(node.attrs.assetId);
        node.content?.forEach(visit);
    }
    visit(note.body);
    const images = new Map<string, string>();
    const files: ZipEntry[] = [];
    let index = 0;
    for (const asset of assets) {
        if (scope.backend !== ApiBase.get())
            throw new Error('站点已切换，请重新打开笔记。');
        const response = await fetch(noteImageUrl(scope, id, asset), { credentials: 'include' });
        if (!response.ok)
            throw new Error('无法导出笔记中的图片，请稍后重试。');
        const file = await response.blob();
        const name = imageName(asset, index, file.type || response.headers.get('content-type') || '');
        files.push({ name, data: new Uint8Array(await file.arrayBuffer()) });
        images.set(asset, name);
        index += 1;
    }
    const title = note.title || '未命名笔记';
    const base = safeArchiveName(title);
    const text = ['# ' + title, markdownBody(note.body, images)].join('\n\n');
    files.unshift({ name: base + '.md', data: new TextEncoder().encode(text) });
    const url = URL.createObjectURL(buildZip(files));
    const link = document.createElement('a');
    link.download = base + '.zip';
    link.href = url;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 30000);
}
export async function downloadPdf(scope: NoteScope, id: string, title: string, revision: number) {
    if (scope.backend !== ApiBase.get())
        throw new Error('站点已切换，请重新打开笔记。');
    const response = await fetch(scope.backend + '/api/notes/' + id + '/pdf?revision=' + revision, {
        credentials: 'include',
        headers: { 'X-Notes-Owner': encodeURIComponent(scope.owner) },
    });
    if (!response.ok) {
        let message = 'PDF 导出失败，请稍后再试。';
        try {
            const detail = await response.json();
            if (detail && typeof detail.error === 'string')
                message = detail.error;
        } catch { void 0; }
        throw new Error(message);
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement('a');
    link.download = safeArchiveName(title || '未命名笔记') + '.pdf';
    link.href = url;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 30000);
}
export function printNote(title: string, editor: HTMLElement) {
    const page = document.createElement('article');
    page.className = 'note-print';
    const heading = document.createElement('h1');
    heading.textContent = title || '未命名笔记';
    const body = editor.cloneNode(true) as HTMLElement;
    body.contentEditable = 'false';
    body
        .querySelectorAll('button,.ProseMirror-widget,.column-resize-handle')
        .forEach((n) => n.remove());
    body.querySelectorAll('[hidden]').forEach((el) => el.removeAttribute('hidden'));
    body.querySelectorAll('details').forEach((el) => (el.open = true));
    page.append(heading, body);
    document.body.append(page);
    try {
        window.print();
    }
    finally {
        page.remove();
    }
}
