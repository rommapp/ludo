import { cloneElement, useEffect, useRef, useState } from "react";
import { t } from "../i18n";
import { EmulatorBuild, PreviousVersion, listEmulatorBuilds, setEmulatorBuild, setSwitchEmulator } from "../rpc";
import { Focusable, GamepadButton, ModalRoot, showModal } from "@ludo/host";
import { FaCheck, FaChevronLeft, FaChevronRight, FaDownload, FaGamepad, FaHistory, FaSync, FaTrash } from "react-icons/fa";
import { toaster } from "../toast";
import { V2, fmtBytes } from "../theme";
import { V2_FOCUS_STYLE, v2Page } from "../focus";
import { libBack, libNavigate } from "../nav";
import { GameActionButton, MODAL_SCRIM_INSET, UserMenuRow, V2CardRow, V2SettingsSection } from "../kit";
import { _forceGamepadFocus } from "../shell";
import { EmuStandalone, activeSwitchEmulator, emulatorAdvice, loadEmulatorStatus, switchEmulators, useEmulatorStatus } from "../emulator";
import { EmulatorUpdates, EmulatorUpdatesSection, failures, runProgress, useEmulatorUpdates, withDates } from "../emulatorUpdates";
// Settings ▸ Emulators — every emulator Ludo drives, one row each in the same
// shape: the name, where it lives, and a line about how it was found. A opens
// that emulator's own page (RetroArch/RetroDECK: its cores) or its build choice
// (the standalone ones). A new standalone emulator needs no change here: it
// arrives in the status with its siblings and gets a row.


type BuildSet = { list: EmulatorBuild[]; selected: string; name: string };

// 'flatpak:<id>' is how Ludo stores a Flatpak; say it the way a terminal would,
// as the RetroDECK row already does.
const showPath = (p: string) => (p.startsWith('flatpak:') ? `flatpak run ${p.slice('flatpak:'.length)}` : p);

export function EmulatorsPage() {
  const status = useEmulatorStatus();
  const updates = useEmulatorUpdates();
  const ready = updates.ready;
  const run = updates.state?.run;
  const [builds, setBuilds] = useState<Record<string, BuildSet>>({});
  const keys = (status?.standalone || []).map((e) => e.key).join(',');
  const loadBuilds = () => {
    keys.split(',').filter(Boolean).forEach((key) => {
      listEmulatorBuilds(key)
        .then((r) => {
          if (r?.success) {
            setBuilds((all) => ({ ...all, [key]: {
              list: r.builds || [], selected: r.selected || '', name: r.name || key } }));
          }
        })
        .catch(() => { /* the row keeps its plain subtitle */ });
    });
  };
  useEffect(loadBuilds, [keys]);

  const pickBuild = (key: string) => {
    const set = builds[key];
    if (!set) return;
    showModal(
      <EmulatorBuildModal
        builds={set.list} selected={set.selected} name={set.name}
        onPick={async (path: string) => {
          setBuilds((all) => ({ ...all, [key]: { ...set, selected: path } }));
          try {
            await setEmulatorBuild(key, path);
            // A build Ludo can't use (an old PCSX2) hands its games to the core.
            loadEmulatorStatus(true);
            toaster.toast({ title: set.name, body: path ? t('emulators.buildSelected') : t('folders.backToAuto') });
          } catch { loadBuilds(); }
        }} />
    );
  };

  // Copying the saves takes a moment; a second pick meanwhile would race it.
  const switching = useRef(false);
  const pickSwitchEmulator = async (e: EmuStandalone) => {
    if (switching.current) return;
    switching.current = true;
    try {
      const r = await setSwitchEmulator(e.key);
      if (r?.success) {
        await loadEmulatorStatus(true);
        toaster.toast({ title: t('emulators.switchChanged', { name: e.name }),
                        body: r.copied ? t('emulators.savesCopied', { count: r.copied }) : '' });
      } else if (r?.status === 'running') {
        toaster.toast({ title: t('emulators.switchRunning'), body: t('emulators.switchRunningBody') });
      } else {
        toaster.toast({ title: t('emulators.switchFailed'),
                        body: r?.status === 'not-installed' ? t('emulators.notInstalled') : '' });
      }
    } catch {
      toaster.toast({ title: t('emulators.switchFailed'), body: '' });
    } finally { switching.current = false; }
  };
  const switchInstalled = switchEmulators(status).filter((e) => e.installed);
  const switchActive = activeSwitchEmulator(status);

  const rows: any[] = [];
  if (status) {
    // RetroArch family first: it runs most of the library.
    rows.push(
      <V2CardRow key="retroarch" icon={<FaGamepad size={15} />} danger={!status.installed}
        title={!status.installed ? t('folders.noEmulator')
          : status.kind === 'retrodeck' ? 'RetroDECK'
            : status.kind === 'flatpak' ? 'RetroArch (Flatpak)'
              : status.kind === 'snap' ? 'RetroArch (Snap)'
                : 'RetroArch'}
        subtitle={status.installed ? (
          <span style={{ wordBreak: 'break-all' }}>
            {status.executable || t('emulators.detected')}
            <span style={{ color: V2.fgFaint }}>
              {'  ·  '}{status.core_count
                ? t('emulators.coresInstalled', { count: status.core_count })
                : t('emulators.noCoresInstalled')}
            </span>
          </span>
        ) : t('emulators.installToPlay', { name: emulatorAdvice(status).name })}
        onClick={() => libNavigate('/romm-sync-cores')}
        right={<FaChevronRight size={12} style={{ color: V2.fgFaint }} />} />
    );
    for (const e of status.standalone || []) {
      const set = builds[e.key];
      const chosen = set?.list.find((b) => b.path === set.selected);
      const inUse = chosen?.path || set?.list.find((b) => b.current)?.path || e.executable;
      rows.push(
        <V2CardRow key={e.key} icon={<FaGamepad size={15} />} title={e.name}
          subtitle={e.installed ? (
            <span style={{ wordBreak: 'break-all' }}>
              {showPath(inUse || t('emulators.detected'))}
              <span style={{ color: V2.fgFaint }}>
                {'  ·  '}{chosen ? t('emulators.chosenByYou') : t('folders.detected')}
              </span>
            </span>
          ) : t('emulators.notInstalled')}
          onClick={e.installed && set ? () => pickBuild(e.key) : undefined}
          right={e.installed ? <FaChevronRight size={12} style={{ color: V2.fgFaint }} /> : undefined} />
      );
    }
  }

  return v2Page(
    <Focusable noFocusRing
      onCancelButton={() => libBack("/romm-sync-settings")}
      style={{ maxWidth: '760px', margin: '0 auto', padding: '20px 20px 0' }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '12px', marginBottom: '24px' }}>
        <div style={{ flexShrink: 0 }}>
          <GameActionButton name={t('common.back')} icon={<FaChevronLeft size={16} />} onClick={() => libBack("/romm-sync-settings")} />
        </div>
        <div style={{ fontSize: '24px', fontWeight: 800, letterSpacing: '-0.01em' }}>{t('folders.emulators')}</div>
        {(ready.length > 0 || run?.active) && (
          <div style={{ marginLeft: 'auto' }}>
            <GameActionButton icon={<FaDownload size={14} />} variant="emphasized" disabled={!!run?.active}
              label={run?.active && run.back ? t('emuUpdates.goingBack')
                : run?.active ? t('emuUpdates.runningOf', { n: run.position, total: run.count })
                : t('emuUpdates.updateAll', { count: ready.length })}
              onClick={() => updates.install(ready.map((u) => u.id))} />
          </div>
        )}
      </div>
      {/* With no emulator at all, "up to date" would be a strange thing to read. */}
      {(!status || status.installed || status.standalone?.some((e) => e.installed))
        && <EmulatorUpdatesSection updates={updates} />}
      <PreviousVersionsSection updates={updates} />
      <V2SettingsSection title={t('addons.installedHeading')}>
        {/* Hairlines inside one card, first/last told they sit in its rounded
            ends — the shape Settings ▸ Emulator & folders uses. */}
        <div style={{
          display: 'flex', flexDirection: 'column',
          borderRadius: V2.radiusCard, background: V2.surface,
          border: `1px solid ${V2.border}`, overflow: 'hidden',
        }}>
          {rows.map((r, i) => cloneElement(r, {
            divider: i > 0, first: i === 0, last: i === rows.length - 1,
          }))}
        </div>
      </V2SettingsSection>
      {/* One question only when there is one: with a single one installed,
          that is the one Ludo uses. */}
      {switchInstalled.length > 1 && switchActive && (
        <V2SettingsSection title={t('emulators.switchHeading')}>
          <div style={{
            display: 'flex', flexDirection: 'column',
            borderRadius: V2.radiusCard, background: V2.surface,
            border: `1px solid ${V2.border}`, overflow: 'hidden',
          }}>
            <V2CardRow icon={<FaGamepad size={15} />} first last
              title={t('emulators.switchWith')}
              subtitle={<span>{switchActive.name}
                <span style={{ color: V2.fgFaint }}>{'  ·  '}{t('emulators.switchFollows')}</span></span>}
              onClick={() => showModal(
                <SwitchEmulatorModal emulators={switchInstalled} active={switchActive.key} onPick={pickSwitchEmulator} />)}
              right={<FaChevronRight size={12} style={{ color: V2.fgFaint }} />} />
          </div>
        </V2SettingsSection>
      )}
    </Focusable>
  );
}

// The chrome both choices below share, the same as FolderActionsModal's: a
// folder row and these ask the same shape of question.
function ChoiceModal({ title, explains, footer, closeModal, children }: {
  title: string; explains: string; footer: any; children: any; closeModal?: () => void;
}) {
  const panelRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const t = setTimeout(() => { if (panelRef.current) _forceGamepadFocus(panelRef.current); }, 60);
    return () => clearTimeout(t);
  }, []);
  return (
    <ModalRoot aria-label={title} bHideCloseIcon onCancel={closeModal} onEscKeypress={closeModal}
      className="romm-modal-collapse" modalClassName="romm-modal-collapse">
      <Focusable noFocusRing className="romm-ui"
        onCancelButton={() => closeModal?.()}
        onButtonDown={(e: any) => { if (e?.detail?.button === GamepadButton.CANCEL) closeModal?.(); }}
        style={{
          position: 'fixed', inset: MODAL_SCRIM_INSET, zIndex: 9999,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          background: 'rgba(7,7,15,0.45)',
          WebkitBackdropFilter: 'blur(8px)', backdropFilter: 'blur(8px)',
        }}>
        <style>{`
          ${V2_FOCUS_STYLE}
          .romm-modal-collapse, .romm-modal-collapse > div {
            background: transparent !important; border: none !important; box-shadow: none !important; padding: 0 !important;
          }
          @keyframes umIn { from { opacity: 0; transform: translateY(-6px) scale(0.98); } to { opacity: 1; transform: none; } }
        `}</style>
        <div onClick={() => closeModal?.()} style={{ position: 'absolute', inset: 0 }} />
        <Focusable noFocusRing autoFocus ref={panelRef} flow-children="vertical" style={{
          position: 'relative', width: '380px', maxWidth: '92vw', boxSizing: 'border-box',
          fontFamily: V2.font, color: V2.fg, padding: '8px',
          display: 'flex', flexDirection: 'column',
          background: 'linear-gradient(180deg, rgba(20,20,30,0.7) 0%, rgba(10,10,18,0.78) 100%)',
          WebkitBackdropFilter: 'blur(28px) saturate(1.1)', backdropFilter: 'blur(28px) saturate(1.1)',
          border: `1px solid rgba(255,255,255,0.12)`, borderRadius: V2.radiusCard,
          boxShadow: '0 16px 48px rgba(0,0,0,0.55)',
          maxHeight: '82vh', overflowY: 'auto',
          animation: 'umIn 0.18s cubic-bezier(0.22,1,0.36,1)',
        }}>
          <div style={{ padding: '8px 10px 10px', minWidth: 0 }}>
            <div style={{ fontSize: '14px', fontWeight: 700, lineHeight: 1.3 }}>{title}</div>
            <div style={{ fontSize: '11px', color: V2.fgMuted, marginTop: '3px', lineHeight: 1.4 }}>
              {explains}
            </div>
          </div>
          <div style={{ height: '1px', background: V2.border, margin: '0 4px 4px' }} />
          {children}
          <div style={{ padding: '4px 12px 8px', fontSize: '10.5px', color: V2.fgFaint, lineHeight: 1.5 }}>
            {footer}
          </div>
        </Focusable>
      </Focusable>
    </ModalRoot>
  );
}

// The version each last update replaced, to go back to when the new one is worse.
function PreviousVersionsSection({ updates }: { updates: EmulatorUpdates }) {
  const older = updates.state?.previous || [];
  const run = updates.state?.run;
  if (!older.length) return null;
  const failed = failures(run?.back ? run : undefined);
  return (
    <V2SettingsSection title={t('emuUpdates.olderHeading')}>
      <div style={{
        display: 'flex', flexDirection: 'column',
        borderRadius: V2.radiusCard, background: V2.surface,
        border: `1px solid ${V2.border}`, overflow: 'hidden',
      }}>
        {older.map((p, i) => {
          const now = !!run?.active && !!run.back && run.id === p.id;
          const error = failed.get(p.id);
          return (
            <V2CardRow key={p.id} divider={i > 0} first={i === 0} last={i === older.length - 1} focusable
              danger={!now && !!(error || p.crashed)}
              icon={<FaHistory size={14} style={now ? { animation: 'spin 1s linear infinite reverse' } : undefined} />}
              title={p.name}
              subtitle={now ? runProgress(run!) : <>
                <div style={{ overflowWrap: 'anywhere' }}>
                  {[t('emuUpdates.olderIs', { version: withDates(p.latest) }), p.size ? fmtBytes(p.size) : '']
                    .filter(Boolean).join(' · ')}
                </div>
                {error ? <div>{error}</div> : p.crashed && <div>{t('emuUpdates.crashed')}</div>}
              </>}
              onClick={run?.active ? undefined : () => showModal(
                <PreviousVersionModal version={p} onBack={() => updates.goBack(p.id)}
                  onForget={() => updates.forget(p.id)} />)}
              right={run?.active ? undefined
                : <FaChevronRight size={12} style={{ color: V2.fgFaint }} />} />
          );
        })}
      </div>
    </V2SettingsSection>
  );
}

export function PreviousVersionModal({ version, onBack, onForget, closeModal }: {
  version: PreviousVersion; onBack: () => void; onForget: () => void; closeModal?: () => void;
}) {
  const [armed, setArmed] = useState(false);
  return (
    <ChoiceModal title={version.name} explains={t(version.id === 'standalone:ryujinx' ? 'emuUpdates.goBackRyujinx' : 'emuUpdates.goBackExplains')}
      footer={t('emuUpdates.goBackFooter')} closeModal={closeModal}>
      <UserMenuRow icon={<FaHistory size={14} />}
        label={t('emuUpdates.goBackTo', { version: withDates(version.latest) })}
        onSelect={() => { closeModal?.(); onBack(); }} />
      {/* A flatpak's takes no room: it is downloaded again. */}
      {version.size > 0 && (
        <UserMenuRow icon={<FaTrash size={14} />} danger armed={armed}
          label={armed ? t('menu.confirmDelete') : t('emuUpdates.forget', { size: fmtBytes(version.size) })}
          onSelect={() => { if (!armed) { setArmed(true); return; } closeModal?.(); onForget(); }} />
      )}
    </ChoiceModal>
  );
}

// Which build of a standalone emulator to launch.
export function EmulatorBuildModal({ builds, selected, name, onPick, closeModal }: {
  builds: EmulatorBuild[]; selected: string; name: string;
  onPick: (path: string) => void; closeModal?: () => void;
}) {
  const act = (path: string) => { closeModal?.(); onPick(path); };
  const auto = builds.find((b) => b.current);
  return (
    // The one question anybody actually has before switching.
    <ChoiceModal title={name} explains={t('emulators.buildsShareSaves')} closeModal={closeModal}
      // The paths, quietly, under the names they belong to: two AppImages
      // called Eden are told apart by where they are.
      footer={builds.map((b) => (
        <div key={b.path} style={{ wordBreak: 'break-all' }}>
          {b.label}: {b.kind === 'flatpak' ? b.path.replace('flatpak:', '') : b.path}
        </div>
      ))}>
      {/* Automatic names the build it resolves to, rather than describing
          the rule and leaving the user to work out which one that is. */}
      <UserMenuRow icon={selected ? <FaSync size={14} /> : <FaCheck size={14} />}
        label={auto ? `${t('emulators.automatic')} — ${auto.label}` : t('emulators.automatic')}
        onSelect={() => act('')} />
      {builds.map((b) => (
        <UserMenuRow key={b.path}
          icon={selected === b.path ? <FaCheck size={14} /> : <FaGamepad size={14} />}
          label={b.label} onSelect={() => act(b.path)} />
      ))}
    </ChoiceModal>
  );
}

// Eden or Ryujinx for Switch games, when both are installed.
function SwitchEmulatorModal({ emulators, active, onPick, closeModal }: {
  emulators: EmuStandalone[]; active: string;
  onPick: (e: EmuStandalone) => void; closeModal?: () => void;
}) {
  return (
    <ChoiceModal title={t('emulators.switchWith')} explains={t('emulators.switchExplains')}
      footer={t('emulators.ryujinxController')} closeModal={closeModal}>
      {emulators.map((e) => (
        <UserMenuRow key={e.key}
          icon={e.key === active ? <FaCheck size={14} /> : <FaGamepad size={14} />}
          label={e.name} onSelect={() => { closeModal?.(); if (e.key !== active) onPick(e); }} />
      ))}
    </ChoiceModal>
  );
}
