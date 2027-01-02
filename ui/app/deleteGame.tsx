// Deleting a game takes its saves on this device along. The backend puts them on
// RomM first; when it can't confirm that, nothing is deleted and the player
// decides here.
import { useEffect, useState } from "react";
import { showModal } from "@ludo/host";
import { t } from "./i18n";
import { PickerModal } from "./kit";
import { countLocalSaves, deleteGame } from "./rpc";

function askAboutSaves(name: string, why: string): Promise<"keep" | "delete" | null> {
  return new Promise((resolve) => {
    showModal(<PickerModal
      title={t(why === 'unsynced' ? 'deleteGame.unsyncedTitle' : 'deleteGame.unknownTitle')}
      message={t(why === 'unsynced' ? 'deleteGame.unsynced' : 'deleteGame.unknown', { name })}
      onDismiss={() => resolve(null)}
      items={[
        { key: 'keep', label: t('deleteGame.keepSaves'), onSelect: () => resolve('keep') },
        { key: 'delete', label: t('deleteGame.withSaves'), danger: true, onSelect: () => resolve('delete') },
        { key: 'cancel', label: t('common.cancel'), onSelect: () => resolve(null) },
      ]} />);
  });
}

/** The backend's answer, or null when the player chose not to delete. */
export async function deleteGameAsking(romId: number, name: string): Promise<any> {
  const res = await deleteGame(romId);
  if (!res?.ask) return res;
  const choice = await askAboutSaves(name, res.ask);
  return choice ? deleteGame(romId, choice) : null;
}

/** Whether deleting would take saves along, looked up once `on`. */
export function useHasLocalSaves(romId: number | undefined, on: boolean): boolean {
  const [has, setHas] = useState(false);
  useEffect(() => {
    setHas(false);
    if (!on || !romId) return;
    let alive = true;
    countLocalSaves(romId).then((n) => { if (alive) setHas(n > 0); }).catch(() => { });
    return () => { alive = false; };
  }, [romId, on]);
  return has;
}
