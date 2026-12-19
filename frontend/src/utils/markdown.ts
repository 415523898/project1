import { extractMath } from '@/utils/math';
const INLINE_SOURCE = /(`[^`\n]+`|<u>[\s\S]*?<\/u>|==[^=\n]+==|~~[^~\n]+~~|\*\*[^*]+\*\*|__[^_]+__|\*[^*\n]+\*|\[[^\]\n]+\]\([^\s)]+\))/;
function inline(parent: HTMLElement, text: string, depth = 0): void {
    if (depth > 4) {
        parent.append(document.createTextNode(text));
        return;
    }
    const pattern = new RegExp(INLINE_SOURCE.source, 'g');
    let last = 0;
    let match = pattern.exec(text);
    while (match) {
        parent.append(document.createTextNode(text.slice(last, match.index)));
        const token = match[0];
        let node: Node;
        if (token.startsWith('`')) {
            const code = document.createElement('code');
            code.textContent = token.slice(1, -1);
            node = code;
        }
        else if (token.startsWith('<u>')) {
            const underline = document.createElement('u');
            inline(underline, token.slice(3, -4), depth + 1);
            node = underline;
        }
        else if (token.startsWith('==')) {
            const mark = document.createElement('mark');
            inline(mark, token.slice(2, -2), depth + 1);
            node = mark;
        }
        else if (token.startsWith('~~')) {
            const strike = document.createElement('s');
            inline(strike, token.slice(2, -2), depth + 1);
            node = strike;
        }
        else if (token.startsWith('**') || token.startsWith('__')) {
            const strong = document.createElement('strong');
            inline(strong, token.slice(2, -2), depth + 1);
            node = strong;
        }
        else if (token.startsWith('*')) {
            const em = document.createElement('em');
            inline(em, token.slice(1, -1), depth + 1);
            node = em;
        }
        else {
            const parts = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(token);
            let link: Node;
            const href = parts?.[2] ?? '';
            try {
                const anchor = document.createElement('a');
                if (href.startsWith('/') && !href.startsWith('//'))
                    anchor.setAttribute('href', href);
                else {
                    const url = new URL(href);
                    if (url.protocol !== 'http:' && url.protocol !== 'https:')
                        throw new Error('protocol');
                    anchor.href = url.href;
                }
                anchor.target = '_blank';
                anchor.rel = 'noopener noreferrer';
                anchor.textContent = parts?.[1] ?? href;
                link = anchor;
            }
            catch {
                link = document.createTextNode(token);
            }
            node = link;
        }
        parent.append(node);
        last = pattern.lastIndex;
        match = pattern.exec(text);
    }
    parent.append(document.createTextNode(text.slice(last)));
}
const TABLE_SEPARATOR = /^\s*\|?\s*:?-{2,}:?(\s*\|\s*:?-{2,}:?)+\s*\|?\s*$/;
const LIST_LINE = /^\s*(?:(\d+)\.|[-*+])\s+(.+)$/;
const FENCE = /^ {0,3}(`{3,}|~{3,})(.*)$/;
const HEADING = /^#{1,6}\s+(.+)$/;
const QUOTE = /^>\s?(.*)$/;
const RULE = /^ {0,3}(?:(?:\* *){3,}|(?:- *){3,}|(?:_ *){3,})$/;
const SETEXT = /^ {0,3}(?:=+|-+)\s*$/;
const BLOCK_START = /^\s*(`{3,}|~{3,}|#{1,6}\s|>|(?:\d+\.|[-*+])\s)/;
const DETAILS_OPEN = /^\s*<details\b([^>]*)>\s*$/;
const DETAILS_CLOSE = /^\s*<\/details>\s*$/;
const SUMMARY_LINE = /^\s*<summary\b[^>]*>([\s\S]*?)<\/summary>\s*$/;
function tableCells(line: string): string[] {
    return line
        .trim()
        .replace(/^\|/, '')
        .replace(/\|$/, '')
        .split('|')
        .map((cell) => cell.trim());
}
function isTableStart(lines: string[], index: number): boolean {
    const head = lines[index] ?? '';
    const separator = lines[index + 1] ?? '';
    return head.includes('|') && TABLE_SEPARATOR.test(separator) && tableCells(head).length >= 2;
}
function table(lines: string[], index: number): {
    node: HTMLElement;
    next: number;
} | null {
    if (!isTableStart(lines, index))
        return null;
    const headers = tableCells(lines[index] ?? '');
    const body: string[][] = [];
    let cursor = index + 2;
    while (cursor < lines.length) {
        const row = lines[cursor] ?? '';
        if (!row.trim() || !row.includes('|'))
            break;
        body.push(tableCells(row));
        cursor += 1;
    }
    const wrapper = document.createElement('div');
    wrapper.className = 'md-table-scroll';
    const node = document.createElement('table');
    node.style.minWidth = `${headers.length * 140}px`;
    const head_row = document.createElement('tr');
    for (const label of headers) {
        const cell = document.createElement('th');
        inline(cell, label);
        head_row.append(cell);
    }
    const thead = document.createElement('thead');
    thead.append(head_row);
    node.append(thead);
    const tbody = document.createElement('tbody');
    for (const row of body) {
        const tr = document.createElement('tr');
        for (let column = 0; column < headers.length; column += 1) {
            const cell = document.createElement('td');
            inline(cell, row[column] ?? '');
            tr.append(cell);
        }
        tbody.append(tr);
    }
    node.append(tbody);
    wrapper.append(node);
    return { node: wrapper, next: cursor };
}
export function renderMarkdown(parent: HTMLElement, text: string, highlightCode = false, forNote = false): void {
    const math = extractMath(text);
    renderBlocks(parent, math.text, highlightCode, forNote);
    math.restore(parent, forNote);
}
function renderBlocks(parent: HTMLElement, text: string, highlightCode: boolean, forNote: boolean): void {
    parent.replaceChildren();
    const lines = text.replace(/\r\n/g, '\n').split('\n');
    let index = 0;
    while (index < lines.length) {
        const line = lines[index] ?? '';
        if (!line.trim()) {
            index += 1;
            continue;
        }
        const details = DETAILS_OPEN.exec(line);
        if (details) {
            index += 1;
            const body: string[] = [];
            while (index < lines.length && !DETAILS_CLOSE.test(lines[index] ?? ''))
                body.push(lines[index++] ?? '');
            if (index < lines.length)
                index += 1;
            const fold = document.createElement('details');
            fold.dataset.type = 'details';
            if (/\bopen\b/.test(details[1] ?? ''))
                fold.open = true;
            const summary = body.findIndex((value) => SUMMARY_LINE.test(value));
            if (summary >= 0) {
                const content = SUMMARY_LINE.exec(body[summary] ?? '');
                const node = document.createElement('summary');
                node.dataset.type = 'detailsSummary';
                inline(node, content?.[1] ?? '');
                fold.append(node);
            }
            const rest = summary >= 0 ? [...body.slice(0, summary), ...body.slice(summary + 1)] : body;
            const content = document.createElement('div');
            content.dataset.type = 'detailsContent';
            renderBlocks(content, rest.join('\n'), highlightCode, forNote);
            fold.append(content);
            parent.append(fold);
            continue;
        }
        const fence = FENCE.exec(line);
        if (fence) {
            index += 1;
            const code: string[] = [];
            const closes = (value: string) => {
                const end = FENCE.exec(value);
                return (end &&
                    end[1]![0] === fence[1]![0] &&
                    end[1]!.length >= fence[1]!.length &&
                    !end[2]?.trim());
            };
            while (index < lines.length && !closes(lines[index] ?? ''))
                code.push(lines[index++] ?? '');
            if (index < lines.length)
                index += 1;
            const pre = document.createElement('pre');
            const codeNode = document.createElement('code');
            codeNode.textContent = code.join('\n');
            if (forNote && /^[\w-]{1,30}$/.test(fence[2]?.trim() ?? ''))
                codeNode.className = 'language-' + fence[2]!.trim();
            pre.append(codeNode);
            parent.append(pre);
            if (highlightCode) {
                const language = fence[2]?.trim().split(/\s+/, 1)[0] ?? '';
                void import('@/utils/code-syntax')
                    .then(({ paintCodeTokens }) => {
                    if (codeNode.isConnected)
                        paintCodeTokens(codeNode, language);
                })
                    .catch(() => {
                });
            }
            continue;
        }
        const grid = table(lines, index);
        if (grid) {
            parent.append(grid.node);
            index = grid.next;
            continue;
        }
        if (!RULE.test(line) && !BLOCK_START.test(line) && SETEXT.test(lines[index + 1] ?? '')) {
            const heading = document.createElement((lines[index + 1] ?? '').trim().startsWith('=') ? 'h2' : 'h3');
            inline(heading, line);
            parent.append(heading);
            index += 2;
            continue;
        }
        if (RULE.test(line)) {
            parent.append(document.createElement('hr'));
            index += 1;
            continue;
        }
        const list = LIST_LINE.exec(line);
        if (list) {
            const ordered = Boolean(list[1]);
            const task = !ordered && /^\[[ xX]\]\s+/.test(list[2] ?? '');
            const node: HTMLOListElement | HTMLUListElement = ordered
                ? document.createElement('ol')
                : document.createElement('ul');
            if (task)
                node.dataset.type = 'taskList';
            if (node instanceof HTMLOListElement)
                node.start = Number(list[1]);
            while (index < lines.length) {
                const item = LIST_LINE.exec(lines[index] ?? '');
                if (!item || Boolean(item[1]) !== ordered || RULE.test(lines[index] ?? ''))
                    break;
                const li = document.createElement('li');
                const checked = task ? /^\[([ xX])\]\s+/.exec(item[2] ?? '') : null;
                if (checked) {
                    const label = document.createElement('label');
                    const input = document.createElement('input');
                    input.type = 'checkbox';
                    input.checked = checked[1]?.toLowerCase() === 'x';
                    label.append(input);
                    const content = document.createElement('div');
                    inline(content, (item[2] ?? '').slice(checked[0].length));
                    li.dataset.type = 'taskItem';
                    li.dataset.checked = String(input.checked);
                    li.append(label, content);
                }
                else
                    inline(li, item[2] ?? '');
                node.append(li);
                index += 1;
            }
            parent.append(node);
            continue;
        }
        const heading = HEADING.exec(line);
        const quote = QUOTE.exec(line);
        const titleTag = forNote ? 'h' + Math.min(3, line.match(/^#+/)?.[0].length ?? 1) : 'h4';
        let node = document.createElement(heading ? titleTag : quote ? 'blockquote' : 'p');
        if (heading || quote) {
            inline(node, (heading ?? quote)?.[1] ?? '');
            index += 1;
        }
        else {
            const paragraph = [lines[index++] ?? ''];
            while (index < lines.length &&
                (lines[index] ?? '').trim() &&
                !BLOCK_START.test(lines[index] ?? '') &&
                !SETEXT.test(lines[index] ?? '') &&
                !RULE.test(lines[index] ?? '') &&
                !isTableStart(lines, index)) {
                paragraph.push(lines[index++] ?? '');
            }
            if (SETEXT.test(lines[index] ?? '')) {
                node = document.createElement((lines[index++] ?? '').trim().startsWith('=') ? 'h2' : 'h3');
            }
            paragraph.forEach((value, position) => {
                if (position)
                    node.append(document.createElement('br'));
                inline(node, value);
            });
        }
        parent.append(node);
    }
}
