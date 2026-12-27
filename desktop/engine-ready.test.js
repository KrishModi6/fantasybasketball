const test = require("node:test");
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const { spawn } = require("node:child_process");
const path = require("node:path");
const { waitForEngine } = require("./engine-ready");

const url = "http://127.0.0.1:1";
const never = () => new Promise(() => {});
function fakeChild() {
    const child = new EventEmitter();
    child.killed = false;
    child.kill = () => { child.killed = true; };
    return child;
}

test("reports a spawn failure rather than crashing", async () => {
    const child = spawn(path.join(__dirname, "missing-engine-executable"));
    await assert.rejects(waitForEngine(child, url, { fetchImpl: never, timeoutMs: 500 }), /could not start/i);

});

test("notices exit while a health request is pending", async () => {
    const child = fakeChild();
    const waiting = waitForEngine(child, url, { fetchImpl: never, timeoutMs: 500 });
    setTimeout(() => child.emit("exit", 7, null), 10);
    await assert.rejects(waiting, /stopped.*7/i);

});

test("bounds a hung probe and stops the engine on timeout", async () => {
    const child = fakeChild();
    await assert.rejects(waitForEngine(child, url, { fetchImpl: never, timeoutMs: 50, probeMs: 10, pollMs: 5 }), /too long/i);
    assert.equal(child.killed, true);

});

test("reports a later exit once after readiness", async () => {
    const child = fakeChild();
    const crashes = [];
    await waitForEngine(child, url, { fetchImpl: async () => ({ ok: true }), onCrash: err => crashes.push(err) });
    child.emit("exit", 3, null);
    child.emit("error", new Error("late error"));
    assert.equal(crashes.length, 1);
    assert.match(crashes[0].message, /3/);

});

test("retries a failed probe until healthy", async () => {
    const child = fakeChild();
    let calls = 0;
    await waitForEngine(child, url, { fetchImpl: async () => ({ ok: ++calls > 1 }), pollMs: 1, timeoutMs: 500 });
    assert.equal(calls, 2);

});