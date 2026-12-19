// Turns the analysts' free text (macro_analysis, upcoming_projects) into themed pieces the report tabs can show
// as cards. Pure keyword matching on the text the backend already sends; nothing is invented or dropped.

export type Theme = { key: string; label: string; words: RegExp };

// shortcut: English keyword lists, earliest keyword wins; upgrade to an LLM-tagged field if themes look wrong often.
export const MACRO_THEMES: Theme[] = [
  { key: "reg", label: "Regulation & policy", words: /regulat|legislat|export control|scrutiny|investigat|probe|complian|antitrust|lawmaker|congress|policy|policies|government/gi },
  { key: "geo", label: "Geopolitics & trade", words: /geopolit|china|chinese|tariff|trade|sanction|overseas|international|cross-border|cross‑border/gi },
  { key: "supply", label: "Supply chain", words: /supply|shortage|component|manufactur|inventory|logistic/gi },
  { key: "macro", label: "Rates & economy", words: /interest rate|inflation|macroeconomic|recession|economy|economic|demand|financing cost|credit risk/gi },
  { key: "market", label: "Market sentiment", words: /sentiment|investor|stock|share price|shares|analyst|valuation|trading|earnings|optimis/gi },
  { key: "sec", label: "Security & technology", words: /security|cyber|breach|vulnerab|outage|AI safety|misstep/gi },
  { key: "comp", label: "Competition", words: /compet|rival|market share|pricing pressure/gi },
];

export const PIPELINE_THEMES: Theme[] = [
  { key: "deal", label: "M&A & partnerships", words: /acqui|partner|ecosystem|alliance|joint venture|design win/gi },
  { key: "ai", label: "AI & data", words: /\bAI\b|generative|copilot|machine learning|model|data[-‑ ]cent/gi },
  { key: "hw", label: "Chips & hardware", words: /GPU|CPU|silicon|chip|hardware|device|server|accelerator|architecture|tensor|iphone|ipad|mac\b|surface|wearable|headset/gi },
  { key: "sw", label: "Software & platform", words: /software|platform|windows|cloud|suite|stack|subscription|CUDA|services?\b|app store|health/gi },
  { key: "risk", label: "Security & compliance", words: /security|compliance|regulat|legislat|responsible|ethic|safety|vulnerab/gi },
  { key: "ops", label: "Efficiency & supply", words: /energy|supply|efficien|cooling|power|resilien|cost|inventor/gi },
  { key: "rnd", label: "Research", words: /research|R&D|quantum|innovat|mixed[-‑ ]reality|AR\/VR|augmented|virtual reality/gi },
];

const OTHER = (label: string): Theme => ({ key: "other", label, words: /$^/g });

/** Theme whose keyword comes first in the text (a bullet leads with its action: "Pursue acquisitions in AI" is a deal);
 *  ties go to the earlier theme; `fallback` when nothing matches. */
export function classify(text: string, themes: Theme[], fallback: string): Theme {
  let best: Theme | null = null, at = Infinity;
  for (const t of themes) {
    const i = text.search(t.words);
    if (i >= 0 && i < at) [best, at] = [t, i];
  }
  return best ?? OTHER(fallback);
}

/** Sentences of a paragraph text. Splits after . ! ? only before a capital, so "U.S. officials" and "$198.3 B" stay whole. */
export function sentences(text: string | null | undefined): string[] {
  return (text ?? "")
    .replace(/\*\*|__|^#+\s*/gm, "")
    .split(/\n+|(?<=[.!?])\s+(?=[A-Z"“])/)
    .map((s) => s.replace(/^\s*(?:[-*•]|\d+[.)])\s+/, "").trim())
    .filter(Boolean);
}

/** Bullet items of a list ("- x", "* x", "1. x"); falls back to sentences when the text isn't a list. */
export function bullets(text: string | null | undefined): string[] {
  const lines = (text ?? "").split("\n").filter((l) => /^\s*(?:[-*•]|\d+[.)])\s+/.test(l));
  return lines.length ? lines.map((l) => l.replace(/^\s*(?:[-*•]|\d+[.)])\s+/, "").replace(/\*\*|__/g, "").trim()).filter(Boolean) : sentences(text);
}

export type Group = { theme: Theme; items: string[] };

/** Groups items by theme, biggest group first; every item lands in exactly one group. */
export function group(items: string[], themes: Theme[], fallback: string): Group[] {
  const m = new Map<string, Group>();
  for (const s of items) {
    const theme = classify(s, themes, fallback);
    const g = m.get(theme.key) ?? { theme, items: [] };
    g.items.push(s);
    m.set(theme.key, g);
  }
  return [...m.values()].sort((a, b) => b.items.length - a.items.length);
}

/** Splits text into plain and figure parts ($198.3 B, 41.6%, 1.3×, 0.71x) so figures can be highlighted.
 *  split() with one capture group puts the matches at the odd indexes. */
export function figures(text: string): { t: string; fig: boolean }[] {
  const re = /(\$[\d,.]*\d(?:[\s ]?(?:[TBMK]\b|trillion|billion|million))?|\d[\d,.]*[\s ]?%|\d[\d.]*[\s ]?×|\b\d[\d.]*x\b)/;
  return text.split(re).map((t, i) => ({ t, fig: i % 2 === 1 })).filter((p) => p.t);
}
