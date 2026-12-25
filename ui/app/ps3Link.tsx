// "One folder for both PS3 emulators": RetroArch's core and RPCS3 each keep
// installed games and saves in a folder of their own. The engine links the two
// by itself when one is empty (engine: ps3_link.py); when both hold something
// it asks, before a launch or when RPCS3 is picked for the platform.
//
// B is "not now": nothing is touched, and the next launch asks again. A no is
// remembered until RPCS3 is picked again.
import { showModal } from "@ludo/host";
import { useState } from "react";
import { FaGamepad, FaLink, FaUnlink } from "react-icons/fa";
import { t } from "./i18n";
import { PickerModal } from "./kit";
import { answerPs3Link } from "./rpc";
import { toaster } from "./toast";

type Side = 'own' | 'core';
export type Ps3LinkQuestion = {
  conflicts: { id: string; name: string; own: number; core: number }[];
};
type Answer = { accept: boolean; choices: Record<string, Side> } | null;

function sideLabel(side: Side, at: number): string {
  const name = side === 'own' ? 'RPCS3' : 'RetroArch';
  return at ? `${name} · ${new Date(at * 1000).toLocaleString()}` : name;
}

export function Ps3LinkPrompt({ question, onAnswer, closeModal }: {
  question: Ps3LinkQuestion; onAnswer: (a: Answer) => void; closeModal?: () => void;
}) {
  // The newer save of each pair to begin with.
  const [choices, setChoices] = useState<Record<string, Side>>(() => Object.fromEntries(
    question.conflicts.map((c) => [c.id, c.core > c.own ? 'core' : 'own'])));
  return (
    <PickerModal title={t('ps3link.title')} closeModal={closeModal} onDismiss={() => onAnswer(null)}
      message={[t('ps3link.explains'), question.conflicts.length ? t('ps3link.differ') : ''].filter(Boolean).join(' ')}
      items={[
        ...question.conflicts.map((c) => ({
          key: c.id, icon: <FaGamepad size={14} />, keepOpen: true,
          label: `${c.name} · ${sideLabel(choices[c.id], c[choices[c.id]])}`,
          onSelect: () => setChoices((p) => ({ ...p, [c.id]: p[c.id] === 'own' ? 'core' : 'own' })),
        })),
        { key: 'share', icon: <FaLink size={14} />, label: t('ps3link.share'),
          onSelect: () => onAnswer({ accept: true, choices }) },
        { key: 'separate', icon: <FaUnlink size={14} />, label: t('ps3link.separate'),
          onSelect: () => onAnswer({ accept: false, choices: {} }) },
      ]} />
  );
}

/** Ask, and do as answered. True when the user answered and it went through,
 *  so a launch waiting on it can go on. */
export async function askPs3Link(question: Ps3LinkQuestion): Promise<boolean> {
  const a = await new Promise<Answer>((resolve) => {
    showModal(<Ps3LinkPrompt question={question} onAnswer={resolve} />);
  });
  if (!a) return false;
  const r = await answerPs3Link(a.accept, a.choices);
  if (!r?.success) {
    toaster.toast({ title: t('ps3link.failed'), body: r?.message || t('common.error') });
    return false;
  }
  if (!a.accept) toaster.toast({ title: t('ps3link.keptTitle'), body: t('ps3link.kept') });
  return true;
}
