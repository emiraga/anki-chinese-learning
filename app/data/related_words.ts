import anki from "~/apis/anki";

// The "Related Words" field of TOCFL notes: words the learner links to a word
// by hand, even when no dictionary calls them synonyms or antonyms. It is the
// same field that utils/hanzi/fill_connections_field.py reads (and --relate
// writes); the script generates a diff for each linked word on its next run.
export const RELATED_WORDS_FIELD = "Related Words";
const RELATED_WORDS_NOTE_TYPE = "TOCFL";

// Commas (full-width too), enumeration commas, semicolons or whitespace
const SEPARATOR_PATTERN = /[,，、;；\s]+/u;
const CHINESE_WORD_PATTERN = /^\p{Script=Han}+$/u;

/** Whether a string is a single Chinese word that may be linked. */
export function isChineseWord(word: string): boolean {
  return CHINESE_WORD_PATTERN.test(word);
}

/**
 * Turn the HTML the Anki editor leaves in a field (<br>, <div>, &nbsp;) into
 * text; the separators between words survive as whitespace.
 */
function fieldText(html: string): string {
  return html
    .replace(/<[^>]*>/g, " ")
    .replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&");
}

/**
 * Split a "Related Words" field into its words, in order and without
 * duplicates.
 */
export function parseRelatedWords(raw: string, noteId: number): string[] {
  const text = fieldText(raw);
  const words: string[] = [];
  for (const token of text.split(SEPARATOR_PATTERN)) {
    if (token.length === 0) {
      continue;
    }
    if (!isChineseWord(token)) {
      throw new Error(
        `Note ${noteId}: "${RELATED_WORDS_FIELD}" holds "${token}", which is not a Chinese word; separate words with commas`,
      );
    }
    if (!words.includes(token)) {
      words.push(token);
    }
  }
  return words;
}

function formatRelatedWords(words: string[]): string {
  return words.join(", ");
}

/** The TOCFL notes (suspended and new too) with the word in Traditional. */
async function notesOfWord(word: string) {
  if (!isChineseWord(word)) {
    throw new Error(`"${word}" is not a Chinese word`);
  }
  const noteIds = await anki.note.findNotes({
    query: `note:${RELATED_WORDS_NOTE_TYPE} "Traditional:re:(^|/)${word}(/|$)"`,
  });
  return noteIds.length === 0
    ? []
    : await anki.note.notesInfo({ notes: noteIds });
}

/** A word and the other "/"-separated forms of its notes (台灣 and 臺灣). */
function formsOf(
  word: string,
  notes: Awaited<ReturnType<typeof notesOfWord>>,
): Set<string> {
  const forms = new Set([word]);
  for (const note of notes) {
    for (const form of note.fields["Traditional"].value.split("/")) {
      if (form.trim()) {
        forms.add(form.trim());
      }
    }
  }
  return forms;
}

/** Rewrite the "Related Words" field of the notes whose value changes. */
async function editRelatedWords(
  notes: Awaited<ReturnType<typeof notesOfWord>>,
  edit: (words: string[]) => string[],
): Promise<void> {
  for (const note of notes) {
    const field = note.fields[RELATED_WORDS_FIELD];
    if (field === undefined) {
      throw new Error(
        `Note ${note.noteId} has no "${RELATED_WORDS_FIELD}" field`,
      );
    }
    const oldWords = parseRelatedWords(field.value, note.noteId);
    const newWords = edit(oldWords);
    if (formatRelatedWords(newWords) !== formatRelatedWords(oldWords)) {
      await anki.note.updateNoteFields({
        note: {
          id: note.noteId,
          fields: { [RELATED_WORDS_FIELD]: formatRelatedWords(newWords) },
        },
      });
    }
  }
}

/**
 * Link two words in "Related Words", or unlink them, on the TOCFL notes of
 * both. The second word may have no TOCFL note: the link is then only on the
 * first word's notes.
 */
export async function setWordsRelated(
  word: string,
  other: string,
  related: boolean,
): Promise<void> {
  const [notes, otherNotes] = await Promise.all([
    notesOfWord(word),
    notesOfWord(other),
  ]);
  if (notes.length === 0) {
    throw new Error(`No ${RELATED_WORDS_NOTE_TYPE} note has the word ${word}`);
  }
  const forms = formsOf(word, notes);
  const otherForms = formsOf(other, otherNotes);
  if ([...otherForms].some((form) => forms.has(form))) {
    throw new Error(`Cannot link ${word} to itself`);
  }

  const editor =
    (linked: string, linkedForms: Set<string>) => (words: string[]) => {
      if (!related) {
        return words.filter((w) => !linkedForms.has(w));
      }
      return words.some((w) => linkedForms.has(w)) ? words : [...words, linked];
    };
  await editRelatedWords(notes, editor(other, otherForms));
  await editRelatedWords(otherNotes, editor(word, forms));
}
