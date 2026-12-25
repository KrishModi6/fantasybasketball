// Where people report a problem with an answer. GitHub's form is public and needs an account there, so the
// Microsoft Store, which wants everyone to be able to report an AI answer, needs an address: set it here.
const SUPPORT_EMAIL: string | null = null;
const GITHUB_FORM = "https://github.com/KrishModi6/fantasybasketball/issues/new?template=ai_answer.yml";

/** The link that reports an answer: an email to look over and send, or GitHub's form (which gets no details). */
export function reportUrl(question: string, answer: string, email = SUPPORT_EMAIL): string {
  if (!email) return GITHUB_FORM;
  // Half an emoji can't go in a link, so a cut never ends on one.
  const start = (text: string, end: number) => text.slice(0, end).replace(/[\uD800-\uDBFF]$/, "");
  const cut = (text: string, most: number) => (text.length > most ? `${start(text, most)}…` : text);
  // Windows drops links longer than about 2,000 characters, and some characters take nine once encoded.
  let body = `What was wrong with it?\n\n\n\nQuestion: ${cut(question, 200)}\n\nAnswer: ${cut(answer, 900)}`;
  while (encodeURIComponent(body).length > 1700) body = `${start(body, -40)}…`;
  return `mailto:${email}?subject=${encodeURIComponent("Courtside: report an AI answer")}&body=${encodeURIComponent(body)}`;
}
