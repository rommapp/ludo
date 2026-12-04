import { showModal } from '@ludo/host';
import { t } from "./i18n";
import { useCallback, useEffect, useRef, useState } from 'react';
import { FaDownload, FaTrash, FaWrench } from 'react-icons/fa';
import { PickerModal, SectionHeading, V2SettingsRow } from './kit';
import { getSwitchModPackages, installSwitchModPackage, removeSwitchModPackage, recoverSwitchModPackages } from './rpc';
import { fetchLabel, runEdenChange, useFetchProgress } from './switchAddOns';
import { _broadcastSwitchModsChanged } from './events';
import { toaster } from './toast';

type ServerPackage = { package_id: string; file_id: number; file_name: string };
type InstalledPackage = { package_id: string; name: string };
type Packages = { title_id: string | null; server: ServerPackage[]; installed: InstalledPackage[]; message?: string; recovery_required?: boolean };

export function SwitchModPackagesSection({ romId }: { romId: number }) {
  const [state, setState] = useState<Packages | null>(null);
  const [busy, setBusy] = useState(false);
  const active = useRef(true);
  const claimed = useRef(false);
  const progress = useFetchProgress(romId, busy);
  const load = useCallback(async () => {
    try {
      const result = await getSwitchModPackages(romId);
      if (active.current) setState(result);
    } catch {
      // RomM unreachable: the section stays hidden, as with no packages.
    }
  }, [romId]);
  useEffect(() => {
    active.current = true;
    void load();
    return () => { active.current = false; };
  }, [load]);

  const change = async (apply: () => Promise<any>, title: string, onChanged?: () => void) => {
    if (claimed.current) return;
    claimed.current = true;
    setBusy(true);
    try {
      const status = await runEdenChange(apply, t('mods.couldNotChange'));
      if (status === 'changed') onChanged?.();
      if (status === 'ok') {
        toaster.toast({ title, body: '' });
        _broadcastSwitchModsChanged(romId);
      }
      await load();
    } catch (e) {
      toaster.toast({ title: t('mods.couldNotChange'), body: String(e) });
    } finally {
      claimed.current = false;
      if (active.current) setBusy(false);
    }
  };

  const chooseInstall = (entry: ServerPackage) => showModal(<PickerModal title={entry.file_name}
    message={t('mods.installExplains')}
    items={[
      { key: 'install', label: t('port.install'), onSelect: () => void change(
        () => installSwitchModPackage(romId, entry.file_id), t('mods.installed')) },
      { key: 'cancel', label: t('common.cancel'), onSelect: () => {} },
    ]} />);

  // Settings files in a mod are made to be edited, so an edit must not leave
  // the package impossible to remove: say so, and offer to remove it anyway.
  const confirmForce = (entry: InstalledPackage) => showModal(<PickerModal
    title={t('mods.filesChanged')} message={t('mods.filesChangedExplains')}
    items={[
      { key: 'force', label: t('mods.removeAnyway'), danger: true, onSelect: () => void change(
        () => removeSwitchModPackage(romId, entry.package_id, true), t('mods.removed')) },
      { key: 'keep', label: t('mods.keepPackage'), onSelect: () => {} },
    ]} />);

  const chooseRemove = (entry: InstalledPackage) => showModal(<PickerModal
    title={t('mods.removeAsk')} message={t('mods.removeExplains')}
    items={[
      { key: 'remove', label: t('mods.removePackage'), danger: true, onSelect: () => void change(
        () => removeSwitchModPackage(romId, entry.package_id), t('mods.removed'),
        () => confirmForce(entry)) },
      { key: 'keep', label: t('mods.keepPackage'), onSelect: () => {} },
    ]} />);

  // Nothing to offer on most games: show nothing rather than a heading and an
  // empty note on every Switch game's Files tab.
  if (!state || !state.title_id) return null;
  if (!state.server.length && !state.installed.length && !state.recovery_required) return null;
  const installed = new Set(state?.installed.map(p => p.package_id) ?? []);
  return <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
    <SectionHeading icon={<FaWrench size={12} />}>{t('mods.title')}</SectionHeading>
    {state?.message ? <V2SettingsRow title={t('mods.status')} subtitle={state.message} /> : null}
    {state?.recovery_required ? <V2SettingsRow title={t('mods.recover')}
      subtitle={t('mods.recoverHint')}
      onClick={busy ? undefined : () => void change(recoverSwitchModPackages, t('mods.recovered'))} /> : null}
    {busy ? <V2SettingsRow title={t('mods.package')} subtitle={fetchLabel(progress)} /> : null}
    {state?.server.map(entry => <V2SettingsRow key={entry.package_id}
      icon={<FaDownload size={14} />} title={entry.file_name}
      subtitle={installed.has(entry.package_id) ? t('mods.installedReinstall') : t('mods.onRommInstall')}
      onClick={busy ? undefined : () => chooseInstall(entry)} />)}
    {state?.installed.map(entry => <V2SettingsRow key={`installed:${entry.package_id}`}
      icon={<FaTrash size={14} />} title={entry.name}
      subtitle={t('mods.installedRemove')}
      onClick={busy ? undefined : () => chooseRemove(entry)} />)}
  </div>;
}
