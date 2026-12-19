<script setup lang="ts">import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue';
import type { JSONContent } from '@tiptap/core';
import NoteSuggestions from '@/components/notes/NoteSuggestions.vue';
import NoteSheet from '@/components/notes/NoteSheet.vue';
import UiIcon from '@/components/common/UiIcon.vue';
import { useLab } from '@/composables/useLab';
import { frontendConfig } from '@/config';
import { bindNote, listNotes, moveNote, purgeTrash, readNote, sessionMemory, writeNote, type Note, type NoteContent, type NoteQuote, type NoteScope, type NoteSummary, type SessionMemory, } from '@/services/notes';
import { newNoteId } from '@/utils/note-drafts';
import { blankNote } from '@/notes/templates';
const props = defineProps<{
    scope: NoteScope;
    session: string | null;
    state?: SessionMemory;
    error: string;
    memoryLoading: boolean;
}>();
const emit = defineEmits<{
    pending: [value: boolean];
    refresh: [
    ];
    quote: [
        value: NoteQuote
    ];
    replace: [
        value: SessionMemory
    ];
}>();
const lab = useLab();
const choosing = ref(false);
const query = ref('');
const notes = shallowRef<NoteSummary[]>([]);
const failure = ref('');
const loading = ref(false);
const busy = ref(false);
const sheet = ref<InstanceType<typeof NoteSheet>>();
const pending = ref<Note | null>(null);
const note = computed(() => props.state?.note ?? null);
const shown = computed(() => note.value ?? pending.value);
const editing = ref(false);
const preparing = ref(false);
watch(() => Boolean(pending.value || preparing.value), value => emit('pending', value), { flush: 'sync' });
let pendingSelection: (() => boolean) | undefined;
let search: AbortController | undefined;
let timer: number | undefined;
let active = true;
onScopeDispose(() => {
    active = false;
    search?.abort();
    window.clearTimeout(timer);
});
defineExpose({ flush: async () => !sheet.value || (await sheet.value.flush()) });
async function searchNotes() {
    search?.abort();
    const token = new AbortController();
    search = token;
    failure.value = '';
    loading.value = true;
    try {
        const result = await listNotes(props.scope, query.value.trim(), false, token.signal);
        if (!token.signal.aborted)
            notes.value = result;
    }
    catch (problem) {
        if (!token.signal.aborted)
            failure.value = (problem as Error).message;
    }
    finally {
        if (!token.signal.aborted)
            loading.value = false;
    }
}
function choose() {
    choosing.value = true;
    query.value = '';
    void searchNotes();
}
function searchChanged() {
    search?.abort();
    window.clearTimeout(timer);
    timer = window.setTimeout(searchNotes, frontendConfig.notes.searchMs);
}
async function bind(id: string | null) {
    if (busy.value)
        return;
    busy.value = true;
    failure.value = '';
    try {
        if (sheet.value && !(await sheet.value.flush()))
            throw new Error('请先处理当前笔记的保存提示。');
        if (!active)
            return;
        const creating = !lab.state.sessionId;
        const session = await lab.ensureSession();
        if (!session || lab.state.sessionId !== session || lab.state.user !== props.scope.owner)
            return;
        const result = await bindNote(props.scope, session, id);
        if (session === lab.state.sessionId && props.scope.owner === lab.state.user) {
            editing.value = false;
            emit('replace', result);
            if (creating)
                void lab.refreshSessions();
            choosing.value = false;
        }
    }
    catch (problem) {
        failure.value = (problem as Error).message;
    }
    finally {
        busy.value = false;
    }
}
const BLANK: NoteContent = {
    title: '',
    body: blankNote(),
    tags: [],
    pinned: false,
    references: [],
};
function isBlankBody(node: JSONContent | undefined): boolean {
    if (!node)
        return true;
    if (node.type === 'text')
        return !(node.text ?? '').trim();
    if (node.type !== 'doc' && node.type !== 'paragraph')
        return false;
    return (node.content ?? []).every(isBlankBody);
}
function isBlankNote(record: Note) {
    return !record.title.trim() &&
        !record.tags.length &&
        !record.pinned &&
        !record.references.length &&
        isBlankBody(record.body);
}
async function discardBlankNote(noteId: string, nextSession: string | null) {
    try {
        if (nextSession) {
            const next = await sessionMemory(props.scope, nextSession).catch(() => null);
            if (next?.note?.id === noteId)
                return;
        }
        const remote = await readNote(props.scope, noteId).catch(() => null);
        if (!remote || !isBlankNote(remote))
            return;
        const trashed = await moveNote(props.scope, noteId, remote.revision, true);
        await purgeTrash(props.scope, [trashed], false);
    }
    catch {
        void 0;
    }
}
async function provisionBlank() {
    if (preparing.value || busy.value || props.error || props.memoryLoading || shown.value)
        return;
    if (!props.scope.owner || props.scope.owner !== lab.state.user || lab.state.authExpired)
        return;
    const current = lab.captureSessionSelection();
    const scope = props.scope;
    const session = props.session;
    preparing.value = true;
    failure.value = '';
    try {
        const saved = await writeNote(scope, newNoteId(), 0, BLANK);
        if (!active || !current())
            return;
        if (!session) {
            pendingSelection = current;
            pending.value = saved;
            return;
        }
        if (session !== lab.state.sessionId || note.value)
            return;
        const memory = await bindNote(scope, session, saved.id);
        if (active && current() && lab.state.sessionId === session)
            emit('replace', memory);
    }
    catch (problem) {
        if (active && current())
            failure.value = (problem as Error).message;
    }
    finally {
        preparing.value = false;
    }
}
async function bindPending() {
    const session = props.session, draft = pending.value, current = pendingSelection;
    if (!draft || !current?.() || !session || !props.state || props.state.note || preparing.value)
        return;
    preparing.value = true;
    failure.value = '';
    try {
        if (sheet.value && !(await sheet.value.flush()))
            throw new Error('请先处理当前笔记的保存提示。');
        if (!active || !current() || lab.state.sessionId !== session || props.state?.note)
            return;
        const memory = await bindNote(props.scope, session, draft.id);
        if (active && current() && lab.state.sessionId === session) {
            pending.value = null;
            emit('replace', memory);
        }
    }
    catch (problem) {
        if (active && current())
            failure.value = (problem as Error).message;
    }
    finally {
        preparing.value = false;
    }
}
watch(() => [props.session, props.state, props.error, props.scope.owner, pending.value] as const, () => {
    if (!pending.value)
        return;
    if (!pendingSelection?.() || props.state?.note) {
        pending.value = null;
        pendingSelection = undefined;
        return;
    }
    if (!props.error && props.session && props.state)
        void bindPending();
}, { flush: 'pre' });
watch(() => [props.session, note.value?.id ?? pending.value?.id ?? ''] as const, (next, previous) => {
    const [nextSession] = next;
    const [previousSession, previousNoteId] = previous;
    if (!previousSession || !previousNoteId || previousSession === nextSession)
        return;
    const oldSheet = sheet.value;
    void (async () => {
        if (oldSheet && !(await oldSheet.flush().catch(() => false)))
            return;
        await discardBlankNote(previousNoteId, nextSession);
    })();
}, { flush: 'pre' });
async function afterWrite() {
    await sheet.value?.reload();
    emit('refresh');
}
</script>

<template>
  <section class="session-memory" aria-label="会话笔记">
    <p v-if="failure || error" role="alert"
      >{{ failure || error }}
      <button type="button" @click="choosing ? choose() : emit('refresh')">重试</button>
    </p>
    <div v-if="choosing" class="picker">
      <header>
        <strong>选择已有笔记</strong>
        <button type="button" :disabled="busy" @click="choosing = false">返回</button>
      </header>
      <input
        v-model="query"
        type="search"
        placeholder="搜索笔记标题、正文或标签"
        maxlength="120"
        @input="searchChanged"
        aria-label="查找笔记"
      />
      <p v-if="loading">正在读取笔记…</p>
      <p v-else-if="!notes.length"
        >没有匹配的笔记。<RouterLink to="/notes">前往学习笔记</RouterLink></p
      >
      <button
        v-for="entry in notes"
        :key="entry.id"
        type="button"
        class="choice"
        :disabled="busy || entry.id === note?.id"
        @click="bind(entry.id)"
      >
        <strong>{{ entry.title || '未命名笔记' }}</strong>
        <span>{{ entry.preview }}</span>
      </button>
    </div>
    <div v-else-if="props.memoryLoading && !shown" class="unlinked">
      <strong>学习笔记</strong>
      <p>正在读取会话笔记…</p>
    </div>
    <div v-else-if="preparing && !shown" class="unlinked">
      <strong>学习笔记</strong>
      <p>正在创建空白笔记…</p>
    </div>
    <div v-else-if="!shown && !error" class="unlinked">
      <strong class="unlinked-title"
        ><span class="unlinked-mark" aria-hidden="true"><UiIcon name="book-open" /></span
        >学习笔记</strong
      >
      <div class="unlinked-actions">
        <button type="button" class="note-action" @click="choose">
          <UiIcon name="search" class="note-action-icon" aria-hidden="true" />
          <span>选择已有笔记</span>
        </button>
        <button type="button" class="note-action note-action-primary" :disabled="preparing" @click="provisionBlank">
          <UiIcon name="plus" class="note-action-icon" aria-hidden="true" />
          <span>新建空白笔记</span>
        </button>
        <RouterLink to="/notes" class="note-action note-action-link">
          <UiIcon name="book-open" class="note-action-icon" aria-hidden="true" />
          <span>前往学习笔记</span>
          <UiIcon name="arrow-up-right" class="note-action-tail" aria-hidden="true" />
        </RouterLink>
      </div>
    </div>
    <template v-if="shown">
      <div v-show="!choosing" class="linked">
        <NoteSheet
          ref="sheet"
          :key="shown.id"
          :scope="scope"
          :id="shown.id"
          :fresh="false"
          :sessions="lab.state.sessions"
          :session="session ?? undefined"
          @list="$router.push({ name: 'notes' })"
          @quote="emit('quote', $event)"
          @editing="editing = $event"
          @refresh="emit('refresh')"
        >
          <template v-if="session" #session-actions>
            <button type="button" :disabled="busy" @click="choose">切换</button>
            <button type="button" :disabled="busy" @click="bind(null)">解除关联</button>
          </template>
        </NoteSheet>
        <NoteSuggestions v-if="state?.suggestions?.length && note" :key="'suggestions-' + note.id"
          :scope="scope" :note-id="note.id" :items="state.suggestions" :editing="editing"
          @refresh="emit('refresh')" @saved="afterWrite" />
      </div>
    </template>
  </section>
</template>

<style scoped>
.linked,
.picker,
.unlinked {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 12px;
  min-width: 0;
  font-size: var(--dsw-text-sm);
  line-height: 1.55;
  overflow-wrap: anywhere;
}
.session-memory {
  display: flex;
  flex-direction: column;
  height: 100%;
  gap: 12px;
  font-size: var(--dsw-text-sm);
}
.linked {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.unlinked {
  justify-items: stretch;
  align-content: start;
  padding: 14px 6px;
  gap: 14px;
}
.unlinked-title {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--dsw-alias-text-primary);
  font-size: var(--dsw-text-sm);
}
.unlinked-mark {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  flex: none;
  border-radius: 7px;
  background: var(--dsw-selection-surface);
  color: var(--dsw-feedback-info-text);
}
.unlinked-mark :deep(svg) {
  width: 15px;
  height: 15px;
}
.unlinked-actions {
  display: grid;
  gap: 8px;
  width: 100%;
}
.unlinked .note-action {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  min-height: 38px;
  box-sizing: border-box;
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 9px;
  padding: 0 12px;
  background: var(--dsw-alias-bg-layer-1);
  color: var(--dsw-alias-text-primary);
  font: inherit;
  font-size: var(--dsw-text-sm);
  text-align: left;
  text-decoration: none;
  cursor: pointer;
  transition:
    background 0.14s ease,
    border-color 0.14s ease,
    color 0.14s ease;
}
.unlinked .note-action:hover {
  border-color: color-mix(in srgb, var(--dsw-alias-border-l2), var(--dsw-feedback-info-text) 22%);
  background: var(--dsw-alias-bg-skeleton);
}
.unlinked .note-action-primary {
  border-color: #d7e3fb;
  background: var(--dsw-action-fill);
  color: var(--dsw-action-ink);
}
.unlinked .note-action-primary:hover {
  border-color: #c6d8f7;
  background: var(--dsw-action-hover);
}
.unlinked .note-action-link {
  border-color: transparent;
  background: transparent;
  color: var(--dsw-feedback-info-text);
}
.unlinked .note-action-link:hover {
  border-color: transparent;
  background: var(--dsw-selection-surface);
}
.note-action-icon,
.note-action-tail {
  width: 16px;
  height: 16px;
  flex: none;
}
.note-action-icon {
  opacity: 0.9;
}
.note-action-tail {
  width: 14px;
  height: 14px;
  margin-left: auto;
  opacity: 0.65;
}
.unlinked .note-action:focus-visible {
  outline: 2px solid var(--dsw-feedback-info-text);
  outline-offset: 2px;
}
header {
  display: flex;
  align-items: center;
  gap: 8px;
}
header strong {
  flex: 1;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.linked > .notes-sheet {
  flex: 1;
  min-height: 0;
}
.picker button,
.unlinked button,
.session-memory > p button,
.picker a,
.unlinked a {
  color: var(--dsw-feedback-info-text);
  font: inherit;
  cursor: pointer;
}
.picker button,
.unlinked button,
.session-memory > p button {
  border: 0;
  background: transparent;
  padding: 3px 6px;
  border-radius: 6px;
}
.picker button:hover,
.unlinked button:hover,
.session-memory > p button:hover {
  background: var(--dsw-selection-surface);
}
.picker button:disabled,
.unlinked button:disabled {
  opacity: 0.55;
  cursor: default;
}
.primary,
.choice,
input[type='search'] {
  border: 1px solid var(--dsw-alias-border-l2);
  padding: 7px 10px;
  border-radius: 8px;
  background: var(--dsw-alias-bg-layer-1);
}
.primary {
  background: var(--dsw-alias-button-primary-fill);
  color: var(--dsw-alias-text-inverted);
}
.choice {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  text-align: left;
  gap: 4px;
}
.choice span,
p {
  margin: 0;
  color: var(--dsw-alias-text-secondary);
}
.choice span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
