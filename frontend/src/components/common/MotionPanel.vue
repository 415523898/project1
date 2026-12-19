<script setup lang="ts">import { onBeforeUnmount, ref, watch } from 'vue';
defineProps<{
    view: string | number | null;
    morph?: boolean;
}>();
const content = ref<HTMLElement | null>(null);
const height = ref(0);
let observer: ResizeObserver | undefined;
watch(content, (element) => {
    observer?.disconnect();
    height.value = element?.getBoundingClientRect().height ?? 0;
    if (element) {
        observer = new ResizeObserver(() => {
            height.value = element.getBoundingClientRect().height;
        });
        observer.observe(element);
    }
}, { flush: 'post' });
onBeforeUnmount(() => observer?.disconnect());
function deactivate(element: Element) {
    (element as HTMLElement).inert = true;
    element.setAttribute('aria-hidden', 'true');
}
</script>

<template>
  <div class="motion-panel" :class="{ 'is-morph': morph }" :style="{ height: `${height}px` }">
    <Transition name="motion-content" @before-leave="deactivate">
      <div v-if="view !== null" :key="view" ref="content" class="motion-content">
        <slot />
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.motion-panel {
  position: relative;
  overflow: clip;
  overflow-anchor: none;
  transition: height 240ms cubic-bezier(0.22, 1, 0.36, 1);
}
.motion-content {
  display: flow-root;
}
.motion-content-enter-active,
.motion-content-leave-active {
  transition:
    opacity 180ms ease,
    transform 220ms cubic-bezier(0.22, 1, 0.36, 1);
}
.motion-content-leave-active {
  position: absolute;
  inset: 0 0 auto;
  pointer-events: none;
}
.motion-content-enter-from {
  opacity: 0;
  transform: translateY(5px);
}
.motion-panel.is-morph .motion-content-enter-active,
.motion-panel.is-morph .motion-content-leave-active {
  transition: opacity 200ms ease;
}
.motion-panel.is-morph .motion-content-enter-from,
.motion-panel.is-morph .motion-content-leave-to {
  opacity: 0;
  transform: none;
}
.motion-content-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}
@media (prefers-reduced-motion: reduce) {
  .motion-panel,
  .motion-content-enter-active,
  .motion-content-leave-active {
    transition: none;
  }
}
</style>
