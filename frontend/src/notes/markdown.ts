import type { JSONContent } from '@tiptap/core';
import { DOMParser, type Schema } from '@tiptap/pm/model';
import { renderMarkdown } from '@/utils/markdown';
const markdown = /^(?:#{1,6}\s|>\s|[-*+]\s|\d+\.\s|\x60{3}|~{3}|\|?\s*:?-{2,}:?\s*\|)|\*\*.+?\*\*|==.+?==|~~.+?~~|<details\b|\[.+?\]\(https?:\/\/|\x60[^\x60]+\x60|\$\$|\\\[|\\\(|\$[^$\n]+\$/m;
const conversationPattern = /^[A-Za-z0-9_-]{6,64}$/;
export function looksLikeMarkdown(text: string) {
    return markdown.test(text);
}
export interface NoteCitationReference {
    number: number;
    sessionId: string;
}
export function normalizeNoteBody(body: JSONContent, references: readonly NoteCitationReference[] = []): JSONContent {
    const referenceByNumber = new Map(references.map((reference) => [reference.number, reference]));
    let changed = false;
    function normalizeText(node: JSONContent): JSONContent[] {
        const text = node.text ?? '';
        const marks = node.marks ?? [];
        const link = marks.find((mark) => mark.type === 'link');
        if (link && /^\d+$/.test(text.trim())) {
            try {
                const href = new URL(
                    String(link.attrs?.href ?? ''),
                    typeof location === 'undefined' ? 'http://localhost' : location.origin,
                );
                const sessionId = href.searchParams.get('session');
                if (sessionId && conversationPattern.test(sessionId))
                    changed = true;
                if (sessionId && conversationPattern.test(sessionId))
                    return [{
                        type: 'noteCitation',
                        attrs: {
                            sessionId,
                            number: Number(text.trim()),
                            message: href.searchParams.get('message'),
                            experiment: href.searchParams.get('experiment'),
                            version: Number(href.searchParams.get('version')) || null,
                        },
                    }];
            }
            catch {
                void 0;
            }
        }
        const pattern = /(`[^`\n]+`|\[([^\]]+)\]\(([^)\s]+)\)|<u>([\s\S]*?)<\/u>|==([^=]+)==|~~([^~]+)~~|\*\*([^*]+)\*\*|__([^_]+)__|\*([^*\n]+)\*|\[(\d+)\])/g;
        const parts: JSONContent[] = [];
        let last = 0;
        for (const match of text.matchAll(pattern)) {
            const index = match.index ?? 0;
            if (index > last)
                parts.push({ ...node, text: text.slice(last, index), marks });
            const token = match[0];
            const add = (type: string, attrs?: Record<string, unknown>) => {
                const mark = { type, ...(attrs ? { attrs } : {}) };
                return marks.some((item) => item.type === type)
                    ? marks
                    : [...marks, mark];
            };
            if (token.startsWith('`'))
                parts.push({ type: 'text', text: token.slice(1, -1), marks: add('code') });
            else if (token.startsWith('[')) {
                if (match[3] && /^(?:https?:|\/|#)/.test(match[3]) && !match[3].startsWith('//')) {
                    parts.push({
                        type: 'text',
                        text: match[2] ?? '',
                        marks: add('link', { href: match[3] }),
                    });
                }
                else if (match[10] && referenceByNumber.has(Number(match[10]))) {
                    const reference = referenceByNumber.get(Number(match[10]))!;
                    changed = true;
                    parts.push({
                        type: 'noteCitation',
                        attrs: {
                            sessionId: reference.sessionId,
                            number: reference.number,
                            message: null,
                            experiment: null,
                            version: null,
                        },
                    });
                }
                else
                    parts.push({ ...node, text: token, marks });
            }
            else if (token.startsWith('<u>'))
                parts.push({ type: 'text', text: match[4] ?? '', marks: add('underline') });
            else if (token.startsWith('=='))
                parts.push({ type: 'text', text: match[5] ?? '', marks: add('highlight') });
            else if (token.startsWith('~~'))
                parts.push({ type: 'text', text: match[6] ?? '', marks: add('strike') });
            else if (token.startsWith('**') || token.startsWith('__'))
                parts.push({ type: 'text', text: match[7] ?? match[8] ?? '', marks: add('bold') });
            else
                parts.push({ type: 'text', text: match[9] ?? token.slice(1, -1), marks: add('italic') });
            last = index + match[0].length;
            changed = true;
        }
        if (last < text.length)
            parts.push({ ...node, text: text.slice(last), marks });
        if (!parts.length || last === 0) {
            const cleaned = text
                .replace(/(^|[\s，。；：、])==(?=$|[\s，。；：、])/g, '$1')
                .replace(/(^|[\s，。；：、])~~(?=$|[\s，。；：、])/g, '$1');
            if (cleaned !== text) {
                changed = true;
                return cleaned ? [{ ...node, text: cleaned, marks }] : [];
            }
            return [node];
        }
        return parts;
    }
    function plainText(node: JSONContent): string {
        return (node.content ?? []).map((child) => child.text ?? plainText(child)).join('');
    }
    function visit(node: JSONContent): JSONContent {
        if (node.type === 'codeBlock')
            return node;
        if (node.type === 'bulletList' && node.content?.length) {
            const items = node.content.map((item) => {
                const paragraph = item.content?.[0];
                const value = paragraph?.content?.[0]?.text ?? '';
                const match = /^\[([ xX])\]\s+/.exec(value);
                return match && paragraph ? {
                    type: 'taskItem',
                    attrs: { checked: match[1]?.toLowerCase() === 'x' },
                    content: [{
                        ...paragraph,
                        content: [{ ...paragraph.content![0], text: value.slice(match[0].length) }, ...(paragraph.content ?? []).slice(1)],
                    }, ...(item.content ?? []).slice(1)],
                } : null;
            });
            if (items.every(Boolean))
                changed = true;
            if (items.every(Boolean))
                return { type: 'taskList', content: items as JSONContent[] };
        }
        if (node.type === 'paragraph' && node.content?.[0]?.text === '!' && node.content[1]?.marks?.some((mark) => mark.type === 'link')) {
            const link = node.content[1]?.marks?.find((mark) => mark.type === 'link');
            try {
                const href = new URL(String(link?.attrs?.href ?? ''));
                const imageId = href.pathname.split('/').filter(Boolean).pop();
                const noteId = href.pathname.match(/\/api\/notes\/([^/]+)\/images\//)?.[1];
                if (imageId && noteId && imageId.length <= 80)
                    changed = true;
                if (imageId && noteId && imageId.length <= 80)
                    return {
                        type: 'noteImage',
                        attrs: { assetId: imageId, caption: node.content[1]?.text ?? '' },
                    };
            }
            catch {
                void 0;
            }
        }
        const source = node.content ?? [];
        const content: JSONContent[] = [];
        for (let index = 0; index < source.length; index += 1) {
            const child = source[index];
            if (!child)
                continue;
            if (child.type === 'paragraph' && plainText(child).trim().startsWith('<details')) {
                const opening = plainText(child);
                const summary = /<summary[^>]*>([\s\S]*?)<\/summary>/i.exec(opening);
                let end = index + 1;
                while (end < source.length) {
                    const next = source[end];
                    if (!next || /^<\/details>\s*$/.test(plainText(next).trim()))
                        break;
                    end += 1;
                }
                if (summary && end < source.length) {
                    const inner = source.slice(index + 1, end).map(visit);
                    content.push({
                        type: 'details',
                        attrs: { open: /<details[^>]*\bopen\b/i.test(opening) },
                        content: [
                            {
                                type: 'detailsSummary',
                                content: [{ type: 'text', text: (summary[1] ?? '').replace(/<[^>]+>/g, '') }],
                            },
                            {
                                type: 'detailsContent',
                                content: inner.length ? inner : [{ type: 'paragraph' }],
                            },
                        ],
                    });
                    changed = true;
                    index = end;
                    continue;
                }
            }
            if (child.type === 'text') {
                if (child.marks?.some((mark) => mark.type === 'code')) {
                    content.push(child);
                    continue;
                }
                content.push(...normalizeText(child));
                continue;
            }
            content.push(visit(child));
        }
        if (!node.content || !changed)
            return node;
        return { ...node, content };
    }
    const result = visit(body);
    return changed ? result : body;
}
export function parseNoteMarkdown(schema: Schema, source: string) {
    const host = document.createElement('div');
    renderMarkdown(host, source, false, true);
    for (const formula of host.querySelectorAll<HTMLElement>('[data-note-formula]')) {
        const parent = formula.parentElement;
        if (parent?.tagName === 'P' && parent.textContent?.trim() === formula.textContent) {
            const block = document.createElement('div');
            block.dataset.noteFormula = formula.dataset.noteFormula!;
            parent.replaceWith(block);
        }
    }
    const doc = DOMParser.fromSchema(schema).parse(host);
    doc.check();
    return doc;
}
export function markdownBody(body: JSONContent, images?: Map<string, string>): string {
    function render(node: JSONContent): string {
        const parts = (node.content ?? []).map(render);
        const inline = parts.join('');
        const attrs = node.attrs ?? {};
        switch (node.type) {
            case 'text': {
                let text = node.text ?? '';
                for (const mark of node.marks ?? []) {
                    if (mark.type === 'link')
                        text = '[' + text + '](' + mark.attrs?.href + ')';
                    else if (mark.type === 'underline')
                        text = '<u>' + text + '</u>';
                    else {
                        const symbol = ({ bold: '**', italic: '*', strike: '~~', highlight: '==', code: '\x60' } as Record<string, string>)[mark.type] ?? '';
                        text = symbol + text + symbol;
                    }
                }
                return text;
            }
            case 'paragraph':
            case 'detailsSummary':
                return inline;
            case 'heading':
                return '#'.repeat(attrs.level ?? 2) + ' ' + inline;
            case 'horizontalRule':
                return '---';
            case 'hardBreak':
                return '  \n';
            case 'noteInlineFormula':
                return '$' + attrs.latex + '$';
            case 'noteFormula':
                return '$$\n' + attrs.latex + '\n$$';
            case 'noteImage':
                return ('![' + (attrs.caption || '笔记图片') + '](' + (images?.get(attrs.assetId) || '') + ')');
            case 'noteCitation': {
                if (!images)
                    return '[' + attrs.number + ']';
                const params = new URLSearchParams({ session: attrs.sessionId });
                if (attrs.experiment && attrs.version) {
                    params.set('experiment', attrs.experiment);
                    params.set('version', String(attrs.version));
                }
                else if (attrs.message)
                    params.set('message', attrs.message);
                return '[' + attrs.number + '](' + location.origin + '/?' + params.toString() + ')';
            }
            case 'codeBlock': {
                let length = 3;
                for (const run of inline.matchAll(/\x60+/g))
                    length = Math.max(length, run[0].length + 1);
                const fence = '\x60'.repeat(length);
                return fence + (attrs.language || '') + '\n' + inline + '\n' + fence;
            }
            case 'blockquote':
                return parts.join('\n\n').replace(/^/gm, '> ');
            case 'listItem':
            case 'taskItem':
                return parts.join('\n').replace(/\n/g, '\n  ');
            case 'bulletList':
            case 'taskList':
            case 'orderedList':
                return parts
                    .map((s, i) => (node.type === 'orderedList'
                    ? (attrs.start ?? 1) + i + '. '
                    : node.type === 'taskList'
                        ? node.content?.[i]?.attrs?.checked
                            ? '- [x] '
                            : '- [ ] '
                        : '- ') + s)
                    .join('\n');
            case 'table': {
                const cols = node.content?.[0]?.content?.length ?? 1;
                if (!node.content?.[0]?.content?.some((c) => c.type === 'tableHeader'))
                    parts.unshift('|' + '  |'.repeat(cols));
                parts.splice(1, 0, '|' + ' --- |'.repeat(cols));
                return parts.join('\n');
            }
            case 'tableRow':
                return ('| ' +
                    parts.map((s) => s.replaceAll('|', '\\|').replace(/\n+/g, '<br>')).join(' | ') +
                    ' |');
            case 'details':
                return (
                    '<details data-type="details"' + (attrs.open ? ' open' : '') + '>\n' +
                    '<summary data-type="detailsSummary">' + parts[0] + '</summary>\n\n' +
                    (parts[1] ?? '') + '\n</details>'
                );
            default:
                return parts.join('\n\n');
        }
    }
    return render(body);
}
