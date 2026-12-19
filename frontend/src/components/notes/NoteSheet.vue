<script setup lang="ts">import type { JSONContent } from '@tiptap/core';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue';
import NoteVersions from '@/components/notes/NoteVersions.vue';
import NoteEditor from '@/components/notes/NoteEditor.vue';
import OutlineRail from '@/components/chat/OutlineRail.vue';
import UiIcon from '@/components/common/UiIcon.vue';
import { frontendConfig } from '@/config';
import type { NoteHeading } from '@/notes/editor';
import { blankNote } from '@/notes/templates';
import { moveNote, NoteRequestError, noteImageUrl, readNote, subscribeNotes, type PreviousNote, uploadNoteImage, writeNote, type Note, type NoteContent, type NoteReference, type NoteScope, type NoteRevisionAssist, type NoteQuote, type SelectionEdit, } from '@/services/notes';
import type { SessionSummary } from '@/types';
import { clearNoteDraft, noteDraftKey, persistNoteDraft, readNoteDrafts, type StoredDraft, } from '@/utils/note-drafts';
const props = defineProps<{
    scope: NoteScope;
    id: string;
    fresh: boolean;
    sessions: SessionSummary[];
    session?: string;
    paragraph?: number;
}>();
const emit = defineEmits<{
    list: [
    ];
    refresh: [
    ];
    quote: [
        value: NoteQuote
    ];
    editing: [
        dirty: boolean
    ];
}>();
const note = shallowRef<Note | null>(null);
const content = shallowRef<NoteContent>({
    title: '',
    body: blankNote(),
    tags: [],
    pinned: false,
    references: [],
});
const loading = ref(true);
const loadError = ref('');
const generation = ref(0);
const dirty = ref(false);
const saving = ref(false);
const moving = ref(false);
const saveError = ref('');
const draftWarning = ref(false);
const restored = ref(false);
const conflict = ref<Note | null>(null);
const conflicted = ref(false);
const tagInput = ref('');
const editorPanel = ref<InstanceType<typeof NoteEditor> | null>(null);
const scroller = ref<HTMLElement | null>(null);
const headings = shallowRef<NoteHeading[]>([]);
const activeHeading = ref(0);
const outlineItems = computed(() => headings.value.map(({ text, level }) => ({ label: text, level })));
const cited = computed(() => {
    const ids = new Set<string>();
    function visit(node: JSONContent) {
        if (node.type === 'noteCitation' && typeof node.attrs?.sessionId === 'string')
            ids.add(node.attrs.sessionId);
        node.content?.forEach(visit);
    }
    visit(content.value.body);
    return ids;
});
const deleted = computed(() => !!note.value?.deleted);
const revision = ref(0);
const status = computed(() => {
    if (saving.value)
        return '保存中…';
    if (saveError.value)
        return '保存失败';
    if (dirty.value)
        return draftWarning.value ? '尚未保存' : '本地草稿';
    return note.value ? '已保存' : '新笔记';
});
const displayTitle = computed(() => content.value.title.trim() || '未命名笔记');
let mounted = true;
let own: StoredDraft | null = null;
let recovered: StoredDraft | null = null;
let stamp = 0;
let timer: number | undefined;
let inFlight: Promise<boolean> | null = null;
let pendingEdit: SelectionEdit | undefined;
const draftKey = noteDraftKey(props.scope, props.id);
const titleSelection = ref('');
const assist = computed<NoteRevisionAssist | undefined>(() => props.session ? quote : undefined);
watch(dirty, (value) => emit('editing', value), { flush: 'sync' });
function selectTitle(event: Event) {
    const input = event.target as HTMLTextAreaElement;
    titleSelection.value = input.value.slice(input.selectionStart, input.selectionEnd);
}
async function quote(text: string) {
    const session = props.session, selectedAt = stamp;
    if (!session || !text.trim() || !(await save()) || !mounted || session !== props.session ||
        dirty.value || selectedAt !== stamp || conflicted.value || deleted.value)
        return;
    titleSelection.value = '';
    emit('quote', { noteId: props.id, session, title: displayTitle.value, revision: revision.value, text });
}
watch([editorPanel, () => props.paragraph], async ([panel, paragraph]) => {
    if (panel && paragraph !== undefined) {
        await nextTick();
        panel.revealParagraph(paragraph);
    }
}, { flush: 'post' });
async function flush() {
    return (await save()) && !dirty.value;
}
defineExpose({
    flush,
    trash: () => changeTrash(true),
    reload: refreshRemote,
});
function message(error: unknown, fallback: string) {
    return error instanceof Error && !(error instanceof TypeError) ? error.message : fallback;
}
function useRemote(record: Note) {
    note.value = record;
    revision.value = record.revision;
    content.value = {
        title: record.title,
        body: record.body,
        tags: record.tags,
        pinned: record.pinned,
        references: record.references ?? [],
    };
    generation.value += 1;
}
async function restoreVersion(record: PreviousNote, expected: number) {
    if (!mounted || revision.value !== expected || dirty.value || saving.value || deleted.value || conflicted.value)
        return false;
    const refs = [...content.value.references];
    for (const ref of record.references) {
        if (refs.some(r => r.sessionId === ref.sessionId && r.number === ref.number))
            continue;
        if (refs.some(r => r.number === ref.number || r.sessionId === ref.sessionId))
            throw new Error('旧版引用编号与当前笔记冲突，已保留当前正文。');
        refs.push(ref);
    }
    const saved = await writeNote(props.scope, props.id, expected, {
        ...content.value, body: record.body, title: record.title, references: refs,
    });
    if (!mounted || dirty.value || revision.value > saved.revision)
        return false;
    useRemote(saved);
    emit('refresh');
    return true;
}
async function refreshRemote() {
    if (!mounted || loading.value || !note.value || moving.value)
        return;
    const remote = await readNote(props.scope, props.id).catch(() => null);
    if (!remote || !mounted || remote.revision <= revision.value)
        return;
    if (dirty.value || saving.value || conflicted.value || editorPanel.value?.uploading()) {
        conflict.value = remote;
        conflicted.value = true;
        saveError.value = '其他窗口已更新笔记。当前草稿已保留，请核对版本。';
        return;
    }
    useRemote(remote);
}
const unsubscribe = subscribeNotes(props.scope, change => {
    if (change.id === props.id && change.revision && change.revision > revision.value)
        void refreshRemote();
});
async function init() {
    loading.value = true;
    loadError.value = '';
    const local = readNoteDrafts(props.scope, props.id)[0];
    try {
        useRemote(await readNote(props.scope, props.id));
    }
    catch (error) {
        if (!local &&
            !(props.fresh &&
                (error instanceof TypeError || (error instanceof NoteRequestError && error.status === 404)))) {
            loadError.value = message(error, '暂时无法打开笔记，请重试。');
        }
    }
    finally {
        loading.value = false;
    }
    if (local) {
        recovered = local;
        pendingEdit = local.value.selectionEdit;
        content.value = { ...local.value.content, references: local.value.content.references ?? [] };
        dirty.value = true;
        restored.value = true;
        stamp += 1;
        conflicted.value = !!note.value && local.value.revision !== revision.value;
        conflict.value = conflicted.value ? note.value : null;
        if (conflicted.value)
            saveError.value = '这篇笔记已有更新，当前草稿已保留。';
        revision.value = local.value.revision;
        generation.value += 1;
    }
    if (!note.value && !restored.value && !loadError.value) {
        await nextTick();
        if (window.matchMedia('(pointer: fine)').matches)
            editorPanel.value?.focus();
    }
}
function storeDraft() {
    if (!dirty.value)
        return;
    const written = persistNoteDraft(draftKey, {
        id: props.id,
        revision: revision.value,
        content: content.value,
        selectionEdit: pendingEdit,
        updatedAt: Date.now(),
    });
    if (written)
        own = written;
    draftWarning.value = !written;
}
function schedule() {
    window.clearTimeout(timer);
    if (mounted && !conflicted.value && !deleted.value) {
        timer = window.setTimeout(() => void save(), frontendConfig.notes.autosaveMs);
    }
}
function change(patch: Partial<NoteContent>) {
    if (deleted.value)
        return;
    if (patch.body)
        pendingEdit = undefined;
    content.value = { ...content.value, ...patch };
    stamp += 1;
    dirty.value = true;
    if (!conflicted.value)
        saveError.value = '';
    storeDraft();
    if (!inFlight)
        schedule();
}
function updateTitle(event: Event) {
    const field = event.target as HTMLTextAreaElement;
    const title = field.value.replace(/[\r\n]+/g, ' ');
    if (field.value !== title)
        field.value = title;
    change({ title });
}
function focusBody(event: KeyboardEvent) {
    if (event.isComposing)
        return;
    event.preventDefault();
    editorPanel.value?.focus();
}
function updateOutline(items: NoteHeading[]) {
    headings.value = items;
    if (activeHeading.value >= items.length)
        activeHeading.value = 0;
    void nextTick(syncOutline);
}
function syncOutline() {
    if (!props.session && scroller.value && editorPanel.value && headings.value.length)
        activeHeading.value = editorPanel.value.activeHeading(scroller.value);
}
function jumpToHeading(index: number) {
    const heading = headings.value[index];
    if (!heading)
        return;
    activeHeading.value = index;
    editorPanel.value?.jumpToHeading(heading.index);
}
function resolveReference(sessionId: string): NoteReference | undefined {
    const references = content.value.references;
    const existing = references.find((reference) => reference.sessionId === sessionId);
    if (existing)
        return existing;
    if (references.length >= frontendConfig.notes.maxReferences)
        return;
    const session = props.sessions.find(({ id }) => id === sessionId);
    if (!session)
        return;
    const number = Math.max(0, ...references.map((reference) => reference.number)) + 1;
    return { sessionId, number, title: session.title };
}
function addReference(sessionId: string) {
    const reference = resolveReference(sessionId);
    if (reference && !content.value.references.includes(reference))
        change({ references: [...content.value.references, reference] });
}
function changeBody(body: JSONContent, reference?: NoteReference) {
    const references = content.value.references;
    change({
        body,
        references: reference && !references.includes(reference) ? [...references, reference] : references,
    });
}
function removeReference(reference: NoteReference) {
    if (cited.value.has(reference.sessionId))
        return;
    change({
        references: content.value.references.filter((item) => item.sessionId !== reference.sessionId),
    });
}
async function markConflict(error: NoteRequestError) {
    conflicted.value = true;
    conflict.value = await readNote(props.scope, props.id).catch(() => null);
    saveError.value = error.message;
}
function save(ensure = false): Promise<boolean> {
    window.clearTimeout(timer);
    if (inFlight)
        return inFlight;
    if (conflicted.value || deleted.value)
        return Promise.resolve(false);
    if (!dirty.value && (!ensure || revision.value > 0))
        return Promise.resolve(true);
    const started = stamp;
    const snapshot = content.value;
    const stored = own;
    saving.value = true;
    saveError.value = '';
    inFlight = (async () => {
        try {
            const updated = await writeNote(props.scope, props.id, revision.value, snapshot, pendingEdit);
            pendingEdit = undefined;
            note.value = updated;
            revision.value = updated.revision;
            clearNoteDraft(recovered);
            recovered = null;
            if (started === stamp) {
                content.value = { ...content.value, references: updated.references ?? snapshot.references };
                clearNoteDraft(own ?? stored);
                own = null;
                dirty.value = false;
                draftWarning.value = false;
                restored.value = false;
            }
            else {
                storeDraft();
                schedule();
            }
            emit('refresh');
            return true;
        }
        catch (error) {
            if (error instanceof NoteRequestError &&
                ['note_conflict', 'note_trashed'].includes(error.code ?? '')) {
                await markConflict(error);
            }
            else {
                saveError.value = message(error, '暂时无法连接，草稿会留在这台设备。');
            }
            storeDraft();
            return false;
        }
        finally {
            saving.value = false;
            inFlight = null;
        }
    })();
    return inFlight;
}
async function upload(file: File, id: string) {
    if (revision.value === 0 && !(await save(true))) {
        throw new Error(saveError.value || '请先保存笔记，再重试上传。');
    }
    await uploadNoteImage(props.scope, props.id, id, file);
}
async function changeTrash(trash: boolean) {
    if (moving.value)
        return;
    moving.value = true;
    try {
        if (trash && (dirty.value || inFlight) && (!(await save()) || dirty.value))
            return;
        if (trash && (!mounted || !note.value || conflicted.value))
            return;
        const expected = note.value?.revision ?? revision.value;
        const remote = await moveNote(props.scope, props.id, expected, trash);
        if (!mounted)
            return;
        if (trash) {
            emit('refresh');
            emit('list');
        }
        else {
            if (dirty.value) {
                note.value = remote;
                conflict.value = remote;
                conflicted.value = true;
                saveError.value = '笔记已恢复，可以继续处理本地草稿。';
            }
            else {
                useRemote(remote);
            }
            emit('refresh');
        }
    }
    catch (error) {
        saveError.value = message(error, '操作失败，请稍后重试。');
        if (error instanceof NoteRequestError && error.code === 'note_conflict')
            await markConflict(error);
    }
    finally {
        moving.value = false;
    }
}
async function replaceWithDraft() {
    if (!conflict.value || conflict.value.deleted)
        return;
    pendingEdit = undefined;
    revision.value = conflict.value.revision;
    conflicted.value = false;
    conflict.value = null;
    storeDraft();
    await save();
}
function useSavedVersion() {
    if (!conflict.value)
        return;
    pendingEdit = undefined;
    clearNoteDraft(own);
    clearNoteDraft(recovered);
    own = null;
    recovered = null;
    useRemote(conflict.value);
    dirty.value = false;
    conflicted.value = false;
    conflict.value = null;
    saveError.value = '';
    restored.value = false;
    draftWarning.value = false;
}
function addTag() {
    const tag = tagInput.value.trim();
    if (tag &&
        content.value.tags.length < 12 &&
        !content.value.tags.some((item) => item.toLowerCase() === tag.toLowerCase())) {
        change({ tags: [...content.value.tags, tag] });
    }
    tagInput.value = '';
}
async function backToList() {
    storeDraft();
    if (dirty.value && !conflicted.value)
        await save();
    emit('list');
}
function online() {
    if (conflicted.value && !conflict.value)
        void checkConflictVersion();
    else if (dirty.value && !conflicted.value)
        schedule();
}
async function checkConflictVersion() {
    conflict.value = await readNote(props.scope, props.id).catch(() => null);
}
onMounted(() => {
    window.addEventListener('pagehide', storeDraft);
    window.addEventListener('online', online);
    void init();
});
onBeforeUnmount(() => {
    mounted = false;
    unsubscribe?.();
    window.removeEventListener('pagehide', storeDraft);
    window.removeEventListener('online', online);
    window.clearTimeout(timer);
    storeDraft();
    if (dirty.value && navigator.onLine && !conflicted.value)
        void save();
});
</script>

<template>
  <section class="notes-sheet" :class="{ 'is-in-session': session }" aria-label="笔记内容">
    <header class="note-sheet-header">
      <button v-if="!session" type="button" class="note-button note-back" @click="backToList">
        <UiIcon name="arrow-left" /><span>笔记列表</span>
      </button>
      <RouterLink v-else :to="{ name: 'notes', params: { noteId: id } }" class="note-button"
        >完整笔记</RouterLink
      >
      <div class="note-sheet-actions">
        <div v-if="session" class="session-actions"><slot name="session-actions" /></div>
        <template v-if="!loading && !loadError">
          <span v-if="!deleted" class="note-save-status" aria-live="polite">{{ status }}</span>
          <button
            v-if="deleted"
            type="button"
            class="note-button note-primary"
            :disabled="moving"
            @click="changeTrash(false)"
            >恢复笔记</button
          >
          <button
            v-else-if="!session"
            type="button"
            class="note-button"
            :aria-pressed="content.pinned"
            @click="change({ pinned: !content.pinned })"
            >{{ content.pinned ? '取消置顶' : '置顶' }}</button
          >
          <NoteVersions
            v-if="!session && !deleted"
            :scope="scope"
            :id="id"
            :content="content"
            :editor="scroller"
            :revision="revision"
            :flush="flush"
            :restore="restoreVersion"
          />
        </template>
      </div>
    </header>
    <div class="note-sheet-body" :class="{ 'with-outline': !session && headings.length }">
      <OutlineRail
        v-if="!session && !loading && !loadError"
        :items="outlineItems"
        :active="activeHeading"
        label="笔记目录"
        tick-role="note-heading-jump"
        preview-role="note-heading-preview"
        current="location"
        @jump="jumpToHeading"
      >
        <template #preview="{ index }">
          <template v-if="headings[index]">
            <span class="outline-count">第 {{ index + 1 }} / {{ headings.length }} 节</span>
            <strong>{{ headings[index].text }}</strong>
            <p v-if="headings[index].detail">{{ headings[index].detail }}</p>
          </template>
        </template>
      </OutlineRail>
      <div ref="scroller" class="note-sheet-scroll" @scroll.passive="syncOutline">
        <div v-if="loading" class="note-sheet-message" role="status">正在打开笔记…</div>
        <div v-else-if="loadError" class="note-sheet-message" role="alert">
          <p>{{ loadError }}</p>
          <button type="button" class="note-button" @click="init">重试</button>
        </div>
        <article v-else class="note-paper" :class="{ 'panel-card': session }">
          <textarea
            v-if="!deleted"
            :value="content.title"
            rows="1"
            maxlength="120"
            aria-label="笔记标题"
            placeholder="未命名笔记"
            class="note-title-input"
            @input="updateTitle"
            @select="selectTitle"
            @blur="titleSelection = ''"
            @keydown.enter="focusBody"
          ></textarea>
          <h1 v-else class="note-reading-title">{{ displayTitle }}</h1>
          <button v-if="session && titleSelection.trim()" type="button" class="note-button"
            @mousedown.prevent @click="quote(titleSelection)">提出修改</button>
          <div class="note-paper-meta">
            <time v-if="note" :datetime="new Date(note.updatedAt).toISOString()">{{
              new Date(note.updatedAt).toLocaleString('zh-CN', {
                dateStyle: 'medium',
                timeStyle: 'short',
              })
            }}</time>
            <div v-if="content.tags.length" class="note-paper-tags" aria-label="笔记标签">
              <span v-for="tag in content.tags" :key="tag" class="note-tag">
                <span class="note-tag-text" :title="tag">{{ tag }}</span>
                <button
                  v-if="!deleted"
                  type="button"
                  :aria-label="'移除标签 ' + tag"
                  @click="change({ tags: content.tags.filter((item) => item !== tag) })"
                  >×</button
                >
              </span>
            </div>
            <form
              v-if="!deleted && content.tags.length < 12"
              class="note-tag-form"
              @submit.prevent="addTag"
            >
              <input
                v-model="tagInput"
                maxlength="24"
                aria-label="新标签"
                placeholder="添加标签"
                autocomplete="off"
              />
              <button v-if="tagInput.trim()" type="submit" aria-label="保存标签">添加</button>
            </form>
          </div>
          <aside
            v-if="restored || draftWarning || saveError || deleted"
            class="note-save-notice"
            aria-live="polite"
          >
            <p v-if="deleted">这篇笔记在回收站。</p>
            <p v-if="restored">已打开这台设备上未同步的草稿。</p>
            <p v-if="saveError">{{ saveError }}</p>
            <p v-if="draftWarning">浏览器存储暂时不可用。请保持页面打开，或复制正文备份。</p>
            <div v-if="conflict" class="note-conflict">
              <p>服务器上的版本 · {{ conflict.title || '未命名笔记' }}</p>
              <p v-if="conflict.preview">{{ conflict.preview }}</p>
              <button
                v-if="!conflict.deleted"
                type="button"
                class="note-button"
                @click="replaceWithDraft"
                >用当前草稿更新</button
              >
              <button type="button" class="note-button" @click="useSavedVersion"
                >放弃草稿并载入已保存版</button
              >
            </div>
            <button
              v-else-if="conflicted"
              type="button"
              class="note-button"
              @click="checkConflictVersion"
              >重新检查版本</button
            >
            <button
              v-else-if="saveError && !deleted && !conflicted"
              type="button"
              class="note-button"
              @click="save()"
              >重试保存</button
            >
          </aside>

          <NoteEditor
            ref="editorPanel"
            :assist="assist"
            :note-id="id"
            :title="displayTitle"
            :session="session"
            :body="content.body"
            :generation="generation"
            :editable="!deleted"
            :references="content.references"
            :sessions="sessions"
            :cited="cited"
            :resolve-reference="resolveReference"
            :image-url="(imageId) => noteImageUrl(scope, id, imageId)"
            :upload-image="upload"
            @change="changeBody"
            @associate="addReference"
            @remove-reference="removeReference"
            @outline="updateOutline"
          />
        </article>
      </div>
    </div>
  </section>
</template>

<style scoped>
.notes-sheet {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  min-width: 0;
  min-height: 0;
  background: var(--dsw-alias-bg-layer-1);
  container: note-sheet / inline-size;
}
.note-sheet-header {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 6px;
  padding: 9px clamp(8px, 2vw, 26px);
  align-items: center;
  border-bottom: 1px solid var(--dsw-alias-border-l2);
}
.note-sheet-actions,
.session-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  align-items: center;
}
.note-button,
.session-actions :slotted(button) {
  display: inline-flex;
  min-height: 35px;
  align-items: center;
  justify-content: center;
  gap: 5px;
  border: 1px solid transparent;
  border-radius: 8px;
  padding: 4px 8px;
  color: inherit;
  background: transparent;
  font: inherit;
  font-size: var(--dsw-text-sm);
  text-decoration: none;
  cursor: pointer;
}
.note-button:hover,
.session-actions :slotted(button:hover:not(:disabled)) {
  background: color-mix(in srgb, currentColor 8%, transparent);
}
.note-button:disabled,
.session-actions :slotted(button:disabled) {
  opacity: 0.45;
  cursor: default;
}
.note-button svg {
  width: 16px;
  height: 16px;
}
.note-primary {
  border-color: var(--dsw-alias-border-l2);
}
.note-save-status {
  font-size: 0.8rem;
  opacity: 0.67;
  padding-inline: 5px;
}
.note-sheet-body {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows: minmax(0, 1fr);
  position: relative;
  min-width: 0;
  min-height: 0;
}
.note-sheet-scroll {
  container-type: size;
  overflow: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
}
.with-outline .note-sheet-scroll {
  padding-inline-start: 33px;
}
.note-paper {
  max-width: 840px;
  margin: 0 auto;
  padding: clamp(14px, 5cqi, 48px);
}
.note-title-input,
.note-reading-title {
  display: block;
  width: 100%;
  color: inherit;
  background: transparent;
  border: 0;
  margin: 0 0 8px;
  padding: 0;
  font-family: inherit;
  font-size: clamp(1.16rem, 5cqi, 2.6rem);
  font-weight: 720;
  letter-spacing: -0.02em;
  line-height: 1.3;
  overflow-wrap: anywhere;
}
.note-title-input:focus {
  outline: none;
}
.note-title-input {
  field-sizing: content;
  min-height: 1.3em;
  resize: none;
}
.note-title-input::placeholder {
  opacity: 0.58;
}
.note-paper-meta {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 0 0 14px;
  font-size: 0.8rem;
}
.note-paper-meta:empty {
  display: none;
}
.note-paper-meta time {
  flex: none;
  opacity: 0.65;
}
.note-paper-tags {
  display: flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
  overflow-x: auto;
  scrollbar-width: thin;
}
.note-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: none;
  max-width: 100%;
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 99px;
  padding: 2px 6px;
}
.note-tag-text {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.note-tag button,
.note-tag-form button {
  color: inherit;
  cursor: pointer;
  background: transparent;
  border: 0;
}
.note-tag-form {
  display: flex;
  flex: none;
  gap: 3px;
}
.note-tag-form input {
  border: 1px solid transparent;
  background: transparent;
  color: inherit;
  border-radius: 6px;
  width: 94px;
  padding: 3px 6px;
}
.note-tag-form input:focus {
  border-color: var(--dsw-alias-border-l2);
  outline: none;
}
.note-sheet-message {
  padding: 32px;
}
.note-save-notice {
  margin: 0 0 12px;
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 8px;
  padding: 6px 10px;
}
.note-save-notice p {
  margin: 3px 0;
}
.note-conflict p {
  overflow-wrap: anywhere;
}
@container note-sheet (max-width: 480px) {
  .note-sheet-header {
    gap: 2px;
    padding: 6px 7px;
  }
  .note-sheet-actions,
  .session-actions {
    gap: 2px;
  }
  .note-paper {
    padding-inline: 12px;
  }
  .with-outline .note-sheet-scroll {
    padding-inline-start: 28px;
  }
  .note-paper-meta {
    flex-wrap: wrap;
    row-gap: 4px;
  }
  .note-paper-meta time {
    flex-basis: 100%;
  }
  .note-paper-tags {
    flex: 1;
  }
}
@container note-sheet (max-width: 320px) {
  .note-button,
  .session-actions :slotted(button) {
    padding-inline: 5px;
  }
  .note-save-status {
    padding-inline: 2px;
  }
}
.notes-sheet.is-in-session {
  background: transparent;
}
.is-in-session .note-sheet-header {
  padding: 3px 4px;
  border-bottom: 0;
}
.is-in-session .note-sheet-scroll {
  padding: 6px 4px 14px;
}
.is-in-session .note-paper {
  padding: clamp(12px, 3.4cqi, 26px);
}
.is-in-session .note-title-input,
.is-in-session .note-reading-title {
  font-size: clamp(1.16rem, 4cqi, 1.65rem);
}
.notes-sheet.is-in-session :deep(.note-document) {
  color: var(--dsw-alias-text-primary);
  font-size: 0.84375rem;
  line-height: 1.8;
}
.notes-sheet.is-in-session :deep(.note-document :is(h1, h2, h3)) {
  font-weight: 650;
}
.notes-sheet.is-in-session :deep(.note-document h1) {
  font-size: 1.38em;
}
.notes-sheet.is-in-session :deep(.note-document h2) {
  font-size: 1.22em;
}
.notes-sheet.is-in-session :deep(.note-document h3) {
  font-size: 1.08em;
}
.notes-sheet.is-in-session :deep(.note-document :is(ol, ul):not([data-type='taskList'])) {
  padding-inline-start: 20px;
}
.notes-sheet.is-in-session :deep(.note-document table) {
  font-size: var(--dsw-text-row);
  line-height: 20px;
}
.notes-sheet.is-in-session :deep(.note-document :is(th, td)) {
  padding: 6px 10px;
}
.notes-sheet.is-in-session :deep(.note-document :not(pre) > code) {
  padding: 1px 4px;
  border-radius: var(--dsw-radius-xs);
  background: var(--dsw-alias-bg-skeleton);
  font-size: var(--dsw-text-row);
}
.notes-sheet.is-in-session :deep(.note-document pre) {
  padding: 10px 12px;
}
</style>
