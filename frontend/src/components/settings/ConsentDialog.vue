<script setup lang="ts">import { useDialogViewport } from '@/composables/useDialogMotion';
import { computed, ref, watch } from 'vue';
import UiIcon from '@/components/common/UiIcon.vue';
import { useConsent } from '@/composables/useConsent';
import { useLab } from '@/composables/useLab';
const consent = useConsent();
const lab = useLab();
const dialog = ref<HTMLDialogElement | null>(null);
useDialogViewport(dialog);
const shouldOpen = computed(() => lab.state.authChecked && Boolean(lab.state.user) && !consent.reviewed.value);
const visible = ref(false);
function sync(): void {
    const element = dialog.value;
    const wanted = shouldOpen.value;
    visible.value = wanted;
    if (!element || element.open === wanted)
        return;
    if (wanted)
        element.showModal();
    else
        element.close();
}
function dismissOnBackdrop(event: MouseEvent): void {
    if (event.target === dialog.value)
        consent.dismiss();
}
watch([shouldOpen, dialog, () => consent.request.value], sync, { immediate: true, flush: 'post' });
const rows = [
    {
        title: '方法库与导航图',
        body: '116 个方法的说明、关系和排列来自后端方法目录，由页面读取后展示；少量示意图随页面一起提供。方法检索与目录更新需要后端可用。',
    },
    {
        title: '本机实验',
        body: '实验由部署这一版本的后端执行，学习记录、实验数据和笔记按账号隔离存放。',
    },
    {
        title: '对话内容',
        body: '你输入的问题、附件已提取的正文、支持的图片和工具摘要，会发往你选择的模型服务商。文件上传成功不代表正文可读，请查看附件状态。语音由后端服务器的 SenseVoice 转写。',
    },
    {
        title: '模型配置',
        body: '模型配置默认只保存在本机（API Key、模型列表等）。如需上传云端，请前往「账号安全」输入当前账号密码验证后点击保存上传；上传后，可在其他设备登录同一账号使用已保存的配置。',
    },
    {
        title: '浏览器存储',
        body: '保存用户名、界面偏好和后端地址；未同步的笔记和自测作答可能暂存在当前浏览器。登录凭据是 HttpOnly Cookie，页面脚本读不到。',
    },
];
</script>

<template>
  <dialog
    ref="dialog"
    class="consent-dialog m-auto w-[min(38rem,calc(100vw-2rem))] rounded-panel border border-line bg-surface p-0 text-ink shadow-panel"
    :data-open="visible ? 'yes' : 'no'"
    aria-labelledby="consent-title"
    @cancel="consent.dismiss()"
    @click="dismissOnBackdrop"
  >
    <div class="p-6" data-role="consent">
      <div class="flex items-start justify-between gap-3">
        <h2 id="consent-title" class="text-lg font-semibold text-ink">数据使用说明</h2>
        <button
          type="button"
          class="ui-icon-button h-7 w-7 flex-none cursor-pointer rounded-card border-0 bg-transparent text-ink-2 hover:bg-field hover:text-ink"
          data-action="consent-dismiss"
          aria-label="关闭数据使用说明"
          title="关闭（不选择时按默认允许）"
          @click="consent.dismiss()"
          ><UiIcon name="close" class="h-4 w-4"
        /></button>
      </div>
      <dl class="mt-5 grid gap-3">
        <div
          v-for="row in rows"
          :key="row.title"
          class="rounded-card border border-line bg-surface-2 p-3"
        >
          <dt class="text-sm font-medium text-ink">{{ row.title }}</dt>
          <dd class="mt-1 text-sm leading-relaxed text-ink-2">{{ row.body }}</dd>
        </div>
      </dl>

      <div class="mt-5 flex flex-wrap justify-end gap-2">
        <button
          v-if="consent.agreed.value"
          type="button"
          class="ui-button ui-button-ghost"
          data-action="consent-decline"
          @click="consent.localOnly()"
          >拒绝连接模型服务商</button
        >
        <button
          v-else
          type="button"
          class="ui-button ui-button-primary"
          data-action="consent-accept"
          @click="consent.accept()"
          >允许连接模型服务商</button
        >
      </div>
    </div>
  </dialog>
</template>
