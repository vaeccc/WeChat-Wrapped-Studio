/** Independent, deterministic DEMO fixture and shared annual-report engine.
 * The fixture matches the normalized decrypted-message shape but never reads real data.
 */
export type Message = {
  message_id: string;
  account_id: string;
  conversation_id: string;
  sender_id: string;
  sender_name: string;
  timestamp: number;
  message_type: string;
  content: string | null;
  is_outgoing: boolean;
  source: "demo";
  raw_type: number;
};
export type Conversation = {
  id: string;
  name: string;
  kind: "person" | "group";
  peer: string;
  members: number;
};
export type Scope = {
  accountId: string;
  kind: "all" | "person" | "group";
  conversationId?: string;
};
export type Report = ReturnType<typeof calculateReport>;

export const account = { id: "demo-account", name: "林间来信", year: 2025 };
export const conversations: Conversation[] = [
  {
    id: "friend-xiaoyu",
    name: "小雨",
    kind: "person",
    peer: "小雨",
    members: 2,
  },
  { id: "friend-阿哲", name: "阿哲", kind: "person", peer: "阿哲", members: 2 },
  { id: "friend-妈妈", name: "妈妈", kind: "person", peer: "妈妈", members: 2 },
  {
    id: "group-weekend",
    name: "周末散步计划",
    kind: "group",
    peer: "",
    members: 8,
  },
  {
    id: "group-book",
    name: "慢慢读书会",
    kind: "group",
    peer: "",
    members: 12,
  },
];
const phraseSets = [
  [
    "周末去看海吗",
    "我拍了日落，颜色像橘子汽水",
    "这家咖啡店的窗边很好看",
    "下次一起散步吧",
  ],
  [
    "今天也要记得吃饭",
    "到家跟我说一声呀",
    "照片收到了，真可爱",
    "晚安，明天见",
  ],
  [
    "这本书我看到最后一页了",
    "把喜欢的句子分享给你",
    "我们找个晴天出发",
    "今天的云很像棉花糖",
  ],
  [
    "生日快乐！愿新的一岁自在明亮",
    "新年快乐，明年也常见面",
    "谢谢你一直都在",
    "这个瞬间想留很久",
  ],
  ["哈哈哈哈太好笑了", "收到！我来安排", "发你一张照片", "好的，路上小心"],
];
const types = [
  "text",
  "text",
  "text",
  "image",
  "text",
  "voice",
  "emoji",
  "video",
  "text",
  "file",
];
const rawTypes: Record<string, number> = {
  text: 1,
  image: 3,
  voice: 34,
  emoji: 47,
  video: 43,
  file: 49,
};
const generated: Message[] = [];
// Stable, deliberately synthetic records spread across every month and several dayparts.
for (let month = 0; month < 12; month++) {
  const days = [2, 5, 8, 11, 14, 17, 20, 23, 26, 28];
  days.forEach((day, dayIndex) => {
    const threadCount = 4 + ((month * 7 + dayIndex * 3) % 5);
    for (let n = 0; n < threadCount; n++) {
      const c = conversations[(month + dayIndex + n) % conversations.length];
      const hour = [8, 10, 12, 15, 19, 21, 22][(month + n * 2 + dayIndex) % 7];
      const minute = (n * 11 + dayIndex * 5) % 60;
      const timestamp = Math.floor(
        new Date(Date.UTC(2025, month, day, hour - 8, minute)).getTime() / 1000,
      );
      const messageType = types[(month * 3 + dayIndex + n) % types.length];
      const words = phraseSets[(month + dayIndex + n) % phraseSets.length];
      const special =
        (month === 1 && day === 14) ||
        (month === 5 && day === 20) ||
        (month === 9 && day === 8) ||
        (month === 11 && day === 28);
      const content =
        messageType === "text"
          ? special
            ? [
                "生日快乐！愿新的一岁自在明亮",
                "谢谢你一直都在",
                "这个瞬间想留很久",
                "新年快乐，明年也常见面",
              ][(month + n) % 4]
            : words[(month + n + dayIndex) % words.length]
          : null;
      generated.push({
        message_id: `demo-${month + 1}-${day}-${n}`,
        account_id: account.id,
        conversation_id: c.id,
        sender_id: n % 2 ? "self" : `${c.id}-peer`,
        sender_name:
          n % 2
            ? account.name
            : c.kind === "person"
              ? c.peer
              : ["小雨", "阿哲", "安安", "Mia"][n % 4],
        timestamp,
        message_type: messageType,
        content,
        is_outgoing: n % 2 === 1,
        source: "demo",
        raw_type: rawTypes[messageType],
      });
    }
  });
}
export const demoMessages = Object.freeze(generated);
export const memories = [
  {
    date: "02.14",
    title: "把喜欢说出口",
    text: "一句生日快乐，成为冬天里最暖的那条消息。",
    conversationId: "friend-xiaoyu",
    icon: "✿",
  },
  {
    date: "06.20",
    title: "夏天的第一张合照",
    text: "那天的阳光和笑声，都被好好收进了聊天框。",
    conversationId: "group-weekend",
    icon: "☀",
  },
  {
    date: "10.08",
    title: "谢谢你一直都在",
    text: "平常的一句回应，原来就是生活给的拥抱。",
    conversationId: "friend-妈妈",
    icon: "♡",
  },
  {
    date: "12.28",
    title: "把这一年装进口袋",
    text: "从春天聊到冬天，明年也继续分享日常。",
    conversationId: "group-book",
    icon: "✧",
  },
];
const keywordBank = [
  "谢谢",
  "周末",
  "一起",
  "照片",
  "喜欢",
  "明天",
  "今天",
  "生日",
  "散步",
  "快乐",
  "晚安",
  "回家",
  "旅行",
  "好看",
];
const monthNames = [
  "一月",
  "二月",
  "三月",
  "四月",
  "五月",
  "六月",
  "七月",
  "八月",
  "九月",
  "十月",
  "十一月",
  "十二月",
];
const part = (ts: number, type: Intl.DateTimeFormatPartTypes) =>
  new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    hourCycle: "h23",
    weekday: "short",
  })
    .formatToParts(new Date(ts * 1000))
    .find((item) => item.type === type)?.value ?? "0";

export function calculateReport(messages: readonly Message[], scope: Scope) {
  const selected = messages
    .filter(
      (m) =>
        m.account_id === scope.accountId &&
        (scope.kind === "all" || m.conversation_id === scope.conversationId),
    )
    .slice()
    .sort((a, b) => a.timestamp - b.timestamp);
  const unique = new Map(
    selected.map((m) => [
      `${m.account_id}\u0000${m.conversation_id}\u0000${m.message_id}`,
      m,
    ]),
  );
  const rows = [...unique.values()];
  const monthly = Array.from(
    { length: 12 },
    (_, i) =>
      rows.filter((m) => Number(part(m.timestamp, "month")) === i + 1).length,
  );
  const dayMap = new Map<string, number>();
  const hours = Array(24).fill(0) as number[];
  const typeCounts = new Map<string, number>();
  const threadCounts = new Map<string, number>();
  const senderCounts = new Map<string, number>();
  rows.forEach((m) => {
    const date = `${part(m.timestamp, "year")}-${part(m.timestamp, "month")}-${part(m.timestamp, "day")}`;
    dayMap.set(date, (dayMap.get(date) ?? 0) + 1);
    hours[Number(part(m.timestamp, "hour")) % 24]++;
    typeCounts.set(m.message_type, (typeCounts.get(m.message_type) ?? 0) + 1);
    threadCounts.set(
      m.conversation_id,
      (threadCounts.get(m.conversation_id) ?? 0) + 1,
    );
    senderCounts.set(m.sender_name, (senderCounts.get(m.sender_name) ?? 0) + 1);
  });
  const activeDays = [...dayMap.values()].filter(Boolean).length;
  const peakDay = [...dayMap].sort((a, b) => b[1] - a[1])[0];
  const peakMonth = monthly.indexOf(Math.max(...monthly));
  const peakHour = hours.indexOf(Math.max(...hours));
  const typeLabels: Record<string, string> = {
    text: "文字",
    image: "图片",
    voice: "语音",
    video: "视频",
    emoji: "表情",
    file: "文件",
    system: "系统",
    unknown: "其他",
  };
  const typesSummary = [...typeCounts]
    .map(([type, count]) => ({
      name: typeLabels[type] ?? type,
      count,
      percent: rows.length ? Math.round((count / rows.length) * 100) : 0,
    }))
    .sort((a, b) => b.count - a.count);
  const threads = [...threadCounts]
    .map(([id, count]) => ({
      ...conversations.find((c) => c.id === id)!,
      count,
      outgoing: rows.filter((m) => m.conversation_id === id && m.is_outgoing)
        .length,
    }))
    .sort((a, b) => b.count - a.count);
  const keywords = keywordBank
    .map((word) => ({
      word,
      count: rows.filter((m) => m.content?.includes(word)).length,
    }))
    .filter((x) => x.count > 0)
    .sort((a, b) => b.count - a.count)
    .slice(0, 8);
  const weekday = Array(7).fill(0) as number[];
  rows.forEach((m) => {
    const day = part(m.timestamp, "weekday");
    weekday[
      day === "Sun"
        ? 6
        : ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].indexOf(day)
    ]++;
  });
  const scopeMemories = memories.filter(
    (m) => scope.kind === "all" || m.conversationId === scope.conversationId,
  );
  return {
    rows,
    monthly,
    dayMap,
    hours,
    typeCounts,
    typesSummary,
    threads,
    senderCounts,
    keywords,
    activeDays,
    peakDay,
    peakMonth,
    peakHour,
    weekday,
    scopeMemories,
    monthNames,
    typeLabels,
    outgoing: rows.filter((m) => m.is_outgoing).length,
    incoming: rows.filter((m) => !m.is_outgoing).length,
    dayCount: rows.length
      ? Math.max(
          1,
          Math.round(
            (rows[rows.length - 1].timestamp - rows[0].timestamp) / 86400,
          ) + 1,
        )
      : 0,
    averagePerDay: activeDays ? Math.round(rows.length / activeDays) : 0,
  };
}
