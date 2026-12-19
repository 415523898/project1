import type { Editor } from '@tiptap/core';
import CodeBlockLowlight from '@tiptap/extension-code-block-lowlight';
import { codeLowlight } from '@/utils/code-syntax';
const indentation = '    ';
export const noteCodeLanguages = [
    { id: '', label: '自动识别' },
    { id: 'python', label: 'Python' },
    { id: 'javascript', label: 'JavaScript' },
    { id: 'typescript', label: 'TypeScript' },
    { id: 'sql', label: 'SQL' },
    { id: 'r', label: 'R' },
    { id: 'matlab', label: 'MATLAB' },
    { id: 'bash', label: 'Bash' },
    { id: 'json', label: 'JSON' },
    { id: 'c', label: 'C' },
    { id: 'cpp', label: 'C++' },
    { id: 'java', label: 'Java' },
    { id: 'xml', label: 'HTML / XML' },
    { id: 'css', label: 'CSS' },
    { id: 'yaml', label: 'YAML' },
    { id: 'plaintext', label: '纯文本' },
] as const;
function indentCode(editor: Editor, outward: boolean) {
    const { state, view } = editor;
    const { $from, $to, empty } = state.selection;
    if ($from.parent.type.name !== 'codeBlock' || !$from.sameParent($to))
        return false;
    const tr = state.tr;
    if (empty && !outward) {
        view.dispatch(tr.insertText(indentation).scrollIntoView());
        return true;
    }
    const code = $from.parent.textContent;
    const first = code.slice(0, $from.parentOffset).lastIndexOf('\n') + 1;
    const last = code.indexOf('\n', empty ? $to.parentOffset : $to.parentOffset - 1);
    const lines = code.slice(first, last < 0 ? undefined : last).split('\n');
    const start = $from.start();
    let offset = first;
    for (const line of lines) {
        const position = tr.mapping.map(start + offset);
        if (outward) {
            const leading = line.match(/^(?: {1,4}|\t)/)?.[0];
            if (leading)
                tr.delete(position, position + leading.length);
        }
        else {
            tr.insertText(indentation, position);
        }
        offset += line.length + 1;
    }
    if (tr.docChanged)
        view.dispatch(tr.scrollIntoView());
    return true;
}
export const NoteCodeBlock = CodeBlockLowlight.extend({
    addKeyboardShortcuts() {
        return {
            ...this.parent?.(),
            Tab: ({ editor }) => indentCode(editor, false),
            'Shift-Tab': ({ editor }) => indentCode(editor, true),
        };
    },
}).configure({ lowlight: codeLowlight });
