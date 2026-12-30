<template>
  <AuthShell title="登录" :description="shellDescription">
    <div v-if="isTeamLogin && teamInviteLoading" role="status" class="flex items-center justify-center gap-space-2 py-space-2 text-body text-muted-foreground">
      <Loader2 class="size-icon-sm animate-spin text-brand" aria-hidden="true" />
      <span>正在识别团队飞书登录配置</span>
    </div>

    <div v-else-if="canUseFeishuLogin" class="grid gap-space-4">
      <Button
        type="button"
        size="lg"
        class="w-full"
        :disabled="loading || feishuRedirecting"
        @click="handleFeishuLogin"
      >
        <Loader2 v-if="feishuRedirecting" class="size-icon-sm animate-spin" aria-hidden="true" />
        <LogIn v-else class="size-icon-sm" aria-hidden="true" />
        {{ feishuRedirecting ? '正在跳转飞书...' : '飞书登录' }}
      </Button>

      <div class="relative flex items-center" role="separator">
        <div class="w-full border-t border-border" />
        <span class="shrink-0 bg-card px-space-3 text-caption text-muted-foreground">或使用邮箱密码登录</span>
        <div class="w-full border-t border-border" />
      </div>
    </div>

    <Alert v-else-if="isTeamLogin && teamInvite !== null" variant="info">
      <AlertDescription>当前团队未开启飞书登录，请使用邮箱和密码登录。</AlertDescription>
    </Alert>

    <Alert v-else-if="isTeamLogin && teamInviteError !== ''" variant="destructive">
      <AlertDescription>{{ teamInviteError }}</AlertDescription>
    </Alert>

    <form class="grid gap-space-4" novalidate @submit.prevent="handleLogin">
      <InputField
        id="login-email"
        v-model="loginForm.email"
        label="邮箱"
        type="email"
        placeholder="name@example.com"
        autocomplete="email"
        required
        :disabled="loading || feishuRedirecting"
        :error="loginErrors.email"
      />
      <InputField
        id="login-password"
        v-model="loginForm.password"
        label="密码"
        type="password"
        placeholder="请输入密码"
        autocomplete="current-password"
        required
        :disabled="loading || feishuRedirecting"
        :error="loginErrors.password"
      />
      <Button
        type="submit"
        :variant="canUseFeishuLogin ? 'outline' : 'default'"
        size="lg"
        class="w-full"
        :disabled="loading || feishuRedirecting"
      >
        <Loader2 v-if="loading" class="size-icon-sm animate-spin" aria-hidden="true" />
        登录
      </Button>
    </form>

    <template #footer>
      <p class="m-0">
        还没有账号？
        <RouterLink to="/signup" class="font-medium text-brand hover:underline">创建账号</RouterLink>
      </p>
    </template>
  </AuthShell>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { toast } from 'vue-sonner'
import { Loader2, LogIn } from 'lucide-vue-next'
import { authApi } from '@/api/auth'
import { oauthApi, type InviteLoginOptionsResponse } from '@/api/oauth'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { InputField } from '@/components/crmwolf'
import AuthShell from '@/layouts/AuthShell.vue'
import { loginFormSchema } from '@/schemas/auth'
import { useTeamStore } from '@/stores/team'
import { useUserStore } from '@/stores/user'
import { handleApiError, isNotFoundError } from '@/utils/errorHandler'
import { logger } from '@/utils/logger'
import {
  consumeAuthReturnPath,
  createAuthReturnQuery,
  getSafeAuthReturnPath,
  rememberOAuthReturnPath,
} from '@/utils/authRecovery'
const route = useRoute()
const router = useRouter()
const userStore = useUserStore()
const teamStore = useTeamStore()

const loading = ref(false)
const teamInviteLoading = ref(false)
const feishuRedirecting = ref(false)
const teamInvite = ref<InviteLoginOptionsResponse | null>(null)
const teamInviteError = ref('')
let inviteLoadSeq = 0

const inviteCode = computed(() => {
  const code = route.params['code']
  return typeof code === 'string' ? code.trim() : ''
})
const isTeamLogin = computed(() => inviteCode.value.length > 0)
const canUseFeishuLogin = computed(() => teamInvite.value?.feishu_login_enabled === true)
const shellDescription = computed(() => {
  if (teamInvite.value !== null) {
    return teamInvite.value.feishu_login_enabled
      ? `登录 ${teamInvite.value.team_name}`
      : `${teamInvite.value.team_name} · 使用邮箱和密码进入系统`
  }
  return '使用邮箱和密码进入系统'
})

async function loadTeamInvite(code: string): Promise<void> {
  inviteLoadSeq += 1
  const requestSeq = inviteLoadSeq
  teamInvite.value = null
  teamInviteError.value = ''
  feishuRedirecting.value = false

  if (code.length === 0) {
    teamInviteLoading.value = false
    return
  }

  teamInviteLoading.value = true
  try {
    const options = await oauthApi.getInviteOptions(code)
    if (requestSeq !== inviteLoadSeq) return
    teamInvite.value = options
  } catch (error: unknown) {
    if (requestSeq !== inviteLoadSeq) return
    teamInviteError.value = isNotFoundError(error)
      ? '未找到对应团队或邀请码已失效，请检查链接或使用邮箱密码登录。'
      : '团队飞书配置加载失败，请刷新重试或使用邮箱密码登录。'
  } finally {
    if (requestSeq === inviteLoadSeq) {
      teamInviteLoading.value = false
    }
  }
}

watch(inviteCode, (code) => {
  void loadTeamInvite(code)
}, { immediate: true })

async function handleFeishuLogin(): Promise<void> {
  const invite = teamInvite.value
  if (invite === null || !invite.feishu_login_enabled || feishuRedirecting.value) return

  feishuRedirecting.value = true
  try {
    const safeReturnPath = getSafeAuthReturnPath(route.query['redirect'])
    if (safeReturnPath !== null) {
      rememberOAuthReturnPath(safeReturnPath)
    }
    const response = await oauthApi.getFeishuLoginUrl(invite.code)
    window.location.assign(response.auth_url)
  } catch (error: unknown) {
    feishuRedirecting.value = false
    handleApiError(error, '发起飞书登录')
  }
}
const loginForm = reactive({
  email: '',
  password: '',
})
const loginErrors = reactive({
  email: '',
  password: '',
})

function validateLoginForm(): boolean {
  loginErrors.email = ''
  loginErrors.password = ''

  const result = loginFormSchema.safeParse(loginForm)
  if (!result.success) {
    for (const error of result.error.errors) {
      const field = error.path[0] as keyof typeof loginErrors
      if (field in loginErrors) loginErrors[field] = error.message
    }
    return false
  }
  return true
}

async function handleLogin(): Promise<void> {
  if (!validateLoginForm()) return

  loading.value = true
  try {
    const res = await authApi.loginWithPassword({
      email: loginForm.email,
      password: loginForm.password,
    })

    userStore.setToken(res.access_token)
    const user = res.user

    try {
      const roles = await authApi.getUserRoles()
      userStore.setUserInfo({ ...user, roles })
    } catch (roleError) {
      logger.warn('[Login]', '获取用户角色失败', { error: roleError })
      userStore.setUserInfo(user)
    }

    toast.success('登录成功', { description: '欢迎使用 CRM 系统' })

    const returnPath = consumeAuthReturnPath(route.query['redirect'])
    try {
      await teamStore.fetchUserTeams()
      if (inviteCode.value.length > 0) {
        const matchedTeam = teamStore.teams.find(team => team.code === inviteCode.value)
        if (matchedTeam !== undefined && teamStore.currentTeam?.id !== matchedTeam.id) {
          try {
            await teamStore.switchTeam(matchedTeam.id)
          } catch (switchError) {
            logger.warn('[Login]', '登录后切换到邀请码对应团队失败', { error: switchError })
          }
        }
      }
      if (teamStore.hasTeam()) {
        void router.replace(returnPath ?? '/assistant')
      } else {
        void router.replace({ name: 'Onboarding', query: createAuthReturnQuery(returnPath) })
      }
    } catch {
      // A failed team request is not equivalent to an empty team list.
      void router.replace({ name: 'TeamUnavailable', query: createAuthReturnQuery(returnPath) })
    }
  } catch (error: unknown) {
    handleApiError(error, '登录', {
      password: {
        title: '密码错误',
        description: '密码不正确，请检查输入或尝试重置密码',
      },
      email: {
        title: '邮箱未注册',
        description: '该邮箱尚未注册，请检查邮箱地址或创建账号',
      },
      invalid: {
        title: '密码错误',
        description: '密码不正确，请检查输入或尝试重置密码',
      },
      'not found': {
        title: '邮箱未注册',
        description: '该邮箱尚未注册，请检查邮箱地址或创建账号',
      },
    })
  } finally {
    loading.value = false
  }
}
</script>
