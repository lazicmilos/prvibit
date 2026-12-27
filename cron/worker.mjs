// Pokreće „Dnevni pipeline“ u tačno vreme (raspored je u wrangler.jsonc). GitHub `schedule`
// kasni i do 24 h, pa ostaje samo kao rezerva (.github/workflows/daily.yml).
const DISPATCH_URL =
  "https://api.github.com/repos/lazicmilos/prvibit/actions/workflows/daily.yml/dispatches";

export default {
  async scheduled(_controller, env) {
    const response = await fetch(DISPATCH_URL, {
      method: "POST",
      headers: {
        Accept: "application/vnd.github+json",
        Authorization: `Bearer ${env.GITHUB_TOKEN}`,
        "User-Agent": "prvibit-cron", // GitHub odbija zahtev bez User-Agent-a
      },
      body: JSON.stringify({ ref: "main" }),
      signal: AbortSignal.timeout(30_000),
    });
    // Izuzetak označava pokretanje kao neuspelo u Cloudflare-u (Past Events i logovi).
    if (!response.ok) throw new Error(`GitHub dispatch: HTTP ${response.status}`);
  },
};
