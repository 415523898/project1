<script setup lang="ts">import type { Editor, JSONContent } from '@tiptap/core';
import type { SelectionBookmark } from '@tiptap/pm/state';
import { closeHistory } from '@tiptap/pm/history';
import { cellAround } from '@tiptap/pm/tables';
import { Decoration, DecorationSet } from '@tiptap/pm/view';
import { EditorContent, useEditor } from '@tiptap/vue-3';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue';
import { useRouter } from 'vue-router';
import MotionPanel from '@/components/common/MotionPanel.vue';
import NoteExperiment from '@/components/notes/NoteExperiment.vue';
import NoteIcon from '@/components/notes/NoteIcon.vue';
import NoteReferences from '@/components/notes/NoteReferences.vue';
import NoteRevision from '@/components/notes/NoteRevision.vue';
import UiIcon from '@/components/common/UiIcon.vue';
import { frontendConfig } from '@/config';
import { useLab } from '@/composables/useLab';
import { looksLikeMarkdown, markdownBody, normalizeNoteBody, parseNoteMarkdown } from '@/notes/markdown';
import { noteCodeLanguages } from '@/notes/code';
import { locateHeading, moveOutlineItem, insertFoldAfter, outlineTarget, noteBlockPosition, noteCitationDragType, noteExtensions, noteTextPosition, shiftOutlineDepth, type NoteHeading, } from '@/notes/editor';
import { fold, noteTemplates, paragraph } from '@/notes/templates';
import { conversationRoute } from '@/services/conversations';
import { organizeNote, type NoteReference, type NoteRevisionAssist } from '@/services/notes';
import type { SessionSummary } from '@/types';
import { sourceLanguage } from '@/utils/code-syntax';
import { newNoteId } from '@/utils/note-drafts';
import { renderMarkdown } from '@/utils/markdown';
import { ApiBase } from '@/utils/api-base';
import '@/styles/source-code.css';
const props = defineProps<{
    noteId: string;
    title?: string;
    session?: string;
    assist?: NoteRevisionAssist;
    body: JSONContent;
    generation: number;
    editable: boolean;
    references: NoteReference[];
    sessions: SessionSummary[];
    cited: ReadonlySet<string>;
    resolveReference: (sessionId: string) => NoteReference | undefined;
    imageUrl: (id: string) => string;
    uploadImage: (file: File, id: string) => Promise<void>;
}>();
const emit = defineEmits<{
    change: [
        body: JSONContent,
        reference?: NoteReference
    ];
    outline: [
        headings: NoteHeading[]
    ];
    associate: [
        sessionId: string
    ];
    removeReference: [
        reference: NoteReference
    ];
}>();
const router = useRouter();
const lab = useLab();
interface Upload {
    id: string;
    file: File;
    where: SelectionBookmark;
    error?: string;
}
type InlineKind = 'formula' | 'caption';
type InlineTarget = {
    element: HTMLElement;
    kind: InlineKind;
    left: number;
    top: number;
};
const inlineLabels = { formula: '编辑公式', caption: '编辑图注' };
const surface = ref<HTMLElement | null>(null);
const inlineTarget = shallowRef<InlineTarget | null>(null);
let inlineTimer: number | undefined;
const pending = shallowRef<Upload[]>([]);
const imageInput = ref<HTMLInputElement | null>(null);
const panelInput = ref<HTMLInputElement | null>(null);
const panel = ref<'' | 'format' | 'insert' | 'experiment' | 'template' | 'references' | 'outline' | 'organize' | InlineKind>('');
const panelValue = ref('');
const citationMeta = 'noteCitationReference';
const organizing = ref(false);
const organizeText = ref('');
const organizeHasText = computed(() => Boolean(organizeText.value.trim()));
const organizeError = ref('');
const organizePreview = ref<HTMLElement | null>(null);
let organizeRequest: AbortController | null = null;
let organizeFrame = 0;
const scope = computed(() => ({ owner: lab.state.user, backend: ApiBase.get() }));
let plainPaste = false;
const editor = useEditor({
    content: normalizeNoteBody(props.body, props.references),
    editable: props.editable,
    extensions: noteExtensions(props.noteId, props.imageUrl, (id) => router.resolve(conversationRoute(id)).href),
    editorProps: {
        attributes: {
            class: 'note-document source-code-surface',
            'aria-label': '笔记正文',
            spellcheck: 'false',
        },
        decorations: (state) => {
            if (!props.editable)
                return null;
            const cell = cellAround(state.selection.$head);
            const node = cell?.nodeAfter;
            return cell && node
                ? DecorationSet.create(state.doc, [
                    Decoration.node(cell.pos, cell.pos + node.nodeSize, { class: 'note-active-cell' }),
                ])
                : null;
        },
        handleKeyDown: (_view, event) => {
            plainPaste = event.shiftKey && (event.ctrlKey || event.metaKey) && event.code === 'KeyV';
            return false;
        },
        handlePaste: (view, event) => {
            const plain = plainPaste;
            plainPaste = false;
            const data = event.clipboardData;
            const text = data?.getData('text/plain') ?? '';
            if (props.editable && !plain && !data?.files.length && !data?.getData('text/html') &&
                !view.state.selection.$from.parent.type.spec.code && looksLikeMarkdown(text)) {
                try {
                    const doc = parseNoteMarkdown(view.state.schema, text);
                    if (!doc.childCount)
                        return false;
                    const tr = view.state.tr;
                    if (doc.childCount === 1 && doc.firstChild?.type.name === 'paragraph' && !text.includes('\n'))
                        tr.replaceSelection(doc.firstChild.slice(0));
                    else
                        tr.replaceSelection(doc.slice(0));
                    view.dispatch(closeHistory(tr).scrollIntoView());
                    return true;
                }
                catch {
                    return false;
                }
            }
            const files = [...(event.clipboardData?.files ?? [])].filter((item) => item.type.startsWith('image/'));
            if (!props.editable || !files.length)
                return false;
            addFiles(files);
            return true;
        },
        handleDOMEvents: {
            dragover: (_view, event) => {
                if (props.editable && event.dataTransfer?.types.includes(noteCitationDragType)) {
                    event.dataTransfer.dropEffect = 'copy';
                }
                return false;
            },
        },
        handleDrop: (view, event) => {
            const transfer = event.dataTransfer;
            if (props.editable && transfer?.types.includes(noteCitationDragType)) {
                const target = view.posAtCoords({ left: event.clientX, top: event.clientY });
                if (target)
                    insertCitation(transfer.getData(noteCitationDragType), target.pos);
                return true;
            }
            const files = [...(event.dataTransfer?.files ?? [])].filter((item) => item.type.startsWith('image/'));
            if (!props.editable || !files.length)
                return false;
            addFiles(files);
            return true;
        },
    },
    onUpdate: ({ editor: active, transaction }) => emit('change', active.getJSON(), transaction.getMeta(citationMeta) as NoteReference | undefined),
    onTransaction: ({ transaction }) => {
        if (!transaction.docChanged)
            return;
        for (const task of pending.value)
            task.where = task.where.map(transaction.mapping);
    },
});
watch(() => props.editable, (value) => {
    panel.value = '';
    hideInline();
    if (!value)
        closeOrganize();
    editor.value?.setEditable(value, false);
});
watch(() => props.generation, () => {
    pending.value = [];
    hideInline();
    closeOrganize();
    editor.value?.commands.setContent(normalizeNoteBody(props.body, props.references), { emitUpdate: false });
});
const headingActions = [
    { label: '一级标题', icon: 'heading1', level: 1 },
    { label: '二级标题', icon: 'heading2', level: 2 },
    { label: '三级标题', icon: 'heading3', level: 3 },
] as const;
const formatActions = [
    {
        label: '编号列表',
        icon: 'ordered',
        active: () => editor.value?.isActive('orderedList'),
        apply: () => editor.value?.chain().focus().toggleOrderedList().run(),
    },
    {
        label: '项目列表',
        icon: 'bullet',
        active: () => editor.value?.isActive('bulletList'),
        apply: () => editor.value?.chain().focus().toggleBulletList().run(),
    },
    {
        label: '勾选清单',
        icon: 'checklist',
        active: () => editor.value?.isActive('taskList'),
        apply: () => editor.value?.chain().focus().toggleTaskList().run(),
    },
] as const;
const alignments = [
    { label: '居中对齐', icon: 'alignCenter', value: 'center' },
    { label: '右对齐', icon: 'alignRight', value: 'right' },
] as const;
function toggleAlignment(value: 'center' | 'right') {
    const active = editor.value;
    if (!active)
        return;
    const attrs = { textAlign: active.isActive({ textAlign: value }) ? null : value };
    active
        .chain()
        .focus()
        .updateAttributes('paragraph', attrs)
        .updateAttributes('heading', attrs)
        .run();
}
function toggleQuote() {
    const active = editor.value;
    if (!active)
        return;
    const chain = active.chain().focus();
    const position = noteTextPosition(active);
    if (position !== active.state.selection.from)
        chain.setTextSelection(position);
    chain.toggleBlockquote().run();
}
const tableActions = [
    { label: '下方加行', command: 'addRowAfter' },
    { label: '右侧加列', command: 'addColumnAfter' },
    { label: '删除行', command: 'deleteRow' },
    { label: '删除列', command: 'deleteColumn' },
    { label: '切换表头', command: 'toggleHeaderRow' },
    { label: '删除表格', command: 'deleteTable' },
] as const;
const outlineActions = [
    {
        label: '上移',
        icon: 'up',
        run: (active: Editor, apply: boolean) => moveOutlineItem(active, -1, apply),
    },
    {
        label: '下移',
        icon: 'down',
        run: (active: Editor, apply: boolean) => moveOutlineItem(active, 1, apply),
    },
    {
        label: '缩进',
        icon: 'indent',
        run: (active: Editor, apply: boolean) => shiftOutlineDepth(active, true, apply),
    },
    {
        label: '取消缩进',
        icon: 'outdent',
        run: (active: Editor, apply: boolean) => shiftOutlineDepth(active, false, apply),
    },
] as const;
const marks = [
    {
        name: 'bold',
        label: '加粗',
        apply: () => editor.value?.chain().focus().toggleBold().run(),
    },
    {
        name: 'italic',
        label: '斜体',
        apply: () => editor.value?.chain().focus().toggleItalic().run(),
    },
    {
        name: 'underline',
        label: '下划线',
        apply: () => editor.value?.chain().focus().toggleUnderline().run(),
    },
    {
        name: 'strike',
        label: '删除线',
        apply: () => editor.value?.chain().focus().toggleStrike().run(),
    },
    {
        name: 'highlight',
        label: '高亮',
        apply: () => editor.value?.chain().focus().toggleHighlight().run(),
    },
] as const;
const headings = computed(() => {
    const rows: NoteHeading[] = [];
    editor.value?.state.doc.descendants((node, index, parent, child) => {
        const text = node.type.name === 'heading' ? node.textContent.trim() : '';
        if (text) {
            const after = parent?.maybeChild(child + 1);
            rows.push({
                text,
                detail: after?.type.name === 'paragraph' ? after.textContent.trim().slice(0, 150) : '',
                level: Number(node.attrs.level),
                index,
            });
        }
    });
    return rows;
});
watch(headings, (items) => emit('outline', items), { immediate: true });
function togglePanel(value: typeof panel.value) {
    if (panel.value === 'organize' && value !== 'organize') {
        organizeRequest?.abort();
        organizeRequest = null;
        organizing.value = false;
        organizeText.value = '';
        organizeError.value = '';
    }
    panel.value = panel.value === value ? '' : value;
    hideInline();
}
function actionElement(target: EventTarget | null) {
    if (!props.editable || !(target instanceof Element))
        return null;
    return target.closest<HTMLElement>('.note-document [data-note-formula], .note-document [data-note-image]');
}
function hideInline() {
    window.clearTimeout(inlineTimer);
    inlineTarget.value = null;
}
function keepInlineVisible() {
    window.clearTimeout(inlineTimer);
}
function showInline(element: HTMLElement) {
    window.clearTimeout(inlineTimer);
    if (inlineTarget.value?.element === element || !surface.value)
        return;
    const frame = surface.value.getBoundingClientRect();
    const rect = element.getBoundingClientRect();
    const kind = element.hasAttribute('data-note-formula') ? 'formula' : 'caption';
    inlineTarget.value = {
        element,
        kind,
        left: Math.max(0, Math.min(rect.left - frame.left, frame.width - 116)),
        top: rect.top + 4 - frame.top,
    };
}
function trackInline(event: Event) {
    const target = actionElement(event.target);
    if (target)
        showInline(target);
}
function leaveInline(event: PointerEvent | FocusEvent) {
    if ('pointerType' in event && event.pointerType === 'touch')
        return;
    const next = event.relatedTarget;
    if (next instanceof Element && next.closest('.note-inline-actions'))
        return;
    if (next instanceof Node && inlineTarget.value?.element.contains(next))
        return;
    window.clearTimeout(inlineTimer);
    inlineTimer = window.setTimeout(hideInline, 200);
}
function tapInline(event: PointerEvent) {
    if (event.pointerType !== 'touch')
        return;
    const target = actionElement(event.target);
    if (target) {
        event.preventDefault();
        showInline(target);
    }
}
function clickInline(event: MouseEvent) {
    const citation = event.target instanceof Element
        ? event.target.closest<HTMLAnchorElement>('a.note-citation[href]')
        : null;
    if (citation && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
        event.preventDefault();
        void router.push(citation.getAttribute('href')!);
        return;
    }
    const target = actionElement(event.target);
    if (target)
        showInline(target);
    else
        hideInline();
}
function editInline() {
    const active = editor.value;
    const target = inlineTarget.value;
    if (!active || !target || !target.element.isConnected)
        return;
    const position = active.view.posAtDOM(target.element, 0, -1);
    const nodeName = target.kind === 'formula' ? (target.element.tagName === 'SPAN' ? 'noteInlineFormula' : 'noteFormula') : 'noteImage';
    if (active.state.doc.nodeAt(position)?.type.name !== nodeName)
        return;
    active.commands.setNodeSelection(position);
    startInput(target.kind);
}
function inlineKey(event: KeyboardEvent) {
    if (event.key === 'Escape') {
        panel.value = '';
        hideInline();
    }
    const target = actionElement(event.target);
    if (event.key === 'F2' && target) {
        event.preventDefault();
        showInline(target);
        editInline();
    }
}
function jumpToHeading(index: number) {
    panel.value = '';
    hideInline();
    void nextTick(() => {
        if (!editor.value)
            return;
        const height = surface.value?.querySelector('.note-tools')?.getBoundingClientRect().height ?? 0;
        surface.value?.style.setProperty('--note-heading-offset', `${height + 12}px`);
        locateHeading(editor.value, index);
    });
}
function activeHeading(scroller: HTMLElement) {
    const active = editor.value;
    if (!active || !headings.value.length)
        return 0;
    const top = scroller.getBoundingClientRect().top;
    const visible = headings.value.flatMap((heading, index) => {
        const element = active.view.nodeDOM(heading.index);
        return element instanceof HTMLElement &&
            element.getClientRects().length &&
            !element.closest('[data-type="detailsContent"][hidden]')
            ? [{ index, top: element.getBoundingClientRect().top }]
            : [];
    });
    const maxScroll = scroller.scrollHeight - scroller.clientHeight;
    if (maxScroll > 2 && maxScroll - scroller.scrollTop <= 2)
        return visible.at(-1)?.index ?? 0;
    const threshold = top + Math.min(120, scroller.clientHeight * 0.3);
    let index = visible[0]?.index ?? 0;
    for (const item of visible) {
        if (item.top <= threshold)
            index = item.index;
    }
    return index;
}
function insertCitation(sessionId: string, dropIndex?: number) {
    const active = editor.value;
    if (!active || !props.editable)
        return;
    const reference = props.resolveReference(sessionId);
    if (!reference)
        return;
    const index = dropIndex ?? noteTextPosition(active);
    const position = active.state.doc.resolve(index);
    const node = {
        type: 'noteCitation',
        attrs: { sessionId: reference.sessionId, number: reference.number },
    };
    const chain = active.chain().setMeta(citationMeta, reference).focus();
    if (position.parent.type.name === 'detailsSummary') {
        chain.insertContentAt(position.after(position.depth - 1), {
            type: 'paragraph',
            content: [node],
        });
    }
    else if (position.parent.inlineContent && !position.parent.type.spec.code) {
        chain.insertContentAt(index, node);
    }
    else {
        const at = position.parent.type.spec.code ? position.after() : index;
        chain.insertContentAt(at, { type: 'paragraph', content: [node] });
    }
    if (chain.run() && dropIndex === undefined)
        panel.value = '';
}
function addFiles(files: File[]) {
    const active = editor.value;
    if (!active || !props.editable)
        return;
    const tasks = files.map((file) => ({
        id: newNoteId(),
        file,
        where: active.state.selection.getBookmark(),
    }));
    pending.value = [...pending.value, ...tasks];
    void (async () => {
        for (const task of tasks)
            await send(task);
    })();
}
function pickImages(event: Event) {
    const input = event.target as HTMLInputElement;
    if (input.files)
        addFiles([...input.files]);
    input.value = '';
    panel.value = '';
}
async function send(task: Upload) {
    task.error = undefined;
    pending.value = [...pending.value];
    try {
        if (task.file.size > frontendConfig.notes.maxImageBytes)
            throw new Error('图片超过 8 MB。');
        await props.uploadImage(task.file, task.id);
        const active = editor.value;
        if (!active || active.isDestroyed || !pending.value.includes(task))
            return;
        const selection = task.where.resolve(active.state.doc);
        const node = { type: 'noteImage', attrs: { assetId: task.id, caption: '' } };
        if (!active.commands.insertContentAt(noteBlockPosition(active, selection.from), node, {
            updateSelection: false,
        })) {
            throw new Error('图片已上传，当前位置无法插入。请换个段落重试。');
        }
        pending.value = pending.value.filter((item) => item !== task);
    }
    catch (error) {
        task.error = error instanceof Error ? error.message : '图片上传失败。';
        pending.value = [...pending.value];
    }
}
function insertExperiment(block: JSONContent, reference: NoteReference) {
    const active = editor.value;
    if (!active || !props.editable)
        return;
    const current = props.resolveReference(reference.sessionId);
    if (current?.number !== reference.number)
        return;
    const at = active.isEmpty ? { from: 0, to: active.state.doc.content.size } :
        active.state.selection.$from.depth ? active.state.selection.$from.after(1) : active.state.selection.from;
    if (active.chain().focus().setMeta(citationMeta, current).insertContentAt(at, block).run())
        panel.value = '';
}
function useTemplate(template: (typeof noteTemplates)[number]) {
    const active = editor.value;
    if (!active)
        return;
    const position = active.isEmpty
        ? { from: 0, to: active.state.doc.content.size }
        : noteBlockPosition(active, active.state.selection.from);
    const inserted = active
        .chain()
        .focus()
        .command(({ tr }) => {
        closeHistory(tr);
        return true;
    })
        .insertContentAt(position, template.create())
        .run();
    if (inserted)
        active.view.dispatch(closeHistory(active.state.tr));
    panel.value = '';
}
function startInput(kind: InlineKind) {
    hideInline();
    const type = kind === 'formula' ? (editor.value?.isActive('noteInlineFormula') ? 'noteInlineFormula' : 'noteFormula') : 'noteImage';
    const attribute = kind === 'formula' ? 'latex' : 'caption';
    panelValue.value = String(editor.value?.getAttributes(type)[attribute] || '');
    panel.value = kind;
    void nextTick(() => panelInput.value?.focus());
}
function applyInput() {
    const active = editor.value;
    if (!active)
        return;
    const value = panelValue.value.trim();
    if (panel.value === 'formula' && value) {
        if (active.isActive('noteFormula') || active.isActive('noteInlineFormula'))
            active.chain().focus().updateAttributes(active.isActive('noteInlineFormula') ? 'noteInlineFormula' : 'noteFormula', { latex: value }).run();
        else
            active
                .chain()
                .focus()
                .insertContentAt(noteBlockPosition(active, active.state.selection.from), {
                type: 'noteFormula',
                attrs: { latex: value },
            })
                .run();
    }
    else if (panel.value === 'caption') {
        active.chain().focus().updateAttributes('noteImage', { caption: value }).run();
    }
    panel.value = '';
}
function insertDivider() {
    const active = editor.value;
    if (!active)
        return;
    const { $to } = active.state.selection;
    const position = $to.parent.isTextblock
        ? $to.after($to.parent.type.name === 'detailsSummary' ? $to.depth - 1 : $to.depth)
        : $to.pos;
    const blocks: JSONContent[] = [{ type: 'horizontalRule' }];
    if (position === active.state.doc.content.size)
        blocks.push(paragraph());
    if (active.chain().focus().insertContentAt(position, blocks).run())
        panel.value = '';
}
function insertFold() {
    const active = editor.value;
    if (!active || !active.isEditable)
        return;
    insertFoldAfter(active, active.schema.nodeFromJSON(fold('折叠标题')));
}
let viewportFrame = 0;
function keepCaretVisible() {
    cancelAnimationFrame(viewportFrame);
    viewportFrame = requestAnimationFrame(() => {
        const active = editor.value;
        if (props.editable && active && !active.isDestroyed && active.view.hasFocus()) {
            active.view.dispatch(active.state.tr.scrollIntoView().setMeta('addToHistory', false));
        }
    });
}
onMounted(() => window.visualViewport?.addEventListener('resize', keepCaretVisible));
onBeforeUnmount(() => {
    window.visualViewport?.removeEventListener('resize', keepCaretVisible);
    cancelAnimationFrame(viewportFrame);
    hideInline();
});
function cleanOrganize(value: string): string {
    const text = value.trim();
    const fenced = text.match(/^```(?:md|markdown)?\s*\n([\s\S]*?)\n```$/i);
    return (fenced?.[1] ?? text).trim();
}
function organizeImages(body: JSONContent): Map<string, string> {
    const images = new Map<string, string>();
    function visit(node: JSONContent) {
        if (node.type === 'noteImage' && typeof node.attrs?.assetId === 'string') {
            images.set(node.attrs.assetId, props.imageUrl(node.attrs.assetId));
        }
        node.content?.forEach(visit);
    }
    visit(body);
    return images;
}
function paintOrganize() {
    const element = organizePreview.value;
    if (element)
        renderMarkdown(element, cleanOrganize(organizeText.value), false, true);
}
watch([organizeText, () => panel.value], () => {
    cancelAnimationFrame(organizeFrame);
    organizeFrame = requestAnimationFrame(paintOrganize);
}, { flush: 'post' });
async function startOrganize() {
    const active = editor.value;
    if (!active || organizing.value || !props.editable)
        return;
    panel.value = 'organize';
    organizeText.value = '';
    if (lab.configurationIssue.value) {
        organizeError.value = lab.configurationIssue.value;
        return;
    }
    organizeRequest?.abort();
    const controller = new AbortController();
    organizeRequest = controller;
    organizing.value = true;
    organizeError.value = '';
    try {
        const body = active.getJSON();
        await organizeNote(scope.value, props.noteId, {
            title: props.title ?? '',
            markdown: markdownBody(body, organizeImages(body)),
        }, lab.config(), controller.signal, { onToken: (text) => (organizeText.value += text) });
    }
    catch (error) {
        if (!controller.signal.aborted)
            organizeError.value = error instanceof Error ? error.message : '整理失败，请稍后重试。';
    }
    finally {
        if (organizeRequest === controller) {
            organizeRequest = null;
            organizing.value = false;
        }
    }
}
function stopOrganize() {
    organizeRequest?.abort();
    organizeRequest = null;
    organizing.value = false;
}
function closeOrganize() {
    stopOrganize();
    organizeText.value = '';
    organizeError.value = '';
    if (panel.value === 'organize')
        panel.value = '';
}
function applyOrganize() {
    const active = editor.value;
    const text = cleanOrganize(organizeText.value);
    if (!active || organizing.value || !text)
        return;
    try {
        const doc = parseNoteMarkdown(active.schema, text);
        if (!doc.childCount)
            throw new Error('empty');
        active.commands.setContent(normalizeNoteBody(doc.toJSON(), props.references), { emitUpdate: true });
        closeOrganize();
    }
    catch {
        organizeError.value = '整理结果无法转换为笔记格式，请复制内容后手动粘贴。';
    }
}
onBeforeUnmount(() => {
    organizeRequest?.abort();
    cancelAnimationFrame(organizeFrame);
});
defineExpose({
    uploading: () => pending.value.length > 0,
    revealParagraph(index: number) {
        const active = editor.value;
        if (!active || index < 0 || index >= active.state.doc.childCount)
            return;
        const target = active.view.dom.children[index];
        target?.scrollIntoView({ block: 'center' });
        target?.animate([{ backgroundColor: 'var(--dsw-selection-surface)' }, { backgroundColor: 'transparent' }], { duration: 1800 });
    },
    focus: () => editor.value?.commands.focus('start'),
    jumpToHeading,
    activeHeading,
});
</script>

<template>
  <div
    ref="surface"
    class="note-edit-surface"
    @pointerleave="leaveInline"
    @focusout="leaveInline"
    @keydown="inlineKey"
  >
    <div v-if="editor && (editable || references.length)" class="note-dock">
      <div class="note-tools" aria-label="正文工具栏">
      <div class="note-tool-row" :class="{ 'is-editable': editable }">
        <div v-if="editable" class="note-quick-tools">
          <div class="note-tool-group">
            <button
              type="button"
              aria-label="撤销"
              title="撤销"
              :disabled="!editor.can().undo()"
              @mousedown.prevent
              @click="editor.chain().focus().undo().run()"
              ><NoteIcon name="undo"
            /></button>
            <button
              type="button"
              aria-label="重做"
              title="重做"
              :disabled="!editor.can().redo()"
              @mousedown.prevent
              @click="editor.chain().focus().redo().run()"
              ><NoteIcon name="redo"
            /></button>
            <button
              type="button"
              class="note-tool-labeled"
              :aria-expanded="panel === 'format'"
              @mousedown.prevent
              @click="togglePanel('format')"
              ><NoteIcon name="format" /><span>格式</span></button
            >
          </div>
          <div class="note-tool-group note-mark-tools">
            <button
              v-for="mark in marks"
              :key="mark.name"
              type="button"
              :title="mark.label"
              :aria-label="mark.label"
              :aria-pressed="editor.isActive(mark.name)"
              @mousedown.prevent
              @click="mark.apply()"
              ><NoteIcon :name="mark.name"
            /></button>
          </div>
        </div>
        <div class="note-tool-group note-panel-tools">
          <template v-if="editable">
            <button
              type="button"
              class="note-tool-labeled"
              :aria-expanded="panel === 'insert' || panel === 'experiment' || panel === 'formula' || panel === 'caption'"
              @mousedown.prevent
              @click="togglePanel(panel === 'formula' || panel === 'caption' || panel === 'experiment' ? panel : 'insert')"
              ><NoteIcon name="insert" /><span>插入</span></button
            >
            <button
              type="button"
              class="note-tool-labeled"
              :aria-expanded="panel === 'template'"
              @mousedown.prevent
              @click="togglePanel('template')"
              ><NoteIcon name="template" /><span>模板</span></button
            >
            <button
              type="button"
              class="note-tool-labeled note-organize-tool"
              :disabled="organizing"
              :aria-expanded="panel === 'organize'"
              @mousedown.prevent
              @click="togglePanel('organize')"
              ><UiIcon name="sparkles" /><span>{{ organizing ? '整理中…' : '整理笔记' }}</span></button
            >
          </template>
          <button
            type="button"
            class="note-tool-labeled"
            :aria-expanded="panel === 'references'"
            @mousedown.prevent
            @click="togglePanel('references')"
            ><NoteIcon name="link" /><span>引用</span></button
          >
          <button
            v-if="editable"
            type="button"
            class="note-tool-labeled note-outline-tool"
            title="段落结构"
            aria-label="段落结构"
            :aria-expanded="panel === 'outline'"
            @mousedown.prevent
            @click="togglePanel('outline')"
            ><NoteIcon name="outline" /><span>段落结构</span></button
          >
        </div>
        <select
          v-if="editable && editor.isActive('codeBlock')"
          class="note-code-language"
          aria-label="代码语言"
          :value="sourceLanguage(editor.getAttributes('codeBlock').language)"
          @change="
            editor
              .chain()
              .focus()
              .updateAttributes('codeBlock', {
                language: ($event.target as HTMLSelectElement).value || null,
              })
              .run()
          "
        >
          <option v-for="language in noteCodeLanguages" :key="language.id" :value="language.id">
            {{ language.label }}
          </option>
        </select>
      </div>

      <div
        v-if="editable && editor.isActive('table')"
        class="note-tool-panel note-table-tools"
        role="group"
        aria-label="表格编辑"
      >
        <UiIcon name="table" aria-hidden="true" />
        <button
          v-for="action in tableActions"
          :key="action.command"
          type="button"
          :disabled="!editor.can()[action.command]()"
          @mousedown.prevent
          @click="editor.chain().focus()[action.command]().run()"
          >{{ action.label }}</button
        >
      </div>


      <input
        ref="imageInput"
        type="file"
        accept="image/png,image/jpeg,image/webp,image/gif"
        multiple
        hidden
        @change="pickImages"
      />
    </div>

      <MotionPanel class="note-panel-layer" morph :view="panel || null">
        <div
          v-if="panel"
          class="note-popover"
          :class="[
            panel === 'organize' ? 'note-organize-panel' : 'note-tool-popover',
            { 'is-active': panel === 'organize' && (organizeHasText || organizeError) },
          ]"
          :aria-label="panel === 'organize' ? '整理笔记' : '笔记工具栏面板'"
          :data-role="panel === 'organize' ? 'note-organize' : undefined"
        >
          <template v-if="panel === 'organize'">

        <div class="note-organize-row">
          <strong>整理笔记</strong>
          <span v-if="organizing" class="note-organize-status">正在整理…</span>
          <div class="note-organize-actions">
            <button
              v-if="!organizing && !organizeHasText"
              type="button"
              class="ui-button ui-button-primary"
              @click="startOrganize"
              >{{ organizeError ? '重试' : '开始整理' }}</button
            >
            <button
              v-if="organizing"
              type="button"
              class="ui-button ui-button-ghost"
              @click="stopOrganize"
              >停止</button
            >
            <button
              v-if="!organizing && !organizeHasText"
              type="button"
              class="ui-button ui-button-ghost"
              @click="closeOrganize"
              >取消</button
            >
          </div>
        </div>
        <p v-if="organizeError" class="note-organize-error" role="alert">{{ organizeError }}</p>
        <div v-if="organizeHasText && !organizeError" class="note-organize-preview">
          <div ref="organizePreview" class="note-document" aria-live="polite"></div>
        </div>
        <footer v-if="organizeHasText && !organizing">
          <button type="button" class="ui-button ui-button-primary" @click="applyOrganize"
            >替换正文</button
          >
          <button type="button" class="ui-button ui-button-ghost" @click="startOrganize"
            >重新整理</button
          >
          <button type="button" class="ui-button ui-button-ghost" @click="closeOrganize"
            >取消</button
          >
        </footer>
                </template>
          <template v-else>

        <div v-if="panel === 'format'" class="note-tool-panel note-format-panel">
          <button
            v-for="heading in headingActions"
            :key="heading.level"
            type="button"
            :title="heading.label"
            :aria-label="heading.label"
            :aria-pressed="editor.isActive('heading', { level: heading.level })"
            @mousedown.prevent
            @click="editor.chain().focus().toggleHeading({ level: heading.level }).run()"
            ><NoteIcon :name="heading.icon"
          /></button>
          <button
            v-for="action in formatActions"
            :key="action.label"
            type="button"
            :title="action.label"
            :aria-label="action.label"
            :aria-pressed="!!action.active()"
            @mousedown.prevent
            @click="
              action.apply();
              panel = '';
            "
            ><NoteIcon :name="action.icon"
          /></button>
          <div class="note-tool-group note-alignment-tools">
            <button
              v-for="alignment in alignments"
              :key="alignment.value"
              type="button"
              :title="alignment.label"
              :aria-label="alignment.label"
              :aria-pressed="editor.isActive({ textAlign: alignment.value })"
              @mousedown.prevent
              @click="toggleAlignment(alignment.value)"
              ><NoteIcon :name="alignment.icon"
            /></button>
            <button
              type="button"
              title="引用段落"
              aria-label="引用段落"
              :aria-pressed="editor.isActive('blockquote')"
              @mousedown.prevent
              @click="toggleQuote"
              ><NoteIcon name="quote"
            /></button>
          </div>
        </div>
        <div v-if="panel === 'experiment'" class="note-tool-panel">
          <NoteExperiment :session="session" :sessions="sessions" :references="references"
            :resolve-reference="resolveReference" :upload-image="uploadImage" @insert="insertExperiment"/>
        </div>
        <div v-if="panel === 'insert'" class="note-tool-panel">
          <button type="button" class="note-tool-labeled" @mousedown.prevent @click="togglePanel('experiment')">
            <UiIcon name="chart-results"/><span>实验结果</span>
          </button>
          <button
            type="button"
            class="note-tool-labeled"
            @mousedown.prevent
            @click="imageInput?.click()"
            ><UiIcon name="image" /><span>图片</span></button
          >
          <button
            v-if="editor.isActive('noteImage')"
            type="button"
            class="note-tool-labeled"
            @mousedown.prevent
            @click="startInput('caption')"
            ><UiIcon name="edit" /><span>编辑图注</span></button
          >
          <button
            type="button"
            class="note-tool-labeled"
            @mousedown.prevent
            @click="startInput('formula')"
            ><NoteIcon name="formula" /><span>{{
              editor.isActive('noteFormula') ? '编辑公式' : '公式'
            }}</span></button
          >
          <button
            type="button"
            class="note-tool-labeled"
            @mousedown.prevent
            @click="
              editor
                .chain()
                .focus()
                .setTextSelection(noteTextPosition(editor))
                .toggleCodeBlock({ language: 'python' })
                .run();
              panel = '';
            "
            ><NoteIcon name="code" /><span>代码块</span></button
          >
          <button
            type="button"
            class="note-tool-labeled"
            @mousedown.prevent
            @click="
              editor
                .chain()
                .focus()
                .setTextSelection(noteTextPosition(editor))
                .insertTable({ rows: 3, cols: 2, withHeaderRow: true })
                .run();
              panel = '';
            "
            ><UiIcon name="table" /><span>表格</span></button
          >
          <button type="button" class="note-tool-labeled" @mousedown.prevent @click="insertDivider"
            ><NoteIcon name="divider" /><span>分割线</span></button
          >
        </div>
        <div v-if="panel === 'template'" class="note-tool-panel">
          <div class="note-tool-cards">
            <button
              v-for="template in noteTemplates"
              :key="template.id"
              type="button"
              class="note-tool-card"
              :title="template.hint"
              @mousedown.prevent
              @click="useTemplate(template)"
            >
              <strong>{{ template.label }}</strong>
              <small>{{ template.hint }}</small>
            </button>
          </div>
        </div>
        <div v-if="panel === 'references'" class="note-tool-panel">
          <NoteReferences
            :references="references"
            :sessions="sessions"
            :cited="cited"
            :editable="editable"
            @associate="emit('associate', $event)"
            @remove="emit('removeReference', $event)"
            @cite="insertCitation($event)"
          />
        </div>
        <div v-if="panel === 'outline'" class="note-tool-panel structure-panel">
          <button type="button" class="note-tool-labeled add-fold"
            @mousedown.prevent @click="insertFold">
            <NoteIcon name="fold" /><span>新建折叠段</span>
          </button>
          <div v-if="outlineTarget(editor)" class="structure-actions" role="group"
            :aria-label="'调整' + outlineTarget(editor)">
            <button v-for="action in outlineActions" :key="action.label" type="button"
              class="note-tool-labeled" :disabled="!action.run(editor, false)"
              @mousedown.prevent @click="action.run(editor, true)">
              <NoteIcon :name="action.icon" /><span>{{ action.label }}</span>
            </button>
          </div>
          <p v-else class="note-outline-hint">在列表、清单或折叠段中点击文字，即可调整顺序和缩进。</p>
        </div>
        <form
          v-if="panel === 'formula' || panel === 'caption'"
          class="note-tool-panel note-inline-form"
          @submit.prevent="applyInput"
        >
          <label>
            {{ panel === 'formula' ? 'LaTeX 公式' : '图片说明' }}
            <input
              ref="panelInput"
              v-model="panelValue"
              :maxlength="panel === 'formula' ? 4000 : 300"
              :required="panel !== 'caption'"
              autocomplete="off"
            />
          </label>
          <button type="submit">确认</button>
          <button
            type="button"
            @click="
              panel = '';
              editor.commands.focus();
            "
            >取消</button
          >
        </form>
          </template>
        </div>
      </MotionPanel>


    </div>

    <ul v-if="pending.length" class="note-upload-list" aria-label="图片上传">
      <li v-for="task in pending" :key="task.id">
        <span>{{ task.file.name }} · {{ task.error || '正在上传…' }}</span>
        <template v-if="task.error">
          <button type="button" @click="send(task)">重试</button>
          <button type="button" @click="pending = pending.filter((item) => item !== task)"
            >关闭提示</button
          >
        </template>
      </li>
    </ul>
    <div v-if="editable && editor?.isEmpty" class="note-empty-editor">
      <button type="button" @click="editor.commands.focus('start')">开始写作</button>
      <span>或</span>
      <button type="button" @click="togglePanel('template')">使用模板</button>
    </div>
    <div
      @pointerover="trackInline"
      @pointerout="leaveInline"
      @pointerdown="tapInline"
      @focusin="trackInline"
      @click.capture="clickInline"
    >
      <NoteRevision v-if="editor && assist && editable" :editor="editor" :assist="assist" />
      <EditorContent :editor="editor" />
    </div>
    <div
      v-if="inlineTarget"
      class="note-inline-actions"
      :style="{ left: `${inlineTarget.left}px`, top: `${inlineTarget.top}px` }"
      @pointerenter="keepInlineVisible"
      @pointerleave="leaveInline"
      @focusin="keepInlineVisible"
    >
      <button type="button" title="F2" @mousedown.prevent @click="editInline">
        <UiIcon name="edit" />{{ inlineLabels[inlineTarget.kind] }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.note-edit-surface {
  position: relative;
  container: note-editor / inline-size;
}
.note-dock {
  position: sticky;
  top: 4px;
  z-index: 6;
  display: block;
}
.note-panel-layer {
  position: absolute;
  top: calc(100% + 8px);
  right: 0;
  left: 0;
  z-index: 1;
  background: var(--dsw-alias-bg-layer-1);
  border-radius: 10px;
}
.note-tools {
  background: var(--dsw-alias-bg-layer-1);
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 12px;
}
.note-popover {
  margin: 0;
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 10px;
  background: var(--dsw-alias-bg-layer-1);
  box-shadow: 0 10px 28px rgb(0 0 0 / 0.12);
}
.note-tool-popover {
  padding: 6px;
  max-height: 46vh;
  overflow-y: auto;
  scrollbar-width: thin;
}
.note-organize-panel {
  padding: 0 14px;
}
.note-organize-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 46px;
}
.note-organize-row strong {
  color: var(--dsw-alias-text-secondary);
  font-size: var(--dsw-text-sm);
  font-weight: 600;
}
.note-organize-status {
  color: var(--dsw-alias-text-tertiary);
  font-size: var(--dsw-text-xs);
}
.note-organize-actions {
  display: flex;
  gap: 6px;
  margin-left: auto;
}
.note-organize-panel .ui-button {
  min-height: 30px;
  height: 30px;
  padding: 0 10px;
  line-height: 1;
}
.note-organize-panel.is-active {
  padding-bottom: 12px;
}
.note-organize-preview {
  max-height: 46vh;
  margin-top: 0;
  padding: 10px 0;
  overflow: auto;
  border-top: 1px solid var(--dsw-alias-border-l1);
}
.note-organize-preview :deep(.note-document) {
  margin: 0;
  padding: 0;
  min-height: 0;
}
.note-organize-error {
  margin: 0;
  padding: 0 0 10px;
  color: var(--dsw-feedback-error-text);
  font-size: var(--dsw-text-xs);
}
.note-organize-panel > footer {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
  padding-top: 10px;
  border-top: 1px solid var(--dsw-alias-border-l1);
}
.note-tool-row,
.note-tool-panel {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  padding: 6px;
}
.note-tool-row.is-editable {
  justify-content: space-between;
}
.note-quick-tools,
.note-tool-group {
  display: flex;
  align-items: center;
  gap: 4px;
}
.note-quick-tools {
  flex-wrap: wrap;
}
.note-mark-tools,
.note-alignment-tools {
  padding-inline-start: 4px;
  border-inline-start: 1px solid var(--dsw-alias-border-l2);
}
.note-panel-tools {
  gap: 3px;
}
.note-panel-tools button {
  flex: none;
  white-space: nowrap;
}
.note-tool-panel {
  border-top: 0;
}
.note-table-tools {
  font-size: var(--dsw-text-sm);
}
.structure-panel {
  gap: 6px 10px;
  padding: 8px;
  font-size: var(--dsw-text-sm);
}
.note-tools .add-fold,
.note-tool-popover .add-fold {
  color: var(--dsw-feedback-info-text);
  background: var(--dsw-selection-surface);
}
.structure-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 2px;
}
.structure-actions button:nth-child(3) {
  margin-inline-start: 6px;
  position: relative;
}
.structure-actions button:nth-child(3)::before {
  content: '';
  position: absolute;
  left: -5px;
  height: 16px;
  width: 1px;
  background: var(--dsw-alias-border-l2);
}
.note-outline-hint {
  flex: 1 1 225px;
  margin: 0;
  padding: 2px 4px;
  color: var(--dsw-alias-text-secondary);
  font-size: var(--dsw-text-xs);
}
.note-table-tools > svg {
  width: 16px;
  height: 16px;
  margin-inline: 5px;
  color: var(--dsw-alias-text-secondary);
}
.note-tools button,
.note-tool-popover button,
.note-empty-editor button,
.note-upload-list button {
  border: 0;
  color: inherit;
  background: transparent;
  border-radius: 6px;
  padding: 6px 9px;
  min-height: 34px;
  cursor: pointer;
}
.note-tools button.note-tool-labeled,
.note-tool-popover button.note-tool-labeled,
.note-tool-group > button,
.note-format-panel > button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
}
.note-tools button:hover,
.note-tool-popover button:hover,
.note-tools button[aria-pressed='true'],
.note-tools button[aria-expanded='true'],
.note-tool-popover button[aria-pressed='true'],
.note-tool-popover button[aria-expanded='true'] {
  background: color-mix(in srgb, currentColor 10%, transparent);
}
.note-tools button:disabled,
.note-tool-popover button:disabled {
  opacity: 0.38;
  cursor: default;
}
.note-tools button svg,
.note-tool-popover button svg {
  width: 18px;
  height: 18px;
  flex: 0 0 auto;
}
.note-code-language {
  min-height: 34px;
  padding: 4px 6px;
  color: inherit;
  background: var(--dsw-alias-bg-layer-1);
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 6px;
}
.note-tool-popover :deep(.note-tool-cards) {
  --note-tool-card-height: var(--note-card-height, 62px);
  --note-tool-card-gap: 4px;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 155px), 1fr));
  grid-auto-rows: var(--note-tool-card-height);
  gap: var(--note-tool-card-gap);
  width: 100%;
  max-height: calc(2 * var(--note-tool-card-height) + var(--note-tool-card-gap));
  margin: 0;
  padding: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
  scrollbar-gutter: stable;
  list-style: none;
}
.note-tool-popover :deep(.note-tool-card) {
  min-width: 0;
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 7px;
}
.note-tool-cards > button.note-tool-card {
  display: grid;
  align-content: start;
  gap: 2px;
  padding: 6px 7px;
  text-align: left;
}
.note-tool-card small {
  display: -webkit-box;
  overflow: hidden;
  color: var(--dsw-alias-text-secondary);
  line-height: 1.3;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}
.note-inline-form label {
  display: flex;
  flex: 1 1 200px;
  align-items: center;
  gap: 6px;
}
.note-inline-form input {
  min-width: 0;
  flex: 1;
  background: transparent;
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 6px;
  padding: 5px 7px;
  color: inherit;
}
.note-inline-actions {
  position: absolute;
  z-index: 5;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 2px;
  max-width: 100%;
  padding: 3px;
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 9px;
  color: var(--dsw-alias-text-primary);
  background: var(--dsw-alias-bg-layer-1);
  box-shadow: var(--dsw-elevation-soft);
}
.note-inline-actions button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 34px;
  gap: 4px;
  padding: 4px 7px;
  color: inherit;
  border: 0;
  border-radius: 6px;
  background: transparent;
  cursor: pointer;
  font: inherit;
  font-size: 0.82rem;
  text-decoration: none;
}
.note-inline-actions button:hover {
  background: color-mix(in srgb, currentColor 10%, transparent);
}
.note-empty-editor {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-top: 14px;
  opacity: 0.74;
}
.note-empty-editor button:last-child {
  background: color-mix(in srgb, currentColor 7%, transparent);
}
.note-upload-list {
  padding: 8px 0;
  list-style: none;
  margin: 0;
  font-size: 0.85rem;
}
.note-upload-list li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.note-upload-list button {
  text-decoration: underline;
}
.note-edit-surface :deep(.note-document) {
  text-align: left;
  padding: 12px 0 80px;
  min-height: 260px;
  outline: none;
  font-size: 1rem;
  line-height: 1.8;
  overflow-wrap: anywhere;
}
.note-edit-surface :deep(.note-document > :first-child) {
  margin-top: 0;
}
.note-edit-surface :deep(.note-document p) {
  margin: 0 0 0.8em;
}
.note-edit-surface :deep(.note-document hr) {
  margin: 1em 0;
  border: 0;
  border-top: 1px solid var(--dsw-alias-border-l2);
}
.note-edit-surface :deep(.note-document h1),
.note-edit-surface :deep(.note-document h2),
.note-edit-surface :deep(.note-document h3) {
  margin: 1.35em 0 0.45em;
  font-weight: 680;
  line-height: 1.45;
  scroll-margin-top: var(--note-heading-offset, 65px);
}
.note-edit-surface :deep(.note-document h1) {
  font-size: 1.65rem;
}
.note-edit-surface :deep(.note-document h2) {
  font-size: 1.32rem;
}
.note-edit-surface :deep(.note-document h3) {
  font-size: 1.13rem;
}
.note-edit-surface :deep(.note-document ul) {
  list-style: disc;
}
.note-edit-surface :deep(.note-document ol) {
  list-style: decimal;
}
.note-edit-surface :deep(.note-document ul),
.note-edit-surface :deep(.note-document ol) {
  margin: 0.6em 0;
  padding-inline-start: 1.35em;
}
.note-edit-surface :deep(.note-document li p) {
  margin: 0;
}
.note-edit-surface :deep(.note-document ul[data-type='taskList']) {
  list-style: none;
  padding-inline-start: 0.25em;
}
.note-edit-surface :deep(.note-document ul[data-type='taskList'] > li) {
  display: flex;
  gap: 8px;
  align-items: baseline;
}
.note-edit-surface :deep(.note-document ul[data-type='taskList'] > li > div) {
  min-width: 0;
  flex: 1;
}
.note-edit-surface :deep(.note-document ul[data-type='taskList'] > li > label) {
  display: inline-grid;
  place-items: center;
  align-self: start;
  min-width: 26px;
  min-height: 28px;
  flex: none;
  margin: 0;
  cursor: pointer;
}
.note-edit-surface :deep(.note-document input[type='checkbox']) {
  width: 16px;
  height: 16px;
  margin: 0;
  accent-color: var(--dsw-action-fill);
  cursor: inherit;
}
.note-edit-surface :deep(.note-document[contenteditable='false'] ul[data-type='taskList'] label) {
  cursor: default;
}
.note-edit-surface :deep(.note-document blockquote) {
  border-inline-start: 3px solid var(--dsw-alias-border-l2);
  margin: 1em 0;
  padding-block: 0.35em;
  padding-inline-start: 0.9em;
}
.note-edit-surface :deep(.note-document blockquote > :first-child) {
  margin-block-start: 0;
}
.note-edit-surface :deep(.note-document blockquote > :last-child) {
  margin-block-end: 0;
}
.note-edit-surface :deep(.note-document pre) {
  border-radius: 8px;
  padding: 10px 14px;
  overflow: auto;
  white-space: pre;
  overflow-wrap: normal;
  word-break: normal;
}
.note-edit-surface :deep(.note-document a) {
  color: inherit;
  text-decoration: underline;
  text-underline-offset: 3px;
}
.note-edit-surface :deep(.note-document a.note-citation) {
  color: var(--dsw-alias-link);
  font-size: 0.8em;
  font-weight: 600;
  text-decoration: none;
  vertical-align: 0.23em;
  white-space: nowrap;
  padding-inline: 0.2em;
}
.note-edit-surface :deep(.note-document a.note-citation:hover) {
  text-decoration: underline;
}
.note-edit-surface :deep(.note-document figure) {
  margin: 1.15em 0;
}
.note-edit-surface :deep(.note-document img) {
  display: block;
  max-width: 100%;
  max-height: 560px;
  border-radius: 8px;
  object-fit: contain;
}
.note-edit-surface :deep(.note-document figcaption) {
  opacity: 0.7;
  font-size: 0.85rem;
  padding-top: 4px;
}
.note-edit-surface :deep(.note-document .ProseMirror-selectednode) {
  outline: 1px solid currentColor;
  outline-offset: 3px;
}
.note-edit-surface :deep(.note-formula) {
  overflow: auto;
}
.note-edit-surface :deep(.note-document div[data-type='details']) {
  --note-fold-control: 26px;
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin: 0.6em 0;
  padding: 7px 10px 7px 7px;
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 9px;
}
.note-edit-surface :deep(.note-document details[data-type='details']) {
  margin: 0.8em 0;
  padding: 4px 10px;
  border-left: 3px solid var(--dsw-alias-border-l2);
  border-radius: 4px;
  background: var(--dsw-specific-tip);
}
.note-edit-surface :deep(.note-document details[data-type='details'] > summary) {
  cursor: pointer;
  font-weight: 600;
}
.note-edit-surface :deep(.note-document details[data-type='details'] > div[data-type='detailsContent']) {
  padding-block-start: 4px;
}
.note-edit-surface :deep(.note-document mark) {
  padding: 0 2px;
  border-radius: 3px;
  background: color-mix(in srgb, #f5c542 42%, transparent);
  color: inherit;
}
.note-edit-surface :deep(.note-document div[data-type='details'] summary) {
  font-weight: 600;
  line-height: var(--note-fold-control);
  list-style: none;
}
.note-edit-surface :deep(.note-document div[data-type='details'] div[data-type='details']) {
  border: none;
  padding-block: 2px;
}
.note-edit-surface :deep(.note-document div[data-type='details']::before) {
  content: '';
  position: absolute;
  inset-block: calc(var(--note-fold-control) + 10px) 10px;
  inset-inline-start: calc(var(--note-fold-control) / 2 + 6.5px);
  width: 1px;
  background: var(--dsw-alias-border-l2);
  opacity: 0;
  pointer-events: none;
}
.note-edit-surface
  :deep(.note-document div[data-type='details']:has(> button[aria-expanded='true'])::before) {
  opacity: 1;
}
.note-edit-surface :deep(.note-document div[data-type='details'] > div) {
  flex: 1;
  min-width: 0;
}
.note-edit-surface :deep(.note-document div[data-type='details'] > button) {
  display: grid;
  place-items: center;
  flex: none;
  width: var(--note-fold-control);
  height: var(--note-fold-control);
  border: 0;
  border-radius: 6px;
  color: inherit;
  background: var(--dsw-selection-surface);
  color: var(--dsw-feedback-info-text);
  cursor: pointer;
}
.note-edit-surface :deep(.note-disclosure-icon) {
  width: 16px;
  height: 16px;
  flex: none;
  pointer-events: none;
  transform-origin: center;
}
.note-edit-surface :deep(button[aria-expanded='true'] > .note-disclosure-icon) {
  transform: rotate(90deg);
}
.note-edit-surface :deep(.note-document div[data-type='detailsContent']) {
  padding-block-start: 4px;
}
.note-edit-surface :deep(.note-document div[data-type='detailsContent'] > :first-child) {
  margin-block-start: 0.5em;
}
.note-edit-surface :deep(.note-document table) {
  width: 100%;
  table-layout: fixed;
  border-collapse: collapse;
}
.note-edit-surface :deep(.note-document th),
.note-edit-surface :deep(.note-document td) {
  position: relative;
  border: 1px solid var(--dsw-alias-border-l2);
  padding: 8px 9px;
  vertical-align: top;
  text-align: left;
  overflow-wrap: anywhere;
}
.note-edit-surface :deep(.note-document :is(th, td) > :first-child) {
  margin-top: 0;
}
.note-edit-surface
  :deep(.note-document :is(th, td) > :nth-last-child(1 of :not(.ProseMirror-widget))) {
  margin-bottom: 0;
}
.note-edit-surface :deep(.note-document th) {
  background: color-mix(in srgb, currentColor 6%, transparent);
}
.note-edit-surface :deep(.note-document .tableWrapper) {
  margin: 1em 0;
  overflow-x: auto;
}
.note-edit-surface :deep(.note-document .note-active-cell) {
  outline: 1px solid var(--dsw-alias-link);
  outline-offset: -1px;
  background: color-mix(in srgb, var(--dsw-alias-link) 6%, transparent);
}
.note-edit-surface :deep(.note-document .selectedCell::after) {
  content: '';
  position: absolute;
  inset: 0;
  background: color-mix(in srgb, var(--dsw-alias-link) 12%, transparent);
  pointer-events: none;
}
.note-edit-surface :deep(.note-document .column-resize-handle) {
  position: absolute;
  inset: 0 -2px 0 auto;
  z-index: 1;
  width: 3px;
  background-color: var(--dsw-alias-link);
  pointer-events: none;
}
.note-edit-surface :deep(.note-document.resize-cursor) {
  cursor: col-resize;
}
@media (prefers-reduced-motion: no-preference) {
  .note-inline-actions,
  .note-edit-surface :deep(.note-document [data-type='detailsContent']:not([hidden])) {
    animation: note-panel-in 180ms ease-out;
  }
  .note-edit-surface :deep(.note-disclosure-icon),
  .note-tools button svg,
  .note-tool-popover button svg {
    transition: transform 180ms ease-out;
  }
  .note-tools button:active svg,
  .note-tool-popover button:active svg {
    transform: scale(0.87);
  }
  .note-edit-surface :deep(.note-document div[data-type='details']::before) {
    transition: opacity 200ms ease;
  }
  @supports (interpolate-size: allow-keywords) and (transition-behavior: allow-discrete) {
    .note-edit-surface :deep(.note-document [data-type='detailsContent']) {
      display: flow-root;
      height: auto;
      overflow: clip;
      opacity: 1;
      interpolate-size: allow-keywords;
      transition:
        height 220ms ease,
        opacity 180ms ease,
        display 220ms allow-discrete;
    }
    .note-edit-surface :deep(.note-document [data-type='detailsContent']:not([hidden])) {
      animation: none;
    }
    .note-edit-surface :deep(.note-document [data-type='detailsContent'][hidden]) {
      display: none;
      height: 0;
      opacity: 0;
      pointer-events: none;
    }
    @starting-style {
      .note-edit-surface :deep(.note-document [data-type='detailsContent']:not([hidden])) {
        height: 0;
        opacity: 0;
      }
    }
  }
}
@keyframes note-panel-in {
  from {
    opacity: 0;
    transform: translateY(-4px);
  }
}
@container note-editor (min-width: 640px) {
  .note-tool-row.is-editable :is(.note-quick-tools, .note-tool-group) {
    display: contents;
  }
  .note-tool-row.is-editable button {
    flex: 1 0 auto;
    padding-inline: 6px;
  }
}
@container note-editor (min-width: 471px) and (max-width: 639px) {
  .note-tool-row.is-editable .note-quick-tools,
  .note-tool-row.is-editable .note-panel-tools {
    flex: 1 0 100%;
    justify-content: space-evenly;
  }
  .note-quick-tools .note-tool-group {
    flex: 1;
    justify-content: space-around;
  }
}
@container note-editor (max-width: 470px) {
  .note-tool-row.is-editable :is(.note-quick-tools, .note-tool-group),
  .note-tool-row.is-editable button {
    flex: 1 0 auto;
  }
  .note-tool-row.is-editable .note-quick-tools {
    flex-shrink: 1;
    min-width: 0;
  }
  .note-tool-row button,
  .note-format-panel button,
  .note-table-tools button {
    min-height: 35px;
    padding: 4px 6px;
  }
  .note-tool-row button svg,
  .note-format-panel button svg {
    width: 16px;
    height: 16px;
  }
}
@container note-editor (max-width: 480px) {
  .structure-actions { width: 100%; }
  .note-tools .structure-actions button,
  .note-tool-popover .structure-actions button { flex: 1; padding: 4px; white-space: nowrap; font-size: var(--dsw-text-xs); }
  .structure-actions button svg { width: 15px; height: 15px; }
}
@container note-editor (max-width: 320px) {
  .structure-actions { display: grid; grid-template-columns: 1fr 1fr; }
  .structure-actions button:nth-child(3) { margin: 0; }
  .structure-actions button:nth-child(3)::before { display: none; }
}
@container note-editor (max-width: 360px) {
  .note-tools {
    --note-card-height: 56px;
  }
  .note-tool-row,
  .note-tool-panel {
    column-gap: 3px;
  }
  .note-quick-tools,
  .note-tool-group {
    gap: 2px;
  }
  .note-mark-tools {
    padding-inline-start: 2px;
  }
  .note-tool-row button,
  .note-format-panel button {
    min-width: 27px;
    padding-inline: 4px;
  }
  .note-tool-row .note-tool-labeled {
    font-size: var(--dsw-text-xs);
  }
  .note-table-tools > svg {
    display: none;
  }
}
@container note-editor (max-width: 245px) {
  .note-panel-tools {
    gap: 0;
  }
  .note-panel-tools button svg {
    display: none;
  }
  .note-mark-tools {
    border-inline-start: 0;
    padding-inline-start: 0;
  }
}
@container note-editor (min-width: 246px) and (max-width: 285px) {
  .note-quick-tools button {
    min-width: 23px;
    padding-inline: 2px;
  }
}
@media (max-width: 640px) {
  .note-inline-actions button {
    min-height: 40px;
  }
}
@media (max-height: 520px) {
  .note-tools {
    max-height: min(54dvh, 62cqh);
    overflow-y: auto;
  }
}
</style>
