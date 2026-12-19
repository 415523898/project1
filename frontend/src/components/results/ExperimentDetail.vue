<script setup lang="ts">import { computed } from 'vue';
import CopyRegion from '@/components/common/CopyRegion.vue';
import { detailSectionLabel, detailTable } from '@/utils/experiment-detail';
import { learnerValue } from '@/utils/learner-text';
import { displayLabel, displayTableCell } from '@/utils/result-format';
const props = defineProps<{
    result: Record<string, unknown>;
}>();
const method = computed(() => {
    const value = learnerValue(props.result.method);
    return typeof value === 'string' ? value : '';
});
const section = computed(() => detailSectionLabel(props.result.section));
const tableName = computed(() => typeof props.result.table === 'string' ? displayLabel(props.result.table) : '');
const table = computed(() => detailTable(props.result.value));
const json = computed(() => {
    const fragment = props.result.json_fragment;
    if (typeof fragment === 'string' && fragment)
        return fragment;
    if (props.result.value === undefined || props.result.value === null)
        return '';
    return JSON.stringify(learnerValue(props.result.value), null, 2) ?? '';
});
const displayed = computed(() => {
    const shown = props.result.displayed_version;
    const version = props.result.experiment_version;
    return typeof shown === 'number' && shown !== version ? ` · 当前展示第 ${shown} 版` : '';
});
const continuation = computed(() => {
    if (typeof props.result.next_char_offset === 'number')
        return '内容较长，这里只显示一段；可让模型从 next_char_offset 继续读取。';
    if (typeof props.result.next_offset === 'number')
        return `还有后续行，可让模型从 offset ${props.result.next_offset} 继续读取。`;
    return '';
});
</script>

<template>
  <section class="experiment-detail" data-role="experiment-detail">
    <p class="detail-caption">
      实验 {{ result.experiment_number ?? '—' }} · 第 {{ result.experiment_version ?? '—' }} 版 ·
      {{ section }}<template v-if="tableName"> · {{ tableName }}</template
      >{{ displayed }}
    </p>
    <p v-if="method" class="detail-method">方法：{{ method }}</p>

    <CopyRegion v-if="table" kind="table">
      <div class="detail-table-scroll" tabindex="0" :aria-label="section + '表格'">
        <table class="result-table" data-role="detail-table">
          <thead>
            <tr>
              <th v-for="(column, index) in table.columns" :key="index" scope="col" :title="column">{{
                displayLabel(column)
              }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(cells, index) in table.rows" :key="index">
              <td v-for="(column, cell) in table.columns" :key="cell">{{
                displayTableCell(cells[cell], column)
              }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="!table.rows.length" class="detail-empty">这张表没有数据行。</p>
      </div>
    </CopyRegion>
    <CopyRegion v-else-if="json" kind="code" :text="json">
      <pre class="detail-json" data-role="detail-json">{{ json }}</pre>
    </CopyRegion>
    <p v-else class="detail-empty">该版本没有保存这项详情。</p>

    <p v-if="table?.truncated" class="detail-caption"
      >共 {{ table.total }} 行，这里显示 {{ table.rows.length }} 行。</p
    >
    <p v-if="continuation" class="detail-caption">{{ continuation }}</p>
  </section>
</template>

<style scoped>
.experiment-detail {
  min-width: 0;
  font-size: var(--dsw-text-sm);
  line-height: 1.6;
}
.detail-caption {
  margin: 0 0 6px;
  color: var(--dsw-alias-text-tertiary);
  font-size: var(--dsw-text-xs);
}
.detail-method {
  margin: 0 0 6px;
  color: var(--dsw-alias-text-secondary);
  font-size: var(--dsw-text-xs);
}
.detail-table-scroll {
  max-width: 100%;
  max-height: 360px;
  overflow: auto;
}
.detail-json {
  max-height: 360px;
  margin: 0;
  overflow: auto;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-family: var(--dsw-font-mono, ui-monospace, SFMono-Regular, Consolas, monospace);
  font-size: var(--dsw-text-xs);
  line-height: 1.65;
  color: var(--dsw-alias-text-secondary);
}
.detail-empty {
  margin: 0;
  color: var(--dsw-alias-text-tertiary);
  font-size: var(--dsw-text-xs);
}
</style>
