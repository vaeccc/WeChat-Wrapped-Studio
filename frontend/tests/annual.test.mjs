import assert from "node:assert/strict";
import test from "node:test";
import {
  account,
  calculateReport,
  conversations,
  demoMessages,
} from "../src/annual.ts";

test("DEMO fixture covers the complete year and uses unique synthetic ids", () => {
  const report = calculateReport(demoMessages, {
    accountId: account.id,
    kind: "all",
  });
  assert.equal(report.monthly.length, 12);
  assert.ok(report.monthly.every((month) => month > 0));
  assert.equal(
    report.monthly.reduce((sum, month) => sum + month, 0),
    demoMessages.length,
  );
  assert.equal(
    new Set(demoMessages.map((message) => message.message_id)).size,
    demoMessages.length,
  );
  assert.ok(
    demoMessages.every(
      (message) =>
        message.source === "demo" && message.account_id === account.id,
    ),
  );
});

test("all, person, and group scopes share the engine and remain isolated", () => {
  const all = calculateReport(demoMessages, {
    accountId: account.id,
    kind: "all",
  });
  const friend = conversations.find(
    (conversation) => conversation.kind === "person",
  );
  const group = conversations.find(
    (conversation) => conversation.kind === "group",
  );
  assert.ok(friend && group);
  const personReport = calculateReport(demoMessages, {
    accountId: account.id,
    kind: "person",
    conversationId: friend.id,
  });
  const groupReport = calculateReport(demoMessages, {
    accountId: account.id,
    kind: "group",
    conversationId: group.id,
  });
  assert.ok(personReport.rows.length > 0);
  assert.ok(groupReport.rows.length > 0);
  assert.ok(
    personReport.rows.every((message) => message.conversation_id === friend.id),
  );
  assert.ok(
    groupReport.rows.every((message) => message.conversation_id === group.id),
  );
  assert.ok(
    personReport.rows.length < all.rows.length &&
      groupReport.rows.length < all.rows.length,
  );
  assert.equal(
    personReport.scopeMemories.every(
      (memory) => memory.conversationId === friend.id,
    ),
    true,
  );
  assert.equal(
    groupReport.scopeMemories.every(
      (memory) => memory.conversationId === group.id,
    ),
    true,
  );
});

test("unknown account data cannot enter the selected account report", () => {
  const extra = {
    ...demoMessages[0],
    message_id: "foreign-1",
    account_id: "other-account",
  };
  const report = calculateReport([...demoMessages, extra], {
    accountId: account.id,
    kind: "all",
  });
  assert.equal(report.rows.length, demoMessages.length);
  assert.ok(report.rows.every((message) => message.account_id === account.id));
});

test("stable ids are deduplicated within an account and conversation only", () => {
  const first = demoMessages[0];
  const duplicate = { ...first };
  const sameIdOtherConversation = { ...first, conversation_id: "other-thread" };
  const result = calculateReport([first, duplicate, sameIdOtherConversation], {
    accountId: account.id,
    kind: "all",
  });
  assert.equal(result.rows.length, 2);
});

test("every message type and send direction is counted without losing total coverage", () => {
  const report = calculateReport(demoMessages, {
    accountId: account.id,
    kind: "all",
  });
  assert.ok(report.typesSummary.some((type) => type.name === "文字"));
  assert.ok(report.typesSummary.some((type) => type.name === "图片"));
  assert.ok(report.typesSummary.some((type) => type.name === "语音"));
  assert.equal(report.outgoing + report.incoming, report.rows.length);
  assert.equal(
    report.typesSummary.reduce((sum, type) => sum + type.count, 0),
    report.rows.length,
  );
  assert.equal(report.dayMap.size, report.activeDays);
});
