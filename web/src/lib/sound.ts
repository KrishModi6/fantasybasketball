// A short attack and soft decay keep cues distinct even when moving quickly.
let context: AudioContext | undefined;

export function soundEnabled() {
  try { return localStorage.getItem("cs.sound") === "on"; }
  catch { return false; }
}

export function chime(kind: "open" | "select" | "confirm") {
  try {
    const audio = context ??= new AudioContext();
    if (audio.state === "suspended") void audio.resume().catch(() => {});
    const notes = kind === "confirm" ? [523, 784] : kind === "open" ? [392, 523] : [330];
    notes.forEach((frequency, i) => {
      const tone = audio.createOscillator();
      const volume = audio.createGain();
      const start = audio.currentTime + i * 0.07;
      tone.frequency.value = frequency;
      volume.gain.setValueAtTime(0, start);
      volume.gain.linearRampToValueAtTime(0.045, start + 0.009);
      volume.gain.exponentialRampToValueAtTime(0.0001, start + 0.19);
      tone.connect(volume).connect(audio.destination);
      tone.start(start);
      tone.stop(start + 0.2);
    });
  } catch { /* Audio may be unavailable in embedded web views. */ }
}
