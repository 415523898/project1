<script setup lang="ts">import { onMounted, ref, useId, watch } from 'vue';
import CollapseTransition from '@/components/common/CollapseTransition.vue';
import MarkdownText from '@/components/common/MarkdownText.vue';
import UiIcon from '@/components/common/UiIcon.vue';
const props = defineProps<{
    text: string;
    lines?: number;
    initiallyExpanded: boolean;
}>();
const expanded = ref(props.initiallyExpanded);
const bodyId = useId();
const box = ref<HTMLElement | null>(null);
let follow = true;
function atBottom(element: HTMLElement): boolean {
    return element.scrollHeight - element.scrollTop - element.clientHeight < 24;
}
function scroll(): void {
    const element = box.value;
    if (element && expanded.value && follow)
        element.scrollTop = element.scrollHeight;
}
function onScroll(): void {
    const element = box.value;
    if (element && expanded.value)
        follow = atBottom(element);
}
watch(() => props.text, scroll, { flush: 'post' });
watch(() => props.initiallyExpanded, (value) => {
    if (expanded.value === value)
        return;
    expanded.value = value;
    if (value)
        requestAnimationFrame(scroll);
});
watch(expanded, (open) => {
    if (open)
        requestAnimationFrame(scroll);
});
onMounted(scroll);
</script>

<template>
  <div class="process-thinking" data-role="process-reasoning">
    <button
      type="button"
      class="thinking-label"
      :aria-expanded="expanded"
      :aria-controls="bodyId"
      @click="expanded = !expanded"
    >
      思考
      <UiIcon name="chevron-right" class="h-3.5 w-3.5" aria-hidden="true" />
    </button>
    <CollapseTransition>
      <div v-if="expanded" :id="bodyId">
        <div
          ref="box"
          class="thinking-scroll"
          :style="{ '--thinking-lines': String(props.lines ?? 8) }"
          data-role="reasoning-scroll"
          tabindex="0"
          @scroll.passive="onScroll"
        >
          <MarkdownText :text="props.text" />
        </div>
      </div>
    </CollapseTransition>
  </div>
</template>

<style scoped>
.process-thinking {
  min-width: 0;
  padding: 6px 9px;
  border-inline-start: 2px solid var(--dsw-alias-border-l2);
  color: var(--dsw-alias-text-tertiary);
  font-size: var(--dsw-text-row);
  line-height: 20px;
}
.thinking-label {
  display: flex;
  align-items: center;
  gap: 7px;
  max-width: 100%;
  min-height: 24px;
  padding: 2px 0;
  border: 0;
  background: transparent;
  color: var(--dsw-alias-text-secondary);
  cursor: pointer;
  font: inherit;
  font-size: var(--dsw-text-sm);
  text-align: left;
}
.thinking-label:hover {
  color: var(--dsw-alias-text-primary);
}
@media (prefers-reduced-motion: no-preference) {
  .thinking-label svg {
    transition: transform 180ms ease;
  }
}
.thinking-label[aria-expanded='true'] svg {
  transform: rotate(90deg);
}
.thinking-scroll {
  max-height: calc(var(--thinking-lines, 8) * 20px);
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
  overflow-wrap: anywhere;
}
.thinking-label:focus-visible,
.thinking-scroll:focus-visible {
  outline: 2px solid var(--dsw-alias-link);
  outline-offset: 2px;
  border-radius: 4px;
}
.thinking-scroll :deep(.markdown-body) {
  color: inherit;
  font-size: inherit;
  line-height: inherit;
}
.thinking-scroll :deep(.markdown-body > :first-child) {
  margin-top: 0;
}
.thinking-scroll :deep(.markdown-body > :last-child) {
  margin-bottom: 0;
}
</style>
