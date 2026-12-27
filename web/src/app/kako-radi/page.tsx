import type { Metadata } from "next";

import { formatNumber, sourceHome, sourceLabel } from "@/lib/format";
import { readFeedConfig, readLlmModels, readSources, type SourceConfig } from "@/lib/pipeline-config";
import { REPO_URL } from "@/lib/site";

export const metadata: Metadata = { title: "Kako radi" };

const ROLES: Record<SourceConfig["role"], string> = {
  tracker: "podaci o modelima",
  news: "vesti",
  both: "vesti i najave modela",
  signal: "samo signal važnosti (bodovi)",
};

/** FR-018: AI sažeci, izvori i formula skora, iz iste konfiguracije koju koristi pipeline. */
export default function HowItWorksPage() {
  const sources = readSources().filter((s) => s.enabled);
  const feed = readFeedConfig();
  const llm = readLlmModels();
  return (
    <article className="max-w-prose space-y-8 leading-relaxed">
      <h1>Kako radi</h1>
      <p>
        Podaci se osvežavaju jednom dnevno u 05:00 UTC (6 ujutru po našem vremenu, leti 7):
        program preuzme podatke iz izvora i obradi ih, pa se sajt ponovo napravi i objavi. Između dva
        pokretanja podaci se ne menjaju.
      </p>

      <section aria-labelledby="ai" className="space-y-3">
        <h2 id="ai">Sažetke piše AI</h2>
        <p>
          Naslove i sažetke vesti na srpskom piše jezički model (<code>{llm.summary}</code>) iz
          teksta izvornih članaka. Pre objave drugi model (<code>{llm.judge}</code>) proverava da
          li izvor podržava svaku tvrdnju; sažetak sa ozbiljnom greškom se piše još jednom, a ako
          ni tada ne prođe, vest se ne objavljuje. Provera smanjuje greške, ali ih ne isključuje:
          zato uz svaki sažetak stoji link na izvor.
        </p>
        <p>
          Kratak opis modela takođe piše AI. Podaci o modelu (cena, kontekst, licenca…) dolaze
          iz strukturiranih izvora; kad ih nema, AI ih može izvući iz zvanične najave
          laboratorije, i tada izvor polja vodi na tu najavu. Vrednost koju izvor ne navodi se ne
          procenjuje: prikazana je crtom.
        </p>
        <p>
          Sa sajta se objavljuju samo naslov, metapodaci, sopstveni sažetak i link, nikad tekst
          članka.
        </p>
      </section>

      <section aria-labelledby="izvori" className="space-y-3">
        <h2 id="izvori">Izvori</h2>
        <ul className="space-y-1">
          {sources.map((s) => {
            const home = sourceHome(s.name, s.url);
            return (
              <li key={s.name}>
                {home ? <a href={home} rel="noopener">{sourceLabel(s.name)}</a> : sourceLabel(s.name)}
                <span className="muted"> · {ROLES[s.role]}</span>
                {s.role !== "tracker" && s.role !== "signal" && (
                  <span className="muted"> · težina {formatNumber(s.weight)}</span>
                )}
              </li>
            );
          })}
        </ul>
      </section>

      <section aria-labelledby="skor" className="space-y-3">
        <h2 id="skor">Kako se biraju vesti</h2>
        <p>
          Članci o istom događaju se grupišu u jedan događaj. Svaki događaj dobija skor:
        </p>
        <pre className="whitespace-pre-wrap rounded bg-neutral-100 p-3 text-sm dark:bg-neutral-900">
          <code>
            skor = n_izvora × prosečna_težina × (1 + log10(1 + hn_bodovi)) × e^(−starost / {feed.tau_hours} h)
          </code>
        </pre>
        <ul className="list-disc space-y-1 pl-5">
          <li><strong>n_izvora</strong>: broj različitih izvora koji pišu o događaju.</li>
          <li><strong>prosečna_težina</strong>: blogovi laboratorija vrede više od opštih sajtova (težine gore).</li>
          <li><strong>hn_bodovi</strong>: najveći broj bodova na Hacker News-u među člancima događaja.</li>
          <li><strong>starost</strong>: sati od trenutka kad je program prvi put video događaj; skor se prepolovi za oko {formatNumber(Math.round(feed.tau_hours * Math.LN2 * 10) / 10)} h.</li>
        </ul>
        <p>
          Dnevni izbor ima najviše {feed.max_per_day} vesti, najviše {feed.max_per_category} iz
          iste kategorije, i samo događaje sa skorom bar {formatNumber(feed.min_score)}. Feed je
          namerno uzak: AI i ono što na AI direktno utiče (čipovi, odluke velikih kompanija,
          bezbednost). Kratak ili prazan dan je očekivan.
        </p>
      </section>

      <p>
        Specifikacija, kod i rezultati merenja kvaliteta (vernost sažetaka, srpski jezik) su
        javni: <a href={REPO_URL}>{REPO_URL.replace("https://", "")}</a>.
      </p>
    </article>
  );
}
