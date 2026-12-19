<script setup lang="ts">import { computed, ref } from 'vue';
import CollapseTransition from '@/components/common/CollapseTransition.vue';
import NoteIcon from '@/components/notes/NoteIcon.vue';
import UiIcon from '@/components/common/UiIcon.vue';
import { frontendConfig } from '@/config';
import { noteCitationDragType } from '@/notes/editor';
import { conversationRoute } from '@/services/conversations';
import type { NoteReference } from '@/services/notes';
import type { SessionSummary } from '@/types';
const props = defineProps<{
    references: NoteReference[];
    sessions: SessionSummary[];
    cited: ReadonlySet<string>;
    editable: boolean;
}>();
const emit = defineEmits<{
    associate: [
        sessionId: string
    ];
    remove: [
        reference: NoteReference
    ];
    cite: [
        sessionId: string
    ];
}>();
const adding = ref(false);
const query = ref('');
const full = computed(() => props.references.length >= frontendConfig.notes.maxReferences);
const titles = computed(() => new Map(props.sessions.map(({ id, title }) => [id, title])));
const cards = computed(() => props.references.map((reference) => ({
    id: reference.sessionId,
    title: titles.value.get(reference.sessionId) || reference.title || '未命名会话',
    reference,
})));
const available = computed(() => {
    const linked = new Set(props.references.map((reference) => reference.sessionId));
    const search = query.value.trim().toLocaleLowerCase();
    return props.sessions
        .filter(({ id }) => !linked.has(id))
        .map(({ id, title }) => ({ id, title: title || '未命名会话' }))
        .filter(({ title }) => title.toLocaleLowerCase().includes(search));
});
function startDrag(event: DragEvent, id: string) {
    if (!props.editable || !event.dataTransfer)
        return;
    event.dataTransfer.clearData();
    event.dataTransfer.setData(noteCitationDragType, id);
    event.dataTransfer.effectAllowed = 'copy';
}
function togglePicker() {
    if (full.value)
        return;
    adding.value = !adding.value;
    if (adding.value)
        query.value = '';
}
</script>

<template>
  <section class="note-reference-panel" aria-label="会话引用">
    <div v-if="editable" class="reference-strip">
      <p>{{ cards.length ? '拖到正文插入引用' : '尚未关联会话' }}</p>
      <button
        type="button"
        class="reference-action reference-add"
        aria-label="添加会话"
        :aria-expanded="adding && !full"
        :aria-disabled="full || undefined"
        :title="full ? '已达到会话关联上限' : '添加会话'"
        @click="togglePicker"
        ><NoteIcon name="insert"
      /></button>
    </div>
    <ul v-if="cards.length" class="note-tool-cards" aria-label="已关联会话">
      <li v-for="card in cards" :key="card.id" class="note-tool-card reference-card">
        <RouterLink
          :to="conversationRoute(card.id)"
          class="reference-card-main reference-source"
          :data-citation-session="card.id"
          :aria-label="`打开会话 ${card.title}`"
          :aria-keyshortcuts="editable ? 'Insert' : undefined"
          :title="card.title"
          :draggable="editable"
          @dragstart="startDrag($event, card.id)"
          @keydown.insert.prevent="editable && emit('cite', card.id)"
        >
          <span class="reference-number">[{{ card.reference.number }}]</span>
          <strong class="reference-title">{{ card.title }}</strong>
        </RouterLink>
        <button
          v-if="editable"
          type="button"
          class="reference-action reference-delete"
          :aria-label="`删除引用 ${card.title}`"
          :aria-disabled="cited.has(card.id) || undefined"
          :title="cited.has(card.id) ? '先删除正文中的引用标记' : '删除会话引用'"
          @click="!cited.has(card.id) && emit('remove', card.reference)"
          ><UiIcon name="trash"
        /></button>
      </li>
    </ul>
    <CollapseTransition>
      <div v-if="editable && adding && !full" class="reference-picker">
      <div class="reference-toolbar">
        <input v-model="query" type="search" aria-label="搜索会话" placeholder="搜索会话名称" />
      </div>
      <ul v-if="available.length" class="reference-picker-list" aria-label="可添加会话">
        <li v-for="session in available" :key="session.id" class="reference-card">
          <button
            type="button"
            class="reference-card-main"
            :aria-label="`添加 ${session.title}`"
            :title="session.title"
            :data-citation-session="session.id"
            draggable="true"
            @dragstart="startDrag($event, session.id)"
            @click="emit('associate', session.id)"
          >
            <NoteIcon name="link" />
            <span class="reference-title">{{ session.title }}</span>
          </button>
        </li>
      </ul>
      <p v-else>{{ query.trim() ? '没有匹配的会话。' : '没有可添加的会话。' }}</p>
      </div>
    </CollapseTransition>
  </section>
</template>

<style scoped>
.note-reference-panel {
  display: grid;
  flex: 1;
  min-width: 0;
  gap: 7px;
  font-size: var(--dsw-text-row);
}
.reference-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  min-width: 0;
}
.reference-strip,
.reference-toolbar,
.reference-picker-list {
  scrollbar-width: thin;
  scrollbar-gutter: stable;
}
.reference-strip,
.reference-toolbar {
  overflow-y: hidden;
}
.reference-picker-list {
  gap: 4px;
  min-width: 0;
  margin: 0;
  padding: 0;
  list-style: none;
}
.reference-picker {
  display: grid;
  gap: 6px;
  min-width: 0;
  padding-top: 7px;
  border-top: 1px solid var(--dsw-alias-border-l2);
}
.reference-toolbar input {
  display: block;
  width: 100%;
  min-width: 0;
  min-height: 32px;
  padding-inline: 8px;
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 7px;
  background: transparent;
  color: inherit;
}
.note-reference-panel p {
  margin: 0;
  color: var(--dsw-alias-text-secondary);
  font-size: var(--dsw-text-xs);
}
.reference-picker-list {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  overflow: auto;
  overscroll-behavior: contain;
  max-height: min(140px, 22vh);
}
.reference-picker-list .reference-card-main {
  min-height: 30px;
}
.reference-card {
  display: flex;
  align-items: stretch;
}
.reference-picker-list .reference-card {
  min-width: 0;
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 7px;
}
.reference-card-main,
.reference-action {
  display: flex;
  align-items: center;
  min-height: 38px;
  padding: 3px 5px;
  gap: 4px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: inherit;
}
.reference-card-main {
  flex: 1;
  min-width: 0;
  text-align: left;
}
button.reference-card-main {
  cursor: grab;
  user-select: none;
}
button.reference-card-main:active {
  cursor: grabbing;
}
.reference-source {
  align-items: baseline;
  align-content: center;
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  line-height: 1.35;
  text-decoration: none;
  padding: 5px 7px;
}
.reference-source .reference-title {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  white-space: normal;
  overflow-wrap: anywhere;
  min-height: 2.7em;
}
.reference-action {
  flex: none;
  justify-content: center;
  min-width: 25px;
  min-height: 0;
  padding-inline: 3px;
  cursor: pointer;
}
.reference-add {
  min-width: 38px;
  min-height: 30px;
  border: 1px solid var(--dsw-alias-border-l2);
}
.reference-add[aria-expanded='true'] {
  background: var(--dsw-alias-bg-skeleton);
}
.reference-action[aria-disabled='true'] {
  cursor: default;
  opacity: 0.45;
}
.reference-delete {
  align-self: center;
  min-width: 30px;
  min-height: 32px;
  margin-inline-end: 2px;
}
button.reference-card-main:hover,
.reference-source:hover,
.reference-action:hover:not([aria-disabled='true']) {
  background: var(--dsw-alias-bg-skeleton);
}
.note-reference-panel :is(button, a):focus-visible {
  outline: 1px solid var(--dsw-alias-link);
  outline-offset: -2px;
}
.note-reference-panel svg {
  flex: none;
  width: 16px;
  height: 16px;
}
.reference-number {
  flex: none;
  color: var(--dsw-alias-link);
  font-size: var(--dsw-text-xs);
}
.reference-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
@media (any-pointer: coarse) {
  .reference-add {
    min-width: 40px;
  }
}
@container note-editor (max-width: 360px) {
  .reference-picker-list {
    max-height: min(104px, 19dvh);
  }
}
</style>
