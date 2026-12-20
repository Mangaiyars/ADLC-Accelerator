"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

type Json = string | number | boolean | null | Json[] | { [key: string]: Json };
type Example = { test: string; payload: Json; accepted: boolean };
type Story = { id: string; req: string; title: string; as_a: string; i_want: string; so_that: string; acceptance: string[]; path: string; passed: boolean | null; examples: Example[] };
type Reply = { ok: boolean; result?: Json; error?: string; printed?: string };

async function send(id: string, body: object) {
  const res = await fetch(`/api/runs/${encodeURIComponent(id)}/try`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error ?? `Request failed (${res.status})`);
  return data;
}
const pretty = (value: unknown) => JSON.stringify(value, null, 2);
const isObject = (value: Json | undefined): value is { [key: string]: Json } => !!value && typeof value === "object" && !Array.isArray(value);
const label = (text: string) => text.replace(/^test_/, "").replace(/_/g, " ");

export default function TryPage() {
  const { id } = useParams<{ id: string }>();
  const [name, setName] = useState("");
  const [stories, setStories] = useState<Story[] | null>(null);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [epoch, setEpoch] = useState(0);

  useEffect(() => {
    send(id, { action: "open" }).then(d => { setName(d.name); setStories(d.stories); }).catch(e => setError((e as Error).message));
  }, [id]);
  async function reset() {
    setError(""); setNote("");
    try { await send(id, { action: "reset" }); setEpoch(e => e + 1); setNote("Saved data was reset."); }
    catch (e) { setError((e as Error).message); }
  }

  return <main className="shell try-shell">
    <header className="topbar"><a className="brand" href="/"><span className="brand-mark">A</span><span>ADLC <b>ACCELERATOR</b></span></a><a className="claims-link" href="/">← Back to the run</a></header>
    <section className="try-hero"><p className="eyebrow">TRY THE GENERATED CODE</p><h1>{name || "Generated project"}</h1>
      <p className="lede">Each card runs the real Python code generated for one user story. Pick an example or enter your own values, then compare the result with the acceptance criteria.</p>
      {stories && <div className="try-tools"><button type="button" className="secondary" onClick={reset}>Reset saved data</button><small>The code keeps its data in memory between runs. This is a local test page, not a finished app, so use sample data only.</small></div>}
      {note && <p className="notice created" role="status">{note}</p>}{error && <p className="notice" role="alert">{error}</p>}</section>
    {!stories && !error && <p className="empty">Loading the generated code and its examples…</p>}
    {stories?.map(story => <StoryCard key={`${story.id}-${epoch}`} id={id} story={story}/>)}
  </main>;
}

function StoryCard({ id, story }: { id: string; story: Story }) {
  const [text, setText] = useState(pretty(story.examples[0]?.payload ?? {}));
  const [example, setExample] = useState(story.examples.length ? "0" : "");
  const [reply, setReply] = useState<Reply | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  let value: Json | undefined;
  try { value = JSON.parse(text); } catch { value = undefined; }

  function choose(index: string) { setExample(index); if (index !== "") setText(pretty(story.examples[Number(index)].payload)); setReply(null); setProblem(""); }
  function setField(key: string, next: Json) { if (isObject(value)) setText(pretty({ ...value, [key]: next })); }
  async function run() {
    setBusy(true); setProblem(""); setReply(null);
    try { setReply(await send(id, { action: "run", story: story.id, payload: value })); }
    catch (e) { setProblem((e as Error).message); }
    finally { setBusy(false); }
  }
  const rejected = reply?.ok && isObject(reply.result) && !!reply.result.error;

  return <section className="card try-card" id={story.id}>
    <div className="section-head"><div><p className="eyebrow">{story.id} · {story.req}</p><h2>{story.title}</h2></div><span className={`status ${story.passed ? "completed" : "failed"}`}>{story.passed ? "TESTS PASSED" : "TESTS FAILED"}</span></div>
    <p className="try-story">As a {story.as_a}, I want {story.i_want} so that {story.so_that}.</p>
    <div className="try-grid"><div><b>Acceptance criteria</b><ul>{story.acceptance.map((a, i) => <li key={i}>{a}</li>)}</ul><code>{story.path}</code></div>
      <div className="try-form">
        {story.examples.length > 0 && <label>Example from the generated tests<select value={example} onChange={e => choose(e.target.value)}>{story.examples.map((x, i) => <option key={i} value={i}>{label(x.test)}{x.accepted ? "" : " (returns an error)"}</option>)}</select></label>}
        {isObject(value) && Object.entries(value).map(([key, v]) => typeof v === "boolean"
          ? <label key={key} className="check-line"><input type="checkbox" checked={v} onChange={e => setField(key, e.target.checked)}/>{label(key)}</label>
          : typeof v === "number" ? <label key={key}>{label(key)}<input type="number" step="any" defaultValue={v} key={`${example}-${key}`} onChange={e => { if (e.target.value !== "") setField(key, Number(e.target.value)); }}/></label>
          : typeof v === "string" ? <label key={key}>{label(key)}<input value={v} onChange={e => setField(key, e.target.value)}/></label>
          : <p key={key} className="micro">{label(key)}: edit below as JSON</p>)}
        <details open={!isObject(value) || Object.keys(value).length === 0 || undefined}><summary>Edit input as JSON</summary><textarea aria-label={`${story.id} input as JSON`} rows={7} spellCheck={false} value={text} onChange={e => setText(e.target.value)}/></details>
        {value === undefined && <p className="notice">The input is not valid JSON.</p>}
        <button type="button" className="primary" disabled={busy || value === undefined} onClick={run}>{busy ? "Running…" : "Run"} <span>→</span></button>
        {problem && <p className="notice" role="alert">{problem}</p>}
        {reply && <div className={`try-result ${reply.ok && !rejected ? "passed" : "failed"}`} role="status"><b>{!reply.ok ? "The code failed" : rejected ? "The code returned an error message" : "Result"}</b><pre>{reply.ok ? pretty(reply.result) : reply.error}</pre>{reply.printed && <pre>{reply.printed}</pre>}</div>}
      </div></div>
  </section>;
}
