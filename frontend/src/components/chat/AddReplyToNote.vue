<script setup lang="ts">import { getSchema, type JSONContent } from '@tiptap/core';
import { ref, computed, onMounted, onBeforeUnmount, shallowRef, watch } from 'vue';
import { noteExtensions } from '@/notes/editor';
import { parseNoteMarkdown } from '@/notes/markdown';
import { listNotes, sessionMemory, readNote, writeNote, bindNote, type NoteScope, type NoteSummary, type Note, } from '@/services/notes';
import { newNoteId, readNoteDrafts } from '@/utils/note-drafts';
const props = defineProps<{
    scope: NoteScope;
    session: string;
    reply: {
        text: string;
        message?: string;
    };
    flush: () => Promise<boolean>;
}>();
const emit = defineEmits<{
    close: [
    ];
    saved: [
    ];
}>();
const dialog = ref<HTMLDialogElement>();
const items = shallowRef<NoteSummary[]>([]);
const target = ref('');
const note = shallowRef<Note>();
const linked = ref('');
const title = ref('');
const section = ref(-1);
const busy = ref(true);
const loading = ref(false);
const problem = ref('');
const completed = ref('');
const bind = ref(false);
let active = true;
let seq = 0;
const chapters = computed(() => (note.value?.body.content ?? []).flatMap((block, index) => block.type === 'heading'
    ? [{ index, title: block.content?.map((c) => c.text).join('') || '未命名章节' }]
    : []));
onMounted(async () => {
    dialog.value?.showModal();
    try {
        if (!(await props.flush()))
            throw new Error('请先完成当前笔记的保存。');
        const [all, state] = await Promise.all([
            listNotes(props.scope, '', false),
            sessionMemory(props.scope, props.session),
        ]);
        if (!active)
            return;
        items.value = all;
        linked.value = state.note?.id ?? '';
        target.value = linked.value || 'new';
        bind.value = !linked.value;
    }
    catch (e) {
        problem.value = (e as Error).message;
    }
    finally {
        busy.value = false;
    }
});
onBeforeUnmount(() => {
    active = false;
    seq++;
    dialog.value?.close();
});
watch(target, async (id) => {
    const token = ++seq;
    section.value = -1;
    note.value = undefined;
    problem.value = '';
    loading.value = id !== 'new';
    if (!loading.value)
        return;
    try {
        const value = await readNote(props.scope, id);
        if (seq === token)
            note.value = value;
    }
    catch (e) {
        if (seq === token)
            problem.value = (e as Error).message;
    }
    finally {
        if (seq === token)
            loading.value = false;
    }
});
function position(blocks: JSONContent[]) {
    if (section.value === -1)
        return blocks.length;
    const level = blocks[section.value]?.attrs?.level;
    const end = blocks.findIndex((block, i) => i > section.value && block.type === 'heading' && block.attrs?.level <= level);
    return end < 0 ? blocks.length : end;
}
async function add() {
    if (busy.value || loading.value)
        return;
    busy.value = true;
    problem.value = '';
    try {
        const current = note.value;
        if (target.value !== 'new' && (!current || current.deleted))
            throw new Error('请重新选择笔记。');
        const id = current?.id ?? newNoteId();
        if (readNoteDrafts(props.scope, id).length)
            throw new Error('这篇笔记还有未同步的草稿，请先打开并保存。');
        const schema = getSchema(noteExtensions(id, () => '', () => ''));
        const response = parseNoteMarkdown(schema, props.reply.text);
        const references = [...(current?.references ?? [])];
        let ref = references.find((r) => r.sessionId === props.session);
        if (!ref) {
            ref = {
                sessionId: props.session,
                number: Math.max(0, ...references.map((r) => r.number)) + 1,
                title: '',
            };
            references.push(ref);
        }
        const blocks = [...(current?.body.content ?? [])];
        if (blocks.length === 1 && blocks[0]?.type === 'paragraph' && !blocks[0]?.content?.length)
            blocks.pop();
        blocks.splice(position(blocks), 0, ...response.content.toJSON(), {
            type: 'paragraph',
            content: [
                { type: 'text', text: '来源会话 ' },
                {
                    type: 'noteCitation',
                    attrs: { sessionId: ref.sessionId, number: ref.number, message: props.reply.message },
                },
            ],
        });
        if (!active)
            return;
        const detach = !bind.value && !linked.value;
        const saved = await writeNote(props.scope, id, current?.revision ?? 0, {
            title: current?.title ?? title.value.trim(),
            body: { type: 'doc', content: blocks },
            tags: current?.tags ?? [],
            pinned: current?.pinned ?? false,
            references,
        }, undefined, detach ? props.session : undefined);
        completed.value = saved.id;
        if (active && bind.value && linked.value !== saved.id) {
            try {
                await bindNote(props.scope, props.session, saved.id);
            }
            catch {
                problem.value = '回复已保存，关联失败。可在笔记面板重新关联。';
            }
        }
        if (active)
            emit('saved');
    }
    catch (e) {
        problem.value = (e as Error).message;
    }
    finally {
        busy.value = false;
    }
}
</script>
<template>
  <Teleport to="body">
    <dialog ref="dialog" aria-label="添加到笔记" @cancel.prevent="!busy && emit('close')">
      <header
        ><strong>添加到笔记</strong
        ><button type="button" :disabled="busy" @click="emit('close')">关闭</button></header
      >
      <template v-if="completed"
        ><p>已添加回复和来源引用。</p>
        <RouterLink :to="{ name: 'notes', params: { noteId: completed } }"
          >打开完整笔记</RouterLink
        ></template
      >
      <form v-else @submit.prevent="add">
        <label
          >笔记<select v-model="target" :disabled="busy">
            <option v-for="item in items" :key="item.id" :value="item.id"
              >{{ item.title || '未命名笔记'
              }}{{ item.id === linked ? '（当前关联）' : '' }}</option
            >
            <option value="new">新建笔记</option>
          </select></label
        >
        <label v-if="target === 'new'"
          >标题<input v-model="title" maxlength="120" placeholder="未命名笔记" :disabled="busy"
        /></label>
        <label v-if="chapters.length"
          >插入位置<select v-model="section" :disabled="busy">
            <option :value="-1">笔记末尾</option
            ><option v-for="item in chapters" :value="item.index" :key="item.index"
              >{{ item.title }} · 章节末尾</option
            >
          </select></label
        >
        <label v-if="target && target !== linked" class="check"
          ><input v-model="bind" type="checkbox" :disabled="busy" />设为当前会话使用的笔记</label
        >
        <button type="submit" :disabled="loading || busy || (!note && target !== 'new')"
          >添加回复</button
        >
      </form>
      <p v-if="problem" role="alert">{{ problem }}</p>
    </dialog>
  </Teleport>
</template>
<style scoped>
dialog {
  margin: auto;
  width: min(410px, 92vw);
  padding: 20px;
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 14px;
  box-shadow: var(--dsw-elevation-panel);
  color: var(--dsw-alias-text-primary);
  background: var(--dsw-alias-bg-layer-1);
  font-size: var(--dsw-text-sm);
}
dialog::backdrop {
  background: rgb(0 0 0 / 25%);
}
form,
label {
  display: grid;
  gap: 8px;
  min-width: 0;
}
form {
  gap: 16px;
  margin-top: 16px;
  grid-template-columns: minmax(0, 1fr);
}
header,
.check {
  display: flex;
  align-items: center;
  gap: 8px;
}
header {
  justify-content: space-between;
  font-size: var(--dsw-text-base);
}
button,
select,
input:not([type='checkbox']) {
  background: transparent;
  border: 1px solid var(--dsw-alias-border-l2);
  padding: 8px;
  border-radius: 8px;
  color: inherit;
  font: inherit;
  min-width: 0;
}
button {
  cursor: pointer;
}
header button {
  border: 0;
  padding: 3px;
}
button:disabled {
  opacity: 0.5;
  cursor: wait;
}
button[type='submit'] {
  background: var(--dsw-alias-button-primary-fill);
  color: white;
  justify-self: end;
  padding-inline: 16px;
}
a {
  color: var(--dsw-feedback-info-text);
}
p {
  margin: 12px 0;
}
[role='alert'] {
  color: var(--dsw-feedback-error-text);
}
</style>
