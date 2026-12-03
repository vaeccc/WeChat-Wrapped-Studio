<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import {
  account,
  calculateReport,
  conversations,
  demoMessages,
  type Scope,
} from "./annual";

const mode = ref<Scope["kind"]>("all");
const source = ref<"demo" | "real">("demo");
const selectedId = ref("friend-xiaoyu");
const selectedConversation = computed(
  () =>
    conversations.find((c) => c.id === selectedId.value) ?? conversations[0],
);
const scope = computed<Scope>(() =>
  mode.value === "all"
    ? { accountId: account.id, kind: "all" }
    : {
        accountId: account.id,
        kind: mode.value,
        conversationId: selectedId.value,
      },
);
type RealResponse = {
  source: "real";
  account_id: string;
  account_label: string;
  year: number;
  kind: "all" | "person" | "group";
  conversation_id: string | null;
  conversation_name: string | null;
  total_messages: number;
  actual_min_timestamp: number | null;
  actual_max_timestamp: number | null;
  monthly: (number | null)[];
  daily: Record<string, number>;
  hours: number[];
  weekdays: number[];
  threads: {
    id: string;
    name: string;
    kind: "person" | "group" | "unknown";
    members: number | null;
    count: number;
    outgoing: null;
  }[];
  conversations: {
    id: string;
    name: string;
    kind: "person" | "group";
    messages: number;
  }[];
  types_summary: { name: string; count: number; percent: number }[];
  raw_type_counts: Record<string, number>;
  coverage: {
    status: string;
    complete_year: false;
    date_start: string | null;
    date_end: string | null;
    matched_messages_in_selected_snapshots: number;
    all_time_matched_messages: number;
    matched_tables: number;
    excluded_tables: number;
    excluded_all_time_rows: number;
    excluded_selected_year_rows: number;
    unrecognized_message_tables: number;
    pages_read_rowid_ascending: number;
    unmapped_sessions: number;
    unclassified_conversations: number;
    multi_table_conversations: number;
    multi_table_rows_retained: number;
    cross_shard_deduplication: false;
    unknown_timestamps: number;
    message_type_mapping_verified: false;
    sender_direction_verified: false;
    snapshot_hash_stable: true;
    read_only: true;
    other_snapshots_not_merged: number;
  };
};
type DisplayThread = {
  id: string;
  name: string;
  kind: "person" | "group" | "unknown";
  peer: string;
  members: number | null;
  count: number;
  outgoing: number | null;
};
type DisplayReport = Omit<
  ReturnType<typeof calculateReport>,
  "monthly" | "threads" | "outgoing" | "incoming"
> & {
  monthly: (number | null)[];
  threads: DisplayThread[];
  outgoing: number | null;
  incoming: number | null;
  totalMessages: number;
  year: number;
  source: "demo" | "real";
  coverage: RealResponse["coverage"] | null;
};
const realReport = ref<RealResponse | null>(null);
const realLoading = ref(false);
const realError = ref("");
let realRequestNumber = 0;
const demoReport = computed(() => calculateReport(demoMessages, scope.value));
const realConversations = computed(() => realReport.value?.conversations ?? []);
const availableConversations = computed(() =>
  source.value === "demo"
    ? conversations.filter((conversation) => conversation.kind === mode.value)
    : realConversations.value.filter(
        (conversation) => conversation.kind === mode.value,
      ),
);
const report = computed<DisplayReport>(() => {
  if (source.value === "demo") {
    const demo = demoReport.value;
    return {
      ...demo,
      threads: demo.threads.map((thread) => ({
        ...thread,
        peer: thread.peer,
        outgoing: thread.outgoing,
      })),
      totalMessages: demo.rows.length,
      year: account.year,
      source: "demo",
      coverage: null,
    };
  }
  if (!realReport.value) {
    const empty = calculateReport([], {
      accountId: "local-pending",
      kind: "all",
    });
    return {
      ...empty,
      scopeMemories: [],
      keywords: [],
      rows: [],
      threads: [],
      totalMessages: 0,
      year: 2025,
      source: "real",
      coverage: null,
      outgoing: null,
      incoming: null,
    };
  }
  const data = realReport.value;
  const empty = calculateReport([], {
    accountId: data.account_id,
    kind: "all",
  });
  const monthCounts = data.monthly.map((count) => count ?? 0);
  const peakMonth = monthCounts.indexOf(Math.max(...monthCounts));
  const dayMap = new Map(Object.entries(data.daily));
  const peakDay = [...dayMap.entries()].sort((a, b) => b[1] - a[1])[0];
  const realThreads: DisplayThread[] = data.threads.map((thread) => ({
    ...thread,
    peer: thread.name,
  }));
  return {
    ...empty,
    rows: [],
    monthly: data.monthly,
    dayMap,
    hours: data.hours,
    typesSummary: data.types_summary,
    threads: realThreads,
    keywords: [],
    scopeMemories: [],
    activeDays: dayMap.size,
    peakDay,
    peakMonth,
    peakHour: data.hours.indexOf(Math.max(...data.hours)),
    weekday: data.weekdays,
    outgoing: null,
    incoming: null,
    averagePerDay: dayMap.size
      ? Math.round(data.total_messages / dayMap.size)
      : 0,
    totalMessages: data.total_messages,
    year: data.year,
    source: "real",
    coverage: data.coverage,
  };
});
const reportName = computed(() =>
  source.value === "real"
    ? (realReport.value?.account_label ?? "本地账号")
    : account.name,
);
const reportYear = computed(() =>
  source.value === "real" ? (realReport.value?.year ?? 2025) : account.year,
);
const reportConversationLabel = computed(() =>
  source.value === "real"
    ? (realReport.value?.conversation_name ??
      realConversations.value.find((item) => item.id === selectedId.value)
        ?.name ??
      "所选会话")
    : selectedConversation.value.name,
);
async function fetchRealReport() {
  const requestNumber = ++realRequestNumber;
  realLoading.value = true;
  realError.value = "";
  realReport.value = null;
  const query = new URLSearchParams({ year: "2025", kind: mode.value });
  if (mode.value !== "all") query.set("conversation_id", selectedId.value);
  try {
    const response = await fetch(
      `/api/local-data/real-report?${query.toString()}`,
    );
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "本地副本读取失败");
    if (requestNumber === realRequestNumber)
      realReport.value = data as RealResponse;
  } catch (e) {
    if (requestNumber === realRequestNumber) {
      realError.value = e instanceof Error ? e.message : "本地副本读取失败";
      realReport.value = null;
    }
  } finally {
    if (requestNumber === realRequestNumber) realLoading.value = false;
  }
}
watch([source, mode, selectedId], () => {
  if (source.value === "demo") {
    if (mode.value !== "all") {
      const choices = conversations.filter(
        (conversation) => conversation.kind === mode.value,
      );
      if (
        !choices.some((conversation) => conversation.id === selectedId.value) &&
        choices[0]
      ) {
        selectedId.value = choices[0].id;
      }
    }
    return;
  }
  if (mode.value !== "all") {
    const choices = realConversations.value.filter(
      (conversation) => conversation.kind === mode.value,
    );
    if (!choices.some((conversation) => conversation.id === selectedId.value)) {
      if (choices[0]) selectedId.value = choices[0].id;
      else
        realError.value =
          mode.value === "person"
            ? "副本中没有可确认的单人会话。"
            : "副本中没有可确认的群聊会话。";
      if (!choices.length) realReport.value = null;
      return;
    }
  }
  void fetchRealReport();
});
const sections = [
  "封面",
  "年度总览",
  "十二个月",
  "活跃日历",
  "聊天时刻",
  "好友互动",
  "群聊时光",
  "年度关键词",
  "重要时刻",
  "精选回忆",
  "年度总结",
];
const activeSection = ref(0);
const diagnosisOpen = ref(false);
const address = ref("http://127.0.0.1:10392");
const loading = ref(false);
const error = ref("");
const result = ref<{
  healthy: boolean;
  version: string;
  compatibility: string;
  endpoints: {
    path: string;
    present: boolean;
    missing_parameters: string[];
    audit_class: string;
  }[];
} | null>(null);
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
async function jump(index: number) {
  activeSection.value = index;
  await nextTick();
  document
    .getElementById(`scene-${index}`)
    ?.scrollIntoView({ behavior: "smooth", block: "start" });
}
function onScroll() {
  const nodes = sections.map((_, i) => document.getElementById(`scene-${i}`));
  let nearest = 0;
  nodes.forEach((node, i) => {
    if (node && node.getBoundingClientRect().top < window.innerHeight * 0.55)
      nearest = i;
  });
  activeSection.value = nearest;
}
onMounted(() => window.addEventListener("scroll", onScroll, { passive: true }));
onUnmounted(() => window.removeEventListener("scroll", onScroll));
const monthTotal = computed(() =>
  Math.max(...report.value.monthly.map((count) => count ?? 0), 1),
);
const maxHour = computed(() => Math.max(...report.value.hours, 1));
const maxDay = computed(() => Math.max(...report.value.dayMap.values(), 1));
const calendarCells = computed(() => {
  const start = new Date(Date.UTC(reportYear.value, 0, 1)).getUTCDay();
  const total =
    reportYear.value % 4 === 0 &&
    (reportYear.value % 100 !== 0 || reportYear.value % 400 === 0)
      ? 366
      : 365;
  return [
    ...Array(start).fill(null),
    ...Array.from({ length: total }, (_, i) => {
      const d = new Date(Date.UTC(reportYear.value, 0, i + 1, 0));
      return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`;
    }),
  ];
});
const conversationLabel = computed(() =>
  source.value === "real"
    ? reportConversationLabel.value
    : mode.value === "person"
      ? `${selectedConversation.value.peer} 和 ${account.name}`
      : selectedConversation.value.name,
);
function density(date: string | null) {
  if (!date) return "";
  const value = report.value.dayMap.get(date);
  if (value === undefined)
    return source.value === "real" ? "level-unverified" : "level-0";
  if (!value) return "level-0";
  const level = Math.min(4, Math.ceil((value / maxDay.value) * 4));
  return `level-${level}`;
}
</script>

<template>
  <div class="report-app">
    <div class="topbar">
      <a class="wordmark" href="#scene-0" @click.prevent="jump(0)"
        ><span class="brand-mark">W</span><span>WRAPPED <i>STUDIO</i></span></a
      >
      <div class="top-meta">
        <div class="source-switch" aria-label="报告数据来源">
          <button
            :class="{ active: source === 'demo' }"
            @click="source = 'demo'"
          >
            DEMO
          </button>
          <button
            :class="{ active: source === 'real' }"
            @click="source = 'real'"
          >
            本地真实数据
          </button>
        </div>
        <span class="demo-pill" :class="{ real: source === 'real' }"
          ><b></b
          >{{
            source === "real" ? "REAL DATA · 本机只读" : "DEMO · 合成数据"
          }}</span
        ><button class="tool-link" @click="diagnosisOpen = true">
          本地数据源诊断 ↗
        </button>
      </div>
    </div>
    <nav class="chapter-nav" aria-label="报告章节">
      <button
        v-for="(chapter, i) in sections"
        :key="chapter"
        :class="{ current: activeSection === i }"
        @click="jump(i)"
      >
        <em>{{ String(i + 1).padStart(2, "0") }}</em><span>{{ chapter }}</span>
      </button>
    </nav>
    <div class="mode-switch">
      <span class="mode-caption">浏览范围</span
      ><button :class="{ chosen: mode === 'all' }" @click="mode = 'all'">
        全部聊天</button
      ><button :class="{ chosen: mode === 'person' }" @click="mode = 'person'">
        单人</button
      ><button :class="{ chosen: mode === 'group' }" @click="mode = 'group'">
        群聊</button
      ><select
        v-if="mode !== 'all'"
        v-model="selectedId"
        :aria-label="
          mode === 'person'
            ? source === 'real'
              ? '选择单人会话'
              : '选择好友'
            : '选择群聊'
        "
      >
        <option
          v-for="conversation in availableConversations"
          :key="conversation.id"
          :value="conversation.id"
        >
          {{ conversation.name }}
        </option>
      </select>
    </div>
    <div class="demo-ribbon" :class="{ 'real-ribbon': source === 'real' }">
      <template v-if="source === 'demo'"
        >✦ &nbsp;独立演示报告 · 虚构账号与消息 ·
        不包含任何真实微信数据</template
      >
      <template v-else-if="realLoading"
        >REAL DATA · 正在对冻结副本执行只读分页，请稍候…</template
      >
      <template v-else-if="realReport"
        >REAL DATA · {{ realReport.account_label }} ·
        {{ realReport.coverage.date_start || "无可确认日期" }}—{{
          realReport.coverage.date_end || "无可确认日期"
        }}
        · {{ realReport.total_messages.toLocaleString() }} 条 ·
        {{
          realReport.coverage.status === "partial" ? "部分覆盖" : "快照范围内"
        }}</template
      >
      <template v-else>REAL DATA · 本地只读数据</template>
    </div>
    <div v-if="source === 'real' && realError" class="real-error">
      {{ realError }}
    </div>

    <main class="story">
      <section id="scene-0" class="scene cover">
        <div class="cover-orbit orbit-one"></div>
        <div class="cover-orbit orbit-two"></div>
        <div class="cover-orbit orbit-three"></div>
        <div class="cover-copy">
          <div class="cover-label">
            A YEAR IN MESSAGES <span>✳</span> {{ reportYear }}
          </div>
          <p class="cover-kicker">亲爱的 {{ reportName }}，</p>
          <h1>这一年，<br /><span>我们一直</span><br />在说话。</h1>
          <p class="cover-desc">
            {{
              mode === "all"
                ? source === "real"
                  ? "已读取本机冻结副本中的可关联记录。"
                  : "把这一年的来来往往，轻轻翻阅。"
                : `关于「${conversationLabel}」的这一年，值得慢慢回看。`
            }}
          </p>
          <button class="round-cta" @click="jump(1)">向下翻阅 <b>↓</b></button>
        </div>
        <div class="cover-stamp">
          <span>VOL.</span><strong>25</strong><span>岁末回望</span>
        </div>
        <div class="cover-bottom">
          <span>WECHAT WRAPPED · {{ reportYear }}</span
          ><span>请向下滚动，开启你的年度故事 ↓</span>
        </div>
      </section>

      <section id="scene-1" class="scene overview">
        <div class="section-head">
          <span class="chapter-tag">01 / THE BIG PICTURE</span
          ><span class="side-note">一条消息，是一次小小的抵达。</span>
        </div>
        <div class="overview-content">
          <div>
            <p class="serif-lead">
              {{
                source === "real"
                  ? mode === "all"
                    ? "已关联的本地消息，汇成这一年的时间线。"
                    : `「${conversationLabel}」的本地消息记录。`
                  : mode === "all"
                    ? "你的 2025，写在每一次「叮」里。"
                    : `${conversationLabel}，把日常聊成了故事。`
              }}
            </p>
            <div class="big-stat">
              <strong>{{
                source === "real" && realLoading
                  ? "…"
                  : report.totalMessages.toLocaleString()
              }}</strong><span>条消息<br />在这一年里来回</span>
            </div>
            <p v-if="source === 'demo' || realReport" class="stat-foot">
              在
              <b>{{ report.activeDays }}</b> 个有消息的日子里<br />平均每天留下
              <b>{{ report.averagePerDay }}</b> 条记录。
            </p>
          </div>
          <div class="stat-side">
            <div v-if="source === 'demo'" class="mini-stat">
              <span>你发出的</span
              ><strong>{{ report.outgoing!.toLocaleString() }}</strong
              ><i>条</i>
              <div class="ratio-bar">
                <b
                  :style="{
                    width: `${report.totalMessages ? (report.outgoing! / report.totalMessages) * 100 : 50}%`,
                  }"
                ></b>
              </div>
            </div>
            <div v-if="source === 'demo'" class="mini-stat">
              <span>收到的</span
              ><strong>{{ report.incoming!.toLocaleString() }}</strong
              ><i>条</i>
              <div class="ratio-bar incoming">
                <b
                  :style="{
                    width: `${report.totalMessages ? (report.incoming! / report.totalMessages) * 100 : 50}%`,
                  }"
                ></b>
              </div>
            </div>
            <div v-if="source === 'real'" class="mini-stat unverified-stat">
              <span>发送方向</span><strong>未验证</strong><i>不计算双方比例</i>
              <div class="ratio-bar"><b style="width: 100%"></b></div>
            </div>
            <div v-if="source === 'real'" class="mini-stat unverified-stat">
              <span>消息类型映射</span><strong>保留原值</strong
              ><i>语义未验证</i>
              <div class="ratio-bar"><b style="width: 100%"></b></div>
            </div>
            <div class="aside-note">
              <template v-if="source === 'demo'"
                >不同消息类型一起<br />拼成了这一年的声音
                <span>↘</span></template
              >
              <template v-else
                >只展示可确认的本地统计。<br />正文未验证，不生成关键词与回忆。</template
              >
            </div>
          </div>
        </div>
        <div v-if="source === 'real' && report.coverage" class="coverage-note">
          <b>部分覆盖</b
          ><span
            >报告年份 {{ report.year }} · 可关联分库
            {{ report.coverage.matched_tables }} 张</span
          >
          <span
            >{{ report.coverage.excluded_tables }} 张表无法关联到所选账号，{{
              report.coverage.excluded_selected_year_rows.toLocaleString()
            }}
            条本年度记录未纳入</span
          >
          <span
            >本次读取
            {{ report.coverage.pages_read_rowid_ascending.toLocaleString() }} 个
            rowid 分页；跨分库
            {{ report.coverage.multi_table_rows_retained.toLocaleString() }}
            条候选记录保留，未自动去重。</span
          >
        </div>
        <div class="floating-doodle">✳</div>
      </section>

      <section id="scene-2" class="scene trends">
        <div class="section-head">
          <span class="chapter-tag">02 / MONTH BY MONTH</span
          ><span class="side-note">有些月份，话题特别多。</span>
        </div>
        <h2 class="display-title">
          十二个月，<br /><em>{{
            source === "real" ? "记录起伏不同。" : "十二种心情。"
          }}</em>
        </h2>
        <div class="trend-card">
          <div class="chart-heading">
            <span>每个月都发生了什么</span
            ><small>消息条数 · {{ report.year }}</small>
          </div>
          <div class="bar-chart">
            <div v-for="(count, i) in report.monthly" :key="i" class="bar-col">
              <span
                class="bar-value"
                :class="{
                  show:
                    count !== null &&
                    count === Math.max(...report.monthly.map((n) => n ?? 0)),
                  'no-data': count === null,
                }"
                >{{ count === null ? "—" : count.toLocaleString() }}</span
              >
              <div class="bar-track">
                <div
                  class="bar-fill"
                  :class="{
                    peak: i === report.peakMonth,
                    'no-data': count === null,
                  }"
                  :style="{
                    height: `${count === null ? 3 : Math.max(3, (count / monthTotal) * 100)}%`,
                  }"
                ></div>
              </div>
              <span class="bar-month">{{ i + 1 }}月</span>
            </div>
          </div>
          <div class="chart-note">
            <span class="sun-dot">✳</span>
            <p>
              {{ report.monthNames[report.peakMonth]
              }}{{ source === "real" ? "记录最多" : "最热闹" }}，共
              <b>{{
                report.monthly[report.peakMonth]?.toLocaleString() ??
                "暂无可确认记录"
              }}</b>
              {{
                report.monthly[report.peakMonth] === null ? "" : "条"
              }}。<br />{{
                source === "real"
                  ? "仅按本机可关联分库统计，整体历史覆盖不完整。"
                  : "那些没有特别原因的分享，后来都成了特别。"
              }}
            </p>
          </div>
        </div>
        <div class="margin-scribble">
          每一页<br />都有新的<br />小事发生。<span>↗</span>
        </div>
      </section>

      <section id="scene-3" class="scene calendar-scene">
        <div class="section-head">
          <span class="chapter-tag">03 / LITTLE MOMENTS, OFTEN</span
          ><span class="side-note">{{
            source === "real"
              ? "空白日期不会推断为零。"
              : "日常的刻度，也值得纪念。"
          }}</span>
        </div>
        <div class="calendar-layout">
          <div>
            <h2 class="display-title">那些<br /><em>亮起来的日子。</em></h2>
            <p class="body-copy">
              报告年份中，有
              <b>{{ report.activeDays }}</b>
              个日期包含可读取记录。<br />记录最多的是
              <b>{{ report.peakDay?.[0] || "—" }}</b>，那天聊了
              <b>{{ report.peakDay?.[1] || 0 }}</b> 条。
            </p>
            <div class="calendar-legend">
              <span>安静</span><i class="level-0"></i><i class="level-1"></i
              ><i class="level-2"></i><i class="level-3"></i
              ><i class="level-4"></i><span>热闹</span>
            </div>
          </div>
          <div class="calendar-wrap">
            <div class="weekday-labels">
              <span
                v-for="d in ['日', '一', '二', '三', '四', '五', '六']"
                :key="d"
                >{{ d }}</span
              >
            </div>
            <div class="heatmap">
              <i
                v-for="(date, i) in calendarCells"
                :key="`${date}-${i}`"
                :class="density(date)"
                :title="
                  date
                    ? report.dayMap.has(date)
                      ? `${date} · ${report.dayMap.get(date)} 条`
                      : `${date} · 无可确认记录（不代表零消息）`
                    : ''
                "
              ></i>
            </div>
            <div class="month-labels">
              <span
                v-for="m in [
                  '1月',
                  '2月',
                  '3月',
                  '4月',
                  '5月',
                  '6月',
                  '7月',
                  '8月',
                  '9月',
                  '10月',
                  '11月',
                  '12月',
                ]"
                :key="m"
                >{{ m }}</span
              >
            </div>
          </div>
        </div>
        <div class="calendar-quote">
          “<span>{{
            source === "real" ? "仅显示已关联记录，" : "日子没有白过，"
          }}</span
          ><br /><span>{{
            source === "real" ? "未覆盖部分不补零。" : "它们都在对话里。"
          }}</span
          >”
        </div>
      </section>

      <section id="scene-4" class="scene time-scene">
        <div class="section-head">
          <span class="chapter-tag">04 / AFTER HOURS</span
          ><span class="side-note">{{
            source === "real"
              ? "按 create_time 的本地时区分桶。"
              : "一天之中，想起彼此的时刻。"
          }}</span>
        </div>
        <div class="time-layout">
          <div>
            <h2 class="display-title">
              {{ source === "real" ? "一天之中，" : "夜深了，" }}<br /><em>{{
                source === "real" ? "消息落下的时刻。" : "话还没说完。"
              }}</em>
            </h2>
            <p class="body-copy">
              最常出现的聊天时段，<br />是
              <b>{{ report.peakHour }}:00</b> 左右。
            </p>
            <div v-if="source === 'demo'" class="time-quote">
              “最后一条消息，<br />总是 <i>明天见。</i>”
            </div>
            <div v-else class="time-quote">
              按消息时间字段统计。<br />方向和对话轮次尚未验证。
            </div>
          </div>
          <div class="hours-card">
            <div class="chart-heading">
              <span>消息出现的时间</span><small>按小时统计</small>
            </div>
            <div class="hour-chart">
              <div
                v-for="(count, hour) in report.hours"
                :key="hour"
                class="hour-col"
              >
                <div
                  class="hour-stick"
                  :class="{
                    night: hour >= 20 || hour < 6,
                    peak: hour === report.peakHour,
                  }"
                  :style="{
                    height: `${Math.max(3, (count / maxHour) * 100)}%`,
                  }"
                  :title="`${hour}:00 · ${count} 条`"
                ></div>
                <span v-if="hour % 3 === 0">{{
                  String(hour).padStart(2, "0")
                }}</span>
              </div>
            </div>
            <div class="hour-axis">
              <span>清晨</span><span>中午</span><span>傍晚</span
              ><span>深夜</span>
            </div>
            <div class="weekday-heading">星期分布 · 周一至周日</div>
            <div class="weekday-chart">
              <div
                v-for="(count, day) in report.weekday"
                :key="day"
                class="weekday-col"
              >
                <i
                  :style="{
                    height: `${Math.max(3, (count / Math.max(...report.weekday, 1)) * 100)}%`,
                  }"
                ></i>
                <span>{{
                  ["一", "二", "三", "四", "五", "六", "日"][day]
                }}</span>
                <small>{{ count.toLocaleString() }}</small>
              </div>
            </div>
          </div>
        </div>
        <div class="star star-a">✳</div>
        <div class="star star-b">✦</div>
      </section>

      <section id="scene-5" class="scene people-scene">
        <div class="section-head">
          <span class="chapter-tag">05 / THE PEOPLE WE KEPT CLOSE</span
          ><span class="side-note">{{
            source === "real"
              ? "仅按可关联会话记录计数。"
              : "每段关系，都有自己的频率。"
          }}</span>
        </div>
        <h2 class="display-title">
          {{ source === "real" ? "已关联的单人会话，" : "熟悉的名字，"
          }}<br /><em>{{
            source === "real" ? "按消息数排序。" : "熟悉的声音。"
          }}</em>
        </h2>
        <div class="people-grid">
          <article
            v-for="(thread, i) in report.threads.filter(
              (t) => t.kind === 'person',
            )"
            :key="thread.id"
            class="person-card"
            :class="`person-${i % 4}`"
          >
            <span class="person-index">0{{ i + 1 }}</span>
            <div class="avatar">{{ thread.peer.slice(0, 1) }}</div>
            <span class="person-type">{{
              source === "real" ? "单人会话 · 本地记录" : "一对一 · 年度往来"
            }}</span>
            <h3>{{ thread.name }}</h3>
            <div class="person-count">
              <strong>{{ thread.count.toLocaleString() }}</strong> 条消息
            </div>
            <div class="person-bar">
              <i
                :style="{
                  width: `${report.threads.filter((t) => t.kind === 'person')[0]?.count ? (thread.count / report.threads.filter((t) => t.kind === 'person')[0].count) * 100 : 0}%`,
                }"
              ></i>
            </div>
            <p>
              {{
                source === "real"
                  ? "发送方向未验证，暂不计算双方消息比例。"
                  : `你发出 ${thread.outgoing} 条，对方也认真回应。`
              }}
            </p>
          </article>
          <div class="friend-note">
            <span>✿</span>
            <p v-if="source === 'demo'">
              联系不需要<br />特别的理由。<br /><em>想起你，就发一条。</em>
            </p>
            <p v-else>只展示可关联的<br />单人会话消息计数。</p>
            <i>{{
              source === "real" ? "不补造对话关系" : "关于陪伴的一点小事"
            }}</i>
          </div>
        </div>
      </section>

      <section id="scene-6" class="scene groups-scene">
        <div class="section-head">
          <span class="chapter-tag">06 / THE GROUP CHAT GLOW</span
          ><span class="side-note">{{
            source === "real"
              ? "发送方向与群成员数未验证。"
              : "人多一点，快乐也会多一点。"
          }}</span>
        </div>
        <h2 class="display-title">
          {{ source === "real" ? "已关联的群聊，" : "群聊里，" }}<br /><em>{{
            source === "real" ? "按消息数排序。" : "总有人接住话题。"
          }}</em>
        </h2>
        <div class="groups-layout">
          <article
            v-for="(thread, i) in report.threads.filter(
              (t) => t.kind === 'group',
            )"
            :key="thread.id"
            class="group-card"
            :class="`group-${i}`"
          >
            <div class="group-orbit">✳</div>
            <span class="person-type"
              >{{ thread.members ?? "成员数未知" }} 位群成员 ·
              {{ source === "real" ? "本地记录" : "年度群聊" }}</span
            >
            <h3>{{ thread.name }}</h3>
            <strong>{{ thread.count.toLocaleString() }}</strong><span
              class="group-unit"
              >条消息在这里集合</span
            >
            <div class="person-bar">
              <i
                :style="{
                  width: `${report.threads.filter((t) => t.kind === 'group')[0]?.count ? (thread.count / report.threads.filter((t) => t.kind === 'group')[0].count) * 100 : 0}%`,
                }"
              ></i>
            </div>
            <p>
              {{
                source === "real"
                  ? "发送方向未验证，暂不计算主动程度。"
                  : `你发出 ${thread.outgoing} 条。一起热闹，一起分享。`
              }}
            </p>
          </article>
          <div class="type-card">
            <span class="card-label">{{
              source === "real" ? "MESSAGE TYPE" : "不只是文字"
            }}</span>
            <h3>
              {{ source === 'real' ? '消息类型<br />' : '消息的<br />' }}<em>{{
                source === "real" ? "保留原始值。" : "另一种样子。"
              }}</em>
            </h3>
            <div
              v-for="type in report.typesSummary.slice(0, 5)"
              :key="type.name"
              class="type-row"
            >
              <span>{{ type.name }}</span>
              <div><i :style="{ width: `${type.percent}%` }"></i></div>
              <b>{{ type.percent }}%</b>
            </div>
          </div>
        </div>
        <p
          v-if="!report.threads.some((t) => t.kind === 'group')"
          class="empty-note"
        >
          {{
            mode === "person"
              ? "当前报告是单人范围，不展示群聊统计。"
              : "这个报告范围里没有可确认的群聊记录。"
          }}
        </p>
      </section>

      <section id="scene-7" class="scene words-scene">
        <div class="section-head">
          <span class="chapter-tag">07 / WORDS WE KEPT</span
          ><span class="side-note">{{
            source === "real"
              ? "正文语义尚未验证。"
              : "反复出现的词，慢慢有了回声。"
          }}</span>
        </div>
        <div class="words-layout">
          <div>
            <h2 class="display-title">
              这一年，<br />我们常说<br /><em>这些话。</em>
            </h2>
            <p class="body-copy">
              {{
                source === "real"
                  ? "本地正文与类型映射尚未验证，"
                  : "词语不大，却装得下"
              }}<br />{{
                source === "real" ? "暂不计算关键词。" : "很多说不出口的在意。"
              }}
            </p>
          </div>
          <div class="word-cloud">
            <span
              v-for="(item, i) in report.keywords"
              :key="item.word"
              :class="`word-${i}`"
              >{{ item.word }}<small>{{ item.count }}</small></span
            ><span v-if="!report.keywords.length" class="word-empty">{{
              source === "real"
                ? "正文语义未验证 · 不展示关键词"
                : "更多词语，等待真实对话。"
            }}</span>
          </div>
        </div>
        <div class="word-foot">
          {{
            source === "real"
              ? "暂不读取或推断消息正文 · REAL DATA"
              : "词频仅依据本演示文字消息中的固定词表统计 · DEMO"
          }}
        </div>
      </section>

      <section id="scene-8" class="scene moments-scene">
        <div class="section-head">
          <span class="chapter-tag">08 / PINNED IN TIME</span
          ><span class="side-note">{{
            source === "real"
              ? "未从未验证正文提取时刻。"
              : "记忆没有排序，但总有一些会发光。"
          }}</span>
        </div>
        <div class="moments-layout">
          <div>
            <h2 class="display-title">
              这一年，<br /><em>{{
                source === "real" ? "时间留下痕迹。" : "值得记住的。"
              }}</em>
            </h2>
            <p class="body-copy">
              {{
                source === "real"
                  ? "只展示消息计数与时间分布。"
                  : "一些小小的时间标记，"
              }}<br />{{
                source === "real"
                  ? "正文和重要时刻未验证。"
                  : "把普通的一年串成了故事。"
              }}
            </p>
            <div v-if="source === 'demo'" class="moment-line-note">
              翻到这一页时<br />希望你也想起了那天。 <span>♡</span>
            </div>
          </div>
          <div class="timeline">
            <article
              v-for="(moment, i) in report.scopeMemories"
              :key="moment.date"
              class="timeline-item"
            >
              <div class="timeline-pin">{{ moment.icon }}</div>
              <span class="timeline-date">{{ moment.date }} <i>· 2025</i></span>
              <h3>{{ moment.title }}</h3>
              <p>{{ moment.text }}</p>
              <span class="timeline-index">0{{ i + 1 }}</span>
            </article>
            <p v-if="!report.scopeMemories.length" class="empty-note">
              {{
                source === "real"
                  ? "真实消息正文映射尚未通过验证，暂不提取重要时刻。"
                  : "这个聊天范围里，还没有可展示的精选时刻。"
              }}
            </p>
          </div>
        </div>
      </section>

      <section id="scene-9" class="scene memories-scene">
        <div class="section-head">
          <span class="chapter-tag">09 / LITTLE THINGS, SAVED</span
          ><span class="side-note">{{
            source === "real"
              ? "不从消息正文生成精选回忆。"
              : "如果重来一次，也想把这些收好。"
          }}</span>
        </div>
        <h2 class="display-title">
          {{ source === "real" ? "本地试运行，" : "有些话，"
          }}<em>{{
            source === "real" ? "暂不展示聊天原文。" : "想再看一遍。"
          }}</em>
        </h2>
        <div class="memory-cards">
          <article
            v-for="(moment, i) in report.scopeMemories.slice(0, 3)"
            :key="moment.title"
            class="memory-card"
            :class="`memory-${i}`"
          >
            <span class="memory-flower">{{ moment.icon }}</span><span
              class="memory-date"
              >{{ moment.date }} / 2025</span
            >
            <blockquote>“{{ moment.text }}”</blockquote>
            <div class="memory-caption">
              <span>{{ moment.title }}</span><i>精选回忆 · DEMO</i>
            </div>
          </article>
          <div v-if="!report.scopeMemories.length" class="memory-empty">
            {{
              source === "real"
                ? "为保护准确性，暂不从未验证正文生成精选回忆。"
                : "换一个聊天范围，看看那里保存的小故事。"
            }}
          </div>
        </div>
        <div class="memory-disclaimer">
          {{
            source === "real"
              ? "不读取完整聊天正文；不会把媒体占位描述当作消息原文。"
              : "精选回忆为演示文案，不是聊天原文，也不代表真实事件。"
          }}
        </div>
      </section>

      <section id="scene-10" class="scene ending">
        <div class="ending-spark">✳</div>
        <span class="chapter-tag">UNTIL NEXT TIME</span>
        <p class="ending-intro">亲爱的 {{ reportName }}，</p>
        <h2>谢谢你，<br />把这一年<br /><em>聊给我们听。</em></h2>
        <div class="ending-rule"></div>
        <p class="ending-summary">
          {{ report.activeDays }} 个有消息的日期<br />{{
            report.totalMessages.toLocaleString()
          }}
          {{ source === "real" ? "条可关联消息" : "次小小的问候" }}<br />{{
            source === "real"
              ? "这份报告仅代表当前冻结副本的部分覆盖。"
              : "还有好多好多，平凡但重要的时刻。"
          }}
        </p>
        <button class="restart" @click="jump(0)">从头再看一遍 ↑</button>
        <div class="ending-footer">
          <span>WECHAT WRAPPED STUDIO</span
          ><span>{{
            source === "real"
              ? "REAL DATA · LOCAL SNAPSHOT · PARTIAL"
              : "THIS IS A DEMO · NOT REAL WECHAT DATA"
          }}</span
          ><span>本地预览 · {{ report.year }}</span>
        </div>
      </section>
    </main>
    <div
      class="scroll-hint"
      @click="jump(Math.min(activeSection + 1, sections.length - 1))"
    >
      <span></span>继续向下
    </div>

    <div
      v-if="diagnosisOpen"
      class="modal-backdrop"
      @click.self="diagnosisOpen = false"
    >
      <section class="diagnosis-modal">
        <button class="modal-close" @click="diagnosisOpen = false">×</button
        ><span class="chapter-tag">LOCAL TOOL · SAFE DIAGNOSTIC</span>
        <h2>上游服务诊断</h2>
        <p>
          连接测试只检查服务状态与接口定义。报告 DEMO
          数据与此诊断完全分开；未审计接口保持禁用。
        </p>
        <label for="api-address">本机服务地址</label>
        <div class="input-row">
          <input id="api-address" v-model="address" /><button
            class="primary"
            :disabled="loading"
            @click="diagnose"
          >
            {{ loading ? "检查中…" : "检查" }}
          </button>
        </div>
        <p v-if="error" class="error">{{ error }}</p>
        <div v-if="result" class="diagnosis-result">
          <p>
            状态：{{ result.healthy ? "可连接" : "异常" }} · 版本：{{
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
              >{{ entry.present ? "已发现" : "未发现" }} · 审计
              {{ entry.audit_class }} · 未启用</span
            >
          </div>
        </div>
        <div class="modal-foot">当前不读取微信数据，也不切换正式数据源。</div>
      </section>
    </div>
  </div>
</template>
