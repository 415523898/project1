<script setup lang="ts">import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import type { JSONContent } from '@tiptap/core';
import { loadExperimentSidebar } from '@/services/experiment-sidebar';
import type { SidebarExperiment, SessionSummary } from '@/types';
import type { NoteReference } from '@/services/notes';
import { experimentFigures, figureReference } from '@/utils/experiment-references';
import { figureSrc } from '@/utils/figure-url';
import { ApiBase } from '@/utils/api-base';
import { newNoteId } from '@/utils/note-drafts';
import { displayValue, entryMetrics } from '@/utils/result-format';
import { paragraph } from '@/notes/templates';
const props = defineProps<{
    session?: string;
    sessions: SessionSummary[];
    references: NoteReference[];
    resolveReference: (id: string) => NoteReference | undefined;
    uploadImage: (file: File, id: string) => Promise<void>;
}>();
const emit = defineEmits<{
    insert: [
        content: JSONContent,
        reference: NoteReference
    ];
}>();
const choices = computed(() => {
    const all = new Map(props.references.map((r) => [r.sessionId, r.title]));
    for (const s of props.sessions)
        all.set(s.id, s.title);
    if (props.session && !all.has(props.session))
        all.set(props.session, '当前会话');
    return Array.from(all, ([id, title]) => ({ id, title }));
});
const session = ref(props.session || choices.value[0]?.id || '');
const records = shallowRef<SidebarExperiment[]>([]);
const experiment = ref('');
const version = ref(0);
const ordinal = ref(0);
const loading = ref(false);
const busy = ref(false);
const error = ref('');
const selected = computed(() => records.value.find((i) => i.id === experiment.value));
const result = computed(() => selected.value?.versions.find((v) => v.version === version.value)?.result);
const figures = computed(() => (result.value ? experimentFigures(result.value) : []));
const controller = new AbortController();
onBeforeUnmount(() => controller.abort());
watch(session, async (id, _, cleanup) => {
    const abort = new AbortController();
    cleanup(() => abort.abort());
    records.value = [];
    experiment.value = '';
    error.value = '';
    loading.value = !!id;
    if (!id)
        return;
    try {
        const sidebar = await loadExperimentSidebar(id, abort.signal);
        if (abort.signal.aborted)
            return;
        records.value = sidebar.experiments.filter((item) => !item.deleted && item.versions.length && /^(manual|runtime):/.test(item.source_key));
        experiment.value =
            records.value.find((item) => item.id === sidebar.selected_id)?.id ??
                records.value.at(-1)?.id ??
                '';
    }
    catch (e) {
        if (!abort.signal.aborted)
            error.value = (e as Error).message;
    }
    finally {
        if (!abort.signal.aborted)
            loading.value = false;
    }
}, { immediate: true });
watch(selected, (item) => {
    version.value = item?.active_version ?? 0;
});
watch(result, () => {
    ordinal.value = 0;
});
function rows() {
    const primary = [
        'rmse',
        'mae',
        'r_squared',
        'accuracy',
        'roc_auc',
        'auc',
        'f1',
        'silhouette',
        'precision',
        'recall',
        'test_rmse',
        'test_mae',
        'test_r2',
    ];
    const data = result.value!;
    const table = [['方法', '数据与划分', '结果']];
    for (const [id, entry] of Object.entries(data.methods ?? {})) {
        if (entry.error)
            continue;
        const metrics = entryMetrics(entry, id);
        const main = metrics.filter((m) => primary.includes(m.key));
        const summary = (main.length ? main : metrics.slice(0, 5))
            .map((m) => m.label +
            ' ' +
            (typeof entry.metrics?.[m.key] === 'number' ? String(entry.metrics[m.key]) : m.value))
            .join(' · ');
        const split = (entry.split ?? data.split) as {
            kind?: string;
        } | undefined;
        const source = (entry.data ?? data.data) as {
            target?: string;
            label?: string;
        } | undefined;
        const conditions = [
            entry.dataset_label || data.dataset_label || source?.label,
            source?.target,
            split?.kind,
            entry.metrics?.evaluation_scope &&
                displayValue(entry.metrics.evaluation_scope, 'evaluation_scope'),
        ]
            .filter(Boolean)
            .join(' · ');
        table.push([entry.label || id, conditions || '未记录', summary || '无数值指标']);
    }
    if (table.length === 1)
        throw new Error('此版本没有可插入的成功结果。');
    return {
        type: 'table',
        content: table.map((row, i) => ({
            type: 'tableRow',
            content: row.map((text) => ({
                type: i ? 'tableCell' : 'tableHeader',
                content: [paragraph(text)],
            })),
        })),
    };
}
async function insert() {
    const item = selected.value;
    const ref = props.resolveReference(session.value);
    if (!item || !result.value || busy.value)
        return;
    if (!ref) {
        error.value = '暂时无法关联该会话，请检查会话引用。';
        return;
    }
    busy.value = true;
    error.value = '';
    try {
        const title = paragraph('实验 ' + item.number + ' · 第 ' + version.value + ' 版 ');
        title.content!.push({
            type: 'noteCitation',
            attrs: {
                number: ref.number,
                sessionId: ref.sessionId,
                experiment: item.id,
                version: version.value,
            },
        });
        const blocks: JSONContent[] = [title, rows()];
        const figure = figures.value[ordinal.value - 1];
        if (figure) {
            const url = new URL(figureSrc(figure.name, figure.url), location.href);
            if (url.origin !== (ApiBase.get() || location.origin) ||
                !url.pathname.startsWith('/api/figures/'))
                throw new Error('实验图片地址无效。');
            const response = await ApiBase.request(url.pathname + url.search, {
                signal: controller.signal,
            });
            if (!response.ok)
                throw new Error('实验图片不可用，请重新选择。');
            const blob = await response.blob();
            const assetId = newNoteId();
            if (controller.signal.aborted)
                return;
            await props.uploadImage(new File([blob], figure.name, { type: blob.type }), assetId);
            blocks.push({
                type: 'noteImage',
                attrs: { assetId, caption: figureReference(item.number, ordinal.value) },
            });
        }
        const current = await loadExperimentSidebar(session.value, controller.signal);
        if (!current.experiments.some((x) => x.id === item.id && !x.deleted && x.versions.some((v) => v.version === version.value)))
            throw new Error('该实验版本已失效，请重新选择。');
        if (!controller.signal.aborted)
            emit('insert', { type: 'blockquote', content: blocks }, ref);
    }
    catch (e) {
        error.value = (e as Error).message;
    }
    finally {
        busy.value = false;
    }
}
</script>
<template>
  <div class="experiment-select">
    <select v-model="session" :disabled="busy" aria-label="来源会话">
      <option v-for="s in choices" :key="s.id" :value="s.id">{{ s.title || '未命名会话' }}</option>
    </select>
    <template v-if="selected">
      <select v-model="experiment" :disabled="busy" aria-label="实验结果">
        <option v-for="item in records" :key="item.id" :value="item.id"
          >实验 {{ item.number }} · {{ item.title }}</option
        ></select
      >
      <select v-model="version" :disabled="busy" aria-label="实验版本">
        <option v-for="v in selected.versions" :key="v.version" :value="v.version"
          >第 {{ v.version }} 版</option
        ></select
      >
      <select v-if="figures.length" v-model="ordinal" :disabled="busy" aria-label="附带实验图片">
        <option :value="0">仅插入结果表</option
        ><option v-for="(_, i) in figures" :key="i" :value="i + 1"
          >附带第 {{ i + 1 }} 张图</option
        ></select
      >
      <button type="button" :disabled="busy || !result" @click="insert">{{
        busy ? '插入中…' : '插入结果'
      }}</button>
    </template>
    <span v-else>{{ loading ? '读取实验中…' : '当前会话没有可插入的已保存实验。' }}</span>
    <span v-if="error" role="alert">{{ error }}</span>
  </div>
</template>
<style scoped>
.experiment-select {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  align-items: center;
  min-width: 0;
  width: 100%;
  font-size: var(--dsw-text-sm);
}
select,
button {
  min-width: 0;
  max-width: 100%;
  border-radius: 7px;
  padding: 6px;
  color: inherit;
  background: var(--dsw-alias-bg-layer-1);
  border: 1px solid var(--dsw-alias-border-l2);
}
select {
  flex: 1 1 140px;
  text-overflow: ellipsis;
}
button {
  color: var(--dsw-feedback-info-text);
  cursor: pointer;
}
[role='alert'] {
  color: var(--dsw-feedback-error-text);
}
</style>
