<script setup lang="ts">import { computed, ref, shallowRef, onBeforeUnmount } from 'vue';
import UiIcon from '@/components/common/UiIcon.vue';
import { noteHistory, previousNote, type NoteScope, type NoteContent, type PreviousNote, type NoteVersion, } from '@/services/notes';
import { markdownBody } from '@/notes/markdown';
import { downloadMarkdown, downloadPdf, printNote } from '@/notes/export';
import '@/styles/note-print.css';
const props = defineProps<{
    scope: NoteScope;
    id: string;
    content: NoteContent;
    revision: number;
    editor: HTMLElement | null;
    flush: () => Promise<boolean>;
    restore: (record: PreviousNote, revision: number) => Promise<boolean>;
}>();
const panel = ref<HTMLDialogElement>();
const versions = shallowRef<NoteVersion[]>([]);
const selected = shallowRef<PreviousNote>();
const compare = ref(false);
const loading = ref(false);
const error = ref('');
const pdfReady = ref(false);
let token = 0;
let expected = 0;
onBeforeUnmount(() => {
    token++;
    panel.value?.close();
});
const currentText = computed(() => markdownBody(props.content.body));
async function open() {
    if (loading.value)
        return;
    selected.value = undefined;
    versions.value = [];
    compare.value = false;
    error.value = '';
    pdfReady.value = false;
    panel.value?.showModal();
    const seq = ++token;
    loading.value = true;
    try {
        if (!(await props.flush()))
            throw new Error('笔记尚未同步，保存后才能导出 PDF。当前草稿可导出 Markdown 或使用浏览器打印。');
        if (seq !== token)
            return;
        expected = props.revision;
        if (!expected)
            return;
        pdfReady.value = true;
        const data = await noteHistory(props.scope, props.id);
        if (seq === token)
            versions.value = data;
    }
    catch (e) {
        error.value = (e as Error).message;
    }
    finally {
        loading.value = false;
    }
}
async function view(revision: number) {
    loading.value = true;
    error.value = '';
    try {
        selected.value = await previousNote(props.scope, props.id, revision);
    }
    catch (e) {
        error.value = (e as Error).message;
    }
    finally {
        loading.value = false;
    }
}
async function applyVersion() {
    if (!selected.value || loading.value)
        return;
    loading.value = true;
    try {
        if (await props.restore(selected.value, expected))
            panel.value?.close();
        else
            error.value = '当前笔记已变化或保存失败，请关闭窗口后核对正文。';
    }
    catch (e) {
        error.value = (e as Error).message;
    }
    finally {
        loading.value = false;
    }
}
async function download() {
    loading.value = true;
    try {
        await downloadMarkdown(props.scope, props.id, props.content);
        panel.value?.close();
    }
    catch (e) {
        error.value = (e as Error).message;
    }
    finally {
        loading.value = false;
    }
}
async function pdf() {
    if (loading.value || !pdfReady.value)
        return;
    const seq = token;
    loading.value = true;
    try {
        if (!(await props.flush()) || props.revision !== expected) {
            pdfReady.value = false;
            throw new Error('笔记内容已变化，请核对并保存后重新打开导出窗口。');
        }
        if (seq !== token)
            return;
        await downloadPdf(props.scope, props.id, props.content.title, expected);
        panel.value?.close();
    }
    catch (e) {
        error.value = (e as Error).message;
    }
    finally {
        loading.value = false;
    }
}
function print() {
    const doc = props.editor?.querySelector<HTMLElement>('.note-document');
    if (!doc)
        return;
    panel.value?.close();
    printNote(props.content.title, doc);
}
</script>
<template>
  <button
    class="more"
    type="button"
          aria-label="版本与导出"
          title="版本与导出"
    @click="open"
    ><UiIcon name="more"
  /></button>
  <Teleport to="body">
    <dialog ref="panel" class="versions" aria-label="版本与导出" :class="{ wide: selected }">
      <header
      ><strong>{{ selected ? '版本对比' : '版本与导出' }}</strong>
        <button type="button" @click="panel?.close()">关闭</button></header
      >
      <div v-if="!selected">
        <div class="actions">
          <button type="button" :disabled="loading" @click="download">导出 Markdown（ZIP）</button>
          <button type="button" :disabled="loading || !pdfReady" @click="pdf">导出 PDF</button>
          <button type="button" :disabled="loading" @click="print">浏览器打印（备用）</button>
        </div>
        <h3>历史版本</h3>
        <p v-if="loading">正在读取…</p>
        <p v-else-if="!versions.length && !error">标题或正文修改并保存后，旧版本会保存在这里。</p>
        <div class="version-list">
          <button
            type="button"
            v-for="v in versions"
            :key="v.revision"
            :disabled="loading"
            @click="view(v.revision)"
          >
            <span>{{ v.title || '未命名笔记' }}</span>
            <small
              >第 {{ v.revision }} 版 · {{ new Date(v.updatedAt).toLocaleString('zh-CN') }}</small
            >
          </button>
        </div>
      </div>
      <template v-else>
        <div class="comparison">
          <section
            ><strong>历史版本</strong><h3>{{ selected.title }}</h3
            ><pre>{{ markdownBody(selected.body) }}</pre>
          </section>
          <section
            ><strong>当前版本</strong><h3>{{ content.title }}</h3
            ><pre>{{ currentText }}</pre>
          </section>
        </div>
        <p>恢复标题和正文，保留当前标签和置顶状态。当前正文将存为历史版本。</p>
        <div class="actions">
          <button
            type="button"
            :disabled="loading"
            @click="
              selected = undefined;
              compare = false;
              error = '';
            "
            >返回列表</button
          >
          <button v-if="!compare" type="button" @click="compare = true">恢复此版本</button>
          <button v-else type="button" class="confirm" :disabled="loading" @click="applyVersion"
            >确认恢复</button
          >
        </div>
      </template>
      <p v-if="error" role="alert">{{ error }}</p>
    </dialog>
  </Teleport>
</template>
<style scoped>
button {
  border: 0;
  background: transparent;
  cursor: pointer;
  color: inherit;
  font: inherit;
  border-radius: 7px;
  padding: 6px 10px;
}
.more {
  display: grid;
  place-items: center;
  padding: 6px;
}
.more svg {
  width: 17px;
  height: 17px;
}
button:hover {
  background: var(--dsw-selection-surface);
}
button:disabled {
  opacity: 0.5;
  cursor: wait;
}
.versions {
  margin: auto;
  width: min(450px, 92vw);
  padding: 18px;
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 14px;
  box-shadow: var(--dsw-elevation-panel);
  color: var(--dsw-alias-text-primary);
  background: var(--dsw-alias-bg-layer-1);
  font-size: var(--dsw-text-sm);
  max-height: 88dvh;
  overflow: auto;
  overflow-wrap: anywhere;
}
.versions::backdrop {
  background: rgb(0 0 0 / 25%);
}
.wide {
  width: min(920px, 94vw);
}
header,
.actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
header {
  font-size: var(--dsw-text-base);
  margin-bottom: 14px;
}
.actions {
  justify-content: flex-start;
  color: var(--dsw-feedback-info-text);
}
.actions button {
  border: 1px solid var(--dsw-alias-border-l2);
}
h3 {
  margin: 16px 0 8px;
}
.version-list {
  max-height: 44dvh;
  overflow: auto;
}
.version-list button {
  display: grid;
  text-align: left;
  gap: 4px;
  width: 100%;
  padding: 10px;
}
small,
p {
  color: var(--dsw-alias-text-secondary);
  margin: 10px 0;
}
.comparison {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
.comparison section {
  overflow: auto;
  max-height: 48dvh;
  border: 1px solid var(--dsw-alias-border-l2);
  padding: 12px;
  border-radius: 8px;
}
pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font: inherit;
  line-height: 1.7;
}
[role='alert'] {
  color: var(--dsw-feedback-error-text);
}
@media (max-width: 600px) {
  .comparison {
    grid-template-columns: minmax(0, 1fr);
  }
  .comparison section {
    max-height: 26dvh;
  }
}
</style>
