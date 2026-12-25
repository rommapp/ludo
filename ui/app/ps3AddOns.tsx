// The Updates & DLC section of a PS3 game's Files tab.
//
// RPCS3 installs a version and its DLC as one folder (engine: ps3_packages.py),
// so there is one choice, made in two lists: which update, and which DLC with
// it. What is only on RomM is downloaded first, without the game.
import { showModal } from "@ludo/host";
import { useEffect, useState } from "react";
import { FaCheck, FaChevronRight, FaDownload, FaExclamationTriangle, FaMicrochip, FaPuzzlePiece } from "react-icons/fa";
import { t } from "./i18n";
import { V2, fmtBytes } from "./theme";
import { PickerModal, V2Switch } from "./kit";
import { getPs3AddOns, getPs3AddOnsProgress, setPs3AddOns } from "./rpc";
import { fetchLabel, useFetchProgress } from "./switchAddOns";
import { toaster } from "./toast";

const label = (fileName: string) => String(fileName || '').replace(/\.(pkg|zip|7z)$/i, '');

// What stops an install, for the ones a sentence of ours says better than the
// engine's message.
const WHY: Record<string, (r: any) => string> = {
  'none': () => t('ps3addons.needsRpcs3'),
  'too-old': (r) => t('ps3addons.tooOld', { version: r.version }),
  'portable': () => t('ps3addons.portable'),
  'running': () => t('ps3addons.gameRunning'),
  'busy': () => t('ps3addons.busy'),
  'missing': (r) => t('ps3addons.missingLink', { version: r.version }),
  'licence': (r) => t('ps3addons.noLicence', { file: label(r.file_name) }),
  'gone': (r) => t('ps3addons.packageGone', { file: label(r.file_name) }),
  'download': (r) => t('ps3addons.notDownloaded', { file: label(r.file_name) }),
  'archive': (r) => t('ps3addons.damaged', { file: label(r.file_name) }),
  'space': (r) => t('ps3addons.noSpace', { size: fmtBytes(r.size) }),
};
const whyText = (r: any): string => WHY[r?.status]?.(r) || r?.message || t('common.error');

const PROBLEM: Record<string, () => string> = {
  'empty': () => t('ps3addons.empty'),
  'empty-on-romm': () => t('ps3addons.emptyOnRomm'),
  'truncated': () => t('ps3addons.truncated'),
  'platform': () => t('ps3addons.otherConsole'),
  'other-game': () => t('ps3addons.otherGame'),
  'archive': () => t('ps3addons.badArchive'),
};

// The DLC to have, ticked one by one, then installed together.
function DlcModal({ dlc, server, onApply, closeModal }: {
  dlc: any[]; server: any[]; onApply: (keys: string[]) => void; closeModal?: () => void;
}) {
  const [on, setOn] = useState<Set<string>>(
    () => new Set(dlc.filter((d) => d.enabled).map((d) => String(d.id))));
  const usable = [...dlc.filter((d) => !d.gone && (!d.no_licence || d.enabled)).map((d) => String(d.id)),
    ...server.map((d) => String(d.key))];
  const all = usable.every((k) => on.has(k));
  const toggle = (key: string) => setOn((p) => {
    const next = new Set(p);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });
  const row = (key: string, name: string, note: string) => ({
    key, label: [name, note].filter(Boolean).join(' · '), keepOpen: true,
    icon: <FaPuzzlePiece size={14} />, trailing: <V2Switch checked={on.has(key)} />,
    onSelect: () => toggle(key),
  });
  return (
    <PickerModal title={t('ps3addons.whichDlc')} closeModal={closeModal} items={[
      { key: 'apply', icon: <FaCheck size={14} />, label: t('ps3addons.install'),
        onSelect: () => onApply([...on]) },
      { key: 'all', label: t('ps3addons.all'), keepOpen: true, icon: null,
        trailing: <V2Switch checked={all} />, onSelect: () => setOn(new Set(all ? [] : usable)) },
      ...dlc.map((d) => row(String(d.id), label(d.file_name),
        d.gone ? t('ps3addons.packageMissing') : d.no_licence ? t('ps3addons.licenceMissing') : '')),
      ...server.map((d) => row(String(d.key), label(d.file_name), `${t('eden.onRomm')} · ${fmtBytes(d.size)}`)),
    ]} />
  );
}

/** The rows of the section, for the game page's cards; null for a game with
 *  no add-ons. */
export function usePs3AddOns(romId: number, isPs3: boolean): { rows: any[]; problems: any[] } | null {
  const [state, setState] = useState<any | null>(null);
  // What is being changed, while it is: its row shows how far that has got.
  const [working, setWorking] = useState<'update' | 'dlc' | null>(null);
  const progress = useFetchProgress(romId, working !== null, getPs3AddOnsProgress);

  const load = async () => {
    try {
      const s = await getPs3AddOns(romId);
      setState(s);
      return s;
    } catch (e) { console.error('ps3_add_ons failed', e); setState(null); }
  };
  useEffect(() => {
    if (!isPs3) return;
    let alive = true;
    void load();
    // An install goes on when its page is left: follow it on coming back.
    (async () => {
      const running = async () => (await getPs3AddOnsProgress(romId))?.what;
      const what = await running();
      if (!what || !alive) return;
      setWorking(what);
      while (alive && await running()) await new Promise((r) => setTimeout(r, 1000));
      if (alive) { setWorking(null); void load(); }
    })().catch(() => { });
    return () => { alive = false; };
  }, [romId, isPs3]);

  if (!isPs3 || !state?.kind) return null;

  const now = state.installed;
  // Only DLC installed: the game has a version, and no update made it.
  const update: string = now?.update || '';
  const updates: any[] = [...(state.updates || [])].reverse();
  const serverUpdates: any[] = [...(state.server_updates || [])].reverse();
  const dlc: any[] = state.dlc || [];
  const serverDlc: any[] = state.server_dlc || [];

  const apply = async (v: string, keys: string[], replace = false): Promise<void> => {
    if (working) return;
    const what = v === update ? 'dlc' : 'update';
    setWorking(what);
    let r: any;
    try { r = await setPs3AddOns(romId, v, keys, replace); }
    catch (e) { r = { status: 'failed', message: String(e) }; }
    setWorking(null);
    const after = await load();
    const has = after?.installed?.update;
    if (r?.status === 'ok' && what === 'dlc') {
      const on = (after?.dlc || []).filter((d: any) => d.enabled).length;
      toaster.toast({ title: t('ps3addons.dlcDone'), body: on ? t('ps3addons.dlcInstalled', { count: on }) : t('ps3addons.noDlc') });
    } else if (r?.status === 'ok') {
      toaster.toast({ title: t('ps3addons.done'), body: has ? t('ps3addons.version', { version: has }) : t('ps3addons.original') });
    } else if (r?.status === 'foreign') {
      showModal(<PickerModal title={t('ps3addons.foreignTitle')}
        message={t('ps3addons.foreign', { version: r.version })} items={[
          { key: 'replace', label: t('ps3addons.replace'), onSelect: () => void apply(v, keys, true) },
          { key: 'keep', label: t('ps3addons.keep'), onSelect: () => { } },
        ]} />);
    } else {
      toaster.toast({ title: t('ps3addons.failed'), body: whyText(r), duration: 10000 });
    }
  };
  const act = (open: () => void) => () => {
    if (working) return;
    if (!state.why_not) { open(); return; }
    toaster.toast({ title: t('ps3addons.failed'),
      body: whyText({ status: state.why_not, version: state.min_version }) });
  };
  const enabled = dlc.filter((d) => d.enabled).map((d) => String(d.id));
  // A version put there by hand may not be among the packages: keep it as is.
  const pickUpdate = act(() => showModal(
    <PickerModal title={t('ps3addons.whichUpdate')} items={[
      ...updates.map((u) => ({
        key: u.version, active: u.version === update,
        label: [t('ps3addons.version', { version: u.version }),
          u.count ? t('ps3addons.toDownload', { count: u.count, size: fmtBytes(u.size) }) : ''].filter(Boolean).join(' · '),
        onSelect: () => void apply(u.version, enabled),
      })),
      ...serverUpdates.map((u) => ({
        key: `romm:${u.key}`,
        label: `${u.version ? t('ps3addons.version', { version: u.version }) : label(u.file_name)} · ${
          t('ps3addons.toDownload', { count: u.count, size: fmtBytes(u.size) })}`,
        icon: <FaDownload size={12} style={{ color: V2.fgMuted }} />,
        onSelect: () => void apply(u.version || u.key, enabled),
      })),
      { key: 'none', active: !update, label: t('ps3addons.original'), onSelect: () => void apply('', enabled) },
    ]} />));
  const pickDlc = act(() => showModal(
    <DlcModal dlc={dlc} server={serverDlc} onApply={(keys) => void apply(update, keys)} />));

  const right = <FaChevronRight size={11} style={{ color: V2.fgMuted }} />;
  const busy = working ? [progress?.file_name && label(progress.file_name), fetchLabel(progress)].filter(Boolean).join(' · ') : '';
  return {
    rows: [
      {
        key: 'update', icon: <FaMicrochip size={14} />, title: t('addons.update'), right, onClick: pickUpdate,
        subtitle: working === 'update' ? busy : [
          update ? t('ps3addons.version', { version: update }) : t('addons.originalVersion'),
          now && !now.managed ? t('ps3addons.byHand') : '',
          serverUpdates.length ? t('addons.moreOnRomm', { count: serverUpdates.length }) : '',
        ].filter(Boolean).join(' · '),
      },
      ...(dlc.length || serverDlc.length ? [{
        key: 'dlc', icon: <FaPuzzlePiece size={14} />, title: t('addons.dlc'), right, onClick: pickDlc,
        subtitle: working === 'dlc' ? busy : [
          dlc.length ? t('ps3addons.dlcOf', { on: enabled.length, count: dlc.length }) : t('addons.noneDownloaded'),
          serverDlc.length ? t('addons.moreOnRomm', { count: serverDlc.length }) : '',
        ].filter(Boolean).join(' · '),
      }] : []),
    ],
    problems: (state.problems || []).map((p: any, i: number) => ({
      key: `${i}:${p.file_name}`, icon: <FaExclamationTriangle size={13} />, focusable: true,
      title: p.file_name, subtitle: PROBLEM[p.why]?.() || t('ps3addons.invalid'),
    })),
  };
}
