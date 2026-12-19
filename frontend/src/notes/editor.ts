import { Extension, Node, type Editor } from '@tiptap/core';
import { Details, DetailsContent, DetailsSummary } from '@tiptap/extension-details';
import Highlight from '@tiptap/extension-highlight';
import { TaskItem, TaskList } from '@tiptap/extension-list';
import { TableKit } from '@tiptap/extension-table';
import { Fragment, type Node as DocumentNode } from '@tiptap/pm/model';
import { TextSelection, type Transaction } from '@tiptap/pm/state';
import StarterKit from '@tiptap/starter-kit';
import { conversationId } from '@/services/conversations';
import { renderFormula } from '@/utils/math';
import { NoteCodeBlock } from './code';
import { noteIconPaths } from './icons';
const imageId = /^[a-f0-9-]{36}$/;
export const noteCitationDragType = 'application/x-zmsys-note-citation';
export interface NoteHeading {
    text: string;
    detail: string;
    level: number;
    index: number;
}
function setControlState(editor: Editor, getPos: () => number | undefined, name: 'details' | 'taskItem', field: 'open' | 'checked', value?: boolean) {
    return editor.commands.command(({ tr }) => {
        const position = getPos();
        if (typeof position !== 'number')
            return false;
        const node = tr.doc.nodeAt(position);
        if (node?.type.name !== name)
            return false;
        tr.setNodeMarkup(position, undefined, { ...node.attrs, [field]: value ?? !node.attrs[field] });
        return true;
    });
}
const NoteDetails = Details.extend({
    addNodeView() {
        const createView = this.parent?.();
        if (!createView)
            return null;
        return (props) => {
            const view = createView(props);
            if (view.dom instanceof HTMLElement) {
                const button = view.dom.querySelector(':scope > button');
                button?.addEventListener('mousedown', (event) => event.preventDefault());
                button?.addEventListener('click', (event) => {
                    if (props.editor.isEditable &&
                        setControlState(props.editor, props.getPos, 'details', 'open')) {
                        event.stopImmediatePropagation();
                    }
                }, true);
            }
            return view;
        };
    },
});
const NoteTaskItem = TaskItem.extend({
    addNodeView() {
        const createView = this.parent?.();
        if (!createView)
            return null;
        return (props) => {
            const view = createView(props);
            const control = view.dom instanceof HTMLElement
                ? view.dom.querySelector<HTMLInputElement>(':scope > label > input')
                : null;
            control?.addEventListener('change', (event) => {
                if (props.editor.isEditable &&
                    setControlState(props.editor, props.getPos, 'taskItem', 'checked', control.checked)) {
                    event.stopImmediatePropagation();
                }
            }, true);
            return view;
        };
    },
});
function renderDisclosure(element: HTMLButtonElement) {
    if (element.firstElementChild)
        return;
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('class', 'note-disclosure-icon');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', 'currentColor');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    const path = document.createElementNS(ns, 'path');
    path.setAttribute('d', noteIconPaths.disclosure);
    svg.append(path);
    element.append(svg);
}
const NoteOutlineShortcuts = Extension.create({
    name: 'noteOutlineShortcuts',
    addKeyboardShortcuts() {
        return {
            Tab: ({ editor }) => editor.isActive('detailsSummary') && shiftOutlineDepth(editor, true),
            'Shift-Tab': ({ editor }) => editor.isActive('detailsSummary') && shiftOutlineDepth(editor, false),
        };
    },
});
const NoteTextAlign = Extension.create({
    name: 'noteTextAlign',
    addGlobalAttributes() {
        return [
            {
                types: ['paragraph', 'heading'],
                attributes: {
                    textAlign: {
                        default: null,
                        parseHTML: (element: HTMLElement) => {
                            const value = element.style.textAlign;
                            return value === 'center' || value === 'right' ? value : null;
                        },
                        renderHTML: ({ textAlign }) => textAlign === 'center' || textAlign === 'right'
                            ? { style: `text-align: ${textAlign}` }
                            : {},
                    },
                },
            },
        ];
    },
});
function safeNoteLink(href: string): boolean {
    if (!href || /[\s\\]/.test(href))
        return false;
    if (href.startsWith('/') && !href.startsWith('//'))
        return true;
    try {
        const url = new URL(href);
        return ['http:', 'https:'].includes(url.protocol) && !!url.hostname;
    }
    catch {
        return false;
    }
}
export function noteExtensions(noteId: string, imageUrl: (id: string) => string, sessionUrl: (id: string) => string) {
    const NoteCitation = Node.create({
        name: 'noteCitation',
        group: 'inline',
        inline: true,
        atom: true,
        marks: '',
        addAttributes: () => ({
            sessionId: { default: '' },
            number: { default: 0 },
            message: { default: null },
            experiment: { default: null },
            version: { default: null },
        }),
        parseHTML: () => [
            {
                tag: 'a[data-note-citation]',
                priority: 100,
                getAttrs(element) {
                    const sessionId = element.getAttribute('data-note-citation');
                    const number = Number(element.getAttribute('data-note-number'));
                    return element.getAttribute('data-note-owner') === noteId &&
                        conversationId(sessionId) &&
                        Number.isInteger(number) &&
                        number > 0
                        ? {
                            sessionId,
                            number,
                            message: element.dataset.noteMessage ?? null,
                            experiment: element.dataset.noteExperiment ?? null,
                            version: Number(element.dataset.noteVersion) || null,
                        }
                        : false;
                },
            },
        ],
        renderHTML({ node }) {
            const { sessionId, number, message, experiment, version } = node.attrs;
            const query = new URLSearchParams();
            if (experiment && version) {
                query.set('experiment', experiment);
                query.set('version', String(version));
            }
            else if (message)
                query.set('message', message);
            return [
                'a',
                {
                    class: 'note-citation',
                    'data-note-citation': sessionId,
                    'data-note-number': String(number),
                    'data-note-message': message,
                    'data-note-experiment': experiment,
                    'data-note-version': version,
                    'data-note-owner': noteId,
                    'aria-label': `打开引用 [${number}] 的会话`,
                    contenteditable: 'false',
                    ...(conversationId(sessionId)
                        ? { href: sessionUrl(sessionId) + (query.size ? '&' + query.toString() : '') }
                        : {}),
                },
                `[${number}]`,
            ];
        },
        renderText: ({ node }) => `[${node.attrs.number}]`,
    });
    const NoteImage = Node.create({
        name: 'noteImage',
        group: 'block',
        atom: true,
        draggable: true,
        addAttributes: () => ({ assetId: { default: null }, caption: { default: '' } }),
        parseHTML: () => [
            {
                tag: 'figure[data-note-image]',
                getAttrs: (el) => {
                    const id = el.getAttribute('data-note-image') ?? '';
                    return el.getAttribute('data-note-owner') === noteId && imageId.test(id)
                        ? { assetId: id, caption: el.querySelector('figcaption')?.textContent ?? '' }
                        : false;
                },
            },
        ],
        renderHTML({ node }) {
            const caption = String(node.attrs.caption || '');
            const id = String(node.attrs.assetId);
            return [
                'figure',
                {
                    'data-note-image': id,
                    'data-note-owner': noteId,
                    tabindex: '0',
                    contenteditable: 'false',
                },
                ['img', { ...(imageId.test(id) ? { src: imageUrl(id) } : {}), alt: caption || '笔记图片' }],
                ['figcaption', caption],
            ];
        },
    });
    const formulaNode = (inline: boolean) => Node.create({
        name: inline ? 'noteInlineFormula' : 'noteFormula',
        group: inline ? 'inline' : 'block',
        inline,
        atom: true,
        addAttributes: () => ({ latex: { default: '' } }),
        parseHTML: () => [
            {
                tag: inline ? 'span[data-note-formula]' : 'div[data-note-formula]',
                getAttrs: (el) => ({ latex: el.getAttribute('data-note-formula') ?? '' }),
            },
        ],
        renderHTML({ node }) {
            return [
                inline ? 'span' : 'div',
                { 'data-note-formula': node.attrs.latex },
                String(node.attrs.latex),
            ];
        },
        addNodeView() {
            return ({ node }) => {
                const dom = document.createElement(inline ? 'span' : 'div');
                dom.className = inline ? 'note-inline-formula' : 'note-formula';
                dom.contentEditable = 'false';
                dom.tabIndex = 0;
                dom.setAttribute('aria-label', '数学公式');
                function render(value: DocumentNode) {
                    const latex = String(value.attrs.latex);
                    dom.dataset.noteFormula = latex;
                    renderFormula(dom, latex, !inline);
                }
                render(node);
                return {
                    dom,
                    update(value) {
                        if (value.type !== node.type)
                            return false;
                        render(value);
                        return true;
                    },
                    ignoreMutation: () => true,
                };
            };
        },
    });
    return [
        StarterKit.configure({
            codeBlock: false,
            dropcursor: { color: 'var(--dsw-alias-link)', width: 2 },
            heading: { levels: [1, 2, 3] },
            link: { autolink: false, linkOnPaste: false, isAllowedUri: safeNoteLink },
        }),
        NoteCodeBlock,
        NoteOutlineShortcuts,
        NoteTextAlign,
        Highlight,
        TaskList,
        NoteTaskItem.configure({
            nested: true,
            a11y: { checkboxLabel: (node) => node.firstChild?.textContent || '清单事项' },
        }),
        TableKit.configure({ table: { resizable: true, renderWrapper: true, cellMinWidth: 72 } }),
        NoteDetails.configure({
            persist: true,
            renderToggleButton({ element, isOpen }) {
                renderDisclosure(element);
                element.contentEditable = 'false';
                element.setAttribute('aria-label', isOpen ? '收起内容' : '展开内容');
                element.setAttribute('aria-expanded', String(isOpen));
            },
        }),
        DetailsSummary,
        DetailsContent,
        NoteImage,
        formulaNode(false),
        formulaNode(true),
        NoteCitation,
    ];
}
export function noteBlockPosition(editor: Editor, position: number) {
    const resolved = editor.state.doc.resolve(position);
    for (let depth = resolved.depth; depth > 0; depth -= 1) {
        if (resolved.node(depth).type.name === 'detailsSummary') {
            return resolved.after(depth) + 1;
        }
    }
    return position;
}
export function noteTextPosition(editor: Editor) {
    const position = editor.state.selection.from;
    const corrected = noteBlockPosition(editor, position);
    return corrected === position
        ? position
        : TextSelection.near(editor.state.doc.resolve(corrected), 1).from;
}
function currentItem(editor: Editor, types: readonly string[]) {
    const { $from } = editor.state.selection;
    for (let depth = $from.depth; depth > 0; depth -= 1) {
        const node = $from.node(depth);
        if (types.includes(node.type.name)) {
            return {
                $from,
                depth,
                node,
                parent: $from.node(depth - 1),
                index: $from.index(depth - 1),
                position: $from.before(depth),
            };
        }
    }
    return null;
}
const outlineTypes = ['listItem', 'taskItem', 'details'] as const;
export function outlineTarget(editor: Editor) {
    const item = currentItem(editor, outlineTypes);
    if (!item)
        return '';
    return item.node.type.name === 'details' ? '折叠段' : item.node.type.name === 'taskItem' ? '清单项' : '列表项';
}
export function insertFoldAfter(editor: Editor, block: DocumentNode) {
    const { $from } = editor.state.selection;
    const fold = currentItem(editor, ['details']);
    const empty = $from.depth === 1 && $from.parent.type.name === 'paragraph' && !$from.parent.content.size;
    const start = fold ? fold.position + fold.node.nodeSize :
        empty ? $from.before(1) : $from.depth ? $from.after(1) : $from.pos;
    const tr = editor.state.tr.replaceWith(start, empty ? $from.after(1) : start, block);
    const title = start + 2;
    tr.setSelection(TextSelection.create(tr.doc, title, title + block.child(0).content.size));
    editor.view.dispatch(tr.scrollIntoView());
    editor.view.focus();
}
function finishMove(editor: Editor, tr: Transaction, pos: number) {
    tr.setSelection(TextSelection.near(tr.doc.resolve(Math.min(pos, tr.doc.content.size)), 1));
    editor.view.dispatch(tr.scrollIntoView());
    editor.view.focus();
}
export function moveOutlineItem(editor: Editor, delta: -1 | 1, apply = true) {
    const item = currentItem(editor, outlineTypes);
    if (!item)
        return false;
    const { node, parent, index, position, $from } = item;
    const neighbour = parent.maybeChild(index + delta);
    if (!neighbour || neighbour.type !== node.type)
        return false;
    if (!apply)
        return true;
    const start = delta < 0 ? position - neighbour.nodeSize : position;
    const contents = Fragment.fromArray(delta < 0 ? [node, neighbour] : [neighbour, node]);
    const tr = editor.state.tr.replaceWith(start, start + node.nodeSize + neighbour.nodeSize, contents);
    finishMove(editor, tr, position + delta * neighbour.nodeSize + $from.pos - position);
    return true;
}
export function shiftOutlineDepth(editor: Editor, inward: boolean, apply = true) {
    const item = currentItem(editor, outlineTypes);
    if (!item)
        return false;
    const activeList = item.node.type.name;
    if (activeList !== 'details') {
        if (!apply)
            return inward ? editor.can().sinkListItem(activeList) : editor.can().liftListItem(activeList);
        const commands = editor.chain().focus();
        return inward
            ? commands.sinkListItem(activeList).run()
            : commands.liftListItem(activeList).run();
    }
    const { node, parent, index, position, depth, $from } = item;
    if (inward) {
        const prior = parent.maybeChild(index - 1);
        if (!prior || prior.type !== node.type)
            return false;
        if (!apply)
            return true;
        const [summary, body] = [prior.child(0), prior.child(1)];
        const start = position - prior.nodeSize;
        const target = start + 2 + summary.nodeSize + body.content.size;
        const wrapper = prior.type.create({ ...prior.attrs, open: true }, [
            summary,
            body.copy(body.content.append(Fragment.from(node))),
        ]);
        const tr = editor.state.tr.replaceWith(start, position + node.nodeSize, wrapper);
        finishMove(editor, tr, target + $from.pos - position);
        return true;
    }
    if (depth < 3 || parent.type.name !== 'detailsContent')
        return false;
    if (!apply)
        return true;
    const wrapper = $from.node(depth - 2);
    const contents: DocumentNode[] = [];
    parent.forEach((child, _offset, childIndex) => {
        if (childIndex !== index)
            contents.push(child);
    });
    const empty = editor.schema.nodes.paragraph?.create();
    if (!contents.length && empty)
        contents.push(empty);
    const reduced = wrapper.copy(Fragment.fromArray([wrapper.child(0), parent.copy(Fragment.fromArray(contents))]));
    const start = $from.before(depth - 2);
    const tr = editor.state.tr.replaceWith(start, start + wrapper.nodeSize, Fragment.fromArray([reduced, node]));
    finishMove(editor, tr, start + reduced.nodeSize + $from.pos - position);
    return true;
}
export function locateHeading(editor: Editor, position: number) {
    const target = editor.view.nodeDOM(position);
    if (!(target instanceof HTMLElement))
        return;
    const toggle: HTMLButtonElement[] = [];
    let wrapper = target.parentElement;
    while (wrapper && wrapper !== editor.view.dom) {
        if (wrapper.dataset.type === 'details' && !wrapper.classList.contains('is-open')) {
            const button = wrapper.querySelector<HTMLButtonElement>(':scope > button');
            if (button)
                toggle.unshift(button);
        }
        wrapper = wrapper.parentElement;
    }
    for (const button of toggle)
        button.click();
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    target.scrollIntoView({ block: 'start', behavior: reducedMotion ? 'instant' : 'smooth' });
}
