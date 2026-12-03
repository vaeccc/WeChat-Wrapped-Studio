<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from "vue";
import {
  account,
  calculateReport,
  conversations,
  demoMessages,
  type Scope,
} from "./annual";

const mode = ref<Scope["kind"]>("all");
const selectedId = ref("friend-xiaoyu");
const selectedConversation = computed(() =>
  conversations.find((c) => c.id === selectedId.value)!,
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
const report = computed(() => calculateReport(demoMessages, scope.value));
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
const monthTotal = computed(() => Math.max(...report.value.monthly, 1));
const maxHour = computed(() => Math.max(...report.value.hours, 1));
const maxDay = computed(() => Math.max(...report.value.dayMap.values(), 1));
const calendarCells = computed(() => {
  const start = new Date("2025-01-01T00:00:00+08:00").getDay();
  const total = 365;
  return [
    ...Array(start).fill(null),
    ...Array.from({ length: total }, (_, i) => {
      const d = new Date(Date.UTC(2025, 0, i + 1, 0));
      return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`;
    }),
  ];
});
const conversationLabel = computed(() =>
  mode.value === "person"
    ? `${selectedConversation.value.peer} 和 ${account.name}`
    : selectedConversation.value.name,
);
function density(date: string | null) {
  if (!date) return "";
  const value = report.value.dayMap.get(date) ?? 0;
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
        <span class="demo-pill"><b></b> DEMO · 合成数据</span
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
        :aria-label="mode === 'person' ? '选择好友' : '选择群聊'"
      >
        <option
          v-for="conversation in conversations.filter((c) => c.kind === mode)"
          :key="conversation.id"
          :value="conversation.id"
        >
          {{ conversation.name }}
        </option>
      </select>
    </div>
    <div class="demo-ribbon">
      ✦ &nbsp;独立演示报告 · 虚构账号与消息 · 不包含任何真实微信数据
    </div>

    <main class="story">
      <section id="scene-0" class="scene cover">
        <div class="cover-orbit orbit-one"></div>
        <div class="cover-orbit orbit-two"></div>
        <div class="cover-orbit orbit-three"></div>
        <div class="cover-copy">
          <div class="cover-label">
            A YEAR IN MESSAGES <span>✳</span> {{ account.year }}
          </div>
          <p class="cover-kicker">亲爱的 {{ account.name }}，</p>
          <h1>这一年，<br /><span>我们一直</span><br />在说话。</h1>
          <p class="cover-desc">
            {{
              mode === "all"
                ? "把这一年的来来往往，轻轻翻阅。"
                : `关于「${conversationLabel}」的这一年，值得慢慢回看。`
            }}
          </p>
          <button class="round-cta" @click="jump(1)">向下翻阅 <b>↓</b></button>
        </div>
        <div class="cover-stamp">
          <span>VOL.</span><strong>25</strong><span>岁末回望</span>
        </div>
        <div class="cover-bottom">
          <span>WECHAT WRAPPED · {{ account.year }}</span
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
                mode === "all"
                  ? "你的 2025，写在每一次「叮」里。"
                  : `${conversationLabel}，把日常聊成了故事。`
              }}
            </p>
            <div class="big-stat">
              <strong>{{ report.rows.length.toLocaleString() }}</strong><span
                >条消息<br />在这一年里来回</span
              >
            </div>
            <p class="stat-foot">
              在
              <b>{{ report.activeDays }}</b> 个有消息的日子里<br />平均每天留下
              <b>{{ report.averagePerDay }}</b> 条记录。
            </p>
          </div>
          <div class="stat-side">
            <div class="mini-stat">
              <span>你发出的</span
              ><strong>{{ report.outgoing.toLocaleString() }}</strong
              ><i>条</i>
              <div class="ratio-bar">
                <b
                  :style="{
                    width: `${report.rows.length ? (report.outgoing / report.rows.length) * 100 : 50}%`,
                  }"
                ></b>
              </div>
            </div>
            <div class="mini-stat">
              <span>收到的</span
              ><strong>{{ report.incoming.toLocaleString() }}</strong
              ><i>条</i>
              <div class="ratio-bar incoming">
                <b
                  :style="{
                    width: `${report.rows.length ? (report.incoming / report.rows.length) * 100 : 50}%`,
                  }"
                ></b>
              </div>
            </div>
            <div class="aside-note">
              不同消息类型一起<br />拼成了这一年的声音 <span>↘</span>
            </div>
          </div>
        </div>
        <div class="floating-doodle">✳</div>
      </section>

      <section id="scene-2" class="scene trends">
        <div class="section-head">
          <span class="chapter-tag">02 / MONTH BY MONTH</span
          ><span class="side-note">有些月份，话题特别多。</span>
        </div>
        <h2 class="display-title">十二个月，<br /><em>十二种心情。</em></h2>
        <div class="trend-card">
          <div class="chart-heading">
            <span>每个月都发生了什么</span
            ><small>消息条数 · {{ account.year }}</small>
          </div>
          <div class="bar-chart">
            <div v-for="(count, i) in report.monthly" :key="i" class="bar-col">
              <span
                class="bar-value"
                :class="{ show: count === Math.max(...report.monthly) }"
                >{{ count }}</span
              >
              <div class="bar-track">
                <div
                  class="bar-fill"
                  :class="{ peak: i === report.peakMonth }"
                  :style="{
                    height: `${Math.max(3, (count / monthTotal) * 100)}%`,
                  }"
                ></div>
              </div>
              <span class="bar-month">{{ i + 1 }}月</span>
            </div>
          </div>
          <div class="chart-note">
            <span class="sun-dot">✳</span>
            <p>
              {{ report.monthNames[report.peakMonth] }}最热闹，聊了
              <b>{{ report.monthly[report.peakMonth] }}</b>
              条。<br />那些没有特别原因的分享，后来都成了特别。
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
          ><span class="side-note">日常的刻度，也值得纪念。</span>
        </div>
        <div class="calendar-layout">
          <div>
            <h2 class="display-title">那些<br /><em>亮起来的日子。</em></h2>
            <p class="body-copy">
              一年里，有
              <b>{{ report.activeDays }}</b> 天，我们在聊天。<br />最热闹的是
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
                  date ? `${date} · ${report.dayMap.get(date) || 0} 条` : ''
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
          “<span>日子没有白过，</span><br /><span>它们都在对话里。</span>”
        </div>
      </section>

      <section id="scene-4" class="scene time-scene">
        <div class="section-head">
          <span class="chapter-tag">04 / AFTER HOURS</span
          ><span class="side-note">一天之中，想起彼此的时刻。</span>
        </div>
        <div class="time-layout">
          <div>
            <h2 class="display-title">夜深了，<br /><em>话还没说完。</em></h2>
            <p class="body-copy">
              最常出现的聊天时段，<br />是
              <b>{{ report.peakHour }}:00</b> 左右。
            </p>
            <div class="time-quote">
              “最后一条消息，<br />总是 <i>明天见。</i>”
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
          </div>
        </div>
        <div class="star star-a">✳</div>
        <div class="star star-b">✦</div>
      </section>

      <section id="scene-5" class="scene people-scene">
        <div class="section-head">
          <span class="chapter-tag">05 / THE PEOPLE WE KEPT CLOSE</span
          ><span class="side-note">每段关系，都有自己的频率。</span>
        </div>
        <h2 class="display-title">熟悉的名字，<br /><em>熟悉的声音。</em></h2>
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
            <span class="person-type">一对一 · 年度往来</span>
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
            <p>你发出 {{ thread.outgoing }} 条，对方也认真回应。</p>
          </article>
          <div class="friend-note">
            <span>✿</span>
            <p>联系不需要<br />特别的理由。<br /><em>想起你，就发一条。</em></p>
            <i>关于陪伴的一点小事</i>
          </div>
        </div>
      </section>

      <section id="scene-6" class="scene groups-scene">
        <div class="section-head">
          <span class="chapter-tag">06 / THE GROUP CHAT GLOW</span
          ><span class="side-note">人多一点，快乐也会多一点。</span>
        </div>
        <h2 class="display-title">群聊里，<br /><em>总有人接住话题。</em></h2>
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
              >{{ thread.members }} 位群成员 · 年度群聊</span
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
            <p>你发出 {{ thread.outgoing }} 条。一起热闹，一起分享。</p>
          </article>
          <div class="type-card">
            <span class="card-label">不只是文字</span>
            <h3>消息的<br /><em>另一种样子。</em></h3>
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
          这个报告范围还没有群聊记录。
        </p>
      </section>

      <section id="scene-7" class="scene words-scene">
        <div class="section-head">
          <span class="chapter-tag">07 / WORDS WE KEPT</span
          ><span class="side-note">反复出现的词，慢慢有了回声。</span>
        </div>
        <div class="words-layout">
          <div>
            <h2 class="display-title">
              这一年，<br />我们常说<br /><em>这些话。</em>
            </h2>
            <p class="body-copy">
              词语不大，却装得下<br />很多说不出口的在意。
            </p>
          </div>
          <div class="word-cloud">
            <span
              v-for="(item, i) in report.keywords"
              :key="item.word"
              :class="`word-${i}`"
              >{{ item.word }}<small>{{ item.count }}</small></span
            ><span v-if="!report.keywords.length" class="word-empty"
              >更多词语，等待真实对话。</span
            >
          </div>
        </div>
        <div class="word-foot">
          词频仅依据本演示文字消息中的固定词表统计 · DEMO
        </div>
      </section>

      <section id="scene-8" class="scene moments-scene">
        <div class="section-head">
          <span class="chapter-tag">08 / PINNED IN TIME</span
          ><span class="side-note">记忆没有排序，但总有一些会发光。</span>
        </div>
        <div class="moments-layout">
          <div>
            <h2 class="display-title">这一年，<br /><em>值得记住的。</em></h2>
            <p class="body-copy">
              一些小小的时间标记，<br />把普通的一年串成了故事。
            </p>
            <div class="moment-line-note">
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
              这个聊天范围里，还没有可展示的精选时刻。
            </p>
          </div>
        </div>
      </section>

      <section id="scene-9" class="scene memories-scene">
        <div class="section-head">
          <span class="chapter-tag">09 / LITTLE THINGS, SAVED</span
          ><span class="side-note">如果重来一次，也想把这些收好。</span>
        </div>
        <h2 class="display-title">有些话，<em>想再看一遍。</em></h2>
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
            换一个聊天范围，看看那里保存的小故事。
          </div>
        </div>
        <div class="memory-disclaimer">
          精选回忆为演示文案，不是聊天原文，也不代表真实事件。
        </div>
      </section>

      <section id="scene-10" class="scene ending">
        <div class="ending-spark">✳</div>
        <span class="chapter-tag">UNTIL NEXT TIME</span>
        <p class="ending-intro">亲爱的 {{ account.name }}，</p>
        <h2>谢谢你，<br />把这一年<br /><em>聊给我们听。</em></h2>
        <div class="ending-rule"></div>
        <p class="ending-summary">
          {{ report.activeDays }} 个有消息的日子<br />{{
            report.rows.length.toLocaleString()
          }}
          次小小的问候<br />还有好多好多，平凡但重要的时刻。
        </p>
        <button class="restart" @click="jump(0)">从头再看一遍 ↑</button>
        <div class="ending-footer">
          <span>WECHAT WRAPPED STUDIO</span
          ><span>THIS IS A DEMO · NOT REAL WECHAT DATA</span
          ><span>本地预览 · {{ account.year }}</span>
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
