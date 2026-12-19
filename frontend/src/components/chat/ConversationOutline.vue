<script setup lang="ts">import { computed } from 'vue';
import OutlineRail from '@/components/chat/OutlineRail.vue';
import type { ChatTurn } from '@/types';
import { previewAnswer } from '@/utils/turn-activity';
const props = defineProps<{
    turns: ChatTurn[];
    active: number;
    formatReply?: (text: string) => string;
}>();
const emit = defineEmits<{
    jump: [
        index: number
    ];
}>();
function plain(text: string, length: number): string {
    const value = text
        .replace(/```[\s\S]*?```/g, ' [代码] ')
        .replace(/!\[[^\]]*\]\([^)]*\)/g, '[图片]')
        .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
        .replace(/<[^>]*>/g, '')
        .replace(/[#*`>|]/g, '')
        .replace(/\s+/g, ' ')
        .trim();
    return value.length > length ? `${value.slice(0, length)}…` : value;
}
const items = computed(() => props.turns.map((turn, index) => ({
    label: `第 ${index + 1} 轮：${plain(turn.question, 100) || '实验结果'}`,
})));
function answer(turn: ChatTurn): string {
    return plain(previewAnswer(turn, props.formatReply) ||
        turn.error ||
        turn.result?.title ||
        (turn.status === 'pending' ? '正在生成回答…' : '查看这一轮的实验与工具结果'), 180);
}
</script>

<template>
  <OutlineRail
    class="conversation-outline"
    :items="items"
    :active="active"
    label="会话消息导航"
    tick-role="message-jump"
    preview-role="message-preview"
    @jump="emit('jump', $event)"
  >
    <template #preview="{ index }">
      <template v-if="turns[index]">
        <span class="outline-count">第 {{ index + 1 }} / {{ turns.length }} 轮</span>
        <strong>{{ plain(turns[index].question, 150) || '实验结果' }}</strong>
        <p>{{ answer(turns[index]) }}</p>
      </template>
    </template>
  </OutlineRail>
</template>
