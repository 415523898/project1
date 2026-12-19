<script setup lang="ts">import type { Editor } from '@tiptap/core';
import { TextSelection, type EditorState } from '@tiptap/pm/state';
import { BubbleMenu } from '@tiptap/vue-3/menus';
import type { NoteRevisionAssist } from '@/services/notes';
const props = defineProps<{
    editor: Editor;
    assist: NoteRevisionAssist;
}>();
function selection(state: EditorState) {
    if (!(state.selection instanceof TextSelection) || state.selection.empty)
        return '';
    const { from, to } = state.selection;
    let valid = true;
    state.doc.nodesBetween(from, to, (node) => {
        if (node.type.name === 'table' ||
            node.type.name === 'codeBlock' ||
            (node.isAtom && !node.isText && node.type.name !== 'hardBreak') ||
            node.marks.some((mark) => mark.type.name === 'code'))
            valid = false;
        return valid;
    });
    if (!valid)
        return '';
    const text = state.doc.textBetween(from, to, '\n', '\n');
    return text.trim() ? text : '';
}
function quote() {
    const text = selection(props.editor.state);
    if (text)
        void props.assist(text);
}
</script>

<template>
  <BubbleMenu
    :editor="editor"
    plugin-key="note-revision-menu"
    class="revision-bubble-layer"
    :options="{ placement: 'top', offset: 8 }"
    :should-show="
      ({ editor: active, state }) => active.isEditable && active.isFocused && !!selection(state)
    "
  >
    <button class="revision-bubble" type="button" @mousedown.prevent @click="quote"
      >提出修改</button
    >
  </BubbleMenu>
</template>

<style scoped>
.revision-bubble-layer {
  z-index: 40;
}
.revision-bubble {
  border-radius: 8px;
  border: 1px solid var(--dsw-alias-border-l2);
  padding: 6px 12px;
  font-size: var(--dsw-text-sm);
  color: var(--dsw-feedback-info-text);
  background: var(--dsw-alias-bg-layer-1);
  cursor: pointer;
  box-shadow: 0 3px 14px rgb(25 52 102 / 12%);
}
.revision-bubble:hover {
  background: var(--dsw-selection-surface);
}
</style>
