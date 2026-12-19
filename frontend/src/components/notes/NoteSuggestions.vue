<script setup lang="ts">import { ref } from 'vue';
import CollapseTransition from '@/components/common/CollapseTransition.vue';
import UiIcon from '@/components/common/UiIcon.vue';
import { applySuggestion, ignoreSuggestion, type NoteScope, type NoteSuggestion, } from '@/services/notes';
import { writeClipboard } from '@/utils/content-copy';
const props = defineProps<{
    scope: NoteScope;
    noteId: string;
    items: NoteSuggestion[];
    editing: boolean;
}>();
const emit = defineEmits<{
    refresh: [
    ];
    saved: [
    ];
}>();
const expanded = ref(false);
const copied = ref('');
const pending = ref('');
const writing = ref('');
const failure = ref('');
function action(item: NoteSuggestion) {
    return item.kind === '删除内容' ? '删除这段' : '写入';
}
async function copy(item: NoteSuggestion) {
    failure.value = '';
    try {
        await writeClipboard([item.original, item.content].filter(Boolean).join('\n'));
        copied.value = item.id;
        window.setTimeout(() => {
            if (copied.value === item.id)
                copied.value = '';
        }, 1800);
    }
    catch {
        failure.value = '复制失败，请选中建议正文手动复制。';
    }
}
async function ignore(item: NoteSuggestion) {
    pending.value = item.id;
    failure.value = '';
    try {
        await ignoreSuggestion(props.scope, props.noteId, item.id);
        emit('refresh');
    }
    catch (error) {
        failure.value = (error as Error).message;
    }
    finally {
        pending.value = '';
    }
}
async function ignoreAll() {
    if (!props.items.length || pending.value)
        return;
    pending.value = 'all';
    failure.value = '';
    try {
        for (const item of props.items) {
            await ignoreSuggestion(props.scope, props.noteId, item.id);
        }
        emit('refresh');
    }
    catch (error) {
        failure.value = (error as Error).message;
    }
    finally {
        pending.value = '';
    }
}
async function write(item: NoteSuggestion) {
    writing.value = item.id;
    failure.value = '';
    try {
        await applySuggestion(props.scope, props.noteId, item.id);
        emit('saved');
    }
    catch (error) {
        failure.value = (error as Error).message;
    }
    finally {
        writing.value = '';
    }
}
</script>

<template>
  <section class="note-suggestions" aria-label="AI 建议">
    <header class="suggestions-head">
      <button
        type="button"
        class="suggestions-toggle"
        :aria-expanded="expanded"
        :aria-controls="expanded ? 'note-suggestion-list' : undefined"
        @click="expanded = !expanded"
      >
        <UiIcon name="chevron-right" class="suggestions-chevron" />
        <span>AI 建议</span>
        <span class="suggestions-count" data-role="suggestion-count">{{ items.length }}</span>
      </button>
      <button type="button" :disabled="!!pending" @click="ignoreAll">全部忽略</button>
    </header>
    <CollapseTransition>
      <div v-if="expanded" id="note-suggestion-list" class="suggestion-list">
        <p v-if="failure" class="suggestions-status" role="alert">{{ failure }}</p>
        <p v-else-if="editing" class="suggestions-status" role="status"> 笔记保存后将核对建议。 </p>
        <ul>
          <li
            v-for="item in items"
            v-show="!editing"
            :key="item.id"
            class="suggestion"
            :data-kind="item.kind"
          >
            <div class="suggestion-head">
              <span class="suggestion-kind">{{ item.kind }}</span>
              <span class="suggestion-location">{{ item.location }}</span>
            </div>
            <p v-if="item.original" class="suggestion-original">{{ item.original }}</p>
            <p v-if="item.content" class="suggestion-content">{{ item.content }}</p>
            <p v-else class="suggestion-note">确认后仅删除这段。</p>
            <footer>
              <small>{{ item.auto ? '自动 · ' : '' }}{{ item.sources.join('、') }}</small>
              <button type="button" @click="copy(item)">{{
                copied === item.id ? '已复制' : '复制'
              }}</button>
              <button
                type="button"
                :class="{ danger: item.kind === '删除内容' }"
                :disabled="!!writing || !!pending"
                @click="write(item)"
              >
                {{ writing === item.id ? '写入中' : action(item) }}
              </button>
              <button type="button" :disabled="!!pending || !!writing" @click="ignore(item)">
                忽略建议
              </button>
            </footer>
          </li>
        </ul>
      </div>
    </CollapseTransition>
  </section>
</template>

<style scoped>
.note-suggestions {
  flex: none;
  overflow: hidden;
  border-radius: var(--dsw-radius-md);
  background: var(--dsw-alias-bg-layer-1);
  box-shadow: var(--dsw-elevation-soft);
  font-size: var(--dsw-text-sm);
}
.suggestions-head {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 6px 8px 6px 6px;
}
.suggestions-toggle,
.suggestions-head > button {
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: inherit;
  cursor: pointer;
  font: inherit;
  padding: 4px 7px;
}
.suggestions-toggle {
  flex: 1;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  text-align: left;
}
.suggestions-head > button {
  color: var(--dsw-alias-text-secondary);
}
.suggestions-toggle:hover,
.suggestions-head > button:hover:not(:disabled) {
  background: color-mix(in srgb, currentColor 8%, transparent);
}
.suggestions-head > button:disabled {
  opacity: 0.45;
  cursor: default;
}
.suggestions-chevron {
  width: 14px;
  height: 14px;
  color: var(--dsw-alias-text-tertiary);
  transition: transform 180ms ease;
}
.suggestions-toggle[aria-expanded='true'] .suggestions-chevron {
  transform: rotate(90deg);
}
.suggestions-count {
  display: grid;
  place-items: center;
  min-width: 15px;
  height: 15px;
  padding: 0 3px;
  border-radius: 9px;
  background: var(--dsw-alias-brand-primary);
  color: var(--dsw-alias-text-inverted);
  font-size: var(--dsw-text-xs);
  line-height: 1;
}
.suggestion-list {
  overflow: auto;
  overscroll-behavior: contain;
  max-height: 46vh;
  border-top: 0.5px solid var(--dsw-alias-border-l1);
}
.suggestions-status {
  margin: 0;
  padding: 7px 10px;
  border-bottom: 0.5px solid var(--dsw-alias-border-l1);
  color: var(--dsw-alias-text-secondary);
  font-size: var(--dsw-text-xs);
}
.suggestions-status[role='alert'] {
  color: var(--dsw-feedback-error-text);
}
ul {
  list-style: none;
  margin: 0;
  padding: 0;
}
.suggestion {
  padding: 9px 10px;
  border-bottom: 0.5px solid var(--dsw-alias-border-l1);
}
.suggestion:last-child {
  border-bottom: 0;
}
.suggestion-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px;
  font-size: var(--dsw-text-xs);
}
.suggestion-kind {
  padding: 1px 7px;
  border-radius: var(--dsw-radius-pill);
  background: color-mix(in srgb, currentColor 10%, transparent);
  color: var(--dsw-feedback-info-text);
}
.suggestion[data-kind='修正内容'] .suggestion-kind {
  color: var(--dsw-feedback-warning-text);
}
.suggestion[data-kind='删除内容'] .suggestion-kind {
  color: var(--dsw-feedback-error-text);
}
.suggestion-location {
  color: var(--dsw-alias-text-tertiary);
}
.suggestion-original {
  margin: 7px 0 0;
  padding-left: 8px;
  border-left: 2px solid var(--dsw-alias-border-l2);
  color: var(--dsw-alias-text-secondary);
  text-decoration: line-through;
  white-space: pre-wrap;
}
.suggestion-content,
.suggestion-note {
  margin: 6px 0 0;
  line-height: 1.7;
  white-space: pre-wrap;
}
.suggestion-note {
  color: var(--dsw-alias-text-tertiary);
  font-size: var(--dsw-text-xs);
}
footer {
  display: flex;
  align-items: center;
  gap: 2px;
  margin-top: 7px;
}
small {
  flex: 1;
  color: var(--dsw-alias-text-tertiary);
  font-size: var(--dsw-text-xs);
}
footer button {
  min-height: 26px;
  padding: 2px 8px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  color: var(--dsw-alias-text-secondary);
  cursor: pointer;
  font: inherit;
  font-size: var(--dsw-text-xs);
  white-space: nowrap;
}
footer button:hover:not(:disabled) {
  background: color-mix(in srgb, currentColor 8%, transparent);
  color: inherit;
}
footer button:disabled {
  opacity: 0.45;
  cursor: default;
}
footer button.danger {
  color: var(--dsw-feedback-error-text);
}
</style>
