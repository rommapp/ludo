// "Share PS3 files?": RetroArch's core and RPCS3 each keep installed games and
// saves in a folder of their own. The engine links the two by itself when one
// is empty (engine: ps3_link.py); when both hold something it asks, before a
// launch or when RPCS3 is picked for the platform.
//
// Updates, DLC and trophies are joined without a question. A save that differs
// is asked about, one window each: the newer one may be a minute of trying the
// game out.
//
// B is "not now", at any of the questions: nothing is touched, and the next
// launch asks again. A no is remembered until RPCS3 is picked again.
import { showModal } from "@ludo/host";
import { FaCompactDisc, FaGamepad, FaLink, FaUnlink } from "react-icons/fa";
import { t } from "./i18n";
import { PickerModal } from "./kit";
import { answerPs3Link } from "./rpc";
import { askSaveConflict } from "./saveConflict";
import { toaster } from "./toast";

type Side = 'own' | 'core';
type Conflict = { id: string; name: string; own: number; core: number };
export type Ps3LinkQuestion = { conflicts: Conflict[] };
type Answer = { accept: boolean; choices: Record<string, Side> } | null;

function askToShare(): Promise<boolean | null> {
  return new Promise((resolve) => {
    showModal(
      <PickerModal title={t('ps3link.title')} message={t('ps3link.explains')} onDismiss={() => resolve(null)}
        items={[
          { key: 'share', icon: <FaLink size={14} />, label: t('ps3link.share'), onSelect: () => resolve(true) },
          { key: 'separate', icon: <FaUnlink size={14} />, label: t('ps3link.separate'), onSelect: () => resolve(false) },
        ]} />);
  });
}

async function askSave(c: Conflict, all: Conflict[]): Promise<Side | null> {
  // A game may keep several saves: then the folder tells which one this is.
  const several = all.filter((o) => o.name === c.name).length > 1;
  const side = (icon: any, label: string) => ({ icon, label, pick: t('conflict.useOthers', { other: label }) });
  const at = (seconds: number) => ({ updated_at: new Date(seconds * 1000).toISOString() });
  const a = await askSaveConflict({
    id: c.id, rom_id: 0, file_name: '', local: at(c.core), server: at(c.own),
    game: several ? `${c.name} (${c.id.split('/').pop()})` : c.name,
  }, {
    explains: t('ps3link.saveDiffers'),
    local: side(<FaGamepad size={13} />, 'RetroArch'),
    server: side(<FaCompactDisc size={13} />, 'RPCS3'),
  });
  return a === 'later' ? null : a === 'local' ? 'core' : 'own';
}

async function ask({ conflicts }: Ps3LinkQuestion): Promise<Answer> {
  const accept = await askToShare();
  if (accept === null) return null;
  const choices: Record<string, Side> = {};
  if (accept) {
    for (const c of conflicts) {
      const side = await askSave(c, conflicts);
      if (!side) return null;
      choices[c.id] = side;
    }
  }
  return { accept, choices };
}

/** Ask, and do as answered. True when the user answered and it went through,
 *  so a launch waiting on it can go on. */
export async function askPs3Link(question: Ps3LinkQuestion): Promise<boolean> {
  const a = await ask(question);
  if (!a) return false;
  const r = await answerPs3Link(a.accept, a.choices);
  if (!r?.success) {
    toaster.toast({ title: t('ps3link.failed'), body: r?.message || t('common.error') });
    return false;
  }
  if (!a.accept) toaster.toast({ title: t('ps3link.keptTitle'), body: t('ps3link.kept') });
  return true;
}
