import { createRouter, createWebHistory } from 'vue-router'
import LandingPage from '../pages/LandingPage.vue'
import LoginPage from '../pages/LoginPage.vue'
import UploadPage from '../pages/UploadPage.vue'
import CanvasPage from '../pages/CanvasPage.vue'
import AutumnSourcePage from '../pages/AutumnSourcePage.vue'
import HelpGuidePage from '../pages/HelpGuidePage.vue'
import WorkspaceLayout from '../components/WorkspaceLayout.vue'
import ResumeCenterPanel from '../components/ResumeCenterPanel.vue'
import DeliveryCenterPanel from '../components/DeliveryCenterPanel.vue'
import ProfileCenterPanel from '../components/ProfileCenterPanel.vue'
import DashboardPanel from '../components/DashboardPanel.vue'
import SectionsPanel from '../components/SectionsPanel.vue'
import JobMatchingUploadPanel from '../components/JobMatchingUploadPanel.vue'
import JobRecommendationPanel from '../components/JobRecommendationPanel.vue'
import CompanyJobsPanel from '../components/CompanyJobsPanel.vue'
import InterviewGuideListPanel from '../components/InterviewGuideListPanel.vue'
import InterviewGuidePanel from '../components/InterviewGuidePanel.vue'

import InterviewGuideFullScreenPage from '../pages/InterviewGuideFullScreenPage.vue'

import AdminLayout from '../layouts/AdminLayout.vue'
import AdminLoginPage from '../pages/AdminLoginPage.vue'
import AdminDashboardPage from '../pages/AdminDashboardPage.vue'
import AdminUsersPage from '../pages/AdminUsersPage.vue'
import AdminInviteCodesPage from '../pages/AdminInviteCodesPage.vue'
import AdminAnnouncementsPage from '../pages/AdminAnnouncementsPage.vue'
import AdminOperationLogsPage from '../pages/AdminOperationLogsPage.vue'
import AdminStatsPage from '../pages/AdminStatsPage.vue'
import AdminAutumnSourcePage from '../pages/AdminAutumnSourcePage.vue'
import AdminSubscriptionOrdersPage from '../pages/AdminSubscriptionOrdersPage.vue'
import AdminFeedbacksPage from '../pages/AdminFeedbacksPage.vue'  // 2026-09-08：用户反馈管理
import AdminResumeTemplatesPage from '../pages/AdminResumeTemplatesPage.vue'
import FeedbackFeedPage from '../pages/FeedbackFeedPage.vue'  // 2026-09-08：用户端反馈圈

import { useAuthStore } from '../stores/auth'
import { useResumeStore } from '../stores/resume'
import OnboardingStartPage from '../pages/OnboardingStartPage.vue'
import GuidedResumePage from '../pages/GuidedResumePage.vue'
import PanelWallPage from '../pages/PanelWallPage.vue'
import KnowledgeWallPage from '../pages/KnowledgeWallPage.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    // —— v3 主链路 ——
    // 根路径：未登录 → /login（默认入口）；已登录 → /workspace（避免登录后再回 LandingPage）
    // 实际跳转逻辑放在 beforeEach 守卫的 rootRedirect 中。
    // LandingPage 仅作为公开宣传页保留（HelpGuidePage 等公开页"返回首页"用 name: 'landing' 直达）。
    { path: '/', component: LandingPage, name: 'landing' },
    { path: '/login', component: LoginPage, name: 'login' },
    {
      path: '/upload',
      component: UploadPage,
      name: 'upload',
      meta: { requiresAuth: true },
    },

    // —— 2026-08-04 注册后开始方式选择 + 引导式生成简历(占位) ——
    // 仅注册成功后落到 /onboarding/start, 老用户登录不会主动跳到这里.
    // /onboarding/guided 是个对所有登录用户都可用的系统功能入口(本次为占位).
    {
      path: '/onboarding/start',
      component: OnboardingStartPage,
      name: 'onboarding-start',
      meta: { requiresAuth: true },
    },
    {
      path: '/onboarding/guided',
      component: GuidedResumePage,
      name: 'onboarding-guided',
      meta: { requiresAuth: true },
    },

    // 2026-08-17：功能墙重构 —— 主界面为 4 张台阶式功能卡（个人知识库 / 简历生成区 /
    // 简历工作台 / 投递信息圈）。/wall/knowledge 是"个人知识库"子界面，沿用原星座墙布局
    // （头像为中心 + 4 张信息卡 + SVG 连线）。
    {
      path: '/wall',
      component: PanelWallPage,
      name: 'wall',
      meta: { requiresAuth: true },
    },
    {
      path: '/wall/knowledge',
      component: KnowledgeWallPage,
      name: 'wall-knowledge',
      meta: { requiresAuth: true },
    },

    // —— 主工作区（M2 完整 Grid 布局：TopBar + LeftPanel + RightPanel + EdgeSidebar）——
    // requiresResume：无简历时跳 /upload（守卫中处理）
    // 子路由出口在 WorkspaceLayout 的 <router-view>（右侧功能区）
    {
      path: '/workspace',
      component: WorkspaceLayout,
      name: 'workspace',
      meta: { requiresAuth: true },
      children: [
        // v4 两大专区（登录后默认进入"简历专区"简历库）
        { path: '', redirect: { name: 'workspace-resume' } },
        // 简历专区：默认展示简历库，选简历后进分析/匹配（不需要 requiresResume，无简历时展示空库 + 上传入口）
        { path: 'resume', component: ResumeCenterPanel, name: 'workspace-resume' },
        { path: 'delivery', component: DeliveryCenterPanel, name: 'workspace-delivery' },
        // 个人专区已合并到简历专区，旧链接重定向
        { path: 'profile', redirect: { name: 'workspace-resume' } },

        // 默认视图：功能卡片入口（保留，供旧链接进入；新流程不暴露入口）
        { path: 'home', component: DashboardPanel, name: 'workspace-home' },
        // v3 功能面板（M3 全部适配完成，保留作旧链接的后向兼容）
        { path: 'sections', component: SectionsPanel, name: 'workspace-sections' },
        { path: 'job-matching/new', component: JobMatchingUploadPanel, name: 'workspace-job-matching-new' },
        // P7：删除 JobMatchingResultPanel（匹配分析界面），匹配流程汇聚到简历专区 matching 模式
        { path: 'job-matching/:id', redirect: (to) => ({ path: '/workspace/resume', query: { jobMatchingId: String(to.params.id) } }), name: 'workspace-job-matching' },
        { path: 'job-matching/:id/chat', redirect: (to) => ({ path: '/workspace/resume', query: { jobMatchingId: String(to.params.id) } }) },
        { path: 'job-recommendation', component: JobRecommendationPanel, name: 'workspace-job-recommendation' },
        { path: 'company-jobs', component: CompanyJobsPanel, name: 'workspace-company-jobs' },
        { path: 'interview-guides', component: InterviewGuideListPanel, name: 'workspace-interview-guides' },
        { path: 'interview-guides/new', component: InterviewGuidePanel, name: 'workspace-interview-guide-new' },
        { path: 'interview-guides/:id', component: InterviewGuidePanel, name: 'workspace-interview-guide' },
        // 2026-09-08：用户反馈圈 → 改为独立顶层路由 /feedbacks
        // （这里保留旧 /workspace/feedbacks 重定向，向后兼容）
        { path: 'feedbacks', redirect: { name: 'feedbacks' } },
        // 信息墙 tab 已从投递专区移除，旧链接重定向到投递专区
        { path: 'quickfill', redirect: { name: 'workspace-delivery' } },
      ],
    },

    // —— 独立全屏页面（决策6：粒子画布保留独立入口）——
    {
      path: '/canvas',
      component: CanvasPage,
      name: 'canvas',
      meta: { requiresAuth: true },
    },

    // —— P3：面试指南独立全屏详情页（无左侧简历区）——
    // 匹配流程的「查看并下载」按钮跳转到此页面；与 WorkspaceLayout 内的
    // /workspace/interview-guides/:id 区分（后者带左栏简历预览）。
    {
      path: '/interview-guide/:id',
      component: InterviewGuideFullScreenPage,
      name: 'fullscreen-interview-guide',
      meta: { requiresAuth: true },
    },

    // —— 2026-09-08：用户反馈圈（独立全屏，无左侧简历预览区）——
    // 与 /workspace/feedbacks 的区别：本路由直接渲染 FeedbackFeedPage，
    // 不走 WorkspaceLayout → 不会出现 LeftPanel 里的简历缩略图。
    // WallUserMenu 的「反馈与联系」弹窗 → "查看反馈圈" 入口跳此处。
    {
      path: '/feedbacks',
      component: FeedbackFeedPage,
      name: 'feedbacks',
      meta: { requiresAuth: true },
    },

    // —— 公开页面（无需登录）——
    { path: '/autumn-source', component: AutumnSourcePage, name: 'autumn-source' },
    { path: '/help-guide', component: HelpGuidePage, name: 'help-guide' },

    // —— v2 → v3 重定向（细化到具体面板路由，设计文档 2.3）——
    { path: '/dashboard', redirect: { name: 'workspace-home' } },
    { path: '/resume/sections', redirect: { name: 'workspace-sections' } },
    { path: '/job-matching/new', redirect: { name: 'workspace-job-matching-new' } },
    { path: '/job-matching/:id', redirect: { name: 'workspace-job-matching' } },
    { path: '/job-matching/:id/chat', redirect: (to) => ({ path: '/workspace/resume', query: { jobMatchingId: String(to.params.id) } }) },
    { path: '/job-recommendation', redirect: { name: 'workspace-job-recommendation' } },
    { path: '/interview-guides', redirect: { name: 'workspace-interview-guides' } },
    { path: '/interview-guides/new', redirect: { name: 'workspace-interview-guide-new' } },
    { path: '/interview-guides/:id', redirect: { name: 'workspace-interview-guide' } },
    { path: '/quickfill', redirect: { name: 'workspace-delivery' } },
    { path: '/company-jobs', redirect: { name: 'workspace-company-jobs' } },
    // 旧 HomePage 已移除，路径由 LandingPage 接管（兜底重定向到 landing）

    // —— v3 → v4 兼容：旧的 /workspace 子路径全部接入"投递专区"——
    { path: '/workspace/sections', redirect: { name: 'workspace-delivery' } },
    { path: '/workspace/job-recommendation', redirect: { name: 'workspace-delivery' } },
    { path: '/workspace/interview-guides', redirect: { name: 'workspace-delivery' } },

    // —— 管理后台（不变）——
    { path: '/admin/login', component: AdminLoginPage, name: 'admin-login' },
    {
      path: '/admin',
      component: AdminLayout,
      meta: { requiresAdmin: true },
      children: [
        { path: 'dashboard', component: AdminDashboardPage },
        { path: 'users', component: AdminUsersPage },
        { path: 'invite-codes', component: AdminInviteCodesPage },
        { path: 'announcements', component: AdminAnnouncementsPage },
        { path: 'operation-logs', component: AdminOperationLogsPage },
        { path: 'stats', component: AdminStatsPage },
        { path: 'autumn-source', component: AdminAutumnSourcePage },
        // 2026-08-28：订阅工单管理
        { path: 'subscription-orders', component: AdminSubscriptionOrdersPage },
        // 2026-09-08：用户反馈管理
        { path: 'feedbacks', component: AdminFeedbacksPage },
        { path: 'resume-templates', component: AdminResumeTemplatesPage },
      ],
    },

    // —— 兜底：未知路由回登录页 ——
    { path: '/:pathMatch(.*)*', redirect: { name: 'login' } },
  ],
})

router.beforeEach(async (to) => {
  // 根路径分流：未登录 → /login；已登录 → /workspace（避免登录后再回 LandingPage）
  // 注意：必须放在所有守卫最前面，否则 to.meta.requiresAuth 等检查会先介入。
  if (to.path === '/') {
    const auth = useAuthStore()
    return auth.isLoggedIn ? { path: '/workspace' } : { path: '/login' }
  }

  // 管理后台守卫
  if (to.meta.requiresAdmin) {
    const adminToken = localStorage.getItem('admin_token')
    if (!adminToken) {
      return { path: '/admin/login', query: { redirect: to.fullPath } }
    }
    return true
  }

  // 登录守卫
  if (to.meta.requiresAuth) {
    const auth = useAuthStore()
    if (!auth.isLoggedIn) {
      return { path: '/login', query: { redirect: to.fullPath } }
    }
  }

  // 2026-09 改造：去掉「个人知识库」5 步必填守卫。
  // 信息墙 4 类核心字段中，basic/education/awards 由简历解析自动回填（后端
  // backfill_from_resume），socials/avatar 简历里没有仍由用户手动补。
  // 缺失项改为在知识库中心区气泡提示，不再强制跳转 /onboarding/profile。

  // 简历守卫：/workspace 等需要简历的路由，无简历时跳 /upload
  if (to.meta.requiresResume) {
    const resumeStore = useResumeStore()
    if (!resumeStore.checked) {
      try {
        await resumeStore.fetchMyResumes()
      } catch {
        // 401 由全局拦截器处理；其他错误保守放行让占位页展示状态
        return true
      }
    }
    if (!resumeStore.hasResume) {
      // 避免循环跳转：如果已经在 /upload，不再重定向
      if (to.name === 'upload') return true
      return { path: '/upload' }
    }
  }

  return true
})

export default router
