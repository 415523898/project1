<script setup lang="ts">import { computed, nextTick, ref, watch } from 'vue';
import MotionPanel from '@/components/common/MotionPanel.vue';
const props = defineProps<{
    items: {
        label: string;
        level?: number;
    }[];
    active: number;
    label: string;
    tickRole: string;
    previewRole: string;
    current?: 'step' | 'location';
}>();
const emit = defineEmits<{
    jump: [
        index: number
    ];
}>();
const root = ref<HTMLElement | null>(null);
const list = ref<HTMLElement | null>(null);
const preview = ref<number | null>(null);
const position = ref({ top: '0px', width: '300px' });
const selected = computed(() => (preview.value === null ? null : props.items[preview.value]));
function show(index: number, event: Event): void {
    const host = root.value;
    if (!host)
        return;
    const button = event.currentTarget as HTMLElement;
    const rect = button.getBoundingClientRect();
    const bounds = host.getBoundingClientRect();
    const width = Math.max(100, Math.min(340, (host.parentElement?.clientWidth ?? 400) - 52));
    position.value = {
        top: `${Math.max(0, Math.min(rect.top - bounds.top - 25, bounds.height - 154))}px`,
        width: `${width}px`,
    };
    preview.value = index;
}
function leave(event: FocusEvent): void {
    if (!root.value?.contains(event.relatedTarget as Node | null))
        preview.value = null;
}
function keydown(event: KeyboardEvent): void {
    if (event.key === 'Escape') {
        preview.value = null;
        return;
    }
    const buttons = Array.from(list.value?.querySelectorAll<HTMLButtonElement>('button') ?? []);
    const index = buttons.indexOf(event.target as HTMLButtonElement);
    if (index < 0)
        return;
    const target = event.key === 'ArrowDown'
        ? Math.min(index + 1, buttons.length - 1)
        : event.key === 'ArrowUp'
            ? Math.max(0, index - 1)
            : event.key === 'Home'
                ? 0
                : event.key === 'End'
                    ? buttons.length - 1
                    : -1;
    if (target < 0)
        return;
    event.preventDefault();
    buttons[target]?.focus({ preventScroll: true });
    reveal(target);
}
function reveal(index: number): void {
    const host = list.value;
    const button = host?.querySelectorAll<HTMLButtonElement>('button')[index];
    if (!host || !button)
        return;
    const rect = button.getBoundingClientRect();
    const bounds = host.getBoundingClientRect();
    if (rect.top < bounds.top)
        host.scrollTop -= bounds.top - rect.top;
    else if (rect.bottom > bounds.bottom)
        host.scrollTop += rect.bottom - bounds.bottom;
}
watch(() => props.active, async (index) => {
    await nextTick();
    reveal(index);
}, { immediate: true });
</script>

<template>
  <nav
    v-if="items.length"
    ref="root"
    class="outline-rail"
    :aria-label="label"
    @mouseleave="preview = null"
    @focusout="leave"
    @keydown="keydown"
  >
    <div ref="list" class="outline-ticks" @scroll="preview = null">
      <button
        v-for="(item, index) in items"
        :key="index"
        type="button"
        class="outline-tick"
        :class="{ 'is-active': index === active, 'is-nested': (item.level ?? 1) > 1 }"
        :aria-current="index === active ? (current ?? 'step') : undefined"
        :aria-label="item.label"
        :data-role="tickRole"
        :data-index="index"
        @mouseenter="show(index, $event)"
        @focus="show(index, $event)"
        @click="
          emit('jump', index);
          preview = null;
        "
      >
        <span aria-hidden="true" />
      </button>
    </div>
    <Transition name="outline-preview">
      <div
        v-if="selected && preview !== null"
        class="outline-card"
        :style="position"
        :data-role="previewRole"
      >
        <MotionPanel :view="preview">
          <div class="outline-card-body">
            <slot name="preview" :index="preview" />
          </div>
        </MotionPanel>
      </div>
    </Transition>
  </nav>
</template>

<style scoped>
.outline-rail {
  position: absolute;
  z-index: 20;
  inset: 12px auto 12px 3px;
  width: 28px;
  display: flex;
  align-items: center;
  pointer-events: none;
}
.outline-ticks {
  width: 100%;
  max-height: 100%;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-width: none;
  pointer-events: auto;
}
.outline-ticks::-webkit-scrollbar {
  display: none;
}
.outline-tick {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 22px;
  padding: 0;
  border: 0;
  background: transparent;
  cursor: pointer;
  border-radius: 4px;
}
.outline-tick span {
  width: 10px;
  height: 2px;
  border-radius: 2px;
  background: var(--dsw-alias-text-secondary);
  opacity: 0.35;
  transition:
    width 160ms ease,
    opacity 160ms ease,
    background 160ms ease;
}
.outline-tick.is-nested span {
  width: 7px;
}
.outline-tick:hover span,
.outline-tick:focus-visible span {
  width: 18px;
  opacity: 0.8;
}
.outline-tick.is-active span {
  width: 24px;
  opacity: 1;
  background: var(--dsw-alias-link);
}
.outline-tick:focus-visible {
  outline: 2px solid var(--dsw-alias-link);
  outline-offset: -2px;
}
.outline-card {
  position: absolute;
  left: 34px;
  border-radius: 14px;
  border: 1px solid var(--dsw-alias-border-l2);
  background: var(--dsw-alias-bg-base);
  color: var(--dsw-alias-text-primary);
  box-shadow: 0 6px 24px #0000001a;
  font-size: var(--dsw-text-row);
  line-height: 1.55;
  pointer-events: auto;
  transition: top 240ms cubic-bezier(0.22, 1, 0.36, 1);
}
.outline-card-body {
  padding: 12px 14px;
}
.outline-card :deep(.outline-count) {
  display: block;
  margin-bottom: 4px;
  font-size: var(--dsw-text-xs);
  color: var(--dsw-alias-text-secondary);
}
.outline-card :deep(strong),
.outline-card :deep(p) {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  overflow: hidden;
  overflow-wrap: anywhere;
}
.outline-card :deep(strong) {
  -webkit-line-clamp: 2;
  font-weight: 600;
}
.outline-card :deep(p) {
  margin: 5px 0 0;
  -webkit-line-clamp: 3;
  color: var(--dsw-alias-text-secondary);
}
.outline-preview-enter-active,
.outline-preview-leave-active {
  transition:
    top 240ms cubic-bezier(0.22, 1, 0.36, 1),
    opacity 140ms ease,
    transform 140ms ease;
}
.outline-preview-enter-from,
.outline-preview-leave-to {
  opacity: 0;
  transform: translateX(-4px);
}
@media (prefers-reduced-motion: reduce) {
  .outline-tick span,
  .outline-card,
  .outline-preview-enter-active,
  .outline-preview-leave-active {
    transition: none;
  }
}
</style>
