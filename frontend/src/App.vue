<script setup lang="ts">
import { ref } from "vue";
type Endpoint = {
  path: string;
  present: boolean;
  missing_parameters: string[];
  enabled: boolean;
  audit_class: string;
};
type Result = {
  healthy: boolean;
  version: string;
  compatibility: string;
  endpoints: Endpoint[];
};
const pages = [
  "首页",
  "数据源管理",
  "账号管理",
  "联系人管理",
  "API 诊断",
  "设置",
];
const page = ref("首页");
const address = ref("http://127.0.0.1:10392");
const result = ref<Result | null>(null);
const error = ref("");
const loading = ref(false);
async function diagnose() {
  loading.value = true;
  error.value = "";
  try {
    const response = await fetch(
      "/api/sources/diagnose?url=" + encodeURIComponent(address.value),
    );
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "连接失败");
    result.value = data;
  } catch (e) {
    error.value = e instanceof Error ? e.message : "连接失败";
    result.value = null;
  } finally {
    loading.value = false;
  }
}
</script>
<template>
  <div class="shell">
    <aside>
      <div class="brand">
        <span class="logo">W</span>
        <div><strong>Wrapped Studio</strong><small>微信年度总结</small></div>
      </div>
      <nav>
        <button
          v-for="(item, i) in pages"
          :key="item"
          :class="{ active: page === item }"
          @click="page = item"
        >
          <span class="nav-icon">{{
            ["▦", "◉", "♙", "☷", "⌁", "⚙"][i]
          }}</span>{{ item }}
        </button>
      </nav>
      <div class="aside-foot">本地工作区 · Stage 0/1</div>
    </aside>
    <main>
      <header>
        <div>
          <div class="eyebrow">WECHAT WRAPPED STUDIO</div>
          <h1>{{ page }}</h1>
          <p>在本机安全地连接和检查数据源。</p>
        </div>
        <span class="badge">● 仅本机访问</span>
      </header>
      <template v-if="page === '首页'"
        ><div class="hero">
          <div>
            <div class="eyebrow">YOUR LOCAL WORKSPACE</div>
            <h2>让回忆，慢慢浮现。</h2>
            <p>连接数据源并检查接口状态，为年度总结做好准备。</p>
            <button class="primary" @click="page = '数据源管理'">
              检查数据源 →
            </button>
          </div>
          <div class="hero-mark">✦</div>
        </div>
        <div class="grid">
          <article>
            <small>服务状态</small>
            <h2>
              {{ result ? (result.healthy ? "已连接" : "异常") : "未检测" }}
            </h2>
            <p>运行连接测试查看状态</p>
          </article>
          <article>
            <small>账号数量</small>
            <h2>—</h2>
            <p>数据接口等待安全审计</p>
          </article>
          <article>
            <small>联系人概览</small>
            <h2>—</h2>
            <p>尚未读取任何联系人</p>
          </article>
        </div></template
      >
      <template v-else-if="page === '数据源管理' || page === 'API 诊断'"
        ><section class="panel">
          <h2>连接诊断</h2>
          <p>仅支持 127.0.0.1 的 HTTP 地址。地址仅在当前页面会话中使用。</p>
          <label for="address">API 地址</label>
          <div class="input-row">
            <input id="address" v-model="address" /><button
              class="primary"
              :disabled="loading"
              @click="diagnose"
            >
              {{ loading ? "检测中…" : "测试连接" }}
            </button>
          </div>
          <p v-if="error" class="error">{{ error }}</p>
          <div v-if="result" class="diagnosis">
            <p>
              健康状态：{{ result.healthy ? "正常" : "异常" }} · 版本：{{
                result.version
              }}
            </p>
            <p>{{ result.compatibility }}</p>
            <div
              v-for="entry in result.endpoints"
              :key="entry.path"
              class="endpoint"
            >
              <code>{{ entry.path }}</code><span
                >{{ entry.present ? "已发现" : "未发现" }} ·
                {{
                  entry.missing_parameters.length
                    ? "缺少 " + entry.missing_parameters.join(", ")
                    : "参数存在"
                }}
                · 审计 {{ entry.audit_class }} · 未启用</span
              >
            </div>
          </div>
        </section></template
      >
      <section v-else-if="page === '设置'" class="panel">
        <h2>隐私与存储</h2>
        <p>当前版本不保存账号、联系人、消息或报告。连接地址不会持久化。</p>
        <p>项目缓存、日志及报告目录已加入 Git 忽略规则。</p>
      </section>
      <section v-else class="panel">
        <h2>{{ page }}</h2>
        <p>等待上游接口和辅助函数的无副作用审计；当前没有读取个人数据。</p>
      </section>
      <footer>WeChat Wrapped Studio · 本地优先 · 当前为安全诊断版本</footer>
    </main>
  </div>
</template>
