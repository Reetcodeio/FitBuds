/* The optional voice path with AI, kept apart so it can be tested without a phone: which requests
   are repeats, what a late answer may still change, and what the person is told. */
import { type Answer, CHANGED, heard, matchesWords } from "./voiceEntry";

export type VoiceNotice = {
  version: string;
  companies: { company: string; receives: string; kept: string }[];
  phone: string;
  server: string;
};
export type VoiceStatus = {
  available: boolean;
  reason: "off" | "age" | "age_unknown" | "consent" | "limit" | "budget" | null;
  message: string | null;
  notice: VoiceNotice | null;
  left: { clips: number; seconds: number; reads: number } | null;
  clip_seconds: number;
};
/* What a save must repeat, so the server can check it is for the words and foods that were shown. */
export type Reviewed = { id: string; text: string };

/* AI is offered only where the server says it can be used. Everyone else gets plain rules. */
export const offersAi = (status: VoiceStatus | null) => !!status?.notice && status.reason !== "age";

export const CANCELLED = "Cancelled. What was already sent can still count toward today’s entries.";
export const EDITED = "You changed the words, so the recording wasn’t used. Send it again to replace them.";
export const NOTHING = "No words were heard. Record again, or type the foods.";

type Needs = {
  newId: () => string;
  words: () => string; // On screen now.
  transcribe: (uri: string, id: string) => Promise<{ text: string; engine: string }>;
  interpret: (id: string, text: string) => Promise<Answer>;
  deleteClips: () => void;
};

export function voiceFlow(needs: Needs) {
  let clip: { uri: string; id: string } | null = null;
  let stop: (() => void) | null = null;
  // The same words keep the same ID, so asking again after a lost connection is not a second call.
  const reads = new Map<string, string>();

  /* Wait for an answer, or for cancel(). An answer that comes after cancel() goes nowhere. */
  const answer = <T,>(work: Promise<T>) =>
    new Promise<T>((done, failed) => {
      const mine = () => failed(Error(CANCELLED));
      stop = mine;
      const over = () => {
        if (stop === mine) stop = null;
      };
      work.then((v) => (over(), done(v)), (e) => (over(), failed(e)));
    });
  const drop = () => {
    if (clip) needs.deleteClips();
    clip = null;
  };

  return {
    waiting: () => !!clip,
    recorded(uri: string) {
      clip = { uri, id: needs.newId() };
    },
    drop,
    cancel: () => stop?.(),
    /* The words in the waiting clip. The clip stays if anything goes wrong, to be sent again under
       the same ID. */
    async hear() {
      if (!clip) throw Error("Record an entry first.");
      const before = needs.words();
      const got = await answer(needs.transcribe(clip.uri, clip.id));
      if (needs.words() !== before) throw Error(EDITED);
      drop();
      const { text } = heard(got.text);
      if (!text) throw Error(NOTHING);
      return { text, engine: got.engine };
    },
    /* A proposal for exactly these words, or an error if they are no longer the words on screen. */
    async read(text: string): Promise<Answer & { review: Reviewed }> {
      const id = reads.get(text) ?? needs.newId();
      reads.set(text, id);
      const got = await answer(needs.interpret(id, text));
      if (!matchesWords(text, needs.words())) throw Error(CHANGED);
      return { ...got, review: { id, text } };
    },
  };
}
