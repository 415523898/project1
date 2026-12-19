<script setup lang="ts">import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
import NoteEditor from '@/components/notes/NoteEditor.vue';
import { useLab } from '@/composables/useLab';
import { noteImageUrl, readNote, type Note, type NoteScope } from '@/services/notes';
import '@/styles/note-print.css';
import { ApiBase } from '@/utils/api-base';
const route = useRoute();
const lab = useLab();
const note = ref<Note | null>(null);
const error = ref('');
const noteId = computed(() => {
    const value = route.params.noteId;
    return typeof value === 'string' ? value : '';
});
const scope = computed<NoteScope>(() => ({ owner: lab.state.user, backend: ApiBase.get() }));
const cited = computed(() => new Set((note.value?.references ?? []).map((item) => item.sessionId)));
async function waitForImages() {
    const images = [...document.querySelectorAll<HTMLImageElement>('.note-print img')];
    await Promise.all(images.map((image) => new Promise<void>((resolve) => {
        if (image.complete) {
            resolve();
            return;
        }
        image.addEventListener('load', () => resolve(), { once: true });
        image.addEventListener('error', () => resolve(), { once: true });
    })));
}
async function markReady() {
    await nextTick();
    await document.fonts.ready;
    await waitForImages();
    document.documentElement.dataset.pdfReady = '1';
}
function imageUrl(id: string) {
    return noteImageUrl(scope.value, noteId.value, id);
}
function noop() { }
onMounted(async () => {
    document.body.classList.add('note-print-page');
    if (!noteId.value) {
        error.value = '缺少笔记编号。';
        return;
    }
    try {
        note.value = await readNote(scope.value, noteId.value);
        document.title = (note.value.title || '未命名笔记') + ' · 打印';
    }
    catch (reason) {
        error.value = reason instanceof Error ? reason.message : '无法读取笔记。';
    }
});
watch(note, () => void markReady(), { flush: 'post' });
onBeforeUnmount(() => {
    document.body.classList.remove('note-print-page');
    delete document.documentElement.dataset.pdfReady;
});
</script>

<template>
  <main class="print-page">
    <p v-if="error" class="print-error">{{ error }}</p>
    <article v-else-if="note" class="note-print is-page">
      <h1>{{ note.title || '未命名笔记' }}</h1>
      <NoteEditor
        :note-id="noteId"
        :body="note.body"
        :generation="0"
        :editable="false"
        :references="note.references"
        :sessions="[]"
        :cited="cited"
        :resolve-reference="() => undefined"
        :image-url="imageUrl"
        :upload-image="async () => {}"
        @change="noop"
        @outline="noop"
        @associate="noop"
        @remove-reference="noop"
      />
    </article>
  </main>
</template>

<style scoped>
.print-page {
  min-height: 100vh;
  padding: 24px 12px 48px;
  background: #f4f5f7;
}

.print-error {
  max-width: 640px;
  margin: 48px auto;
  padding: 16px 20px;
  border: 1px solid #d9dde5;
  border-radius: 8px;
  color: #333;
  background: #fff;
}

@media print {
  .print-page {
    min-height: 0;
    padding: 0;
    background: #fff;
  }
}
</style>
