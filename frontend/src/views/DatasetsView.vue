<script setup lang="ts">import { useRouter } from 'vue-router';
import DatasetLibrary from '@/components/datasets/DatasetLibrary.vue';
const router = useRouter();
function close(): void {
    void router.push('/');
}
</script>

<template>
  <main class="datasets-view" data-view="datasets" aria-label="数据集">
    <header class="datasets-head">
      <div class="datasets-heading">
        <h1>数据集</h1>
      </div>
    </header>
    <section class="datasets-body">
      <DatasetLibrary @close="close" />
    </section>
  </main>
</template>

<style scoped>
.datasets-view {
  display: flex;
  min-width: 0;
  min-height: 0;
  height: 100%;
  flex-direction: column;
  overflow: hidden;
  background: #ffffff;
  color: var(--dsw-alias-text-primary);
}
.datasets-head {
  display: flex;
  align-items: center;
  flex: none;
  min-height: 66px;
  padding: 10px 24px;
  border-bottom: 1px solid #e9eef8;
  background: color-mix(in srgb, #ffffff 74%, transparent);
  backdrop-filter: blur(16px);
}
.datasets-heading {
  min-width: 0;
  max-width: 780px;
}
.datasets-eyebrow {
  margin: 0 0 2px;
  color: #7f8da5;
  font-size: 0.53125rem;
  font-weight: 600;
  letter-spacing: 0.18em;
  line-height: 1.3;
}
.datasets-head h1 {
  margin: 0;
  color: #13203a;
  font-size: 1.0625rem;
  font-weight: 650;
  letter-spacing: -0.02em;
  line-height: 1.25;
}
.datasets-body {
  min-height: 0;
  flex: 1;
  overflow: auto;
  padding: 22px 32px 30px;
}
@media (max-width: 1000px) {
  .datasets-head {
    padding: 10px 14px;
  }
}
@media (max-width: 720px) {
  .datasets-head {
    padding: 10px 12px;
  }
  .datasets-head h1 {
    font-size: var(--dsw-text-title);
  }
  .datasets-body {
    padding: 14px 16px 22px;
  }
}
</style>
