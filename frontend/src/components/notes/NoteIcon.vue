<script setup lang="ts">import { noteIconPaths } from '@/notes/icons';
defineProps<{
    name: keyof typeof noteIconPaths;
}>();
</script>

<template>
  <svg
    class="note-icon"
    :data-note-icon="name"
    width="18"
    height="18"
    viewBox="0 0 24 24"
    :fill="name === 'disclosure' ? 'currentColor' : 'none'"
    :stroke="name === 'disclosure' ? 'none' : 'currentColor'"
    stroke-width="1.8"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
  >
    <path :d="noteIconPaths[name]" />
  </svg>
</template>
