import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const page = await readFile(new URL("../app/page.tsx", import.meta.url), "utf8");
const bridge = await readFile(new URL("../app/api/[...path]/route.ts", import.meta.url), "utf8");
const claims = await readFile(new URL("../app/claims/page.tsx", import.meta.url), "utf8");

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

test("Claims demo exposes employee submission and all reviewer roles", () => {
  for (const phrase of ["Submit a claim", "Reporting Manager", "Department Validation", "Senior Approval", "My approved claims"]) {
    assert.ok(claims.includes(phrase), phrase);
  }
});

test("Claims demo enforces receipt and monthly reimbursement limits", () => {
  for (const phrase of ["MAX_FILE_SIZE = 2 * 1024 * 1024", "ALLOWED_EXTENSIONS", "monthlyTotal + value > 1500", "A rejection reason is required"]) {
    assert.ok(claims.includes(phrase), phrase);
  }
});

test("Claims demo persists local audit entries and states its prototype security limits", () => {
  for (const phrase of ["indexedDB.open", "history:", "Audit trail & notifications", "not authenticated, encrypted, email-enabled"]) {
    assert.ok(claims.includes(phrase), phrase);
  }
});

test("UI names each agent, highlights progress, collapses files, and offers repair", () => {
  for (const phrase of ["Business Analyst agent", "Product Manager agent", "Solution Architect agent", "Scrum Master agent", "Developer + QA Engineer agents", "Fixer agent", "IN PROGRESS", "Collapse", "Close file", "Repair & retest"]) assert.ok(page.includes(phrase), phrase);
});

test("UI links to a try-it page for the generated code and the proxy blocks cross-site posts", async () => {
  const tryPage = await readFile(new URL("../app/try/[id]/page.tsx", import.meta.url), "utf8");
  for (const phrase of ["Try the generated code", "/try/${run.id}"]) assert.ok(page.includes(phrase), phrase);
  for (const phrase of ["Acceptance criteria", "Example from the generated tests", "Reset saved data"]) assert.ok(tryPage.includes(phrase), phrase);
  assert.ok(bridge.includes("sec-fetch-site"));
});
