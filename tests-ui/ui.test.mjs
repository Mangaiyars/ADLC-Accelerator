import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const page = await readFile(new URL("../app/page.tsx", import.meta.url), "utf8");
const bridge = await readFile(new URL("../app/api/[...path]/route.ts", import.meta.url), "utf8");

test("UI offers the supported model and tracker names", () => {
  for (const value of ["mock", "openai", "anthropic", "local", "ado", "jira", "asana", "github"]) assert.ok(page.includes(`value="${value}"`), value);
});

test("UI exposes explicit stage approvals, revision feedback, and live-write confirmation", () => {
  for (const phrase of ["Approve stage", "Request revision", "Quit", "confirmLive", "Dry-run is on"]) assert.ok(page.includes(phrase), phrase);
});

test("UI presents all workflow phases and run artifact inspection", () => {
  for (const phrase of ["inception", "construction", "verification", "Run artifacts", "artifactNames", "Run coverage", "Analyze impact"]) assert.ok(page.includes(phrase), phrase);
});

test("Next API bridge keeps the backend URL on the server", () => {
  assert.ok(bridge.includes("process.env.ADLC_API_URL"));
  assert.ok(bridge.includes("ADLC Python bridge is unavailable"));
});
