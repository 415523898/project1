<script setup lang="ts">import { computed, onBeforeUnmount, ref, useId, watch } from 'vue';
import type { ChatTurn, ToolTrace } from '@/types';
import { answerBlocks, activities, processBlocks } from '@/utils/turn-activity';
import { assistantDisplay } from '@/utils/assistant-display';
import CollapseTransition from '@/components/common/CollapseTransition.vue';
import MarkdownText from '@/components/common/MarkdownText.vue';
import ReasoningBlock from '@/components/chat/ReasoningBlock.vue';
import ToolCallRow from '@/components/chat/ToolCallRow.vue';
import UiIcon from '@/components/common/UiIcon.vue';
const props = defineProps<{
    turn: ChatTurn;
    formatReply?: (text: string) => string;
}>();
const emit = defineEmits<{
    zoom: [
        url: string,
        name: string
    ];
    viewResult: [
        trace: ToolTrace
    ];
}>();
const bodyId = useId();
const expanded = ref(props.turn.status !== 'complete');
const now = ref(Date.now());
let timer: ReturnType<typeof setInterval> | undefined;
let started = Date.now();
const running = computed(() => props.turn.status === 'pending');
const malformed = computed(() => activities(props.turn).some((item) => item.kind === 'message' && assistantDisplay(item.text).malformed));
const answers = computed(() => answerBlocks(props.turn));
const process = computed(() => processBlocks(props.turn));
function toggleProcess() {
    expanded.value = !expanded.value;
}
const hasAnswer = computed(() => answers.value.length > 0);
const streaming = computed(() => {
    const last = answers.value.at(-1);
    return (running.value &&
        !activeTool.value &&
        props.turn.model_phase === 'generating' &&
        last?.kind === 'message' &&
        !last.phase);
});
const shownTools = computed(() => (props.turn.tools ?? []).flatMap((trace, index) => (trace.hidden ? [] : [{ trace, index }])));
const toolCount = computed(() => shownTools.value.length);
const hasProcess = computed(() => Boolean(process.value.length) || running.value || props.turn.status !== 'complete');
const failures = computed(() => shownTools.value.filter(({ trace }) => trace.status === 'error').length);
const activeTool = computed(() => props.turn.tools
    ?.slice()
    .reverse()
    .find((tool) => tool.status === 'running'));
const liveLabel = computed(() => {
    if (activeTool.value)
        return '正在执行工具';
    const phase = props.turn.model_phase;
    if (phase === 'connecting')
        return '正在请求模型';
    if (phase === 'thinking')
        return '模型正在思考';
    if (phase === 'connected')
        return '等待模型响应';
    if (phase === 'tool_call')
        return '正在准备工具调用';
    if (phase === 'generating')
        return '正在生成';
    return !hasAnswer.value ? '正在连接模型' : '正在生成';
});
const duration = computed(() => {
    const elapsed = running.value ? Math.max(0, now.value - started) : props.turn.elapsed_ms;
    if (elapsed === undefined)
        return '';
    const seconds = Math.max(1, Math.round(elapsed / 1000));
    if (seconds < 60)
        return `${seconds} 秒`;
    if (seconds < 3600)
        return `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`;
    return `${Math.floor(seconds / 3600)} 小时 ${Math.floor((seconds % 3600) / 60)} 分`;
});
const savedExperiment = computed(() => props.turn.tools?.some((tool) => tool.status === 'complete' &&
    ['run_ml_suite', 'experiment'].includes(tool.name) &&
    Object.keys(tool.result?.methods ?? {}).length > 0));
const label = computed(() => running.value
    ? liveLabel.value
    : props.turn.status === 'stopped'
        ? '已停止'
        : props.turn.status === 'error'
            ? savedExperiment.value
                ? '回答中断，已有实验结果'
                : '回答未完成'
            : '工作过程');
watch([() => props.turn, () => props.turn.status], ([, status]) => {
    expanded.value = status !== 'complete';
    if (timer) {
        clearInterval(timer);
        timer = undefined;
    }
    if (status === 'pending') {
        const parsed = Date.parse(props.turn.created_at ?? '');
        started = Number.isFinite(parsed) ? parsed : Date.now();
        now.value = Date.now();
        timer = setInterval(() => {
            now.value = Date.now();
        }, 1000);
    }
}, { immediate: true });
onBeforeUnmount(() => {
    if (timer)
        clearInterval(timer);
});
</script>

<template>
  <div class="turn-response" :data-status="turn.status">
    <div v-if="hasProcess" class="turn-work">
      <button
        type="button"
        class="work-toggle"
        :disabled="!process.length"
        :aria-expanded="process.length ? expanded : undefined"
        :aria-controls="process.length ? bodyId : undefined"
        data-action="toggle-work-process"
        @click="toggleProcess"
      >
        <UiIcon v-if="running" name="spinner" class="h-3.5 w-3.5" />
        <UiIcon v-else-if="turn.status !== 'complete'" name="warning" class="h-3.5 w-3.5" />
        <span
          ><span :role="running ? 'status' : undefined">{{ label }}</span
          ><span v-if="duration"> · {{ duration }}</span></span
        >
        <span v-if="toolCount" class="work-count">{{ toolCount }} 次工具调用</span>
        <span v-if="failures" class="work-failures">{{ failures }} 次未成功</span>
        <UiIcon
          v-if="process.length"
          name="chevron-right"
          class="work-chevron h-3.5 w-3.5"
          :class="{ 'is-open': expanded }"
        />
      </button>
      <CollapseTransition>
        <div
          v-if="expanded && process.length"
          :id="bodyId"
          class="work-process-window"
          data-role="work-process"
        >
          <div class="work-process">
            <template v-for="(block, index) in process" :key="index">
              <ToolCallRow
                v-if="block.kind === 'tool'"
                :trace="(turn.tools ?? [])[block.index]!"
                :index="block.index"
                @zoom="(url, name) => emit('zoom', url, name)"
                @view-result="emit('viewResult', $event)"
              />
              <div v-else-if="block.kind === 'message'" class="process-text" data-role="process-text">
                <MarkdownText :text="block.text" />
              </div>
              <ReasoningBlock
                v-else-if="block.kind === 'reasoning'"
                :key="'reasoning-' + index"
                :text="block.text"
                :initially-expanded="running && !answers.length && index === process.length - 1"
              />
            </template>
          </div>
        </div>
      </CollapseTransition>
    </div>
    <div
      v-for="(block, index) in answers"
      :key="'answer-' + index"
      class="final-answer"
      :class="{ 'is-streaming': streaming && index === answers.length - 1 }"
      data-role="final-answer"
      :aria-busy="running"
    >
      <MarkdownText v-if="block.kind === 'message'" :text="block.text" highlight-code />
    </div>
    <p v-if="!running && malformed" class="text-xs text-ink-3" role="status"
      >此条回复格式异常，请重新生成回复。</p
    >
  </div>
</template>

<style scoped>
.turn-response {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}
.turn-work {
  min-width: 0;
}
.work-toggle {
  display: flex;
  align-items: center;
  gap: 7px;
  max-width: 100%;
  padding: 5px 0;
  border: 0;
  background: transparent;
  color: var(--dsw-alias-text-secondary);
  cursor: pointer;
  font: inherit;
  font-size: var(--dsw-text-sm);
  line-height: 20px;
  text-align: left;
  flex-wrap: wrap;
}
.work-toggle:hover {
  color: var(--dsw-alias-text-primary);
}
.work-toggle:disabled {
  cursor: default;
}
.work-toggle:focus-visible {
  outline: 2px solid var(--dsw-alias-link);
  outline-offset: 4px;
  border-radius: 4px;
}
.work-count {
  font-size: var(--dsw-text-xs);
  opacity: 0.75;
}
.work-failures {
  font-size: var(--dsw-text-xs);
  color: var(--dsw-feedback-error-text);
}
.work-chevron {
  flex: none;
  transition: transform 180ms ease;
}
.work-chevron.is-open {
  transform: rotate(90deg);
}
.work-process-window {
  display: flow-root;
  min-height: 0;
}
.work-process {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin: 5px 0 6px;
  padding: 11px 13px;
  border: 1px solid var(--dsw-alias-border-l2);
  border-radius: 10px;
  background: var(--dsw-alias-bg-layer-2);
  min-width: 0;
}
.work-process > * {
  flex-shrink: 0;
}
.process-text {
  color: var(--dsw-alias-text-secondary);
  font-size: var(--dsw-text-row);
  line-height: 1.7;
  overflow-wrap: anywhere;
  min-width: 0;
}
.process-text :deep(.markdown-body > :first-child) {
  margin-top: 0;
}
.process-text :deep(.markdown-body > :last-child) {
  margin-bottom: 0;
}
.final-answer {
  overflow-wrap: anywhere;
  min-width: 0;
}
.final-answer.is-streaming :deep(.markdown-body > :last-child:not(.copy-region))::after,
.final-answer.is-streaming
  :deep(.markdown-body > :last-child > .copy-content > :last-child)::after {
  content: '';
  display: inline-block;
  width: 5px;
  height: 14px;
  margin-left: 4px;
  border-radius: 2px;
  background: currentColor;
  opacity: 0.45;
  animation: reply-caret 1s ease-in-out infinite;
}
@keyframes reply-caret {
  50% {
    opacity: 0.12;
  }
}
.final-answer :deep(.markdown-body > :first-child) {
  margin-top: 0;
}
@media (prefers-reduced-motion: reduce) {
  .work-chevron {
    transition: none;
  }
  .final-answer.is-streaming :deep(.markdown-body > :last-child:not(.copy-region))::after,
  .final-answer.is-streaming
    :deep(.markdown-body > :last-child > .copy-content > :last-child)::after {
    animation: none;
  }
}
</style>
