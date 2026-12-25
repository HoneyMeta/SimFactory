<template>
  <div class="login" :class="{ art: !!bg }">
    <LangSwitch class="lang-pos" />
    <div class="lg-card">
    <div class="intro">
      <img v-if="bg" class="lg-art" :src="bg" alt="" />
      <img :src="logoSrc()" :alt="$t('common.simfactory')" :class="{ word: wordmark }" />
      <h1 v-if="!wordmark">{{ $t('common.simfactory') }}</h1>
      <p>{{ $t('layout.industrialDigitalTwinSimulationPlatf') }}</p>
      <ul>
        <li><el-icon><Check /></el-icon>{{ $t('login.realisticSignalsDrivenByProcess') }}</li>
        <li><el-icon><Check /></el-icon>{{ $t('login.scenarioOrchestrationExperimentsAndO') }}</li>
        <li><el-icon><Check /></el-icon>{{ $t('login.integrationTestingForMesScada') }}</li>
        <li><el-icon><Check /></el-icon>{{ $t('login.plcLabCoursesLadderDiagram') }}</li>
      </ul>
    </div>
    <!-- Desktop client: server address + server account (from "Users & Roles" in the web app), or standalone use without a server -->
    <div v-if="desk.on" class="box">
      <img class="lg-mark" :src="logoSrc()" :alt="$t('common.simfactory')" /><h2>{{ $t('common.signIn') }}</h2>
      <el-form @submit.prevent="goDesk" label-position="top">
        <!-- 5.0: connect to Honey Cloud by default; schools/companies with self-hosted servers enter their own address (button, not an input, to preserve the input order below) -->
        <div class="srv-pick" data-k="login-srv-pick">
          <button type="button" :class="{ on: srvKind === 'cloud' }" data-k="login-cloud" :disabled="busy" @click="pickCloud">{{ $t('login.honeyCloud') }}</button>
          <button type="button" :class="{ on: srvKind === 'own' }" data-k="login-own" :disabled="busy" @click="pickOwn">{{ $t('login.schoolOrganizationServer') }}</button>
        </div>
        <div v-if="srvKind === 'cloud' && !cloudReady" class="cloud-tip">{{ $t('login.theHoneyCloudUrlIs') }}</div>
        <el-form-item :label="srvKind === 'cloud' ? $t('login.serverUrlHoneyCloud') : $t('login.serverUrl')">
          <el-input v-model="srv" size="large" :placeholder="$t('login.exampleHttp1921681')" :disabled="busy">
            <template #prefix><el-icon><Link /></el-icon></template>
          </el-input>
        </el-form-item>
        <el-form-item :label="$t('common.username')"><el-input v-model="u" size="large" :disabled="busy" /></el-form-item>
        <el-form-item :label="$t('common.password')"><el-input v-model="p" type="password" size="large" show-password :disabled="busy" @keyup.enter="goDesk" /></el-form-item>
        <el-button type="primary" size="large" style="width:100%" :loading="busy" @click="goDesk">{{ $t('common.signIn') }}</el-button>
      </el-form>
      <div class="demo">{{ $t('login.useYourWebAccountCreated') }}</div>
      <div v-if="alone" class="alone"><el-button link type="info" :disabled="busy" @click="goAlone">{{ $t('login.useStandaloneMode') }}</el-button></div>
      <div class="foot">{{ $t('login.simfactory0DesktopClientHoneymeta', [desk.version]) }}</div>
    </div>
    <!-- First run of a production install (no administrator yet): create one here (GET/POST /api/setup/admin) -->
    <div v-else-if="setup.needed" class="box" data-test="setup-admin">
      <img class="lg-mark" :src="logoSrc()" :alt="$t('common.simfactory')" /><h2>{{ $t('login.setupTitle') }}</h2>
      <el-form @submit.prevent="createAdmin" label-position="top">
        <el-form-item :label="$t('login.setupName')"><el-input v-model="setup.name" size="large" autofocus /></el-form-item>
        <el-form-item :label="$t('common.username')"><el-input v-model="setup.username" size="large" /></el-form-item>
        <el-form-item :label="$t('login.setupPw')"><el-input v-model="setup.pw" type="password" size="large" show-password /></el-form-item>
        <el-form-item :label="$t('login.setupPw2')"><el-input v-model="setup.pw2" type="password" size="large" show-password @keyup.enter="createAdmin" /></el-form-item>
        <el-button type="primary" size="large" style="width:100%" :loading="busy" @click="createAdmin">{{ $t('login.setupBtn') }}</el-button>
      </el-form>
      <div class="demo">{{ $t('login.setupIntro') }}</div>
    </div>
    <div v-else class="box">
      <img class="lg-mark" :src="logoSrc()" :alt="$t('common.simfactory')" /><h2>{{ $t('common.signIn') }}</h2>
      <el-form @submit.prevent="go" label-position="top">
        <el-form-item :label="$t('common.username')"><el-input v-model="u" size="large" autofocus /></el-form-item>
        <el-form-item :label="$t('common.password')"><el-input v-model="p" type="password" size="large" show-password @keyup.enter="go" /></el-form-item>
        <el-button type="primary" size="large" style="width:100%" :loading="busy" @click="go">{{ $t('common.signIn') }}</el-button>
      </el-form>
      <!-- 7.0.4 Visitor trial (server started with VF_VISITOR=1): a time-limited student account without sign-up -->
      <div v-if="visitor" class="pj-try" data-k="login-try">
        <el-button size="large" style="width:100%" :loading="tryBusy" :disabled="busy" @click="goTry">{{ $t('login.tryWithoutAccount') }}</el-button>
        <div class="pj-try-note">{{ $t('login.tryNote', [visitor.minutes]) }}</div>
      </div>
      <div class="demo">{{ $t('login.studentsAndTeachersShouldSign') }}<br>{{ $t('login.seeTheInstallationInstructionsFor') }}</div>
      <div class="foot">{{ $t('login.honeymetaTechnologyZhengzhouCoLtd') }}</div>
    </div>
    </div>
    <!-- Initial-password login: change the password first (enter the new password twice, with clear rules). Required for students/teachers; admins/engineers can choose "Later" -->
    <PasswordDialog v-model="pwOpen" :old="pwOld" :must="pwMust" :title="$t('opsApp.changeYourInitialPassword')" :later-text="pwMust ? '' : $t('common.maybeLater')"
                    :intro="$t('login.youAreUsingTheInitial') + (pwMust ? '' : $t('login.changeItBeforeProductionDeployment'))" @done="pwDone" @later="pwDone" />
  </div>
</template>

<script setup lang="ts">
import { $t, isZh } from '../i18n';
import { ElMessage } from 'element-plus';
import { computed, onMounted, reactive, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { desk, get, loadSession, post, session, setDeskSession } from '../api';
import PasswordDialog from '../components/PasswordDialog.vue';
import LangSwitch from '../components/LangSwitch.vue';
import { homeFor } from '../start/recent';
import { brand, firstBrand, loadBrand, logoFor, markUrl, themed } from '../brand';

loadBrand();
// Left illustration (login-bg artwork; top 45% reserved for logo and introduction); light theme only
const bg = computed(() => (brand.loaded ? themed('login-bg').src : ''));
// the delivered wordmark images spell the Chinese brand name: English shows the mark + a text title instead
const wordmark = computed(() => isZh && brand.loaded && !!firstBrand('logo-dark.png', 'logo-light.png'));
const logoSrc = () => (wordmark.value ? logoFor() : markUrl());


const u = ref(''), p = ref(''), busy = ref(false);
const WEAK = ['honey123', '123456', 'teach123'];   // Initial passwords from installation or roster import: require a password change on login
const router = useRouter(), route = useRoute();
const srv = ref('');
const cloud = ref(''), cloudReady = ref(false), alone = ref(true);   // alone: the installer can hide standalone use (server.json)
const norm = (s: string) => s.trim().replace(/\/+$/, '').toLowerCase();
const srvKind = computed(() => (cloud.value && norm(srv.value) === norm(cloud.value) ? 'cloud' : 'own'));
function pickCloud() { srv.value = cloud.value; }
function pickOwn() { if (srvKind.value === 'cloud') srv.value = ''; }
const setup = reactive({ needed: false, name: '', username: 'admin', pw: '', pw2: '' });
const visitor = ref<{ minutes: number } | null>(null), tryBusy = ref(false);   // 7.0.4 visitor trial: shown when the server offers it
onMounted(async () => {
  if (!desk.on) {
    // production install without any administrator yet (backend: GET /api/setup/admin -> { needed }); older servers: 404 -> normal login
    try {
      const r = await fetch('/api/setup/admin');
      if (r.ok) { const j = await r.json(); setup.needed = !!j.needed; visitor.value = j.visitor || null; }
    } catch { /* */ }
    if (route.query.ended === 'try') ElMessage.info($t('login.tryEnded'));
    return;
  }
  try {
    const i = await (await fetch('/api/desktop/login_info')).json();
    srv.value = i.server || ''; u.value = u.value || i.username || '';
    cloud.value = i.cloud || ''; cloudReady.value = !!i.cloud_ready; alone.value = i.standalone !== false;
  } catch { /* */ }
});
/** Desktop client: the local service logs in to the server (keeping the server token locally) and gives the web page a local session. */
async function goDesk() {
  if (!srv.value.trim()) { ElMessage.warning($t('login.enterTheServerUrlAsk')); return; }
  busy.value = true;
  try {
    const r = await post('/api/desktop/login', { server: srv.value, username: u.value, password: p.value });
    setDeskSession(r);
    if (r.offline) ElMessage.warning($t('login.theServerIsCurrentlyUnreachable'));
    await afterLogin(p.value, !!r.must_change_pw);
  } finally { busy.value = false; }
}
async function goAlone() {
  busy.value = true;
  try {
    setDeskSession(await post('/api/desktop/standalone', {}));
    await afterLogin('');
  } finally { busy.value = false; }
}
/** Post-login destination: return to next if redirected from a protected page; otherwise open the start page (Teaching / All Factories if "Show welcome page on startup" is off). */
const nextOr = (role: string) => { const n = (route.query.next as string) || ''; return n && n !== '/' ? n : homeFor(role); };
async function afterLogin(pw: string, must = false) {
  await loadSession();
  if (pw && (WEAK.includes(pw) || must)) await forceChange(pw, ['student', 'teacher'].includes(session.user?.role) || must);
  const role = session.user?.role;
  router.replace(nextOr(role));
}
/** 7.0.4 Visitor trial: the server creates a temporary student account (deleted when the time is up) and returns a session like /api/login. */
async function goTry() {
  tryBusy.value = true;
  try {
    const r = await post('/api/visitor/start', {});
    session.token = r.token; localStorage.setItem('vf_token', r.token);
    await loadSession();
    router.replace(homeFor('student'));
  } catch { /* post() already showed the reason (all places taken, try again in a few seconds) */ } finally { tryBusy.value = false; }
}
async function createAdmin() {
  if (setup.pw.length < 8) { ElMessage.warning($t('login.setupShort')); return; }
  if (setup.pw !== setup.pw2) { ElMessage.warning($t('login.setupMismatch')); return; }
  busy.value = true;
  try {
    const r = await post('/api/setup/admin', { username: setup.username.trim(), password: setup.pw, name: setup.name.trim() || setup.username.trim() });
    session.token = r.token; localStorage.setItem('vf_token', r.token);
    await loadSession();
    router.replace(nextOr(session.user?.role));
  } finally { busy.value = false; }
}
async function go() {
  busy.value = true;
  try {
    const r = await post('/api/login', { username: u.value, password: p.value });
    session.token = r.token; localStorage.setItem('vf_token', r.token);
    await loadSession();
    // 5.0: admin-issued temporary passwords must also be changed first (teachers created by org admins, imported students, org admins created by operations)
    const tm = await get('/api/teach/me', true).catch(() => null);
    if (WEAK.includes(p.value) || tm?.must_change_password) await forceChange(p.value, ['student', 'teacher', 'orgadmin'].includes(session.user?.role) || !!tm?.must_change_password);
    const role = session.user?.role;
    router.replace(nextOr(role));
  } finally { busy.value = false; }
}
/** Initial-password login: students/teachers must change it; admins/engineers get one reminder and may choose "Later" (initial passwords are common in automated tests and demos).
 *  The dialog (components/PasswordDialog.vue) requires the new password twice and checks each rule: at least 6 characters, different from the old password, not an initial password. */
const pwOpen = ref(false), pwOld = ref(''), pwMust = ref(false);
let pwResolve: (() => void) | null = null;
function forceChange(old: string, must: boolean) {
  pwOld.value = old; pwMust.value = must; pwOpen.value = true;
  return new Promise<void>((res) => { pwResolve = res; });
}
function pwDone() { pwOpen.value = false; const r = pwResolve; pwResolve = null; r?.(); }
</script>

<style scoped>
/* 7.1: the left side is the "desk" with the machine cell and its hologram twin, the form is a raised sheet on the right (same picture as the app shell) */
.lang-pos { position: fixed; top: 26px; right: 30px; z-index: 5; }
.login { min-height: 100vh; display: flex; color: var(--hm-text);
  background: radial-gradient(760px 520px at 0% 0%, rgba(20, 99, 214, .09), transparent 64%), radial-gradient(820px 560px at 52% 108%, rgba(16, 160, 143, .10), transparent 62%), #f0f6fe; }
.lg-card { flex: 1; min-width: 0; display: grid; grid-template-columns: minmax(0, 1.22fr) minmax(430px, .78fr); }
.intro { position: relative; min-width: 0; padding: clamp(28px, 6vh, 64px) clamp(32px, 5.2vw, 96px) 0; overflow: hidden; } .intro > * { position: relative; }
.intro img { height: 60px; } .intro img.word { height: 44px; width: auto; }
.intro img.lg-art { position: absolute; left: 50%; bottom: -5vh; height: min(88vh, 1240px); width: auto; max-width: none; transform: translateX(-50%); mix-blend-mode: multiply; pointer-events: none; user-select: none; }
.intro h1 { font-size: 34px; font-weight: 700; margin: 12px 0 0; letter-spacing: -.2px; }
.intro p { margin: 12px 0 14px; font-size: 17px; font-weight: 600; letter-spacing: .04em; color: var(--hm-text); }
.intro ul { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(2, max-content); gap: 7px 28px; font-size: var(--hm-fs-sm); color: var(--hm-text-2); }
.intro li { display: flex; align-items: center; gap: 7px; } .intro li .el-icon { color: var(--hm-twin); font-size: 14px; }
.box { margin: 12px 12px 12px 0; padding: 40px 36px 24px; display: flex; flex-direction: column; justify-content: center; background: var(--hm-surface); border: 1px solid var(--hm-border); border-radius: 22px; box-shadow: var(--hm-e3); animation: lg-in .5s var(--hm-ease) both; }
@keyframes lg-in { from { opacity: 0; transform: translateX(18px); } }
@media (prefers-reduced-motion: reduce) { .box { animation: none; } }
.box > * { width: 100%; max-width: 364px; margin-left: auto; margin-right: auto; }
.box .lg-mark { display: none; }
h2 { margin: 0 0 22px; font-size: 27px; font-weight: 700; letter-spacing: -.2px; color: var(--hm-text); }
.box :deep(.el-form-item) { margin-bottom: 16px; } .box :deep(.el-form-item__label) { font-weight: 500; color: var(--hm-text-2); }
.box :deep(.el-form > .el-button) { margin-top: 6px; height: 44px; font-size: 15px; }
.demo { margin-top: 18px; font-size: var(--hm-fs-xs); color: var(--hm-text-3); line-height: 1.7; }
.alone { margin-top: 10px; text-align: center; }
.srv-pick { display: flex; gap: 2px; margin-bottom: 16px; padding: 3px; border-radius: var(--hm-r-md); background: var(--hm-surface-3); }
.srv-pick button { flex: 1; border: 0; background: transparent; border-radius: 6px; padding: 8px 6px; font: inherit; font-size: var(--hm-fs-sm); cursor: pointer; color: var(--hm-text-2); transition: background var(--hm-dur-1), color var(--hm-dur-1); }
.srv-pick button:hover:not(:disabled) { color: var(--hm-text); }
.srv-pick button.on { color: var(--hm-primary); background: var(--hm-surface); font-weight: 600; box-shadow: var(--hm-e1), 0 0 0 1px var(--hm-hairline); }
.cloud-tip { font-size: var(--hm-fs-xs); color: var(--hm-idle-ink); margin: -4px 0 8px; line-height: 1.5; }
.foot { margin-top: 22px; font-size: var(--hm-fs-xs); color: var(--hm-text-3); }
.pj-try { margin-top: 12px; }
.pj-try-note { margin-top: 6px; font-size: var(--hm-fs-xs); color: var(--hm-text-2); line-height: 1.6; }
@media (max-width: 1100px) { .intro ul { grid-template-columns: max-content; } }
@media (max-width: 900px) {
  .lg-card { grid-template-columns: minmax(0, 1fr); align-items: center; justify-items: center; } .intro { display: none; }
  .box { width: min(440px, calc(100% - 24px)); margin: 64px 12px 24px; box-sizing: border-box; } .box .lg-mark { display: block; width: auto; height: 34px; margin: 0 auto 18px; }
}
</style>
