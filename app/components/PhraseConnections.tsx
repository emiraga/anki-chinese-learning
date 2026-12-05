import { useState } from "react";
import { Link, useOutletContext } from "react-router";
import {
  CONNECTIONS_REGIONS,
  phraseForms,
  type PhraseConnections,
  type PhraseType,
  type WordDiff,
} from "~/data/phrases";
import { isChineseWord, setWordsRelated } from "~/data/related_words";
import type { OutletContext } from "~/data/types";
import { PhraseLink } from "./Phrase";

type PhrasesByForm = Map<string, PhraseType>;

/**
 * Map every "/"-separated form of every phrase to its phrase. Phrases are only
 * loaded for unsuspended, non-new notes, so a word found here is a learned one.
 */
function buildPhrasesByForm(phrases: PhraseType[]): PhrasesByForm {
  const result: PhrasesByForm = new Map();
  for (const phrase of phrases) {
    for (const form of phraseForms(phrase)) {
      if (!result.has(form)) {
        result.set(form, phrase);
      }
    }
  }
  return result;
}

/** Learned words first, keeping the order within each part. */
function learnedFirst<T>(
  items: T[],
  word: (item: T) => string,
  phrasesByForm: PhrasesByForm,
): T[] {
  return [...items].sort(
    (a, b) =>
      Number(!phrasesByForm.has(word(a))) - Number(!phrasesByForm.has(word(b))),
  );
}

/**
 * A related word: bold with its pinyin when learned, gray otherwise - matching
 * how fill_connections_field.py renders "Connections HTML" on the card.
 */
const RelatedWord: React.FC<{ word: string; phrasesByForm: PhrasesByForm }> = ({
  word,
  phrasesByForm,
}) => {
  const phrase = phrasesByForm.get(word);
  if (phrase === undefined) {
    return (
      <Link
        to={`/phrase/${encodeURIComponent(word)}`}
        className="font-serif text-gray-400 dark:text-gray-500 hover:underline"
      >
        {word}
      </Link>
    );
  }
  return (
    <span className="whitespace-nowrap">
      <span className="font-serif font-bold text-lg">
        <PhraseLink value={word} />
      </span>{" "}
      <span
        className="text-gray-500 dark:text-gray-400 text-sm"
        dangerouslySetInnerHTML={{ __html: phrase.pinyin }}
      />
    </span>
  );
};

const RelatedWordList: React.FC<{
  words: string[];
  phrasesByForm: PhrasesByForm;
}> = ({ words, phrasesByForm }) => (
  <div className="flex flex-wrap gap-x-4 gap-y-1">
    {learnedFirst(words, (w) => w, phrasesByForm).map((w) => (
      <RelatedWord key={w} word={w} phrasesByForm={phrasesByForm} />
    ))}
  </div>
);

/** Related words, each with how this phrase differs from it below the word. */
const WordDiffList: React.FC<{
  words: WordDiff[];
  phrasesByForm: PhrasesByForm;
}> = ({ words, phrasesByForm }) => (
  <ul className="space-y-2">
    {learnedFirst(words, (w) => w.w, phrasesByForm).map((w) => (
      <li key={w.w}>
        <RelatedWord word={w.w} phrasesByForm={phrasesByForm} />
        <div
          className={
            phrasesByForm.has(w.w)
              ? "text-gray-700 dark:text-gray-300"
              : "text-gray-400 dark:text-gray-500"
          }
        >
          {w.diff}
        </div>
      </li>
    ))}
  </ul>
);

/** The main form of a word in the loaded phrases (台灣 for 臺灣), or the word itself. */
function canonicalWord(word: string, phrasesByForm: PhrasesByForm): string {
  const phrase = phrasesByForm.get(word);
  return phrase === undefined ? word : phraseForms(phrase)[0];
}

/**
 * The words linked to a phrase by hand, each with its diff and a button that
 * unlinks it, and an input that links another word. Changes are written to the
 * "Related Words" field of both notes; fill_connections_field.py generates the
 * diffs of new links on its next run.
 */
const RelatedWordsEditor: React.FC<{
  word: string;
  related: WordDiff[];
  phrasesByForm: PhrasesByForm;
}> = ({ word, related, phrasesByForm }) => {
  const { reload } = useOutletContext<OutletContext>();
  const [newWord, setNewWord] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const change = async (other: string, link: boolean) => {
    setBusy(true);
    setError(null);
    try {
      await setWordsRelated(word, other, link);
      setNewWord("");
      reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const trimmed = newWord.trim();
  return (
    <div className="space-y-2">
      {related.length > 0 && (
        <ul className="space-y-2">
          {learnedFirst(related, (r) => r.w, phrasesByForm).map((r) => (
            <li key={r.w}>
              <RelatedWord word={r.w} phrasesByForm={phrasesByForm} />
              <button
                type="button"
                title={`Unlink ${r.w}`}
                disabled={busy}
                onClick={() => change(r.w, false)}
                className="ml-2 px-1.5 rounded text-xs text-gray-400 hover:text-red-600 hover:bg-red-50 dark:hover:bg-red-950 disabled:opacity-50"
              >
                ✕
              </button>
              <div
                className={
                  phrasesByForm.has(r.w)
                    ? "text-gray-700 dark:text-gray-300"
                    : "text-gray-400 dark:text-gray-500"
                }
              >
                {r.diff || (
                  <span className="italic">
                    No explanation yet: run fill_connections_field.py
                  </span>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      <form
        className="flex items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (isChineseWord(trimmed)) {
            void change(trimmed, true);
          }
        }}
      >
        <input
          value={newWord}
          onChange={(e) => setNewWord(e.target.value)}
          placeholder="Add related word"
          disabled={busy}
          className="w-40 px-2 py-0.5 rounded border border-gray-300 dark:border-gray-600 bg-transparent font-serif"
        />
        <button
          type="submit"
          disabled={busy || !isChineseWord(trimmed)}
          className="px-2 py-0.5 rounded bg-blue-100 dark:bg-blue-900 text-blue-700 dark:text-blue-300 text-sm hover:bg-blue-200 dark:hover:bg-blue-800 disabled:opacity-50"
        >
          {busy ? "Saving..." : "Link"}
        </button>
      </form>
      {error && <div className="text-sm text-red-600">{error}</div>}
    </div>
  );
};

const Section: React.FC<{ title: string; children: React.ReactNode }> = ({
  title,
  children,
}) => (
  <>
    <dt className="font-semibold text-gray-600 dark:text-gray-300 pt-0.5">
      {title}
    </dt>
    <dd>{children}</dd>
  </>
);

/**
 * Show a phrase's "Connections JSON": its meaning hint, similar words with how
 * they differ, opposites, words linked by hand, correlative pairings, measure
 * words, regional equivalents and register.
 *
 * All relations are symmetric, so words whose own connections list this
 * phrase are shown too, as on the Anki card. A word linked by hand ("Related
 * Words") is shown only under Related words.
 */
export const PhraseConnectionsSection: React.FC<{
  phrase: PhraseType;
  connections?: PhraseConnections;
  phrases: PhraseType[];
}> = ({ phrase, connections: storedConnections, phrases }) => {
  if (storedConnections === undefined && phrase.relatedWords === undefined) {
    return null;
  }
  const connections: PhraseConnections = storedConnections ?? {
    hint: "",
    synonyms: [],
    antonyms: [],
    measureWords: [],
    register: "neutral",
    region: { usage: "both", equivalents: [] },
    pairsWith: [],
    related: [],
  };
  const relatedWords = phrase.relatedWords ?? [];
  const phrasesByForm = buildPhrasesByForm(phrases);
  const forms = new Set(phraseForms(phrase));
  const linked = new Set(
    relatedWords.map((w) => canonicalWord(w, phrasesByForm)),
  );
  const notLinked = (related: WordDiff) =>
    !linked.has(canonicalWord(related.w, phrasesByForm));

  // A diff names both words, so it reads correctly from either side
  const synonyms = connections.synonyms.filter(notLinked);
  const antonyms = connections.antonyms.filter(notLinked);
  const relatedDiffs = new Map<string, string>();
  for (const other of phrases) {
    if (other.connections === undefined || other.noteId === phrase.noteId) {
      continue;
    }
    const otherWord = phraseForms(other)[0];
    const addListedBy = (listed: WordDiff[], into: WordDiff[]) => {
      for (const related of listed) {
        if (
          forms.has(related.w) &&
          into.every((r) => r.w !== otherWord) &&
          !linked.has(otherWord)
        ) {
          into.push({ w: otherWord, diff: related.diff });
        }
      }
    };
    addListedBy(other.connections.synonyms, synonyms);
    addListedBy(other.connections.antonyms, antonyms);
    for (const related of other.connections.related) {
      if (forms.has(related.w)) {
        relatedDiffs.set(otherWord, related.diff);
      }
    }
  }
  for (const related of connections.related) {
    relatedDiffs.set(canonicalWord(related.w, phrasesByForm), related.diff);
  }
  // The field decides which words are shown; the diff comes from either side
  const related = relatedWords.map((w) => ({
    w,
    diff: relatedDiffs.get(canonicalWord(w, phrasesByForm)) ?? "",
  }));

  const { region } = connections;
  const equivalents = learnedFirst(
    region.equivalents,
    (e) => e.w,
    phrasesByForm,
  );

  const hasSections =
    phrase.relatedWords !== undefined ||
    synonyms.length > 0 ||
    antonyms.length > 0 ||
    connections.pairsWith.length > 0 ||
    connections.measureWords.length > 0 ||
    equivalents.length > 0 ||
    connections.register !== "neutral";

  if (!connections.hint && !hasSections) {
    return null;
  }

  return (
    <section>
      <h3 className="text-xl font-semibold mb-2">Connections</h3>

      <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-3">
        {connections.hint && (
          <Section title="Hint">
            <div className="pt-0.5">{connections.hint}</div>
          </Section>
        )}

        {/* Words linked by hand come first: the learner picked them */}
        {phrase.relatedWords !== undefined && (
          <Section title="Related words">
            <RelatedWordsEditor
              word={phraseForms(phrase)[0]}
              related={related}
              phrasesByForm={phrasesByForm}
            />
          </Section>
        )}

        {synonyms.length > 0 && (
          <Section title="Similar words">
            <WordDiffList words={synonyms} phrasesByForm={phrasesByForm} />
          </Section>
        )}

        {antonyms.length > 0 && (
          <Section title="Opposites">
            <WordDiffList words={antonyms} phrasesByForm={phrasesByForm} />
          </Section>
        )}

        {connections.pairsWith.length > 0 && (
          <Section title="Pairs with">
            <div className="flex flex-wrap gap-x-4 gap-y-1 font-serif text-lg">
              {connections.pairsWith.map((p) => (
                <span key={p.pattern}>{p.pattern}</span>
              ))}
            </div>
          </Section>
        )}

        {connections.measureWords.length > 0 && (
          <Section title="Measure words">
            <RelatedWordList
              words={connections.measureWords}
              phrasesByForm={phrasesByForm}
            />
          </Section>
        )}

        {/* Only shown with an equivalent word: "Mainly used in Taiwan" alone
              tells a learner of Taiwan Mandarin nothing */}
        {equivalents.length > 0 && (
          <Section title="Region">
            {region.usage !== "both" && (
              <div>Mainly used in {CONNECTIONS_REGIONS[region.usage]}</div>
            )}
            {equivalents.map((e) => (
              <div key={e.w}>
                {CONNECTIONS_REGIONS[e.region]}:{" "}
                <RelatedWord word={e.w} phrasesByForm={phrasesByForm} />
              </div>
            ))}
          </Section>
        )}

        {connections.register !== "neutral" && (
          <Section title="Register">
            <span className="capitalize">{connections.register}</span>
          </Section>
        )}
      </dl>
    </section>
  );
};
