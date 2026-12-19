// Wait for the local engine without losing spawn or exit errors during a probe.
async function waitForEngine(child, url, { timeoutMs = 90000, pollMs = 250, probeMs = 1000, fetchImpl = fetch, onCrash = () => { } } = {}) {
    let reason;
    let ready = false;
    let wake;
    const stopped = new Promise(resolve => { wake = resolve; });
    const stop = error => { if (reason) return; reason = error; wake(error); if (ready) onCrash(error); };
    child.on("error", err => stop(new Error(`The engine could not start: ${err.message}`)));
    child.once("exit", (code, signal) => stop(new Error(`The engine stopped (exit code ${code}, signal ${signal ?? "none"}).`)));
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
        const controller = new AbortController();
        let timer;
        const probe = Promise.resolve().then(() => fetchImpl(`${url}/api/health`, { signal: controller.signal })).then(res => Boolean(res.ok), () => false);
        const timed = new Promise(resolve => { timer = setTimeout(() => resolve(false), Math.min(probeMs, Math.max(0, deadline - Date.now()))); });
        const result = await Promise.race([stopped, probe, timed]);
        clearTimeout(timer);
        controller.abort();
        if (result instanceof Error) throw result;
        if (result) { if (reason) throw reason; ready = true; return; }
        const pause = new Promise(resolve => { timer = setTimeout(resolve, Math.min(pollMs, Math.max(0, deadline - Date.now()))); });
        const interrupted = await Promise.race([stopped, pause]);
        clearTimeout(timer);
        if (interrupted) throw interrupted;
    }
    if (reason) throw reason;
    child.kill();
    throw new Error("The engine took too long to start.");

}

module.exports = { waitForEngine };
