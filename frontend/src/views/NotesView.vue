<script setup lang="ts">import type { JSONContent } from '@tiptap/core';
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import ConfirmDialog from '@/components/common/ConfirmDialog.vue';
import NoteSheet from '@/components/notes/NoteSheet.vue';
import UiIcon from '@/components/common/UiIcon.vue';
import { useLab } from '@/composables/useLab';
import { frontendConfig } from '@/config';
import { listNotes, moveNote, purgeTrash, noteImageUrl, subscribeNotes, type NoteScope, type NoteSummary } from '@/services/notes';
import { ApiBase } from '@/utils/api-base';
import { newNoteId, readNoteDrafts, type StoredDraft } from '@/utils/note-drafts';
import { trashPanelMessage } from '@/utils/notes-trash';
const route = useRoute();
const router = useRouter();
const lab = useLab();
const scope = computed<NoteScope>(() => ({ owner: lab.state.user, backend: ApiBase.get() }));
const noteId = computed(() => {
    const value = route.params.noteId;
    return typeof value === 'string' && /^[a-f0-9-]{36}$/.test(value) ? value : '';
});
const showLibrary = computed(() => !noteId.value);
const query = ref('');
const activeTag = ref('');
const trash = ref(false);
const sheet = ref<InstanceType<typeof NoteSheet>>();
type DeleteRequest = {
    mode: 'move' | 'delete' | 'clear';
    notes: NoteSummary[];
};
const deleteTarget = shallowRef<DeleteRequest | null>(null);
const deletePrompt = computed(() => {
    const target = deleteTarget.value;
    if (!target)
        return { title: '', message: '', confirm: '' };
    const name = '「' + (target.notes[0]?.title || '未命名笔记') + '」';
    if (target.mode === 'move')
        return {
            title: '移到回收站', message: '将' + name + '移到回收站？之后可以恢复。', confirm: '移到回收站',
        };
    const all = target.mode === 'clear';
    return {
        title: all ? '清空回收站' : '删除笔记',
        message: (all ? '将永久删除回收站内全部 ' + target.notes.length + ' 篇笔记，包括筛选外的笔记。' : '将永久删除' + name + '。') +
            '笔记中的图片和历史版本也会删除，此操作无法恢复。',
        confirm: all ? '清空回收站' : '删除',
    };
});
const deleting = ref(false);
const loading = ref(true);
const error = ref('');
const results = shallowRef<NoteSummary[]>([]);
const drafts = shallowRef<StoredDraft[]>([]);
const width = ref(window.innerWidth);
const viewportHeight = ref<number>();
const compact = computed(() => width.value <= frontendConfig.notes.compactWidth);
const listScope = computed(() => scope.value.backend + '\n' + scope.value.owner);
let timer: number | undefined;
let request: AbortController | null = null;
function updateDrafts() {
    drafts.value = scope.value.owner ? readNoteDrafts(scope.value) : [];
}
function resize() {
    width.value = window.innerWidth;
    const height = window.visualViewport?.height;
    viewportHeight.value =
        height && height + 48 < window.innerHeight ? Math.floor(height) : undefined;
}
function innerText(node: JSONContent): string {
    return [node.text || '', ...(node.content || []).map(innerText)].filter(Boolean).join(' ');
}
const entries = computed(() => {
    const current = new Map(results.value.map((note) => [note.id, { ...note, local: false }]));
    if (!trash.value) {
        const search = query.value.trim().toLocaleLowerCase();
        const seen = new Set<string>();
        for (const { value } of drafts.value) {
            if (seen.has(value.id))
                continue;
            seen.add(value.id);
            const remote = current.get(value.id);
            const { content, updatedAt, id, revision } = value;
            const text = innerText(content.body);
            if (search &&
                ![content.title, text, ...content.tags].join(' ').toLocaleLowerCase().includes(search)) {
                current.delete(id);
                continue;
            }
            current.set(id, {
                id,
                title: content.title,
                tags: content.tags,
                pinned: content.pinned,
                preview: text.slice(0, 180),
                thumbnail: remote?.thumbnail ?? null,
                updatedAt,
                revision,
                deleted: false,
                local: true,
            });
        }
    }
    return [...current.values()].sort((a, b) => Number(b.pinned) - Number(a.pinned) || b.updatedAt - a.updatedAt);
});
const tags = computed(() => [...new Set(entries.value.flatMap((item) => item.tags))].sort((a, b) => a.localeCompare(b, 'zh-CN')));
const shown = computed(() => entries.value.filter((item) => !activeTag.value || item.tags.includes(activeTag.value)));
const trashMessage = computed(() => trashPanelMessage({ loading: loading.value, count: shown.value.length, error: error.value }));
async function refresh() {
    updateDrafts();
    request?.abort();
    error.value = '';
    if (!scope.value.owner) {
        results.value = [];
        loading.value = false;
        return;
    }
    const token = new AbortController();
    request = token;
    loading.value = true;
    try {
        const rows = await listNotes(scope.value, query.value.trim(), trash.value, token.signal);
        if (request === token)
            results.value = rows;
    }
    catch {
        if (request === token && !token.signal.aborted)
            error.value = '无法读取服务器笔记。';
    }
    finally {
        if (request === token)
            loading.value = false;
    }
}
function setTrash(value: boolean) {
    if (trash.value === value)
        return;
    trash.value = value;
    activeTag.value = '';
    results.value = [];
    void refresh();
}
function showNote(id: string, fresh = false) {
    void router.push({ name: 'notes', params: { noteId: id }, query: fresh ? { new: '1' } : {} });
}
function showNotes() {
    void router.push({ name: 'notes', params: { noteId: '' } });
}
async function requestClear() {
    if (deleting.value || !trash.value)
        return;
    const identity = listScope.value;
    deleting.value = true;
    try {
        const notes = await listNotes(scope.value, '', true);
        if (identity !== listScope.value || !trash.value)
            return;
        if (!notes.length)
            await refresh();
        else
            deleteTarget.value = { mode: 'clear', notes };
    }
    catch (problem) {
        if (identity === listScope.value)
            error.value = (problem as Error).message;
    }
    finally {
        deleting.value = false;
    }
}
async function confirmDelete() {
    const target = deleteTarget.value;
    const item = target?.notes[0];
    if (!target || !item || deleting.value)
        return;
    deleting.value = true;
    error.value = '';
    try {
        if (target.mode === 'move' && noteId.value === item.id && sheet.value) {
            await sheet.value.trash();
            return;
        }
        const ids = new Set(target.notes.map(n => n.id));
        if (!item.revision || readNoteDrafts(scope.value).some(d => ids.has(d.value.id))) {
            error.value = '有笔记包含未同步的草稿，请先打开并处理草稿。';
            return;
        }
        if (target.mode === 'move')
            await moveNote(scope.value, item.id, item.revision, true);
        else
            await purgeTrash(scope.value, target.notes, target.mode === 'clear');
        if (deleteTarget.value !== target)
            return;
        if (ids.has(noteId.value))
            showNotes();
        if (target.mode === 'clear') {
            query.value = '';
            activeTag.value = '';
        }
        await refresh();
    }
    catch (problem) {
        if (deleteTarget.value === target)
            error.value = problem instanceof Error ? problem.message : '删除失败，请稍后重试。';
    }
    finally {
        if (deleteTarget.value === target)
            deleteTarget.value = null;
        deleting.value = false;
    }
}
watch(query, () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => void refresh(), frontendConfig.notes.searchMs);
});
watch(listScope, (_, __, cleanup) => {
    const unsubscribe = subscribeNotes(scope.value, change => {
        if (change.removed?.includes(noteId.value))
            showNotes();
        void refresh();
    });
    if (unsubscribe)
        cleanup(unsubscribe);
    deleteTarget.value = null;
    results.value = [];
    drafts.value = [];
    activeTag.value = '';
    trash.value = false;
    void refresh();
}, { immediate: true });
watch(showLibrary, (visible) => {
    if (visible)
        void refresh();
});
onMounted(() => {
    window.addEventListener('resize', resize);
    window.visualViewport?.addEventListener('resize', resize);
    window.addEventListener('storage', updateDrafts);
    window.addEventListener('online', refresh);
});
onBeforeUnmount(() => {
    request?.abort();
    window.clearTimeout(timer);
    window.removeEventListener('resize', resize);
    window.visualViewport?.removeEventListener('resize', resize);
    window.removeEventListener('storage', updateDrafts);
    window.removeEventListener('online', refresh);
});
const dateFormat = new Intl.DateTimeFormat('zh-CN', { month: 'short', day: 'numeric' });
</script>

<template>
  <main
    v-if="scope.owner"
    class="notes-workspace"
    :class="{ 'is-compact': compact }"
    :style="compact && viewportHeight ? { maxHeight: viewportHeight + 'px' } : undefined"
    aria-label="学习笔记"
  >
    <section v-if="!compact || showLibrary" class="notes-library" aria-label="笔记列表">
      <header class="notes-library-head">
        <div class="notes-library-title">
          <div class="notes-library-heading">
            <h1>学习笔记</h1>
          </div>
          <button type="button" class="notes-new" @click="showNote(newNoteId(), true)">
            <UiIcon name="plus" /><span>新建</span>
          </button>
        </div>
        <label class="notes-search">
          <UiIcon name="search" />
          <input
            v-model="query"
            type="search"
            maxlength="120"
            aria-label="搜索笔记"
            placeholder="搜索标题或正文"
          />
        </label>
        <div class="notes-library-tabs" aria-label="笔记范围">
          <button type="button" :aria-pressed="!trash" @click="setTrash(false)">全部笔记</button>
          <button type="button" :aria-pressed="trash" @click="setTrash(true)">回收站</button>
          <button v-if="trash" type="button" class="clear-trash" :disabled="loading || deleting || (!query && !results.length)" @click="requestClear">清空回收站</button>
        </div>
        <div v-if="tags.length || activeTag" class="notes-tags" aria-label="按标签筛选">
          <button v-if="activeTag" type="button" @click="activeTag = ''">清除筛选</button>
          <button
            v-for="tag in tags"
            :key="tag"
            type="button"
            :aria-pressed="activeTag === tag"
            @click="activeTag = activeTag === tag ? '' : tag"
            >{{ tag }}</button
          >
        </div>
      </header>

      <div class="notes-items">
        <div v-if="error" class="notes-list-message" role="alert">
          {{ error }}
          <button type="button" @click="refresh">重试</button>
        </div>
        <p v-if="loading && !shown.length" class="notes-list-message" role="status"
          >正在读取笔记…</p
        >
        <p v-else-if="!shown.length && !error" class="notes-list-message">
          {{ query || activeTag ? '没有匹配的笔记。' : trash ? '回收站为空。' : '还没有笔记。' }}
        </p>
        <ul v-if="shown.length" class="notes-results">
          <li v-for="item in shown" :key="item.id" class="notes-row">
            <button
              type="button"
              class="notes-entry"
              :aria-current="noteId === item.id ? 'page' : undefined"
              @click="showNote(item.id)"
            >
              <span class="notes-entry-text">
                <strong>{{ item.title || '未命名笔记' }}</strong>
                <span v-if="item.preview" class="notes-entry-preview">{{ item.preview }}</span>
                <span class="notes-entry-meta">
                  {{ dateFormat.format(item.updatedAt) }}
                  <template v-if="item.pinned"> · 置顶</template>
                  <template v-if="item.local"> · 本地草稿</template>
                </span>
              </span>
              <img
                v-if="item.thumbnail"
                :src="noteImageUrl(scope, item.id, item.thumbnail)"
                alt=""
                loading="lazy"
              />
            </button>
            <button
              type="button"
              class="note-delete"
              :aria-label="trash ? '删除' : '将「' + (item.title || '未命名笔记') + '」移到回收站'"
              :title="trash ? '删除' : '移到回收站'"
              :disabled="deleting"
              @click="deleteTarget = { mode: trash ? 'delete' : 'move', notes: [item] }"
            ><UiIcon name="trash" /></button>
          </li>
        </ul>
      </div>
    </section>

    <NoteSheet
      v-if="noteId"
      ref="sheet"
      :key="listScope + noteId"
      :scope="scope"
      :id="noteId"
      :fresh="route.query.new === '1'"
      :sessions="lab.state.sessions"
      :paragraph="typeof route.query.paragraph === 'string' && /^\d+$/.test(route.query.paragraph) ? Number(route.query.paragraph) : undefined"
      @list="showNotes"
      @refresh="refresh"
    />
    <div v-else-if="!compact && !trash" class="notes-welcome">
      <UiIcon name="file-document" class="notes-welcome-icon" />
      <p>选择左侧一篇笔记，或新建一篇。</p>
      <button type="button" class="notes-new" @click="showNote(newNoteId(), true)">
        <UiIcon name="plus" /><span>新建笔记</span>
      </button>
    </div>
    <div v-else-if="!compact" class="notes-welcome">
      <UiIcon name="trash" class="notes-welcome-icon" />
      <p>{{ trashMessage }}</p>
    </div>
    <ConfirmDialog
      :open="!!deleteTarget"
      :title="deletePrompt.title"
      :message="deletePrompt.message"
      :confirm="deletePrompt.confirm"
      :busy="deleting"
      @cancel="deleteTarget = null"
      @confirm="confirmDelete"
    />
  </main>
</template>

<style scoped>
.notes-workspace {
  min-width: 0;
  min-height: 0;
  height: 100%;
  display: grid;
  grid-template-columns: clamp(205px, 26vw, 310px) minmax(0, 1fr);
  background: var(--dsw-alias-bg-layer-1);
}
.notes-workspace.is-compact {
  grid-template-columns: minmax(0, 1fr);
}
.notes-library {
  --notes-list-inset: clamp(12px, 1.2vw, 16px);
  min-width: 0;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows: auto minmax(0, 1fr);
  border-right: 1px solid var(--dsw-alias-border-l2);
}
.notes-library-head {
  padding: 0 var(--notes-list-inset) 8px;
}
.notes-library-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 66px;
  margin: 0 calc(-1 * var(--notes-list-inset)) 8px;
  padding: 10px var(--notes-list-inset);
  border-bottom: 1px solid #e9eef8;
  background: color-mix(in srgb, var(--dsw-alias-bg-layer-1) 80%, transparent);
}
.notes-library-heading span {
  display: block;
  margin-bottom: 2px;
  color: #7f8da5;
  font-size: 0.53125rem;
  font-weight: 600;
  letter-spacing: 0.18em;
  line-height: 1.3;
  white-space: nowrap;
}
.notes-library-heading h1 {
  margin: 0;
  color: #13203a;
  font-size: 1.0625rem;
  font-weight: 650;
  letter-spacing: -0.02em;
  line-height: 1.25;
  white-space: nowrap;
}
.notes-new {
  min-height: 36px;
  padding: 4px 9px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  border-radius: 8px;
  border: 1px solid var(--dsw-alias-border-l2);
  color: inherit;
  background: transparent;
  cursor: pointer;
}
.notes-new svg,
.notes-search svg {
  width: 16px;
  height: 16px;
  flex: none;
}
.notes-library-title .notes-new {
  flex: none;
  padding-inline: 12px;
  border: 1px solid #d7e3fb;
  border-radius: 10px;
  background: #eef3ff;
  color: #274a9a;
  font-size: 0.71875rem;
  font-weight: 600;
}
.notes-library-title .notes-new:hover {
  background: #e1ebff;
}
.notes-search {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 4px 7px;
  min-height: 35px;
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 8px;
}
.notes-search input {
  min-width: 0;
  width: 100%;
  background: transparent;
  border: 0;
  outline: none;
  color: inherit;
}
.notes-search:focus-within {
  outline: 1px solid currentColor;
}
.notes-library-tabs,
.notes-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 8px;
}
.notes-library-tabs button,
.notes-tags button,
.notes-list-message button {
  border: 0;
  background: transparent;
  color: inherit;
  border-radius: 6px;
  padding: 5px 8px;
  cursor: pointer;
  font-size: 0.85rem;
}
.notes-library-tabs .clear-trash {
  margin-inline-start: auto;
  color: var(--dsw-feedback-error-text);
}
.clear-trash:disabled { opacity: .45; cursor: default; }
.notes-tags button {
  font-size: 0.78rem;
  border: 1px solid var(--dsw-alias-border-l2);
  min-width: 0;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.notes-tags {
  max-height: 64px;
  align-content: flex-start;
  overflow-y: auto;
  scrollbar-width: thin;
}
.notes-tags button[aria-pressed='true'],
.notes-library-tabs button[aria-pressed='true'],
.notes-new:hover {
  background: color-mix(in srgb, currentColor 9%, transparent);
}
.notes-items {
  min-height: 0;
  overflow: auto;
}
.notes-list-message {
  padding: 14px var(--notes-list-inset);
  opacity: 0.75;
  margin: 0;
  font-size: 0.85rem;
}
.notes-results {
  list-style: none;
  padding: 0 var(--notes-list-inset) 10px;
  margin: 0;
}
.notes-row {
  display: flex;
  align-items: center;
  border-radius: 10px;
}
.notes-row:hover,
.notes-row:has(.notes-entry[aria-current='page']) {
  background: color-mix(in srgb, currentColor 8%, transparent);
}
.note-delete {
  display: grid;
  place-items: center;
  flex: none;
  width: 32px;
  height: 32px;
  margin-inline-end: 4px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--dsw-alias-text-secondary);
  cursor: pointer;
}
.note-delete svg {
  width: 16px;
  height: 16px;
}
.note-delete:hover,
.note-delete:focus-visible {
  color: #b92f34;
  background: color-mix(in srgb, currentColor 9%, transparent);
}
.notes-entry {
  display: flex;
  min-height: 64px;
  min-width: 0;
  flex: 1;
  align-items: center;
  gap: 8px;
  border: 0;
  border-radius: 10px;
  padding: 8px;
  text-align: start;
  color: inherit;
  background: transparent;
  cursor: pointer;
}
.notes-entry-text {
  display: grid;
  flex: 1;
  gap: 2px;
  min-width: 0;
}
.notes-entry-text strong,
.notes-entry-preview {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.notes-entry-preview,
.notes-entry-meta {
  opacity: 0.7;
  font-size: 0.8rem;
}
.notes-entry img {
  flex: none;
  width: 48px;
  height: 48px;
  object-fit: cover;
  border-radius: 6px;
}
.notes-welcome {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  min-width: 0;
  gap: 10px;
}
.notes-welcome p {
  margin: 0;
  opacity: 0.7;
}
.notes-welcome-icon {
  width: 30px;
  height: 30px;
  opacity: 0.7;
}
</style>
