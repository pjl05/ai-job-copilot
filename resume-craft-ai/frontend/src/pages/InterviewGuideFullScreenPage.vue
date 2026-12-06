<script setup lang="ts">
/**
 * InterviewGuideFullScreenPage — P3 面试指南独立全屏详情页
 *
 * 用户要求：面试指南详情页只展示指南内容，不展示左侧简历区。
 * 该页面脱离 WorkspaceLayout（无 LeftPanel / RightPanel 双栏），
 * 在顶层路由 /interview-guide/:id 渲染，由 InterviewGuidePanel
 * 以 fullscreen 模式填充整个视口。
 *
 * 与 /workspace/interview-guides/:id（位于 WorkspaceLayout 内、带左栏）
 * 区分：匹配流程的「查看并下载」按钮跳转到本全屏页。
 */
import InterviewGuidePanel from '@/components/InterviewGuidePanel.vue'
</script>

<template>
  <div class="ig-fs">
    <InterviewGuidePanel fullscreen />
  </div>
</template>

<style scoped>
.ig-fs {
  height: 100vh;
  width: 100vw;
  overflow: hidden;
  background: var(--bg);
}
</style>
