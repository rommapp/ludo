/**
 * A game's own menu (Y / Options), on its library tile and its details page.
 *
 * Y means "this item's menu" everywhere: platforms already had one, games
 * used Y for Delete on the tile and for the disc picker on the details page.
 * Everything that used to hide behind a hold or a lone icon is listed here by
 * name: Play/Download, the version pickers, the Steam shortcut, Delete.
 *
 * Same glass chrome as PlatformActionsModal, so the two read as one menu.
 */
import { useEffect, useRef, useState } from "react";
import { t } from "./i18n";
import { Focusable, GamepadButton, ModalRoot, showModal } from "@ludo/host";
import { FaBan, FaCheck, FaCompactDisc, FaDownload, FaGlobe, FaInfoCircle, FaPlay, FaSteam, FaSync, FaTrash } from "react-icons/fa";
import { V2 } from "./theme";
import { V2_FOCUS_STYLE } from "./focus";
import { MODAL_SCRIM_INSET, ToastCover, UserMenuRow, wrapMenu } from "./kit";
import { _forceGamepadFocus } from "./shell";
import { useGameSteamShortcut } from "./steamShortcut";
import { useHasLocalSaves } from "./deleteGame";

export type GameMenuSpec = {
  romId: number;
  name: string;
  platform?: string | null;
  hasCover: boolean;
  downloaded: boolean;
  /** RomM has no file for it: nothing Steam could start. */
  noFile?: boolean;
  /** Play / Resume / Download; omitted where the caller has no primary action. */
  primary?: { label: string; disabled?: boolean; run: () => void };
  /** Shown when the game has regional versions. */
  onRegions?: () => void;
  /** Shown when the downloaded game has several discs. */
  onDiscs?: () => void;
  /** Tile only: the details page is already open on the game page. */
  onDetails?: () => void;
  /** Shown when downloaded. Called on the second press. */
  onDelete?: () => void;
  /** Label for the armed Delete row ("Delete for good" for orphans). */
  deleteLabel?: string;
};

export function openGameMenu(spec: GameMenuSpec) {
  showModal(<GameMenuModal spec={spec} />);
}

function GameMenuModal({ spec, closeModal }: { spec: GameMenuSpec; closeModal?: () => void }) {
  const panelRef = useRef<HTMLDivElement>(null);
  useEffect(() => { const t = setTimeout(() => { if (panelRef.current) _forceGamepadFocus(panelRef.current); }, 60); return () => clearTimeout(t); }, []);
  const steam = useGameSteamShortcut(spec.romId, spec.name, spec.downloaded || !spec.noFile);
  const [armed, setArmed] = useState(false);
  // An orphan's page already says more than this.
  const takesSaves = useHasLocalSaves(spec.romId, armed && !spec.deleteLabel);
  const close = () => closeModal?.();
  const run = (fn: () => void) => () => { close(); fn(); };
  const sub = [spec.platform || '', spec.downloaded ? t('tile.downloaded') : ''].filter(Boolean).join('  ·  ');

  return (
    <ModalRoot aria-label={spec.name} bHideCloseIcon onCancel={close} onEscKeypress={close}
      className="romm-modal-collapse" modalClassName="romm-modal-collapse">
      <Focusable noFocusRing className="romm-ui"
        onCancelButton={close}
        onButtonDown={(e: any) => { if (e?.detail?.button === GamepadButton.CANCEL) close(); }}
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
        <div onClick={close} style={{ position: 'absolute', inset: 0 }} />
        <Focusable noFocusRing autoFocus ref={panelRef} flow-children="vertical" data-menu="" onButtonDown={wrapMenu} style={{
          position: 'relative', width: '290px', maxWidth: '90vw', boxSizing: 'border-box',
          fontFamily: V2.font, color: V2.fg, padding: '8px',
          display: 'flex', flexDirection: 'column',
          background: 'linear-gradient(180deg, rgba(20,20,30,0.7) 0%, rgba(10,10,18,0.78) 100%)',
          WebkitBackdropFilter: 'blur(28px) saturate(1.1)', backdropFilter: 'blur(28px) saturate(1.1)',
          border: `1px solid rgba(255,255,255,0.12)`, borderRadius: V2.radiusCard,
          boxShadow: '0 16px 48px rgba(0,0,0,0.55)',
          maxHeight: '82vh', overflowY: 'auto',
          animation: 'umIn 0.18s cubic-bezier(0.22,1,0.36,1)',
        }}>
          {/* Opened from a grid of covers, so it says which game it is for. */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', padding: '6px 8px 12px', minWidth: 0 }}>
            <div style={{ width: '34px', height: '44px', flexShrink: 0, borderRadius: '4px', overflow: 'hidden', background: 'rgba(255,255,255,0.06)' }}>
              <ToastCover romId={spec.romId} hasCover={spec.hasCover} />
            </div>
            <div style={{ minWidth: 0 }}>
              <div style={{
                fontSize: '13px', fontWeight: 700, color: V2.fg, lineHeight: 1.3,
                overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
              }}>{spec.name}</div>
              {sub && <div style={{ fontSize: '10.5px', fontWeight: 600, color: V2.fgMuted, marginTop: '2px', whiteSpace: 'nowrap' }}>{sub}</div>}
            </div>
          </div>
          <div style={{ height: '1px', background: V2.border, margin: '0 4px 4px' }} />

          {spec.primary && (
            <UserMenuRow disabled={spec.primary.disabled}
              icon={spec.primary.disabled ? <FaBan size={14} /> : spec.downloaded ? <FaPlay size={13} /> : <FaDownload size={14} />}
              label={spec.primary.label} onSelect={run(spec.primary.run)} />
          )}
          {spec.onRegions && (
            <UserMenuRow icon={<FaGlobe size={14} />} label={t('menu.chooseRegion')} onSelect={run(spec.onRegions)} />
          )}
          {spec.onDiscs && (
            <UserMenuRow icon={<FaCompactDisc size={14} />} label={t('menu.chooseDisc')} onSelect={run(spec.onDiscs)} />
          )}

          {/* After the version pickers: those qualify Play/Download. */}
          {spec.onDetails && (
            <UserMenuRow icon={<FaInfoCircle size={15} />} label={t('tile.details')} onSelect={run(spec.onDetails)} />
          )}
          {steam.supported && (
            <>
              <div style={{ height: '1px', background: V2.border, margin: '4px' }} />
              {/* Stays open while it works, so the row can show the new state. */}
              <UserMenuRow disabled={steam.busy}
                icon={steam.busy ? <FaSync size={13} style={{ animation: 'spin 1s linear infinite' }} /> : <FaSteam size={15} />}
                label={steam.installed ? t('menu.removeFromSteam') : t('menu.addToSteam')}
                onSelect={steam.toggle}
                trailing={steam.installed && !steam.busy ? <InSteamChip /> : undefined} />
            </>
          )}

          {spec.downloaded && spec.onDelete && (
            <>
              <div style={{ height: '1px', background: V2.border, margin: '4px' }} />
              <UserMenuRow danger armed={armed}
                icon={armed ? <FaCheck size={13} /> : <FaTrash size={13} />}
                label={armed ? (spec.deleteLabel || t('menu.confirmDelete')) : t('menu.delete')}
                okHint={armed ? t('menu.confirmDelete') : t('menu.delete')}
                onSelect={() => { if (armed) run(spec.onDelete!)(); else setArmed(true); }} />
              {takesSaves && (
                <div style={{ fontSize: '11.5px', color: V2.fg2, lineHeight: 1.35, padding: '4px 10px 6px' }}>
                  {t('deleteGame.takesSaves')}
                </div>
              )}
            </>
          )}
        </Focusable>
      </Focusable>
    </ModalRoot>
  );
}

function InSteamChip() {
  return (
    <span style={{
      marginLeft: 'auto', display: 'inline-flex', alignItems: 'center', gap: '4px',
      fontSize: '10.5px', fontWeight: 700, color: V2.success,
      padding: '2px 7px', borderRadius: '999px', background: 'rgba(74,222,128,0.12)',
    }}>
      <FaCheck size={9} /> {t('game.inSteam')}
    </span>
  );
}
