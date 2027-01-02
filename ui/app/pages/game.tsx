import { Focusable, GamepadButton, ModalRoot, showModal, Navigation } from "@ludo/host";
import { toaster } from "../toast";
import { V2, DEVICE_COLORS, fmtBytes, fmtPlayTime, fmtReleaseDate, formatEta, formatSpeed } from "../theme";
import { FaBan, FaWrench, FaChevronDown, FaChevronRight, FaBookmark, FaBoxOpen, FaCheckCircle, FaClock, FaClone, FaCloudUploadAlt, FaCopy, FaDownload, FaFolder, FaLayerGroup, FaPlay, FaPuzzlePiece, FaRedo, FaSync, FaTimes, FaTrash, FaUndo, FaUnlink, FaExclamationTriangle, FaExternalLinkAlt, FaLink, FaMicrochip, FaUsers, FaBook, FaImages, FaSteam, FaCheck, FaEllipsisH} from "react-icons/fa";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { dateLocale, t, tLanguage } from "../i18n";
import { V2Focus, V2_FOCUS_STYLE, v2Page } from "../focus";
import { peekDetail, storeDetail } from "../detailcache";
import { downloadGame, getGameDetail, refreshGameMetadata, getLocalDiscs, getRaEarned, getSaveHistory, getSaveScreenshot, restoreSaveVersion, getLocalSiblings, getRegionOrder, getDefaultVersion, setDefaultVersion, getSwitchAddOns, setSwitchAddOnEnabled, setSwitchDlc, setSwitchUpdate, fetchSwitchAddOn, getGamePlayTime } from "../rpc";
import { _libRefreshListeners, _switchModsChangedListeners } from "../events";
import { _forceGamepadFocus, _gpFocusEl, playSteamSound, useAutoFocus } from "../shell";
import { Bumper, GameActionButton, spokenPct, PlatformIcon, V2Button, V2CardRow, V2SettingsRow, V2Switch, MODAL_SCRIM_INSET, SectionHeading, ToastCover, useRommImage, useArmedPress} from "../kit";
import { _dlSucceeded, _setDlActive, awaitDownload, cancelDownload, claimDownloadStart, downloadBusy, joinDownload, releaseDownloadStart, useDownloadProgress, useIsDownloading, downloadOne} from "../downloads";
import { maybePromptSwitchFirmware } from "../firmware";
import { libBack, libNavigate } from "../nav";
import { GameCover, _coverCache, _coverCacheSet } from "../media";
import { NAV_ENTER_FIRST } from "../scrub";
import { DocumentViewer } from "../reader";
import { ScreenshotViewer } from "../shots";
import { viewerOpen } from "../glass";
import { MdVerified } from "react-icons/md";
import { getLibGameHolder, getLibGameOrigin, getPrefLang, libCacheSetDownloaded, openGameById} from "../libcache";
import { cannotLaunch, runLaunch, useResumable } from "../launch";
import { emulatorProblem, standaloneFor, useEmulatorStatus } from "../emulator";
import { LocalDisc, discDisplayLabel, openDiscPicker, openRegionPicker, versionParts } from "../tiles";
import { useSaveActivityFor } from "../status";
import { usePs3AddOns } from "../ps3AddOns";
import { SwitchDlcModal, addOnLabel, fetchLabel, openUpdatePicker, runEdenChange, useFetchProgress } from "../switchAddOns";
import { SwitchModPackagesSection } from "../switchModPackages";
import { useGameSteamShortcut } from "../steamShortcut";
import { usePlayRequest, waitForServer } from "../steamPlay";
import { gameLanguage, openingVersion, regionRanks, sortByRank, speaks, versionRank as rankVersion } from "../versionOrder";
import { MDI, Mdi, VersionPill, type Version } from "../versionPill";
import { openGameMenu } from "../gameMenu";
import { deleteGameAsking, useHasLocalSaves } from "../deleteGame";
// One game, in full: the hero art, the actions, and the four metadata tabs.
//
// The tabs are where most of this lives — overview, files, save data,
// achievements — and they are cycled with the bumpers rather than tapped,
// because that is what a gamepad makes cheap. The page reads its rom from the
// holder the previous screen set rather than from its route parameter; see
// the note in the library cache for why the parameter is decorative.

// MetadataTab — file info · hashes (click-to-copy) · verification tags ·
// provider grid (RomM MetadataTab).
// RomM RTabNav "underlined" variant — tabs over a bottom border with a 2px
// brand underline that slides between the active tab (GameDetails tab strip).
// AgeRatingBadges — 44px icon badges from the IGDB rating-icon CDN (loaded
// directly), falling back to a shield text chip when the icon 404s (RomM
// AgeRatingBadges).
// A hash as RomM draws it: the algorithm name on a darker inset, the abbreviated
// value in monospace, and a copy affordance. Activating it copies the FULL hash.
// RomM abbreviates a hash to its head and tail (e014f6…8c8fe5) — the full value
// is only useful pasted somewhere, and the chip is a copy button, not a readout.
function shortHash(v: string): string {
  return v.length > 16 ? `${v.slice(0, 6)}…${v.slice(-6)}` : v;
}

function HashChip({ label, value }: { label: string; value: string | null | undefined }) {
  const [focused, setFocused] = useState(false);
  if (!value) return null;
  const copy = () => {
    try { navigator.clipboard?.writeText(value); toaster.toast({ title: `${label} copied`, body: value }); } catch { /* ignore */ }
  };
  return (
    <Focusable noFocusRing onActivate={copy} onClick={copy}
      onFocus={() => setFocused(true)} onBlur={() => setFocused(false)} style={{
      display: 'inline-flex', alignItems: 'center', gap: '8px', maxWidth: '100%',
      background: V2.surface, border: `1px solid ${focused ? V2.brand : V2.borderStrong}`,
      borderRadius: V2.radiusChip, overflow: 'hidden', cursor: 'pointer', fontSize: '11px',
      transition: 'border-color 0.15s ease, box-shadow 0.15s ease',
      ...V2Focus.flat(focused),
    }}>
      <span style={{
        alignSelf: 'stretch', display: 'flex', alignItems: 'center', padding: '3px 8px',
        background: 'rgba(0,0,0,0.28)', fontWeight: 700, letterSpacing: '0.04em',
        color: V2.fgFaint,
      }}>{label}</span>
      <span style={{
        fontFamily: 'monospace', color: V2.fg2, overflow: 'hidden',
        textOverflow: 'ellipsis', whiteSpace: 'nowrap',
      }}>{shortHash(value)}</span>
      <FaCopy size={10} style={{ color: V2.fgFaint, flexShrink: 0, marginRight: '8px' }} />
    </Focusable>
  );
}

function AgeRatingBadge({ item }: { item: { category: string; rating: string; icon_url: string | null } }) {
  const [failed, setFailed] = useState(false);
  const label = item.category ? `${item.category}: ${item.rating}` : item.rating;
  if (item.icon_url && !failed) {
    return <img src={item.icon_url} alt={label} title={label} loading="lazy"
      onError={() => setFailed(true)}
      style={{
        width: '44px', height: '44px', objectFit: 'contain', borderRadius: V2.radiusSm,
        background: V2.surface, padding: '3px', border: `1px solid ${V2.border}`
      }} />;
  }
  return (
    <span title={label} style={{
      display: 'inline-flex', alignItems: 'center', gap: '5px', padding: '4px 10px',
      background: V2.surface, border: `1px solid ${V2.borderStrong}`, borderRadius: V2.radiusChip,
      fontSize: '11.5px', fontWeight: 600, color: V2.fg2, letterSpacing: '0.02em',
    }}>🛡 {label}</span>
  );
}

// ── Files tab ───────────────────────────────────────────────────────────────
// Mirrors RomM's ROM Files tab: a header card for the entry itself (filename,
// file count + total size, ROM-level hashes), then one card per RomFile with its
// category, size and own hashes. Everything is visible at once — nothing
// collapses — and the file's path and modified date are deliberately absent,
// because RomM shows neither.
const FILE_CATEGORIES = ['game', 'dlc', 'update', 'mod', 'patch', 'demo', 'manual', 'hack',
  'prototype', 'translation', 'walkthrough', 'screenshot', 'soundtrack'];
const FILE_CATEGORY_LABEL: Record<string, string> = new Proxy({}, {
  get: (_, k) => FILE_CATEGORIES.includes(String(k)) ? t(`fileCategory.${String(k)}`) : undefined,
});

function HashChipRow({ crc, md5, sha1 }: { crc?: string | null; md5?: string | null; sha1?: string | null }) {
  if (!crc && !md5 && !sha1) return null;
  return (
    // RomM's order: the strongest hash first.
    <Focusable noFocusRing style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
      <HashChip label="SHA-1" value={sha1} />
      <HashChip label="MD5" value={md5} />
      <HashChip label="CRC" value={crc} />
    </Focusable>
  );
}

// Metadata-provider registry (RomM providers.ts): id field · brand colour ·
// logo asset · external URL builder.
const PROVIDERS: { key: string; name: string; color: string; logo: string; url: ((id: any) => string) | null }[] = [
  { key: 'igdb_id', name: 'IGDB', color: '#6366f1', logo: '/assets/scrappers/igdb.png', url: (id) => `https://www.igdb.com/search?type=1&q=${id}` },
  { key: 'moby_id', name: 'MobyGames', color: '#f59e0b', logo: '/assets/scrappers/moby.png', url: (id) => `https://www.mobygames.com/game/${id}/` },
  { key: 'ss_id', name: 'ScreenScraper', color: '#3b82f6', logo: '/assets/scrappers/ss.png', url: (id) => `https://www.screenscraper.fr/gameinfos.php?gameid=${id}` },
  { key: 'ra_id', name: 'RetroAchievements', color: '#ef4444', logo: '/assets/scrappers/ra.png', url: (id) => `https://retroachievements.org/game/${id}` },
  { key: 'sgdb_id', name: 'SteamGridDB', color: '#0ea5e9', logo: '/assets/scrappers/sgdb.png', url: (id) => `https://www.steamgriddb.com/game/${id}` },
  { key: 'launchbox_id', name: 'LaunchBox', color: '#8b5cf6', logo: '/assets/scrappers/launchbox.png', url: (id) => `https://gamesdb.launchbox-app.com/games/dbid/${id}` },
  { key: 'hasheous_id', name: 'Hasheous', color: '#6b7280', logo: '/assets/scrappers/hasheous.png', url: null },
  { key: 'flashpoint_id', name: 'Flashpoint Archive', color: '#f97316', logo: '/assets/scrappers/flashpoint.png', url: null },
  { key: 'hltb_id', name: 'HowLongToBeat', color: '#22c55e', logo: '/assets/scrappers/hltb.png', url: (id) => `https://howlongtobeat.com/game/${id}` },
];

// One 16:9 screenshot thumbnail — opens the lightbox on activate.
function ScreenshotThumb({ paths, index, title }: { paths: string[]; index: number; title?: string; }) {
  const uri = useRommImage(paths[index]);
  const [focused, setFocused] = useState(false);
  const open = () => showModal(<ScreenshotViewer paths={paths} index={index} title={title} />);
  return (
    <Focusable noFocusRing
      onActivate={open}
      onClick={open}
      onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
      onMouseEnter={() => setFocused(true)}
      onMouseLeave={() => setFocused(false)}
      style={{
        cursor: 'pointer', position: 'relative', aspectRatio: '16 / 9',
        borderRadius: V2.radiusChip, overflow: 'hidden', background: V2.surface,
        transform: 'scale(1)',
        transition: 'transform 0.18s ease, box-shadow 0.18s ease',
        ...V2Focus.tile(focused),
      }}>
      {uri ? (
        <img src={uri} loading="lazy" style={{
          width: '100%', height: '100%', objectFit: 'cover', display: 'block',
        }} />
      ) : null}
    </Focusable>
  );
}

// Where an add-on actually lives, which is the thing a file list cannot show.
// A record written before the two modes existed has no 'mode' and is a NAND
// install by construction.
function switchAddOnWhere(record: any): string {
  return record?.mode === 'extcontent'
    ? t('addons.inUpdatesFolder') : t('addons.inNand');
}

// ── Switch updates and DLC ──────────────────────────────────────────────────
// A Switch patch is not a file the game reads from beside itself. Eden applies
// add-on content only out of its own registered cache, so "downloaded" and
// "installed" are two different states for the same file, and neither one is
// visible from the file list above — a patch NSP sitting in the library folder
// looks identical whether or not it is doing anything. This section is the
// only place that says which.
//
// Everything comes from the switch_add_ons RPC, which answers {kind: null} for
// anything that is not Switch content, so this renders nothing at all on every
// other platform without the Files tab having to know the platform.
function switchVersionLabel(v: any): string {
  return (v === null || v === undefined || v === '') ? '' : `v${v}`;
}


// Header tag chips on one line: as many as fit, the rest folded into a "+N"
// chip (the full list is in the Metadata tab). Widths come from an invisible
// copy of every chip, so the count is right before anything is hidden.
type HeaderTag = { text: string; tone?: string };
function tagChip(tg: HeaderTag, key: number | string, more = false) {
  const palette = more ? { c: V2.fg2, b: 'rgba(255,255,255,0.08)', br: 'rgba(255,255,255,0.18)' }
    : tg.tone === 'info' ? { c: '#93c5fd', b: 'rgba(147,197,253,0.14)', br: 'rgba(147,197,253,0.30)' }
      : tg.tone === 'brand' ? { c: V2.brandHover, b: 'rgba(139,116,232,0.16)', br: 'rgba(139,116,232,0.30)' }
        : { c: V2.fg2, b: V2.surface, br: V2.border };
  return (
    <span key={key} style={{
      fontSize: '11px', fontWeight: 600, lineHeight: 1.6, padding: '1px 8px', flexShrink: 0, whiteSpace: 'nowrap',
      borderRadius: V2.radiusPill, color: palette.c, background: palette.b, border: `1px solid ${palette.br}`,
    }}>{tg.text}</span>
  );
}
function FitTags({ tags }: { tags: HeaderTag[] }) {
  const boxRef = useRef<HTMLSpanElement>(null);
  const measRef = useRef<HTMLSpanElement>(null);
  const [shown, setShown] = useState(tags.length);
  useLayoutEffect(() => {
    const box = boxRef.current, meas = measRef.current;
    if (!box || !meas) return;
    const GAP = 6;
    const fit = () => {
      const kids = Array.from(meas.children) as HTMLElement[];
      const widths = kids.slice(0, tags.length).map((k) => k.offsetWidth);
      const moreW = (n: number) => { const m = kids[tags.length]; m.textContent = `+${n}`; return m.offsetWidth; };
      const avail = box.clientWidth;
      let used = 0, n = 0;
      for (; n < widths.length; n++) {
        const w = used + (n ? GAP : 0) + widths[n];
        const rest = widths.length - n - 1;
        if (w + (rest ? GAP + moreW(rest) : 0) > avail) break;
        used = w;
      }
      setShown(n);
    };
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(box);
    return () => ro.disconnect();
  }, [tags.map((t) => t.text).join('|')]);
  const hidden = tags.length - shown;
  return (
    <span ref={boxRef} style={{ position: 'relative', display: 'flex', flex: '1 1 0', minWidth: 0, gap: '6px', overflow: 'clip' }}>
      <span ref={measRef} aria-hidden style={{ position: 'absolute', visibility: 'hidden', display: 'flex', gap: '6px', pointerEvents: 'none' }}>
        {tags.map((tg, i) => tagChip(tg, i))}
        {tagChip({ text: '+0' }, 'm', true)}
      </span>
      {tags.slice(0, shown).map((tg, i) => tagChip(tg, i))}
      {hidden > 0 && tagChip({ text: `+${hidden}` }, 'more', true)}
    </span>
  );
}

function V2TabNav({ tabs, active, onTab }:
  { tabs: { id: string; label: string }[]; active: string; onTab: (id: string) => void }) {
  const refs = useRef<(HTMLDivElement | null)[]>([]);
  const [ind, setInd] = useState<{ left: number; width: number } | null>(null);
  const idx = tabs.findIndex((t) => t.id === active);
  // Which edges have tabs scrolled out past them: those edges fade, so a
  // clipped strip reads as one that slides rather than one cut off.
  const stripRef = useRef<HTMLDivElement | null>(null);
  const [more, setMore] = useState({ left: false, right: false });
  const measure = () => {
    const s = stripRef.current;
    if (!s) return;
    const left = s.scrollLeft > 1;
    const right = s.scrollLeft + s.clientWidth < s.scrollWidth - 1;
    setMore((m) => (m.left === left && m.right === right ? m : { left, right }));
  };
  useEffect(() => {
    const s = stripRef.current;
    if (!s) return;
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(s);
    return () => ro.disconnect();
  }, [tabs.length]);
  const FADE = '40px';
  const mask = more.left || more.right
    ? `linear-gradient(to right, ${more.left ? `transparent, #000 ${FADE}` : '#000'}, ${more.right ? `#000 calc(100% - ${FADE}), transparent` : '#000'})`
    : undefined;
  useEffect(() => {
    const el = refs.current[idx];
    if (el) setInd({ left: el.offsetLeft, width: el.offsetWidth });
    // A narrow screen (1280x720 handheld) can't fit every tab beside the
    // L1/R1 hints: the strip scrolls instead, so keep the active one in view.
    const strip = el?.parentElement;
    if (el && strip && strip.scrollWidth > strip.clientWidth) {
      const left = el.offsetLeft - strip.clientWidth / 2 + el.offsetWidth / 2;
      strip.scrollTo({ left: Math.max(0, left), behavior: 'smooth' });
    }
  }, [idx, tabs.length]);
  return (
    // Deliberately NOT gamepad-focusable: tabs switch with L1/R1 only (the
    // Bumper hints render beside the strip), so the dpad walks straight from
    // the action buttons into the tab CONTENT without stepping through pills.
    // The labels stay clickable for touch/mouse.
    <div ref={stripRef} role="tablist" onScroll={measure} style={{
      position: 'relative', display: 'flex', gap: '2px', borderBottom: `1px solid ${V2.borderStrong}`,
      overflowX: 'auto', overflowY: 'hidden', scrollbarWidth: 'none',
      maskImage: mask, WebkitMaskImage: mask,
    }}>
      {tabs.map((t, i) => {
        const on = active === t.id;
        return (
          <div key={t.id} role="tab" aria-selected={on} onClick={() => onTab(t.id)} ref={(el) => { refs.current[i] = el; }}
            style={{
              padding: '8px 18px', fontSize: '13px', cursor: 'pointer',
              whiteSpace: 'nowrap', flexShrink: 0,
              fontWeight: 500, color: on ? V2.fg : V2.fgMuted, transition: 'color 0.15s ease',
            }}>
            {t.label}
          </div>
        );
      })}
      {ind && (
        <div style={{
          position: 'absolute', bottom: '-1px', height: '2px', borderRadius: '2px 2px 0 0',
          left: `${ind.left}px`, width: `${ind.width}px`, background: V2.brand,
          transition: 'left 0.25s cubic-bezier(0.22,1,0.36,1), width 0.25s cubic-bezier(0.22,1,0.36,1)',
        }} />
      )}
    </div>
  );
}

// PlayerCountBadge — pill with a player icon whose glyph scales with the
// max player count parsed from the free-form string (RomM PlayerCountBadge).
function PlayerCountBadge({ value }: { value: string }) {
  const nums = (value.match(/\d+/g) || []).map(Number);
  const n = nums.length ? Math.max(...nums) : null;
  const label = n === 1 ? t('game.singlePlayer') : (n && n > 1) ? t('game.players', { value }) : value;
  return (
    <div style={{
      display: 'inline-flex', alignItems: 'center', gap: '8px', padding: '5px 12px 5px 10px',
      background: V2.surface, border: `1px solid ${V2.borderStrong}`, borderRadius: V2.radiusPill,
      fontSize: '12px', color: V2.fg2,
    }}>
      <FaUsers size={14} color={V2.brand} />
      <span style={{ fontWeight: 600, letterSpacing: '0.01em' }}>{label}</span>
    </div>
  );
}

function AgeRatingBadges({ items }: { items: any[] }) {
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: '10px', alignItems: 'center' }}>
      {items.map((b, i) => <AgeRatingBadge key={i} item={b} />)}
    </div>
  );
}

// HLTBStrip — up to four columns (main story / +extra / completionist / all
// styles). Durations are seconds → hours rounded to 0.5h (RomM HLTBStrip).
function HLTBStrip({ hltb }: { hltb: any }) {
  const fmtHours = (secs?: number | null): string | null => {
    if (!secs || secs <= 0) return null;
    const hours = secs / 3600;
    if (hours < 1) { const m = Math.round(secs / 60); return m > 0 ? `${m}m` : null; }
    return `${Math.round(hours * 2) / 2}h`;
  };
  const candidates: [string, number | undefined, number | undefined][] = [
    [t('hltb.mainStory'), hltb?.main_story, hltb?.main_story_count],
    [t('hltb.mainExtra'), hltb?.main_plus_extra, hltb?.main_plus_extra_count],
    [t('hltb.completionist'), hltb?.completionist, hltb?.completionist_count],
    [t('hltb.allStyles'), hltb?.all_styles, hltb?.all_styles_count],
  ];
  const entries = candidates
    .map(([label, v, c]) => ({ label, value: fmtHours(v), count: c }))
    .filter((e) => e.value);
  if (!entries.length) return null;
  return (
    <div style={{
      display: 'flex', alignItems: 'stretch', background: V2.bgElevated,
      border: `1px solid ${V2.border}`, borderRadius: V2.radiusLg, padding: '14px 0', maxWidth: '720px',
    }}>
      {entries.map((e, i) => (
        <div key={e.label} style={{
          flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '4px',
          padding: '0 12px', borderRight: i < entries.length - 1 ? `1px solid ${V2.border}` : 'none',
        }}>
          <div style={{ fontSize: '10px', fontWeight: 700, letterSpacing: '0.07em', textTransform: 'uppercase', color: V2.fgFaint, textAlign: 'center' }}>{e.label}</div>
          <div style={{ fontSize: '20px', fontWeight: 700, color: V2.fg }}>{e.value}</div>
          {e.count ? <div style={{ fontSize: '10px', color: V2.fgFaint }}>{t('game.players', { value: e.count.toLocaleString() })}</div> : null}
        </div>
      ))}
    </div>
  );
}

// InfoGrid — two-column section grid; each section is icon + uppercase label
// over a row of chips (RomM InfoGrid).
function InfoGrid({ sections }: { sections: { label: string; items: string[]; icon?: any }[] }) {
  const visible = sections.filter((s) => s.items.length > 0);
  if (!visible.length) return null;
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(240px, auto))', gap: '18px 24px', width: '100%' }}>
      {visible.map((s) => (
        <div key={s.label}>
          <div style={{
            display: 'inline-flex', alignItems: 'center', gap: '6px', marginBottom: '8px',
            fontSize: '10.5px', fontWeight: 700, letterSpacing: '0.08em', textTransform: 'uppercase', color: V2.fgFaint,
          }}>
            {s.icon && <span style={{ color: V2.brand, display: 'inline-flex' }}>{s.icon}</span>}
            <span>{s.label}</span>
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
            {s.items.map((it, i) => (
              <span key={i} style={{
                background: V2.surface, border: `1px solid ${V2.borderStrong}`, borderRadius: V2.radiusChip,
                padding: '4px 10px', fontSize: '11.5px', fontWeight: 500, color: V2.fg2,
              }}>{it}</span>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

// RelatedGameCard — static cover tile using IGDB's external cover URL (loads
// directly, no auth). Cover + truncated label, focus lift (RomM RelatedGameCard
// in GameCard static mode). Non-navigating (synthetic).
function RelatedGameCard({ game }: { game: { id: number; name: string; cover_url?: string | null } }) {
  const [focused, setFocused] = useState(false);
  // IGDB thumb URLs are tiny (t_thumb); request the bigger cover art variant.
  const cover = game.cover_url ? game.cover_url.replace('/t_thumb/', '/t_cover_big/') : null;
  return (
    <Focusable noFocusRing
      onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
      onMouseEnter={() => setFocused(true)} onMouseLeave={() => setFocused(false)}
      style={{ width: '110px', flexShrink: 0, display: 'flex', flexDirection: 'column', gap: '6px', cursor: 'default' }}
    >
      <div style={{
        width: '100%', aspectRatio: '3 / 4', borderRadius: V2.radiusArt, overflow: 'hidden',
        background: V2.coverPlaceholder, display: 'flex', alignItems: 'center', justifyContent: 'center',
        transform: 'scale(1)', transition: 'transform 0.18s ease, box-shadow 0.18s ease',
        ...V2Focus.tile(focused),
      }}>
        {cover
          ? <img src={cover} style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }} />
          : <span style={{ color: V2.fgMuted, fontSize: '10px', padding: '0 6px', textAlign: 'center' }}>{game.name}</span>}
      </div>
      <div style={{
        fontSize: '11px', color: focused ? V2.fg : V2.fg2, textAlign: 'center',
        whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
      }}>{game.name}</div>
    </Focusable>
  );
}

// ProviderCard — logo + name + linked id (or "Not linked"); clickable when a
// URL resolves. Logo is base64'd via get_image (RomM-served asset).
function ProviderCard({ p, id }: { p: typeof PROVIDERS[number]; id: any }) {
  const [focused, setFocused] = useState(false);
  const logo = useRommImage(p.logo);
  const linked = id !== null && id !== undefined && id !== '' && id !== 0;
  const href = linked && p.url ? p.url(id) : null;
  const open = () => { if (href) try { Navigation?.NavigateToExternalWeb?.(href); } catch { /* ignore */ } };
  return (
    <Focusable noFocusRing
      onActivate={open} onClick={open}
      onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
      onMouseEnter={() => setFocused(true)} onMouseLeave={() => setFocused(false)}
      style={{
        display: 'flex', flexDirection: 'column', gap: '6px', padding: '12px 14px',
        background: V2.bgElevated, borderRadius: V2.radiusMd, color: V2.fg,
        border: `1px solid ${focused && href ? p.color : V2.border}`,
        opacity: linked ? 1 : 0.55, cursor: href ? 'pointer' : 'default',
        transform: focused && href ? 'translateY(-1px)' : 'none',
        transition: 'background 0.15s, border-color 0.15s, transform 0.15s',
      }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
        {logo && <img src={logo} alt={p.name} style={{ width: '16px', height: '16px', objectFit: 'contain', borderRadius: '2px' }} />}
        <span style={{ flex: 1, fontSize: '12.5px', fontWeight: 600, color: V2.fg }}>{p.name}</span>
        {href && <FaExternalLinkAlt size={11} color={V2.fgMuted} />}
      </div>
      <div style={{ fontSize: '11.5px', color: V2.fg2, fontVariantNumeric: 'tabular-nums' }}>
        {linked ? String(id) : <span style={{ fontStyle: 'italic', color: V2.fgFaint }}>{t('game.notLinked')}</span>}
      </div>
    </Focusable>
  );
}

// One RomFile, laid out as RomM's file card: name line, then category + size,
// then the file's own hashes. No path or modified date — RomM shows neither.
// A card the gamepad can land on even though it does nothing. The Files tab is
// mostly read-only text, and the page only scrolls to what has focus: a file
// without hashes had nothing focusable in it, so D-pad Down skipped over it and
// the list could not be scrolled without touching the screen. Steam drops a
// Focusable that has no action, hence the no-op activate. A card that already
// holds focusable hash chips does not need it -- nesting the two would only
// make the chips harder to reach.
function ReadOnlyCard({ focusable, style, children }:
  { focusable: boolean; style: any; children: any }) {
  const [focused, setFocused] = useState(false);
  if (!focusable) return <div style={style}>{children}</div>;
  return (
    <Focusable noFocusRing role="group" onActivate={() => {}}
      onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
      style={{ ...style, transition: 'border-color 0.15s ease, box-shadow 0.15s ease',
        // Both branches: a borderColor present only while focused is dropped by
        // React on blur, and the 1px border then falls back to white.
        borderColor: focused ? V2.brand : V2.border, ...V2Focus.flat(focused) }}>
      {children}
    </Focusable>
  );
}

function FileRow({ f }: { f: any }) {
  const cat = String(f?.category || '').toLowerCase();
  const catLabel = FILE_CATEGORY_LABEL[cat] || (cat ? cat[0].toUpperCase() + cat.slice(1) : '');
  return (
    <ReadOnlyCard focusable={!f?.crc && !f?.md5 && !f?.sha1} style={{
      display: 'flex', flexDirection: 'column', gap: '8px',
      // radiusLg is the surface radius the Screenshots, Save Data and
      // Achievements tabs use — the file cards and the header card above them
      // all share it so the tab reads as one stack.
      padding: '12px', borderRadius: V2.radiusLg,
      background: V2.surface, border: `1px solid ${V2.border}`,
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', minWidth: 0 }}>
        {/* On this device? Only shown when the backend could actually read the
            ROM's folder — an unknown state stays blank rather than guessing. */}
        {f?.on_disk === true
          ? <FaCheckCircle size={12} style={{ color: V2.success, flexShrink: 0 }} />
          : <FaLink size={11} style={{ color: V2.fgFaint, flexShrink: 0 }} />}
        <span style={{
          fontSize: '13px', color: f?.missing ? V2.fgFaint : V2.fg, minWidth: 0,
          overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
          textDecoration: f?.missing ? 'line-through' : 'none',
        }}>{f?.name || '—'}</span>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: '10px', fontSize: '11.5px' }}>
        {catLabel && (
          <span style={{
            flexShrink: 0, padding: '2px 8px', borderRadius: V2.radiusChip,
            background: 'rgba(139,116,232,0.18)', color: V2.brandHover,
            fontSize: '10.5px', fontWeight: 700,
          }}>{catLabel}</span>
        )}
        <span style={{ color: V2.fgMuted }}>{fmtBytes(f?.size)}</span>
        {/* RomM flags files its scanner can no longer find on disk. */}
        {f?.missing && (
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: '5px', color: V2.fgMuted }}>
            <FaExclamationTriangle size={11} />{t('files.missingOnServer')}
          </span>
        )}
      </div>
      <HashChipRow crc={f?.crc} md5={f?.md5} sha1={f?.sha1} />
    </ReadOnlyCard>
  );
}

// A row that opens and closes the rows under it. The chevron turns like the
// "Show all" button in Settings; the header is an ordinary settings row so the
// controller reaches it like any other.
// Rows that answer one question share ONE card, separated by hairlines, the
// way Settings groups its toggles. Each row is V2CardRow props plus a key.
function CardGroup({ rows }: { rows: any[] }) {
  if (!rows.length) return null;
  return (
    <div style={{
      display: 'flex', flexDirection: 'column',
      borderRadius: V2.radiusCard, background: V2.surface,
      border: `1px solid ${V2.border}`, overflow: 'hidden',
    }}>
      {rows.map(({ key, ...r }, i) => (
        <V2CardRow key={key} {...r} first={i === 0} divider={i > 0} last={i === rows.length - 1} />
      ))}
    </div>
  );
}

// RomM's slug and the names a folder can have (engine: ps3_games.SLUGS).
const PS3_SLUGS = new Set(['ps3', 'playstation-3', 'playstation3', 'sony-playstation-3']);

// A card whose first row is a header that folds the rest of it away.
function CollapsibleRows({ icon, title, rows }: { icon: any; title: string; rows: any[] }) {
  const [open, setOpen] = useState(false);
  if (!rows.length) return null;
  const header = {
    key: 'header', icon, title,
    subtitle: open ? t('game.hide') : t('game.showCount', { count: rows.length }),
    onClick: () => setOpen((o) => !o),
    right: <FaChevronDown size={11} style={{ color: V2.fgMuted, transition: 'transform 0.18s ease',
                                             transform: open ? 'rotate(180deg)' : 'none' }} />,
  };
  return <CardGroup rows={open ? [header, ...rows] : [header]} />;
}

function Ps3AddOnsSection({ romId, isPs3 }: { romId: number; isPs3: boolean }) {
  const section = usePs3AddOns(romId, isPs3);
  if (!section) return null;
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
      <SectionHeading icon={<FaPuzzlePiece size={12} />}>{t('addons.updatesAndDlc')}</SectionHeading>
      <CardGroup rows={section.rows} />
      <CollapsibleRows icon={<FaExclamationTriangle size={14} />} title={t('ps3addons.problems')} rows={section.problems} />
    </div>
  );
}

function SwitchAddOnsSection({ romId }: { romId: number }) {
  const [state, setState] = useState<any | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  const [toggling, setToggling] = useState<string | null>(null);
  const [fetching, setFetching] = useState<string | null>(null);

  const load = async () => {
    try { setState(await getSwitchAddOns(romId)); }
    catch (e) { console.error('switch_add_ons failed', e); setState(null); }
  };
  useEffect(() => { load(); }, [romId]);
  useEffect(() => {
    const changed = (id: number) => { if (id === romId) void load(); };
    _switchModsChangedListeners.add(changed);
    return () => { _switchModsChangedListeners.delete(changed); };
  }, [romId]);
  // Up here, before the early returns: a hook has to run on every render.
  const fetchProgress = useFetchProgress(romId, fetching !== null);

  if (!state?.kind) return null;

  // This ROM is itself a patch or an add-on. Its own detail page should say
  // what it belongs to and whether it is live in Eden — listing "its" add-ons
  // would just list itself.
  if (state.kind !== 'base') {
    const label = state.kind === 'update' ? t('addons.update') : t('addons.dlc');
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
        <SectionHeading icon={<FaPuzzlePiece size={12} />}>{t('addons.switchAddOn')}</SectionHeading>
        <V2SettingsRow icon={<FaPuzzlePiece size={14} />}
          title={t('addons.forBase', { label, base: state.base_id })}
          subtitle={[state.title_id, switchVersionLabel(state.version),
                     state.installed ? t('addons.activeInEden') : t('addons.notActiveInEden')]
                    .filter(Boolean).join(' · ')}
          right={state.installed
            ? <FaCheckCircle size={12} style={{ color: V2.success }} />
            : <FaLink size={11} style={{ color: V2.fgFaint }} />} />
      </div>
    );
  }

  const update = state.installed_update;
  const dlc: any[] = state.installed_dlc || [];
  // An available add-on is matched to an installed record by the filename the
  // install recorded, which is the only identifier both sides carry: the
  // server row has no title ID until its name is parsed, and the manifest has
  // no ROM ID at all.
  const installedNames = new Set<string>(
    [update, ...dlc].filter(Boolean).map((r: any) => String(r.file_name || '')));
  const available: any[] = (state.available || [])
    .filter((a: any) => !installedNames.has(String(a.file_name || '')));

  const mods: any[] = state.mods || [];

  if (!update && !dlc.length && !available.length && !mods.length
      && !(state.server_updates || []).length && !(state.server_dlc || []).length) return null;

  const fetchAddOn = async (a: any) => {
    setBusy(a.rom_id);
    try {
      // The plugin installs a downloaded .nsp/.xci into Eden on the download
      // worker itself, so there is nothing to trigger here afterwards — only
      // the state to re-read.
      const ok = await downloadOne(a.rom_id, a.name || a.file_name);
      toaster.toast({
        title: ok ? t('addons.installed') : t('addons.downloadFailed'),
        body: a.name || a.file_name,
      });
      await load();
    } finally { setBusy(null); }
  };

  // Eden applies one update, so the update row opens a choice of version; it
  // has one switch for all of a game's DLC, so the DLC row opens a list that
  // turns single ones off by hiding their file (switchAddOns.tsx). Mods are
  // one folder each and stay plain switches. Eden rewrites its config on
  // exit, so runEdenChange offers to close it first.
  const enabled = state.enabled || { update: true, dlc: true };
  const updates: any[] = state.updates || [];
  const serverUpdates: any[] = state.server_updates || [];
  const serverDlc: any[] = state.server_dlc || [];
  const fetchFromRomm = async (e: any) => {
    setFetching(e.file_name);
    try {
      const r = await fetchSwitchAddOn(romId, e.rom_id, e.file_id ?? null, e.file_name);
      if (r?.status !== 'ok') {
        toaster.toast({ title: t('addons.couldNotDownload'),
                        body: `${addOnLabel(e.file_name)}${r?.message ? ` · ${r.message}` : ''}` });
      }
      return r;
    } finally { setFetching(null); }
  };
  const choice = state.update_choice ?? null;
  const chosen = updates.find((u: any) => (u.mode === 'extcontent' ? u.version : 'nand') === choice);
  const activeDlc = enabled.dlc ? dlc.filter((d: any) => d.enabled !== false).length : 0;
  const applyUpdate = async (c: number | string | null) => {
    setToggling('update');
    try { await runEdenChange(() => setSwitchUpdate(romId, c)); await load(); }
    finally { setToggling(null); }
  };
  const pickUpdate = () => openUpdatePicker({
    updates, server: serverUpdates, choice,
    onPick: applyUpdate,
    // Downloaded on purpose to be played, so it becomes the one Eden applies.
    // A NAND install has no version of its own in Eden's eyes.
    onFetch: async (e) => {
      const r = await fetchFromRomm(e);
      await load();
      if (r?.status === 'ok') await applyUpdate(state.mode === 'extcontent' ? r.version : 'nand');
    },
  });
  const pickDlc = () => showModal(
    <SwitchDlcModal romId={romId} dlc={dlc} server={serverDlc} enabled={!!enabled.dlc}
      onFetch={async (e) => { const r = await fetchFromRomm(e); await load(); return r; }}
      onApply={async (ids) => {
        const status = await runEdenChange(() => setSwitchDlc(romId, ids));
        await load();
        return status;
      }} />
  );

  const toggleMod = async (mod: any) => {
    setToggling(`mod:${mod.name}`);
    try {
      await runEdenChange(() => setSwitchAddOnEnabled(romId, 'mod', !mod.enabled, mod.name));
      await load();
    } finally { setToggling(null); }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
      <SectionHeading icon={<FaPuzzlePiece size={12} />}>{t('addons.updatesAndDlc')}</SectionHeading>
      <CardGroup rows={[
        ...(updates.length || serverUpdates.length ? [{
          key: 'update', icon: <FaMicrochip size={14} />, title: t('addons.update'),
          subtitle: fetching && serverUpdates.some((u: any) => u.file_name === fetching)
            ? `${addOnLabel(fetching)} · ${fetchLabel(fetchProgress)}`
            : chosen
            ? t('addons.appliedByEden', { name: addOnLabel(chosen.file_name) })
            : t('addons.originalVersion'),
          onClick: () => { if (toggling === null && fetching === null) pickUpdate(); },
          right: <FaChevronRight size={11} style={{ color: V2.fgMuted }} />,
        }] : []),
        ...(dlc.length || serverDlc.length ? [{
          key: 'dlc', icon: <FaPuzzlePiece size={14} />, title: t('addons.dlc'),
          subtitle: [
            !dlc.length ? t('addons.noneDownloaded')
              : activeDlc === dlc.length ? t('addons.dlcActive', { count: dlc.length })
              : t('addons.dlcActiveOf', { active: activeDlc, count: dlc.length }),
            serverDlc.length ? t('addons.moreOnRomm', { count: serverDlc.length }) : '',
          ].filter(Boolean).join(' · '),
          onClick: () => { if (toggling === null && fetching === null) pickDlc(); },
          right: <FaChevronRight size={11} style={{ color: V2.fgMuted }} />,
        }] : []),
        // One switch per mod: Eden reads each mod folder's name, so these
        // turn on and off one at a time in Eden's own config.
        ...mods.map((m: any) => ({
          key: `mod:${m.name}`, icon: <FaWrench size={14} />, title: m.name,
          subtitle: m.enabled ? t('addons.modActive') : t('addons.modOff'),
          onClick: () => { if (toggling === null) toggleMod(m); },
          right: <V2Switch checked={!!m.enabled} />,
        })),
      ]} />
      <CollapsibleRows icon={<FaCheckCircle size={14} />} title={t('addons.installedHeading')} rows={[
        ...(update ? [{
          key: 'update', icon: <FaMicrochip size={14} />,
          title: `${t('addons.update')} ${switchVersionLabel(update.version)}`.trim(),
          subtitle: [update.file_name, switchAddOnWhere(update)].filter(Boolean).join(' · '),
          focusable: true,
          right: <FaCheckCircle size={12} style={{ color: V2.success }} />,
        }] : []),
        ...dlc.map((d: any) => ({
          key: d.title_id, icon: <FaPuzzlePiece size={14} />, focusable: true,
          title: d.file_name || d.title_id,
          subtitle: [d.title_id, switchAddOnWhere(d), d.enabled === false ? t('addons.turnedOff') : '']
            .filter(Boolean).join(' · '),
          right: <FaCheckCircle size={12} style={{ color: V2.success }} />,
        })),
      ]} />
      <CollapsibleRows icon={<FaDownload size={14} />} title={t('addons.onServer')} rows={available.map((a: any) => ({
        key: a.rom_id, icon: <FaPuzzlePiece size={14} />,
        // The filename first, not the name: RomM reports an add-on's name as
        // the base game's, so a list keyed on it is several identical rows.
        // The filename is what carries the title ID and the DLC's label.
        title: a.file_name || a.name,
        subtitle: busy === a.rom_id ? t('game.downloading')
          : a.is_downloaded ? t('addons.downloadedNotActive')
          : t('addons.onServer'),
        onClick: () => { if (busy === null) fetchAddOn(a); },
        right: <FaDownload size={12} style={{ color: V2.fgMuted }} />,
      }))} />
    </div>
  );
}

// The documents RomM files on a game that are read rather than booted. RomM
// 5.3.0 stores a walkthrough as a file on the rom with category 'walkthrough'
// and shows it under the Media tab; so does this page.
function walkthroughsOf(detail: any): any[] {
  return (detail?.files || []).filter((f: any) =>
    String(f?.category || '').toLowerCase() === 'walkthrough' && !f.missing);
}

const DOC_KIND_KEY: Record<string, string> = {
  txt: 'text', md: 'markdown', markdown: 'markdown', html: 'webPage', htm: 'webPage', pdf: 'pdf',
};
const DOC_KIND: Record<string, string> = new Proxy({}, {
  get: (_, k) => DOC_KIND_KEY[String(k)] ? t(`docKind.${DOC_KIND_KEY[String(k)]}`) : undefined,
});

// One walkthrough, as a row in the Media tab — opens the reader on activate.
function WalkthroughRow({ romId, file }: { romId: number; file: any }) {
  const open = () => showModal(<DocumentViewer romId={romId} file={file} />);
  const name = String(file.name || '');
  const dot = name.lastIndexOf('.');
  const title = dot > 0 ? name.slice(0, dot) : name;
  const ext = dot > 0 ? name.slice(dot + 1).toLowerCase() : '';
  const kind = DOC_KIND[ext] || ext.toUpperCase();
  const [focused, setFocused] = useState(false);
  return (
    <Focusable noFocusRing onActivate={open} onClick={open}
      onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
      onMouseEnter={() => setFocused(true)} onMouseLeave={() => setFocused(false)}
      style={{
        display: 'flex', alignItems: 'center', gap: '12px', padding: '12px 14px',
        // Border as longhands so V2Focus.row's borderColor hands back cleanly
        // on blur (a `border` shorthand here left a white outline behind).
        background: V2.surface, borderWidth: '1px', borderStyle: 'solid', borderColor: V2.border,
        borderRadius: V2.radiusLg,
        cursor: 'pointer', transition: 'transform 0.18s ease, box-shadow 0.18s ease',
        ...V2Focus.row(focused),
      }}>
      <FaBook size={16} style={{ color: V2.fgFaint, flexShrink: 0 }} />
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontSize: '13px', fontWeight: 600, color: V2.fg, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{title}</div>
        <div style={{ fontSize: '11.5px', color: V2.fgMuted }}>
          {[kind, file.size ? fmtBytes(file.size) : null].filter(Boolean).join(' · ')}
        </div>
      </div>
    </Focusable>
  );
}

// Media tab (RomM MediaTab): walkthroughs above the screenshot grid.
function MediaTab({ romId, detail }: { romId: number; detail: any }) {
  const guides = walkthroughsOf(detail);
  const shots: string[] = detail?.screenshots || [];
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
      {guides.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', padding: '6px 6px 0' }}>
          <SectionHeading icon={<FaBook size={12} />}>{t('media.walkthroughs')}</SectionHeading>
          <Focusable noFocusRing style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            {guides.map((f) => <WalkthroughRow key={f.id} romId={romId} file={f} />)}
          </Focusable>
        </div>
      )}
      {shots.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
          {guides.length > 0 && <div style={{ padding: '0 6px' }}><SectionHeading icon={<FaImages size={12} />}>{t('media.screenshots')}</SectionHeading></div>}
          <ScreenshotGrid paths={shots} title={detail?.name} />
        </div>
      )}
    </div>
  );
}

// Responsive grid of screenshot thumbnails (RomM ScreenshotsTab).
function ScreenshotGrid({ paths, title }: { paths: string[]; title?: string; }) {
  return (
    <Focusable noFocusRing style={{
      display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))',
      gap: '10px', padding: '6px 6px 4px',
    }}>
      {paths.map((p, i) => <ScreenshotThumb key={p || i} paths={paths} index={i} title={title} />)}
    </Focusable>
  );
}

interface HistoryEntry {
  id: number; slot: any; save_type: string; file_name: string;
  updated_at: string | null; size_bytes: number | null;
  device: string | null; has_screenshot: boolean;
}

// One related-games section: eyebrow heading + flex-wrap row of cards.
function RelatedSection({ icon, title, items }: { icon: any; title: string; items: any[] }) {
  if (!items?.length) return null;
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
      <SectionHeading icon={icon}>{title}</SectionHeading>
      <Focusable noFocusRing flow-children="horizontal" style={{ display: 'flex', flexWrap: 'wrap', gap: '14px 16px', padding: '6px 6px 4px' }}>
        {items.map((g) => <RelatedGameCard key={g.id ?? g.name} game={g} />)}
      </Focusable>
    </div>
  );
}

function fmtHistTs(iso: string | null): string {
  if (!iso) return t('saves.unknownTime');
  try {
    const d = new Date(iso);
    if (isNaN(d.getTime())) return iso;
    return d.toLocaleString(dateLocale(), { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  } catch { return iso; }
}

function slotLabel(e: HistoryEntry): string {
  const fn = (e.file_name || '').toLowerCase();
  if (fn.endsWith('.state.auto')) return t('saves.auto');
  const m = fn.match(/\.state(\d+)$/);
  if (m) return t('saves.slot', { n: m[1] });
  if (fn.endsWith('.state')) return t('saves.quicksave');
  if (e.slot != null && e.slot !== '') return String(e.slot);
  return e.save_type === 'states' ? t('saves.state') : t('saves.save');
}

// A percentage padded to three cells with U+2007 FIGURE SPACE, which in any
// sane font is exactly one digit wide. Combined with `fontVariantNumeric:
// tabular-nums` on the button, this makes "5%" and "100%" render at the SAME
// width, so a counting progress label cannot resize the pill around it. A
// pixel minWidth alone could not do this: it only sets a floor, and the label
// still outgrew it at 100%.
function padPct(n: number): string {
  return String(n).padStart(3, '\u2007');
}

function fmtHistSize(n: number | null): string {
  if (n == null || isNaN(n as any)) return "";
  let v = Number(n);
  for (const u of ['B', 'KB', 'MB', 'GB']) {
    if (v < 1024) return u === 'B' ? `${v.toFixed(0)} ${u}` : `${v.toFixed(1)} ${u}`;
    v /= 1024;
  }
  return `${v.toFixed(1)} TB`;
}

type TypeFilter = 'all' | 'progression' | 'missable' | 'win_condition';

type StatusFilter = 'all' | 'earned' | 'locked';

type Achievement = {
  ra_id: number | null; title: string; description: string; points: number;
  type: string; badge_id: string | null; badge_url: string | null;
  badge_url_lock: string | null; earned: boolean;
};

// Eases a displayed integer toward a target so a stepwise percentage (updated
// every poll) counts up smoothly. Resets to 0 when inactive.
function useSmoothNumber(target: number | null, active: boolean): number {
  const [val, setVal] = useState(0);
  const cur = useRef(0);
  const raf = useRef<any>(null);
  useEffect(() => {
    if (!active) { cur.current = 0; setVal(0); return; }
    const t = target ?? 0;
    const step = () => {
      const diff = t - cur.current;
      if (Math.abs(diff) < 0.5) { cur.current = t; setVal(t); return; }
      cur.current += diff * 0.18;
      setVal(cur.current);
      raf.current = requestAnimationFrame(step);
    };
    cancelAnimationFrame(raf.current);
    raf.current = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf.current);
  }, [target, active]);
  return Math.round(val);
}

// Each game's default version as RomM last said, so the bookmark opens lit
// instead of waiting on the server round-trip every time.
const _defaultVersionCache = new Map<number, number>();

export function MetadataTab({ detail, onRefresh }: { detail: any; onRefresh?: () => Promise<void> }) {
  const [refreshing, setRefreshing] = useState(false);
  const refresh = async () => {
    if (!onRefresh || refreshing) return;
    setRefreshing(true);
    try { await onRefresh(); } finally { setRefreshing(false); }
  };
  const providers = detail?.providers || {};
  const ordered = [...PROVIDERS].sort((a, b) => {
    const av = providers[a.key] ? 1 : 0, bv = providers[b.key] ? 1 : 0;
    return bv - av;
  });
  const hashes = detail?.hashes || {};
  const hashRows: [string, string | null][] = [
    ['CRC', hashes.crc], ['MD5', hashes.md5], ['SHA1', hashes.sha1], ['RA', hashes.ra],
  ];
  const copy = (v: string) => { try { navigator.clipboard?.writeText(v); toaster.toast({ title: t('files.copied'), body: v }); } catch { /* ignore */ } };
  const [hashFocus, setHashFocus] = useState<string | null>(null);
  const heading = (txt: string) => (
    <div style={{ fontSize: '13px', fontWeight: 600, color: V2.fg }}>{txt}</div>
  );
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '24px' }}>
      {/* File info */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
        {heading(t('files.fileInfo'))}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: '12px 24px' }}>
          {[[t('files.filename'), detail?.fs_name || '—'], [t('files.size'), detail?.fs_size_bytes ? fmtBytes(detail.fs_size_bytes) : '—']].map(([l, v]) => (
            <div key={l as string} style={{ display: 'flex', flexDirection: 'column', gap: '4px', minWidth: 0 }}>
              <div style={{ fontSize: '10.5px', fontWeight: 700, letterSpacing: '0.08em', textTransform: 'uppercase', color: V2.fgFaint }}>{l}</div>
              <div style={{ fontSize: '13px', color: V2.fg2, wordBreak: 'break-all' }}>{v}</div>
            </div>
          ))}
        </div>
      </div>
      {/* Hashes */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
        {heading(t('files.hashes'))}
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', alignItems: 'center' }}>
          {hashRows.map(([label, val]) => (
            <Focusable key={label} noFocusRing
              onActivate={() => val && copy(val)} onClick={() => val && copy(val)}
              onFocus={() => setHashFocus(label)} onBlur={() => setHashFocus((c) => c === label ? null : c)}
              style={{
                display: 'inline-flex', alignItems: 'center', gap: '6px', padding: '4px 10px',
                background: V2.surface, border: `1px solid ${hashFocus === label ? V2.brand : V2.borderStrong}`, borderRadius: V2.radiusChip,
                fontSize: '11.5px', cursor: val ? 'pointer' : 'default',
                transition: 'border-color 0.15s ease, box-shadow 0.15s ease',
                ...V2Focus.flat(hashFocus === label),
              }}>
              <span style={{ fontWeight: 700, color: V2.fgFaint, letterSpacing: '0.06em' }}>{label}</span>
              <span style={{ fontFamily: 'monospace', color: val ? V2.fg2 : V2.fgFaint }}>
                {val ? `${String(val).slice(0, 8)}…` : '—'}
              </span>
            </Focusable>
          ))}
        </div>
      </div>
      {/* Verification */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
        {heading(t('files.verification'))}
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', alignItems: 'center' }}>
          {(detail?.verifications || []).map((v: any) => (
            <span key={v.label} style={{
              display: 'inline-flex', alignItems: 'center', gap: '5px', padding: '4px 10px',
              borderRadius: V2.radiusChip, fontSize: '11.5px', fontWeight: 600,
              background: v.match ? 'rgba(74,222,128,0.12)' : V2.surface,
              border: `1px solid ${v.match ? 'rgba(74,222,128,0.4)' : V2.borderStrong}`,
              color: v.match ? V2.success : V2.fgMuted,
            }}>{v.match ? <FaCheckCircle size={12} /> : <FaTimes size={12} />}{v.label}</span>
          ))}
        </div>
      </div>
      {/* Provider links */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px' }}>
          {heading(t('files.metadataSources'))}
          {onRefresh && (
            <V2Button onClick={refresh} disabled={refreshing}>
              <FaSync size={11} />
              {refreshing ? t('files.refreshing') : t('files.refreshMetadata')}
            </V2Button>
          )}
        </div>
        <Focusable noFocusRing style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', gap: '10px' }}>
          {ordered.map((p) => <ProviderCard key={p.key} p={p} id={providers[p.key]} />)}
        </Focusable>
      </div>
    </div>
  );
}

export function FilesTab({ detail }: { detail: any }) {
  const list = detail?.files || [];
  const total = list.reduce((a: number, f: any) => a + (Number(f?.size) || 0), 0)
    || Number(detail?.fs_size_bytes) || 0;
  // RomM groups the ROM's own files ahead of the extras (DLC, updates, manuals);
  // within a group it keeps filename order, which is what disc numbering needs.
  const ordered = [...list].sort((a: any, b: any) => {
    const rank = (f: any) => (String(f?.category || 'game').toLowerCase() === 'game' ? 0 : 1);
    return rank(a) - rank(b) || String(a?.name || '').localeCompare(String(b?.name || ''));
  });
  const hashes = detail?.hashes || {};
  const count = ordered.length;
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
      {/* ROM header — the whole entry: its filename, what it weighs, and the
          ROM-level hashes. RomM leads the Files tab with this card, above the
          per-file list. */}
      <ReadOnlyCard focusable={!hashes.crc && !hashes.md5 && !hashes.sha1} style={{
        display: 'flex', flexDirection: 'column', gap: '10px',
        padding: '14px', borderRadius: V2.radiusLg,
        background: V2.surface, border: `1px solid ${V2.border}`,
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px', minWidth: 0 }}>
          <FaFolder size={14} style={{ color: V2.fg2, flexShrink: 0 }} />
          <span style={{
            fontSize: '15px', fontWeight: 600, color: V2.fg, minWidth: 0,
            overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
          }}>{detail?.fs_name || detail?.name || '—'}</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: V2.fgMuted, fontSize: '11.5px' }}>
          <span>{t('files.count', { count })}</span>
          {total > 0 && <><span>·</span><span>{fmtBytes(total)}</span></>}
          {ordered.some((f: any) => f?.on_disk === true) && (
            <><span>·</span><span>{t('game.onThisDevice', { count: ordered.filter((f: any) => f?.on_disk === true).length })}</span></>
          )}
        </div>
        <HashChipRow crc={hashes.crc} md5={hashes.md5} sha1={hashes.sha1} />
      </ReadOnlyCard>

      {/* Per-file list, under the same "N files" label RomM puts above it. */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
        <div style={{ fontSize: '11.5px', color: V2.fgMuted, padding: '0 2px' }}>
          {t('files.count', { count })}
        </div>
        {count === 0 ? (
          <div style={{ color: V2.fgMuted, fontSize: '12px' }}>{t('files.noInfo')}</div>
        ) : ordered.map((f: any, i: number) => <FileRow key={f?.id ?? i} f={f} />)}
      </div>
    </div>
  );
}

export function AchievementsTab({ achievements }: { achievements: Achievement[] }) {
  const [typeFilter, setTypeFilter] = useState<TypeFilter>('all');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  // Which filter pill is focused, so it shows a highlight under the controller
  // (the pills otherwise only reflect active/inactive, not focus).
  const [filterFocus, setFilterFocus] = useState<string | null>(null);
  // Drive the summary progress bar from 0 → pct after mount so it animates in.
  const [barReady, setBarReady] = useState(false);
  useEffect(() => { const t = setTimeout(() => setBarReady(true), 60); return () => clearTimeout(t); }, []);

  if (!achievements.length) {
    return (
      <div style={{ padding: '30px 0', color: V2.fgMuted, fontSize: '13px', fontStyle: 'italic', textAlign: 'center' }}>
        {t('achievements.noData')}
      </div>
    );
  }

  const earnedCount = achievements.filter((a) => a.earned).length;
  const totalPoints = achievements.reduce((s, a) => s + (a.points || 0), 0);
  const progressionCount = achievements.filter((a) => a.type === 'progression').length;
  const missableCount = achievements.filter((a) => a.type === 'missable').length;

  const isVisible = (a: Achievement) => {
    if (typeFilter !== 'all' && a.type !== typeFilter) return false;
    if (statusFilter === 'earned' && !a.earned) return false;
    if (statusFilter === 'locked' && a.earned) return false;
    return true;
  };

  const typeLabel = (kind: string) => kind === 'win_condition' ? t('achievements.winCondition') : kind.charAt(0).toUpperCase() + kind.slice(1);
  const toggleStatus = (s: StatusFilter) => setStatusFilter((cur) => cur === s ? 'all' : s);

  const stat = (val: any, lbl: string, missable = false) => (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '4px', padding: '0 12px' }}>
      <div style={{ fontSize: '20px', fontWeight: 700, color: missable ? V2.warning : V2.fg, fontVariantNumeric: 'tabular-nums' }}>{val}</div>
      <div style={{ fontSize: '10px', fontWeight: 700, letterSpacing: '0.07em', textTransform: 'uppercase', color: V2.fgMuted }}>{lbl}</div>
    </div>
  );

  const typeTagStyle = (t: string): any => {
    const base: any = { fontSize: '9.5px', fontWeight: 700, letterSpacing: '0.06em', textTransform: 'uppercase', padding: '2px 7px', borderRadius: '8px' };
    if (t === 'progression') return { ...base, background: 'rgba(99,102,241,0.18)', color: V2.igdb };
    if (t === 'missable') return { ...base, background: 'rgba(251,191,36,0.18)', color: V2.warning };
    if (t === 'win_condition') return { ...base, background: 'rgba(74,222,128,0.18)', color: V2.success };
    return { ...base, background: V2.surface, color: V2.fg2 };
  };

  const filterBtn = (key: string, label: string, active: boolean, onClick: () => void, accent?: 'earned' | 'locked') => {
    let bg = V2.surface, color = V2.fg2, border = V2.border;
    if (active) {
      if (accent === 'earned') { bg = 'rgba(74,222,128,0.30)'; border = 'rgba(74,222,128,0.50)'; color = V2.fg; }
      else if (accent === 'locked') { bg = 'rgba(255,80,80,0.24)'; border = 'rgba(255,80,80,0.45)'; color = V2.fg; }
      else { bg = V2.fg; border = V2.fg; color = V2.bg; }
    }
    const focused = filterFocus === key;
    return (
      <Focusable noFocusRing aria-pressed={active}
        key={key}
        onActivate={onClick}
        onClick={onClick}
        onFocus={() => setFilterFocus(key)} onBlur={() => setFilterFocus((c) => c === key ? null : c)}
        onMouseEnter={() => setFilterFocus(key)} onMouseLeave={() => setFilterFocus((c) => c === key ? null : c)}
        style={{
          background: focused && !active ? V2.surfaceHover : bg,
          border: `1px solid ${focused ? V2.brand : border}`, borderRadius: V2.radiusPill,
          color, padding: '5px 13px', fontSize: '11.5px', fontWeight: 500, cursor: 'pointer',
          transition: 'background 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease',
          ...V2Focus.flat(focused, { glow: true }),
        }}
      >
        {label}
      </Focusable>
    );
  };

  const pct = achievements.length ? Math.round((earnedCount / achievements.length) * 100) : 0;
  const EASE = 'cubic-bezier(0.22,1,0.36,1)';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
      <style>{`
        @keyframes achFade { from { opacity: 0; transform: translateY(14px); } to { opacity: 1; transform: translateY(0); } }
        .ach-fade { animation: achFade 320ms ${EASE} both; animation-delay: calc(var(--ach-i, 0) * 28ms); }
        /* Row hover is the shared .romm-row (see V2_ROW_STYLE). */
      `}</style>

      <div className="ach-fade" style={{ display: 'flex', flexDirection: 'column', background: V2.surface, border: `1px solid ${V2.border}`, borderRadius: V2.radiusLg, overflow: 'hidden' }}>
        <div style={{ display: 'flex', padding: '14px 0' }}>
          {stat(
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '8px' }}>
              {earnedCount} / {achievements.length}
              <span style={{ width: '4px', height: '4px', borderRadius: '50%', background: V2.fgMuted }} />
              {pct}%
            </span>, t('achievements.title'))}
          <div style={{ width: '1px', background: V2.border }} />
          {stat(totalPoints, t('achievements.totalPoints'))}
          {progressionCount > 0 && <><div style={{ width: '1px', background: V2.border }} />{stat(progressionCount, t('achievements.progression'))}</>}
          {missableCount > 0 && <><div style={{ width: '1px', background: V2.border }} />{stat(missableCount, t('achievements.missable'), true)}</>}
        </div>
        <div style={{ height: '4px', background: 'rgba(255,255,255,0.06)' }}>
          <div style={{
            height: '100%', width: barReady ? `${pct}%` : '0%',
            background: `linear-gradient(90deg, ${V2.brand}, ${V2.success})`,
            borderRadius: '0 2px 2px 0', transition: `width 800ms ${EASE}`,
          }} />
        </div>
      </div>

      <Focusable noFocusRing className="ach-fade" style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '6px', '--ach-i': 1 } as any}>
        {(['all', 'progression', 'missable', 'win_condition'] as TypeFilter[]).map((f) =>
          filterBtn(f, typeLabel(f), typeFilter === f, () => setTypeFilter(f)))}
        <span style={{ width: '1px', height: '16px', background: V2.surfaceHover, margin: '0 4px' }} />
        {filterBtn('earned', '✓ Earned', statusFilter === 'earned', () => toggleStatus('earned'), 'earned')}
        {filterBtn('locked', '⊘ Locked', statusFilter === 'locked', () => toggleStatus('locked'), 'locked')}
      </Focusable>

      {/* Filtered-out rows simply unmount (with a fade on the survivors) so the
          list re-flows without a clipping wrapper — that lets the shared
          .romm-row outset glow show, identical to the saves list. */}
      <Focusable noFocusRing style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
        {achievements.filter(isVisible).map((a, i) => {
          const src = a.earned ? a.badge_url : a.badge_url_lock;
          // Dim LOCKED rows via their contents, not the Focusable itself: the
          // desktop shim reads an inline opacity<1 on a Focusable as the
          // "disabled control" signal and strips its tabindex, which made locked
          // rows unreachable by the controller (Down dead-ended at the filters).
          const dim = a.earned ? 1 : 0.55;
          return (
            <Focusable noFocusRing role="group" key={a.ra_id ?? i} onActivate={() => { }} className="romm-row ach-fade" style={{
              display: 'grid', gridTemplateColumns: '52px 1fr auto', gap: '14px', alignItems: 'center',
              padding: '10px 14px', borderRadius: V2.radiusMd,
              '--ach-i': Math.min(i, 12) + 2,
            } as any}>
              <div style={{ width: '52px', height: '52px', borderRadius: '8px', overflow: 'hidden', background: V2.coverPlaceholder, flexShrink: 0, opacity: dim }}>
                {src && <img src={src} alt={a.title} loading="lazy" style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }}
                  onError={(e) => { (e.target as HTMLImageElement).style.visibility = 'hidden'; }} />}
              </div>
              <div style={{ minWidth: 0, opacity: dim }}>
                <div style={{ fontSize: '13px', fontWeight: 600, color: V2.fg }}>{a.title}</div>
                <div style={{ fontSize: '11.5px', color: V2.fgMuted, marginTop: '2px', lineHeight: 1.4 }}>{a.description}</div>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: '4px', whiteSpace: 'nowrap', opacity: dim }}>
                <div style={{ fontSize: '12px', fontWeight: 700, color: V2.fg2, fontVariantNumeric: 'tabular-nums' }}>{t('game.points', { points: a.points })}</div>
                {a.type && <span style={typeTagStyle(a.type)}>{typeLabel(a.type)}</span>}
              </div>
            </Focusable>
          );
        })}
      </Focusable>
    </div>
  );
}

// Restore modal — a bare ModalRoot styled entirely in the RomM v2 design
// language (tokens, V2Button) rather than Steam chrome. Previews the chosen
// version (screenshot for states) and exposes Restore / Restore-as-copy /
// Cancel. closeModal is injected by showModal.
export function RestoreModal({ romId, entry, shotUri, onDone, closeModal }: {
  romId: number; entry: HistoryEntry; shotUri?: string; onDone: () => void; closeModal?: () => void;
}) {
  const isState = entry.save_type === 'states';
  const [shot, setShot] = useState<string | null>(shotUri ?? null);
  // Fetch a preview for any version (saves can carry screenshots too), unless
  // we were handed a cached one. Loading runs until the fetch resolves.
  const [loadingShot, setLoadingShot] = useState(!shotUri);
  const [busy, setBusy] = useState<null | 'restore' | 'copy'>(null);
  const cardRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (shotUri) return;
    getSaveScreenshot(romId, entry.id, entry.save_type)
      .then((r: any) => setShot(r?.data_uri || null))
      .catch(() => setShot(null))
      .finally(() => setLoadingShot(false));
  }, []);

  // Move controller focus into the overlay (no ModalRoot to do it for us).
  useEffect(() => {
    const t = setTimeout(() => { if (cardRef.current) _forceGamepadFocus(cardRef.current); }, 60);
    return () => clearTimeout(t);
  }, []);

  const run = async (asCopy: boolean) => {
    if (busy) return;
    setBusy(asCopy ? 'copy' : 'restore');
    try {
      const res = await restoreSaveVersion(romId, entry.id, entry.save_type, asCopy);
      if (res?.success) {
        toaster.toast({ title: t('restore.restored'), body: res.tgt_name ? `→ ${res.tgt_name}` : t('restore.versionRestored') });
        onDone();
        closeModal?.();
      } else {
        toaster.toast({ title: t('restore.failed'), body: res?.message || t('common.unknownError') });
        setBusy(null);
      }
    } catch (e) {
      toaster.toast({ title: t('restore.failed'), body: String(e) });
      setBusy(null);
    }
  };

  const meta = [slotLabel(entry), entry.device || '', fmtHistSize(entry.size_bytes)].filter(Boolean).join(' · ');

  return (
    <ModalRoot aria-label={isState ? t('restore.state') : t('restore.save')} bHideCloseIcon onCancel={closeModal} onEscKeypress={closeModal}
      className="romm-modal-collapse" modalClassName="romm-modal-collapse">
      <Focusable noFocusRing
        className="romm-ui"
        onCancelButton={() => closeModal?.()}
        onButtonDown={(e: any) => { if (e?.detail?.button === GamepadButton.CANCEL) closeModal?.(); }}
        style={{
          position: 'fixed', inset: MODAL_SCRIM_INSET, zIndex: 9999,
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          background: 'rgba(7,7,15,0.45)',
          WebkitBackdropFilter: 'blur(8px)', backdropFilter: 'blur(8px)',
        }}
      >
        <style>{`
        @keyframes sdShimmer { 0% { background-position: -150% 0; } 100% { background-position: 150% 0; } }
        .sd-shimmer { background-image: linear-gradient(100deg, transparent 20%, rgba(255,255,255,0.22) 50%, transparent 80%) !important; background-size: 200% 100% !important; background-repeat: no-repeat; animation: sdShimmer 1.1s linear infinite; }
        ${V2_FOCUS_STYLE}
        /* Collapse ModalRoot's own panel chrome so only our overlay shows. */
        .romm-modal-collapse, .romm-modal-collapse > div {
          background: transparent !important; border: none !important; box-shadow: none !important; padding: 0 !important;
        }
      `}</style>
        <Focusable noFocusRing autoFocus ref={cardRef} flow-children="vertical" style={{
          fontFamily: V2.font, color: V2.fg, width: '520px', maxWidth: '90vw', boxSizing: 'border-box',
          padding: '18px', display: 'flex', flexDirection: 'column', gap: '12px',
          maxHeight: '82vh', overflowY: 'auto',
          background: 'linear-gradient(180deg, rgba(20,20,30,0.7) 0%, rgba(10,10,18,0.78) 100%)',
          WebkitBackdropFilter: 'blur(28px) saturate(1.1)', backdropFilter: 'blur(28px) saturate(1.1)',
          border: `1px solid rgba(255,255,255,0.12)`, borderRadius: V2.radiusCard,
          boxShadow: '0 16px 48px rgba(0,0,0,0.55)',
        }}>
          <div>
            <div style={{ fontSize: '11px', fontWeight: 700, letterSpacing: '0.07em', textTransform: 'uppercase', color: V2.brand }}>
              {isState ? t('restore.state') : t('restore.save')}
            </div>
            <div style={{ fontSize: '20px', fontWeight: 800, marginTop: '4px' }}>{fmtHistTs(entry.updated_at)}</div>
            {meta && <div style={{ fontSize: '13px', color: V2.fg2, marginTop: '4px' }}>{meta}</div>}
          </div>

          <div className={loadingShot ? 'sd-shimmer' : ''} style={{
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            minHeight: loadingShot || !shot ? '120px' : undefined,
            backgroundColor: (loadingShot || !shot) ? V2.coverPlaceholder : 'transparent',
            borderRadius: V2.radiusLg, overflow: 'hidden',
            border: (loadingShot || !shot) ? `1px solid ${V2.border}` : 'none',
          }}>
            {loadingShot ? (
              <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '8px', color: V2.fgMuted }}>
                <FaSync size={16} style={{ animation: 'spin 1s linear infinite' }} />
                <span style={{ fontSize: '12px' }}>{t('restore.loadingPreview')}</span>
              </div>
            ) : shot ? (
              <img src={shot} style={{ maxWidth: '100%', maxHeight: '210px', width: 'auto', display: 'block', borderRadius: V2.radiusLg }} />
            ) : (
              <span style={{ fontSize: '12px', color: V2.fgMuted }}>{t('restore.noPreview')}</span>
            )}
          </div>

          <div style={{ fontSize: '12.5px', color: V2.fg2, lineHeight: 1.55, background: V2.surface, border: `1px solid ${V2.border}`, borderRadius: V2.radiusMd, padding: '10px 12px' }}>
            <span style={{ color: V2.fg, fontWeight: 600 }}>{t('restore.overwrite')}</span> {t('restore.overwriteExplains')}
            {isState && <><br /><span style={{ color: V2.fg, fontWeight: 600 }}>{t('restore.asCopy')}</span> {t('restore.asCopyExplains')}</>}
          </div>

          <Focusable noFocusRing flow-children="horizontal" style={{ display: 'flex', gap: '8px', flexWrap: 'nowrap', justifyContent: 'flex-end', alignItems: 'center' }}>
            <V2Button variant="text" disabled={!!busy} onClick={() => closeModal?.()}>{t('common.cancel')}</V2Button>
            {isState && (
              <V2Button variant="tonal" disabled={!!busy} onClick={() => run(true)}>
                {busy === 'copy' ? <FaSync size={12} style={{ animation: 'spin 1s linear infinite' }} /> : <FaCopy size={12} />}
                <span>{t('restore.asCopy')}</span>
              </V2Button>
            )}
            <V2Button variant="danger" disabled={!!busy} onClick={() => run(false)}>
              {busy === 'restore' ? <FaSync size={12} style={{ animation: 'spin 1s linear infinite' }} /> : <FaUndo size={12} />}
              <span>{t('restore.overwrite')}</span>
            </V2Button>
          </Focusable>
        </Focusable>
      </Focusable>
    </ModalRoot>
  );
}

// Inline Save Data tab — Saves + States subtabs, mirrors RomM's SaveDataTab.
// Saves are a vertical info list; States are a screenshot tile grid. Selecting
// an item reveals inline restore actions (restore-in-place, and restore-as-copy
// for states) backed by the same callables the standalone history page uses.
export function SaveDataTab({ romId }: { romId: number }) {
  const [sub, setSub] = useState<'saves' | 'states'>('saves');
  const [loading, setLoading] = useState(true);
  const [saves, setSaves] = useState<HistoryEntry[]>([]);
  const [states, setStates] = useState<HistoryEntry[]>([]);
  // shots[id]: 'loading' while fetching, '' once resolved with no screenshot,
  // otherwise the data URI. Absence means not yet requested.
  const [shots, setShots] = useState<Record<number, string>>({});
  // Gamepad focus under gamescope doesn't reliably fire CSS :focus-within, so
  // the selected save/state gets no highlight. Track the focused entry in JS
  // and paint the brand highlight explicitly (same approach as the nav tabs).
  const [focusedId, setFocusedId] = useState<number | null>(null);
  const [pillFocus, setPillFocus] = useState<'saves' | 'states' | null>(null);
  const EASE = 'cubic-bezier(0.22,1,0.36,1)';

  const load = async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const res = await getSaveHistory(romId);
      if (res?.success) {
        setSaves(res.saves || []);
        setStates(res.states || []);
      } else if (!silent) {
        setSaves([]); setStates([]);
      }
    } catch (e) {
      console.error('get_save_history failed', e);
      if (!silent) { setSaves([]); setStates([]); }
    } finally {
      if (!silent) setLoading(false);
    }
  };
  useEffect(() => { load(); }, []);

  // After a restore the new version is written locally and the file watcher
  // uploads it to the server a moment later. Mirror the GTK app's
  // _await_restore_sync: snapshot the current ids, wait for the upload debounce,
  // then poll once a second until a new id appears (bounded deadline).
  const pollCancelRef = useRef<(() => void) | null>(null);
  useEffect(() => () => pollCancelRef.current?.(), []);
  const reloadAfterRestore = () => {
    pollCancelRef.current?.();
    const baseline = new Set<number>([...saves, ...states].map((e) => e.id));
    let cancelled = false;
    pollCancelRef.current = () => { cancelled = true; };
    const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
    (async () => {
      await sleep(3500); // upload debounce + buffer
      const deadline = Date.now() + 20000;
      while (!cancelled) {
        try {
          const res = await getSaveHistory(romId);
          if (res?.success) {
            const ids = [...(res.saves || []), ...(res.states || [])].map((e: any) => e.id);
            const hasNew = ids.some((id) => !baseline.has(id));
            if (hasNew || Date.now() >= deadline) {
              setSaves(res.saves || []); setStates(res.states || []);
              return;
            }
          }
        } catch { /* keep polling */ }
        if (Date.now() >= deadline) return;
        await sleep(1000);
      }
    })();
  };

  // Lazily fetch state screenshots once the States subtab is opened. The
  // backend serves them one request at a time, so fetch sequentially, newest
  // first, and commit each result as it lands — tiles fill in progressively
  // instead of all appearing only once the last one finishes.
  const requestedRef = useRef<Set<number>>(new Set());
  useEffect(() => {
    if (sub !== 'states') return;
    const queue = states
      .filter((s) => !requestedRef.current.has(s.id))
      .sort((a, b) => String(b.updated_at || '').localeCompare(String(a.updated_at || '')));
    if (!queue.length) return;
    queue.forEach((s) => requestedRef.current.add(s.id));
    setShots((p) => {
      const next = { ...p };
      queue.forEach((s) => { if (!(s.id in next)) next[s.id] = 'loading'; });
      return next;
    });
    let cancelled = false;
    (async () => {
      for (const s of queue) {
        if (cancelled) return;
        try {
          const r: any = await getSaveScreenshot(romId, s.id, 'states');
          setShots((p) => ({ ...p, [s.id]: r?.data_uri || '' }));
        } catch {
          setShots((p) => ({ ...p, [s.id]: '' }));
        }
      }
    })();
    return () => { cancelled = true; };
  }, [sub, states]);

  const openRestore = (e: HistoryEntry) => {
    const cached = shots[e.id];
    const shotUri = (cached && cached !== 'loading') ? cached : undefined;
    showModal(<RestoreModal romId={romId} entry={e} shotUri={shotUri} onDone={reloadAfterRestore} />);
  };

  const pill = (id: 'saves' | 'states', label: string, count: number) => {
    const active = sub === id;
    const focused = pillFocus === id;
    return (
      <Focusable noFocusRing
        key={id}
        onActivate={() => setSub(id)}
        onClick={() => setSub(id)}
        onFocus={() => setPillFocus(id)} onBlur={() => setPillFocus((c) => c === id ? null : c)}
        onMouseEnter={() => setPillFocus(id)} onMouseLeave={() => setPillFocus((c) => c === id ? null : c)}
        style={{
          display: 'inline-flex', alignItems: 'center', gap: '7px',
          background: active ? V2.fg : (focused ? V2.surfaceHover : V2.surface),
          border: `1px solid ${active ? V2.fg : (focused ? V2.brand : V2.border)}`,
          borderRadius: V2.radiusPill, color: active ? V2.bg : V2.fg2,
          padding: '5px 14px', fontSize: '12px', fontWeight: 600, cursor: 'pointer',
          transition: 'background 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease',
          // Ring on focus even when the pill is the ACTIVE one (like the
          // achievements filters) — the tab-switch focus-pull lands here, and
          // without the ring the landing was invisible.
          ...V2Focus.flat(focused, { glow: true }),
        }}
      >
        {label}
        <span style={{
          fontSize: '10px', fontWeight: 700, padding: '0px 6px', borderRadius: V2.radiusPill,
          background: active ? 'rgba(0,0,0,0.18)' : V2.surfaceHover, color: active ? V2.bg : V2.fgMuted,
        }}>{count}</span>
      </Focusable>
    );
  };

  // Group a type's entries by slot, newest-first within each slot (the newest
  // is the live/current file). Mirrors the standalone history browser.
  const groupBySlot = (entries: HistoryEntry[]) => {
    const groups: Record<string, HistoryEntry[]> = {};
    entries.forEach((e) => {
      const slot = (e.slot != null && e.slot !== '') ? String(e.slot) : slotLabel(e);
      (groups[slot] = groups[slot] || []).push(e);
    });
    return Object.keys(groups).sort().map((slot) => ({
      slot,
      items: groups[slot].slice().sort((a, b) => String(b.updated_at || '').localeCompare(String(a.updated_at || ''))),
    }));
  };

  const slotHeader = (slot: string, count: number) => (
    <div style={{ display: 'flex', alignItems: 'center', gap: '10px', margin: '2px 0' }}>
      <span style={{ fontSize: '11px', fontWeight: 700, letterSpacing: '0.06em', textTransform: 'uppercase', color: V2.fgMuted, whiteSpace: 'nowrap' }}>{t('game.slot', { slot })}</span>
      <span style={{ flex: 1, height: '1px', background: V2.border }} />
      <span style={{ fontSize: '10px', color: V2.fgMuted, whiteSpace: 'nowrap' }}>{t('game.versions', { count })}</span>
    </div>
  );

  const currentChip = (
    <span style={{ fontSize: '9.5px', fontWeight: 700, letterSpacing: '0.05em', textTransform: 'uppercase', padding: '1px 7px', borderRadius: V2.radiusPill, background: 'rgba(74,222,128,0.18)', color: V2.success }}>{t('saves.current')}</span>
  );

  if (loading) {
    return <div data-tab-loading style={{ color: V2.fgMuted, fontSize: '12px', padding: '12px 0' }}>{t('saves.loading')}</div>;
  }

  const total = saves.length + states.length;
  if (total === 0) {
    return <div style={{ color: V2.fgMuted, fontSize: '13px', padding: '24px 0', textAlign: 'center', fontStyle: 'italic' }}>
      {t('saves.noneOnServer')}
    </div>;
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
      <style>{`
        @keyframes sdFade { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: translateY(0); } }
        .sd-fade { animation: sdFade 300ms ${EASE} both; animation-delay: calc(var(--sd-i, 0) * 26ms); }
        /* Row/tile hover is the shared .romm-row / .romm-tile (see V2_ROW_STYLE). */
        @keyframes sdShimmer { 0% { background-position: -150% 0; } 100% { background-position: 150% 0; } }
        .sd-shimmer { background-image: linear-gradient(100deg, transparent 20%, rgba(255,255,255,0.22) 50%, transparent 80%) !important; background-size: 200% 100% !important; background-repeat: no-repeat; animation: sdShimmer 1.1s linear infinite; }
      `}</style>

      <Focusable noFocusRing flow-children="horizontal" style={{ display: 'flex', gap: '8px' }}>
        {pill('saves', t('saves.saves'), saves.length)}
        {pill('states', t('saves.states'), states.length)}
      </Focusable>

      {sub === 'saves' ? (
        saves.length === 0 ? (
          <div style={{ color: V2.fgMuted, fontSize: '12px', padding: '12px 0' }}>{t('saves.noSaves')}</div>
        ) : (
          <Focusable noFocusRing style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
            {groupBySlot(saves).map((g) => (
              <div key={`sg-${g.slot}`} style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                {slotHeader(g.slot, g.items.length)}
                {g.items.map((e, idx) => {
                  const isCur = idx === 0;
                  const sub2 = [e.device || '', fmtHistSize(e.size_bytes)].filter(Boolean).join(' · ');
                  return (
                    <div key={`save-${e.id}`} className="sd-fade" style={{ '--sd-i': Math.min(idx, 14) } as any}>
                      <Focusable noFocusRing
                        className="romm-row"
                        onActivate={() => openRestore(e)}
                        onClick={() => openRestore(e)}
                        onFocus={() => setFocusedId(e.id)} onBlur={() => setFocusedId((c) => c === e.id ? null : c)}
                        onMouseEnter={() => setFocusedId(e.id)} onMouseLeave={() => setFocusedId((c) => c === e.id ? null : c)}
                        style={{
                          display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '10px', textAlign: 'left',
                          padding: '10px 13px', cursor: 'pointer', borderRadius: V2.radiusMd,
                          ...V2Focus.row(focusedId === e.id),
                        }}
                      >
                        <div style={{ display: 'flex', flexDirection: 'column', gap: '3px', minWidth: 0 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                            <span style={{ fontSize: '13px', fontWeight: 600, color: V2.fg }}>{fmtHistTs(e.updated_at)}</span>
                            {isCur && currentChip}
                          </div>
                          {sub2 && <div style={{ fontSize: '11px', color: V2.fgMuted }}>{sub2}</div>}
                        </div>
                        <FaUndo size={13} style={{ color: V2.fgMuted, flexShrink: 0 }} />
                      </Focusable>
                    </div>
                  );
                })}
              </div>
            ))}
          </Focusable>
        )
      ) : (
        states.length === 0 ? (
          <div style={{ color: V2.fgMuted, fontSize: '12px', padding: '12px 0' }}>{t('saves.noStates')}</div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
            {(() => {
              const pending = states.filter((s) => shots[s.id] === undefined || shots[s.id] === 'loading').length;
              if (pending === 0) return null;
              const loaded = states.length - pending;
              return (
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '11px', color: V2.fgMuted }}>
                  <FaSync size={11} style={{ animation: 'spin 1s linear infinite' }} />
                  <span>{t('game.loadingPreviews', { loaded, total: states.length })}</span>
                </div>
              );
            })()}
            {groupBySlot(states).map((g) => (
              <div key={`stg-${g.slot}`} style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                {slotHeader(g.slot, g.items.length)}
                <Focusable noFocusRing style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: '12px' }}>
                  {g.items.map((e, idx) => {
                    const isCur = idx === 0;
                    const shot = shots[e.id];
                    const loadingShot = shot === undefined || shot === 'loading';
                    return (
                      <Focusable noFocusRing
                        key={`state-${e.id}`}
                        className="romm-tile sd-fade"
                        onActivate={() => openRestore(e)}
                        onClick={() => openRestore(e)}
                        onFocus={() => setFocusedId(e.id)} onBlur={() => setFocusedId((c) => c === e.id ? null : c)}
                        onMouseEnter={() => setFocusedId(e.id)} onMouseLeave={() => setFocusedId((c) => c === e.id ? null : c)}
                        style={{
                          display: 'flex', flexDirection: 'column', cursor: 'pointer', overflow: 'hidden',
                          borderRadius: V2.radiusLg,
                          '--sd-i': Math.min(idx, 14),
                          ...V2Focus.row(focusedId === e.id),
                        } as any}
                      >
                        <div className={loadingShot ? 'sd-shimmer' : ''} style={{ position: 'relative', aspectRatio: '16 / 9', backgroundColor: V2.coverPlaceholder, display: 'flex', alignItems: 'center', justifyContent: 'center', overflow: 'hidden' }}>
                          {loadingShot ? (
                            <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '6px', color: V2.fgMuted }}>
                              <FaSync size={14} style={{ animation: 'spin 1s linear infinite' }} />
                              <span style={{ fontSize: '10px' }}>{t('game.downloading')}</span>
                            </div>
                          ) : shot ? (
                            <img src={shot} style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }} />
                          ) : (
                            <span style={{ fontSize: '10px', color: V2.fgMuted }}>{t('saves.noScreenshot')}</span>
                          )}
                          {isCur && <div style={{ position: 'absolute', top: '6px', left: '6px' }}>{currentChip}</div>}
                        </div>
                        <div style={{ padding: '8px 10px' }}>
                          <div style={{ fontSize: '11px', color: V2.fg2 }}>{fmtHistTs(e.updated_at)}</div>
                        </div>
                      </Focusable>
                    );
                  })}
                </Focusable>
              </div>
            ))}
          </div>
        )
      )}
    </div>
  );
}

export function GameDetailPage() {
  // Keyed: a game started from Steam can replace the one whose page is open.
  return <GamePage key={getLibGameHolder()?.rom_id ?? 0} />;
}

function GamePage() {
  const game = getLibGameHolder();
  const cached = game ? peekDetail(game.rom_id) : undefined;
  const [detail, setDetail] = useState<any>(cached ?? null);
  const [loading, setLoading] = useState(!cached);
  const [busy, setBusy] = useState<null | 'download' | 'delete' | 'launch'>(null);
  const resumable = useResumable(game?.rom_id);
  const [confirmDelete, setConfirmDelete] = useState(false);
  // Cancelling the confirmation hands focus back to the trash button it came
  // from, instead of losing it when the confirm buttons unmount.
  const deleteRef = useRef<any>(null);
  const refocusDelete = useRef(false);
  const cancelDelete = () => { refocusDelete.current = true; setConfirmDelete(false); };
  useEffect(() => {
    if (confirmDelete || !refocusDelete.current) return;
    refocusDelete.current = false;
    (deleteRef.current as HTMLElement | null)?.focus?.();
  }, [confirmDelete]);
  const [isDownloaded, setIsDownloaded] = useState<boolean>(!!game?.is_downloaded);
  const [discs, setDiscs] = useState<LocalDisc[]>([]);
  const [discLast, setDiscLast] = useState<string>('');
  const [bgUri, setBgUri] = useState<string | null>(null);
  const [tab, setTab] = useState('overview');
  const [playTime, setPlayTime] = useState<any>(null);
  useEffect(() => {
    const romId = game?.rom_id;
    if (!romId) return;
    let alive = true;
    const load = () => getGamePlayTime(romId).then((r) => { if (alive && r?.success) setPlayTime(r); }).catch(() => { });
    load();
    // A play session that just ended changes the total.
    _libRefreshListeners.add(load);
    return () => { alive = false; _libRefreshListeners.delete(load); };
  }, [game?.rom_id]);
  // The version downloading: the game itself, or a regional sibling picked
  // from the region picker. Progress, cancel and the spinner follow it.
  const [dlRomId, setDlRomId] = useState<number | null>(null);
  const dlId = dlRomId ?? game?.rom_id ?? -1;
  const dlProg = useDownloadProgress(dlId, busy === 'download');
  const dlPct = dlProg?.percent ?? null;
  const extracting = dlProg?.state === 'extracting';
  const globalDownloading = useIsDownloading(dlId);
  const downloading = busy === 'download' || globalDownloading;
  const smoothPct = useSmoothNumber(dlPct, downloading);
  const cancelArm = useArmedPress(() => {
    if (!game) return;
    // Too late to stop the download is not too late to stop the start.
    playRequest?.finish(null);
    cancelDownload(dlId);
  });
  // Nothing to launch into: Play dims rather than disappearing, and says why
  // when focused. Downloading stays available — building a library before you
  // own an emulator is legitimate.
  const saveActivity = useSaveActivityFor(game);
  const emu = useEmulatorStatus();
  // Per-game, not global: a Switch ROM is playable on a machine with only Eden,
  // and unplayable on one with only RetroArch — no core can run it either way.
  const gameStandalone = standaloneFor(emu, game?.platform, game?.platform_slug);
  // Removed from RomM but kept because it is on disk. The server has nothing to
  // serve for it, so anything that would re-fetch it is a guaranteed failure.
  const orphan = !!game?.is_orphan;
  const takesSaves = useHasLocalSaves(game?.rom_id, confirmDelete && !orphan);
  const noEmulator = cannotLaunch(emu, game?.platform, game?.platform_slug);
  const [ctaFocused, setCtaFocused] = useState(false);
  // The game's own Steam shortcut (#105). Not downloaded is fine: starting it
  // from Steam downloads it first (#170). No file on RomM leaves nothing to start.
  const steamShortcut = useGameSteamShortcut(game?.rom_id, game?.name || 'game',
    isDownloaded || !(detail?.no_server_file || game?.no_server_file), isDownloaded);
  // Started from Steam before it was downloaded: download, then play.
  const playRequest = usePlayRequest(game?.rom_id);
  // Land gamepad focus on the primary CTA (Play / Download) when the page
  // opens. As an internal view (LibraryRootPage) there is no route change, so
  // Steam gives us no focus pass — without this the generic view focus-pull
  // could park focus on the page's invisible root Focusable.
  const ctaRef = useAutoFocus(true, game?.rom_id);

  // Bumped after a metadata refresh so the cover remounts and refetches.
  const [coverGen, setCoverGen] = useState(0);
  const refreshMeta = async () => {
    if (!game) return;
    const rid = game.rom_id;
    const res = await refreshGameMetadata(rid);
    if (!res?.success) {
      toaster.toast({ title: t('game.refreshFailed'), body: res?.message || t('game.couldNotReachRomm') });
      return;
    }
    for (const lg of [false, true]) {
      const k = `cover:${rid}:${lg}`;
      if (_coverCache.has(k)) { _coverCacheSet(k, null); _coverCache.delete(k); }
    }
    if (res.has_cover) game.has_cover = true;
    await load(true);
    setCoverGen((n) => n + 1);
    toaster.toast({ title: t('game.metadataRefreshed'), body: game.name || '' });
  };

  // quiet: refetch in place. Showing the loader unmounts the tab body, which
  // drops gamepad focus from whatever was focused there onto the next control.
  const load = async (quiet = false) => {
    if (!game) { setLoading(false); return; }
    if (!quiet) setLoading(true);
    const rid = game.rom_id;
    try {
      const res = await getGameDetail(rid);
      if (res?.success) {
        storeDetail(rid, res);
        setDetail(res);
        // get_game_detail reports is_downloaded from the in-memory games index,
        // which a just-finished download may not have reached yet (and which
        // holds nothing at all for a rom folded into a parent). Treat a
        // completed download in this session as the stronger evidence — it is
        // only ever cleared by an actual delete, via libCacheSetDownloaded.
        setIsDownloaded(!!res.is_downloaded || _dlSucceeded.has(rid));
        // Earned achievements are fetched separately so nothing blocks on the
        // extra /users/me round-trip; patch earned flags in once they arrive.
        if (res.ra_id && (res.achievements?.length)) {
          getRaEarned(res.ra_id).then((r: any) => {
            const earned = new Set<string>(r?.earned || []);
            if (!earned.size) return;
            setDetail((prev: any) => prev && prev.rom_id === rid ? {
              ...prev,
              achievements: prev.achievements.map((a: any) =>
                ({ ...a, earned: a.badge_id != null && earned.has(String(a.badge_id)) })),
            } : prev);
          }).catch(() => { });
        }
      }
    } catch (e) {
      console.error('get_game_detail failed', e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(!!cached); }, []);

  // If a download for this game finishes on another surface (e.g. its cover
  // tile), refresh so the CTA flips Download → Play here too.
  const prevDownloading = useRef(false);
  useEffect(() => {
    if (prevDownloading.current && !downloading) {
      // Flip the CTA on the registry alone, before load() answers. The reload
      // is a round-trip to RomM and it can fail outright — a ROM download
      // finishing has just been hammering the same connection, and a reset
      // there returns success:false, which leaves the CTA saying Download for
      // a game that is on disk. The registry cannot fail and is the reason the
      // library tiles heal correctly today.
      if (game && _dlSucceeded.has(game.rom_id)) setIsDownloaded(true);
      // Quietly: the page is already showing this game, and the loader would
      // swap its tab for "Loading details…" for as long as RomM takes to
      // answer, seconds right after a download.
      load(true);
      void loadVersions(false);
    }
    prevDownloading.current = downloading;
  }, [downloading]);

  // Resolve the on-disk disc files once the game is downloaded. A multi-disc
  // game exposes >1 entry (plus an .m3u); a single-disc game returns [].
  // `discReload` bumps after a disc launch so the remembered-disc checkmark and
  // the resume target stay current without leaving the page.
  const [discReload, setDiscReload] = useState(0);
  useEffect(() => {
    if (!game || !isDownloaded) { setDiscs([]); setDiscLast(''); return; }
    let alive = true;
    (async () => {
      try {
        const r = await getLocalDiscs(game.rom_id);
        if (alive) { setDiscs(r?.success ? (r.discs || []) : []); setDiscLast(r?.last || ''); }
      } catch { if (alive) { setDiscs([]); setDiscLast(''); } }
    })();
    return () => { alive = false; };
  }, [isDownloaded, game?.rom_id, discReload]);

  // A game is "multi-disc" for picker purposes when more than one bootable
  // disc exists (the .m3u playlist alone does not count as a choice).
  const pickableDiscs = discs.filter((d) => !d.is_m3u);
  const isMultiDisc = pickableDiscs.length > 1;

  // `romId` is a regional sibling picked from the region picker; the game
  // itself when absent. Either way the game counts as downloaded after.
  const doDownload = async (romId?: number): Promise<boolean> => {
    if (!game) return false;
    const target = romId ?? game.rom_id;
    if (!claimDownloadStart(target)) return false;
    // Before the busy/active flags: they repaint the button as "Downloading…",
    // and nothing is downloading until this modal has been answered.
    await maybePromptSwitchFirmware(target);
    setBusy('download');
    setDlRomId(target);
    _setDlActive(target, true, detail?.name || game.name);
    releaseDownloadStart(target);
    let ok = false;
    try {
      const start = await downloadGame(target);
      if (!start?.success) {
        toaster.toast({ title: t('tile.downloadFailed'), body: start?.message || t('common.unknownError') });
        return false;
      }
      const res = await awaitDownload(target);
      if (res.ok) {
        ok = true;
        if (!res.warning) toaster.toast({
          title: t('tile.downloaded'), body: detail?.name || game.name,
          logo: <ToastCover romId={game.rom_id} hasCover={game.has_cover} />,
          // Started from this page, but the toast outlives it — a click has to
          // bring the user back rather than do nothing.
          onClick: () => openGameById(game.rom_id, detail?.name || game.name, "/romm-sync-library"),
        });
        setIsDownloaded(true);
        // The same session registry the library tiles heal from. Without it
        // this page is the only surface that does not know the download
        // succeeded, so anything that re-reads state here — a remount with a
        // stale `game` prop, or the reload below — silently flips the CTA back
        // to Download while the library shows the game as present.
        _dlSucceeded.add(game.rom_id);
        libCacheSetDownloaded(game.rom_id, true);
      } else if (!res.cancelled && !res.shown) {
        toaster.toast({ title: t('tile.downloadFailed'), body: res.message || t('common.unknownError') });
      }
    } catch (e) {
      toaster.toast({ title: t('tile.downloadFailed'), body: String(e) });
    } finally {
      _setDlActive(target, false);
      setDlRomId(null);
      setBusy(null);
    }
    return ok;
  };

  useEffect(() => {
    if (!game || !playRequest?.take()) return;
    void (async () => {
      let ok = false;
      try {
        await waitForServer(playRequest);
        if (!playRequest.live) return;
        ok = downloadBusy(game.rom_id) ? await joinDownload(game.rom_id) : await doDownload();
        if (ok && isMultiRegion) void loadVersions(false);
      } finally { playRequest.finish(ok ? setBusy : null); }
    })();
  }, [playRequest]);

  // Hold A on Download / Play: pick the version (region) to get or start.
  const isMultiRegion = !!game?.region_count && game.region_count > 1;

  // The version switcher beside Download / Play: the version the buttons act
  // on, which versions are on disk, and the one marked default in RomM.
  // The library's main version leads; the rest follow Settings ▸ Region order,
  // the versions that speak its preferred language first.
  type Ranking = { ranks: Record<string, number>; lang: string };
  const [regionRank, setRegionRank] = useState<Ranking>({ ranks: {}, lang: '' });
  const rankLoad = useRef<Promise<Ranking> | null>(null);
  const loadRanks = () => rankLoad.current ??= getRegionOrder()
    .then((r: any) => {
      const rk = { ranks: regionRanks(r?.success ? r.order : []), lang: r?.success ? String(r.language || '') : '' };
      setRegionRank(rk); return rk;
    })
    .catch(() => ({ ranks: {}, lang: '' }));
  const versionRank = (v: Version, rk = regionRank) => {
    const p = versionParts(v.file);
    return rankVersion(p.region, p.langCodes, rk.ranks, rk.lang);
  };
  const versions: Version[] = !game || !isMultiRegion ? [] : [
    { rom_id: game.rom_id, name: detail?.name || game.name,
      file: game.file_name?.replace(/\.[^.]+$/, ''), ext: game.file_name?.match(/\.([^.]+)$/)?.[1] },
    ...sortByRank(((game.sibling_roms || []) as any[]).map((s): Version => ({
      rom_id: s.rom_id, name: s.name, file: s.fs_name_no_ext, ext: s.fs_extension })), (v) => versionRank(v)),
  ];
  const rankOf = (id: number, rk: Ranking) => {
    const v = versions.find((x) => x.rom_id === id);
    return v ? versionRank(v, rk) : 2e6;
  };
  const [selVersion, setSelVersion] = useState<number>(game?.rom_id ?? -1);
  // Tags animate only after the user picks a version, not on the first paint.
  const tagsPicked = useRef(false);
  const [onDiskIds, setOnDiskIds] = useState<Set<number> | null>(null);
  const [defaultVersion, setDefaultVersionIdRaw] = useState<number>(() => (game ? _defaultVersionCache.get(game.rom_id) ?? 0 : 0));
  const setDefaultVersionId = (id: number) => { if (game) _defaultVersionCache.set(game.rom_id, id); setDefaultVersionIdRaw(id); };
  const [versionsOpen, setVersionsOpen] = useState(false);
  const loadVersions = async (pickLast: boolean) => {
    if (!game || !isMultiRegion) return;
    try {
      const [r, rk] = await Promise.all([getLocalSiblings(game.rom_id), loadRanks()]);
      if (!r?.success) return;
      const ids = new Set<number>(r.downloaded_ids || []);
      setOnDiskIds(ids);
      if (pickLast) setSelVersion(openingVersion(game.rom_id, [...ids], r.last || 0, (id) => rankOf(id, rk)));
    } catch { /* stays on the game itself */ }
  };
  useEffect(() => {
    setSelVersion(game?.rom_id ?? -1); setOnDiskIds(null); setDefaultVersionIdRaw(game ? _defaultVersionCache.get(game.rom_id) ?? 0 : 0);
    if (!game || !isMultiRegion) return;
    void loadVersions(true);
    const rid = game.rom_id;
    getDefaultVersion(rid).then((r: any) => { if (r?.success) { _defaultVersionCache.set(rid, r.default_id || 0); setDefaultVersionIdRaw(r.default_id || 0); } }).catch(() => { });
  }, [game?.rom_id]);
  const selOnDisk = onDiskIds ? onDiskIds.has(selVersion) : isDownloaded;
  // With versions, the buttons follow the one picked: Play when it is here,
  // Download when it isn't (even if another version is).
  const ctaDownload = isMultiRegion ? !selOnDisk : !isDownloaded;
  // The buttons that come with Play slide in only when Play replaces
  // Download on this page, not when the page opens.
  const ctaSwitched = useRef(false);
  const ctaPrev = useRef(ctaDownload);
  if (ctaPrev.current !== ctaDownload) { ctaPrev.current = ctaDownload; ctaSwitched.current = true; }
  // The meta row's tags describe the version picked, so they come from its
  // own detail.
  const [selDetail, setSelDetail] = useState<any>(null);
  useEffect(() => {
    if (!game || selVersion === game.rom_id) return;
    const hit = peekDetail(selVersion);
    if (hit) { setSelDetail(hit); return; }
    let alive = true;
    getGameDetail(selVersion).then((r: any) => {
      if (alive && r?.success) { storeDetail(selVersion, r); setSelDetail(r); }
    }).catch(() => { });
    return () => { alive = false; };
  }, [selVersion, game?.rom_id]);
  const metaDetail = !game || selVersion === game.rom_id ? detail
    : selDetail && selDetail.rom_id === selVersion ? selDetail : detail;
  const isDefault = !!defaultVersion && defaultVersion === selVersion;
  // Slide the bookmark in when it changes after the page opened, not on open.
  const firstDefault = useRef<boolean | null>(null);
  if (firstDefault.current === null) firstDefault.current = isDefault;
  const defaultSwapped = useRef(false);
  if (isDefault !== firstDefault.current) defaultSwapped.current = true;
  useEffect(() => { firstDefault.current = null; defaultSwapped.current = false; }, [game?.rom_id]);
  const toggleDefault = async () => {
    const id = selVersion, on = !isDefault;
    const r = await setDefaultVersion(id, on).catch((e: any) => ({ success: false, message: String(e) }));
    if (!r?.success) {
      toaster.toast({ title: t('game.defaultNotChanged'), body: r?.message || t('game.rommNoAnswer') });
      return;
    }
    setDefaultVersionId(on ? id : 0);
    const v = versions.find((x) => x.rom_id === id);
    toaster.toast({ title: on ? t('game.defaultSet') : t('game.defaultRemoved'), body: v?.name || '' });
  };
  const versionControls = isMultiRegion && versions.length > 1 ? (
    <>
      <VersionPill versions={versions} selected={selVersion} defaultId={defaultVersion}
        onSelect={(id: number) => { tagsPicked.current = true; setSelVersion(id); }} onOpenChange={setVersionsOpen} />
      {/* Acts on the version shown, so it steps aside while the list is open. */}
      <span style={{ display: 'inline-flex', opacity: versionsOpen ? 0 : 1, pointerEvents: versionsOpen ? 'none' : undefined, transition: 'opacity 0.15s' }}>
        <GameActionButton variant="surface" onClick={() => { void toggleDefault(); }}
          okHint={isDefault ? t('game.unsetDefault') : t('game.setDefault')}
          icon={<span key={String(isDefault)} style={{ display: 'inline-flex', animation: defaultSwapped.current ? 'ctaSwap 0.28s ease-out' : undefined }}>
            <Mdi d={isDefault ? MDI.bookmark : MDI.bookmarkOutline} size={18} color={isDefault ? V2.brandHover : undefined} /></span>} />
      </span>
    </>
  ) : null;
  const openRegions = async () => {
    if (!game) return;
    let ids = new Set<number>(), noFile = new Set<number>(), last: number | undefined;
    try {
      const r = await getLocalSiblings(game.rom_id);
      if (r?.success) {
        ids = new Set<number>(r.downloaded_ids || []);
        noFile = new Set<number>(r.no_file_ids || []);
        last = r.last || undefined;
      }
    } catch { /* picker still opens, every version reads not downloaded */ }
    openRegionPicker(game.rom_id, detail?.name || game.name, game.sibling_roms || [], ids, last,
      async (picked) => {
        const have = ids.has(picked);
        // As on the library tile: a version not here yet downloads, then starts.
        if (!have && !(await doDownload(picked))) return;
        await runLaunch(game.rom_id, detail?.name || game.name, null, undefined, setBusy, undefined,
          picked === game.rom_id ? null : picked);
      },
      game.file_name, ids.has(game.rom_id), noFile);
  };

  const doLaunch = async (disc?: string | null, label?: string) => {
    if (!game) return;
    await runLaunch(game.rom_id, detail?.name || game.name, disc ?? null, label, setBusy, undefined,
      isMultiRegion && selVersion !== game.rom_id ? selVersion : null);
    if (disc) setDiscReload((n) => n + 1);  // refresh remembered-disc marker
  };

  // Y / Options on the Play button: pick which disc to boot.
  const openDiscMenu = () => {
    if (game) openDiscPicker(game.rom_id, detail?.name || game.name, discs, discLast,
      setBusy, () => setDiscReload((n) => n + 1));
  };

  // Y anywhere on the page (and the ⋯ button): the game's menu, the same one
  // its library tile opens.
  const openMenu = () => {
    if (!game) return;
    openGameMenu({
      romId: game.rom_id, name: detail?.name || game.name, platform: game.platform,
      hasCover: game.has_cover || !!detail?.has_cover, downloaded: isDownloaded,
      noFile: !!(detail?.no_server_file || game.no_server_file),
      primary: isDownloaded
        ? { label: resumable ? t('tile.resume') : t('tile.play'), disabled: noEmulator, run: () => doLaunch() }
        : { label: detail?.no_server_file ? t('tile.noFile') : t('tile.download'), disabled: !!detail?.no_server_file || downloading, run: () => { void doDownload(); } },
      onRegions: isMultiRegion ? () => { void openRegions(); } : undefined,
      onDiscs: isMultiDisc && !noEmulator ? openDiscMenu : undefined,
      onDelete: () => { void doDelete(); },
      deleteLabel: orphan ? t('game.deleteForGood') : undefined,
    });
  };

  const doDelete = async () => {
    if (!game) return;
    setBusy('delete');
    try {
      const res = await deleteGameAsking(game.rom_id, detail?.name || game.name);
      if (!res) return;
      if (res.success) {
        setIsDownloaded(false);
        // Deleting takes every version with it, and with versions the buttons
        // follow this list rather than isDownloaded.
        setOnDiskIds(new Set());
        libCacheSetDownloaded(game.rom_id, false);
      } else {
        toaster.toast({ title: t('tile.deleteFailed'), body: res?.message || t('common.unknownError') });
      }
    } catch (e) {
      toaster.toast({ title: t('tile.deleteFailed'), body: String(e) });
    } finally {
      setBusy(null);
      setConfirmDelete(false);
    }
  };

  if (!game) {
    return v2Page(<div style={{ padding: '16px', color: V2.fgMuted }}>{t('game.noneSelected')}</div>);
  }

  const name = detail?.name || game.name;
  const platform = detail?.platform || game.platform;
  const releaseDate = fmtReleaseDate(detail?.release_date);
  // RomM GameHeader meta row: platform-icon + platform · release date ·
  // verified — text items only (the tag chips render after as RTags).
  const meta: { text: string; color?: string }[] = [];
  if (platform) meta.push({ text: platform });
  if (releaseDate) meta.push({ text: releaseDate });

  // Header tag chips (RomM GameHeader): regions (info), languages (brand),
  // custom tags (neutral) — each an RTag.
  // The preferred language leads when a version of the game speaks it and the
  // version shown does not say so itself: the reader's question, answered
  // before the version's own chips.
  const prefLang = getPrefLang();
  const prefLangChip = !!prefLang && !!game && gameLanguage(prefLang, game) === 'yes'
    && !speaks(prefLang, (metaDetail?.languages || []) as string[], ((metaDetail?.regions || []) as string[]).join(','));
  const headerTags: { text: string; tone: 'info' | 'brand' | 'neutral' }[] = [
    ...(prefLangChip ? [{ text: t('game.languageVersion', { language: tLanguage(prefLang) }), tone: 'brand' as const }] : []),
    ...((metaDetail?.regions || []) as string[]).map((r) => ({ text: r, tone: 'info' as const })),
    ...((metaDetail?.languages || []) as string[]).map((l) => ({ text: l, tone: 'brand' as const })),
    ...((metaDetail?.tags || []) as string[]).map((t) => ({ text: t, tone: 'neutral' as const })),
  ];

  // Overview "InfoGrid" sections — icon + label + chip items (RomM InfoGrid).
  const infoGrid: { label: string; items: string[]; icon?: any }[] = [];
  if (detail?.genres?.length) infoGrid.push({ label: t('game.genres'), items: detail.genres });
  // RomM 5.3.0 tells publisher and developer apart; before it, and for a
  // library not yet rescanned, only the combined list is filled. Show whichever
  // the server can answer rather than two empty rows next to a populated one.
  if (detail?.publishers?.length || detail?.developers?.length) {
    if (detail?.developers?.length) infoGrid.push({ label: t('game.developers'), items: detail.developers });
    if (detail?.publishers?.length) infoGrid.push({ label: t('game.publishers'), items: detail.publishers });
  } else if (detail?.companies?.length) {
    infoGrid.push({ label: t('game.companies'), items: detail.companies });
  }
  if (detail?.franchises?.length) infoGrid.push({ label: t('game.franchises'), items: detail.franchises });
  if (detail?.collections?.length) infoGrid.push({ label: t('home.collections'), items: detail.collections });

  const related = detail?.related || {};
  const hasRelated = ['expansions', 'dlcs', 'remakes', 'remasters']
    .some((k) => (related[k] || []).length);
  const ageRatings = detail?.age_ratings || [];
  const userCollections: string[] = detail?.user_collections || [];

  // Tab strip — Files only when the server reported files (RomM hides empty tabs).
  const tabList: { id: string; label: string }[] = [{ id: 'overview', label: t('tabs.overview') }];
  if (detail?.files?.length) tabList.push({ id: 'files', label: t('tabs.files') });
  if (detail?.screenshots?.length || walkthroughsOf(detail).length) tabList.push({ id: 'media', label: t('tabs.media') });
  tabList.push({ id: 'save-data', label: t('tabs.saveData') });
  if (detail?.achievements?.length) tabList.push({ id: 'achievements', label: t('achievements.title') });
  tabList.push({ id: 'metadata', label: t('tabs.metadata') });

  // L1 / R1 page through the detail tabs (RomM pages detail tabs with bumpers).
  // After a switch, land gamepad focus on the new tab's FIRST interactive
  // element (subtab pill, screenshot, filter, save row …) so the content is
  // immediately steerable — not back on the Play/Download CTA. The retry
  // ladder covers tabs whose content mounts async (Save Data fetches first);
  // a tab with nothing focusable (Overview's plain text) parks focus on the
  // CTA only if it died with the old tab's unmount, and each attempt bails
  // once focus is inside the content so the user is never fought.
  const tabContentRef = useRef<HTMLDivElement | null>(null);
  // First LEAF focusable in the tab body: containers (noFocusRing grids/lists)
  // also carry tabindex, but focusing them paints no highlight.
  const tabLeaf = (): HTMLElement | null => {
    const host = tabContentRef.current;
    if (!host) return null;
    const nodes = Array.from(host.querySelectorAll('[tabindex]')) as HTMLElement[];
    return nodes.find((n) => n.tabIndex >= 0 && !n.querySelector('[tabindex]')) || null;
  };
  // Hand focus to the new tab in the same frame it renders, before paint. The
  // old body unmounting takes focus with it; left to the retry ladder, focus
  // would sit on the Play button until the first timer fired.
  // Only when focus was in the old body (tabFollow): focus parked up on Play or
  // the other header actions stays put, as a bumper shouldn't move the cursor.
  const tabFollow = useRef(false);
  // Elements we put focus on during a switch. Focus sitting on one of these
  // (or lost because one unmounted) is still ours to move; focus anywhere else
  // means the user moved it, and the switch stops steering.
  const tabPlaced = useRef<Set<Element>>(new Set());
  const tabWatch = useRef<(() => void) | null>(null);
  const placeTabFocus = (el: HTMLElement) => { tabPlaced.current.add(el); _forceGamepadFocus(el); };
  useEffect(() => () => tabWatch.current?.(), []);
  useLayoutEffect(() => {
    // A new tab opens at its top. The page scroller otherwise keeps the old
    // tab's depth (deep in a save list), dropping the new one mid-way down.
    for (let el = tabContentRef.current?.parentElement; el; el = el.parentElement) {
      if (el.scrollTop > 0 && /(auto|scroll)/.test(getComputedStyle(el).overflowY)) { el.scrollTop = 0; break; }
    }
    if (!tabFollow.current) return;
    const leaf = tabLeaf();
    if (leaf) placeTabFocus(leaf);
  }, [tab]);
  const cycleTab = (dir: -1 | 1) => {
    const i = tabList.findIndex((t) => t.id === tab);
    const ni = (i < 0 ? 0 : i + dir + tabList.length) % tabList.length;
    const host = tabContentRef.current;
    const cur0: any = _gpFocusEl();
    // Focus outside the tab body (Play, Delete…) isn't touched by the switch:
    // leave it where the user put it, as a bumper shouldn't move the cursor.
    tabFollow.current = !!host && (!cur0 || !cur0.isConnected || host.contains(cur0));
    tabWatch.current?.();
    tabPlaced.current = new Set();
    setTab(tabList[ni].id);
    if (!tabFollow.current || !host) return;
    // Hold focus on the tab body itself across the switch: it outlives every
    // tab, so focus never falls back to the header while content mounts.
    placeTabFocus(host);
    // Content can arrive late (Save Data fetches first) and in stages (a
    // "Loading…" row replaced by the real list), so follow the body's
    // DOM for a few seconds rather than polling: each change re-homes focus
    // before paint, so the shell never gets to drop it on the header.
    // Up to Play; if Play can't take focus (disabled — no emulator), the next
    // action in its row (Delete…) instead.
    const leaveTabBody = () => {
      const cta = ctaRef.current;
      if (cta) _forceGamepadFocus(cta);
      if (_gpFocusEl() !== host || !cta) return;
      const row = Array.from(cta.parentElement?.querySelectorAll('[tabindex]') || []) as HTMLElement[];
      const next = row.find((n) => n !== cta && n.tabIndex >= 0 && !n.querySelector('[tabindex]'));
      if (next) _forceGamepadFocus(next);
    };
    const settle = () => {
      const cur: any = _gpFocusEl();
      const lost = !cur || !cur.isConnected || cur === document.body;
      if (!lost && !tabPlaced.current.has(cur)) { stop(); return; }   // user moved
      const leaf = tabLeaf();
      if (leaf) { if (leaf !== cur) placeTabFocus(leaf); return; }
      // Nothing to land on and nothing on the way (no data-tab-loading row):
      // this tab simply has no controls, so go up to Play rather than leave
      // the cursor invisible on the tab body.
      if (!host.querySelector('[data-tab-loading]')) { stop(); leaveTabBody(); }
    };
    const mo = new MutationObserver(settle);
    // Attributes and text too: React can turn the loading row into the
    // result in place (same <div>, data-tab-loading dropped, text swapped).
    mo.observe(host, { childList: true, subtree: true, characterData: true,
                       attributes: true, attributeFilter: ['data-tab-loading', 'tabindex'] });
    // Give up after a while: a fetch that never resolves shouldn't keep
    // focus invisibly parked on the tab body.
    const timer = setTimeout(() => {
      const cur: any = _gpFocusEl();
      stop();
      if (!tabLeaf() && (!cur || cur === host || !cur.isConnected)) leaveTabBody();
    }, 8000);
    const stop = () => { mo.disconnect(); clearTimeout(timer); if (tabWatch.current === stop) tabWatch.current = null; };
    tabWatch.current = stop;
    requestAnimationFrame(() => { if (tabWatch.current === stop) settle(); });
  };
  const onButtonDown = (evt: any) => {
    if (viewerOpen()) return;   // the viewer on top owns the pad
    const b = evt?.detail?.button;
    if (b === GamepadButton.BUMPER_LEFT) cycleTab(-1);
    else if (b === GamepadButton.BUMPER_RIGHT) cycleTab(1);
    else if (b === GamepadButton.SELECT) { playSteamSound('deck_ui_show_modal'); libNavigate("/romm-sync-settings"); }
  };
  // Back returns to the page this game was opened from (collection/platform games
  // page or the library index). onCancelButton CONSUMES B so Steam's default
  // router-back doesn't also fire (which would land somewhere else entirely).
  // Back (B / Esc) first drops a pending delete confirmation, as its ✕ does;
  // only with nothing pending does it leave the page.
  const onBack = () => { if (confirmDelete) cancelDelete(); else libBack(getLibGameOrigin()); };

  return v2Page(
    <Focusable noFocusRing onButtonDown={onButtonDown} onCancelButton={onBack}
      onOptionsButton={openMenu} onOptionsActionDescription={t('tile.options')} style={{ padding: '20px 16px' }}>
      <Focusable noFocusRing flow-children="horizontal" style={{ display: 'flex', gap: '22px', alignItems: 'flex-start' }}>
        {/* Cover */}
        <div style={{ flex: '0 0 220px', maxWidth: '220px' }}>
          <div style={{ boxShadow: V2.elev2, borderRadius: V2.radiusLg, overflow: 'hidden' }}>
            <GameCover key={coverGen} romId={game.rom_id} hasCover={game.has_cover || !!detail?.has_cover} large
              radius={V2.radiusLg} onLoaded={setBgUri} />
          </div>
        </div>

        {/* Info + actions */}
        <Focusable noFocusRing flow-children="vertical" style={{ flex: '1 1 auto', minWidth: 0, display: 'flex', flexDirection: 'column', gap: '14px' }}>
          <div>
            <div style={{ fontSize: '30px', fontWeight: 800, lineHeight: '1.15', letterSpacing: '-0.01em' }}>{name}</div>
            <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '0', marginTop: '8px', fontSize: '13.5px', color: V2.fg2,
              // The row is as tall as its tag chips from the first paint: the chips
              // arrive with the detail, and without this everything below them
              // (actions, tabs) drops a few pixels when they do.
              minHeight: '24px' }}>
              {/* Platform icon leads the meta row (RomM GameHeader). */}
              {game.platform_slug && (
                <span style={{ display: 'inline-flex', width: '16px', height: '16px', marginRight: '6px', alignItems: 'center', justifyContent: 'center' }}>
                  <PlatformIcon slug={game.platform_slug} size={16} />
                </span>
              )}
              {meta.map((m, i) => (
                <span key={i} style={{ display: 'inline-flex', alignItems: 'center' }}>
                  {i > 0 && <span style={{ opacity: 0.3, margin: '0 8px' }}>·</span>}
                  <span style={{ color: m.color || V2.fg2 }}>{m.text}</span>
                </span>
              ))}
              {/* Verified — icon-only check matching RomM GameHeader
                  (mdi-check-decagram seal); MdVerified is its react-icons twin. */}
              <span key={`${metaDetail?.verified ? 1 : 0}|${headerTags.map((t) => t.text).join('|')}`}
                style={{ display: 'inline-flex', alignItems: 'center', flex: '1 1 0', minWidth: 0,
                  animation: tagsPicked.current ? 'tagSwap 0.28s cubic-bezier(0.22,1,0.36,1)' : undefined }}>
              <style>{`@keyframes tagSwap { from { opacity: 0; transform: translateX(-12px); } to { opacity: 1; transform: none; } }`}</style>
              {metaDetail?.verified && (
                <>
                  <span style={{ opacity: 0.3, margin: '0 8px' }}>·</span>
                  <MdVerified size={17} color={V2.success} />
                </>
              )}
              {/* Region / language / custom tag chips (RomM RTags). */}
              {headerTags.length > 0 && (
                <>
                  <span style={{ opacity: 0.3, margin: '0 8px' }}>·</span>
                  <FitTags tags={headerTags} />
                </>
              )}
              </span>
            </div>
          </div>

          {/* Removed-from-RomM notice. Stated once, up front, rather than only
              at the delete step: it changes what the whole page means — no
              re-download, no save sync target, and this copy is the last one. */}
          {orphan && (
            <div style={{
              display: 'flex', alignItems: 'flex-start', gap: '8px', margin: '0 0 14px',
              padding: '8px 12px', borderRadius: V2.radiusMd,
              background: 'rgba(251,191,36,0.10)', border: `1px solid rgba(251,191,36,0.30)`,
              color: V2.warning, fontSize: '12px', lineHeight: 1.4, maxWidth: '560px',
            }}>
              <FaUnlink size={12} style={{ marginTop: '2px', flexShrink: 0 }} />
              <span>{t('game.orphanExplains')}</span>
            </div>
          )}

          {/* Actions — RomM GameActions ribbon: an emphasized white pill for the
              primary CTA (Download when absent, Play when present) + circular
              surface icon buttons for the secondary actions (Delete). */}
          {/* Entered from anywhere (Up from the tabs), focus lands on the
              primary action — Play/Download — never on Delete beside it. */}
          <Focusable noFocusRing flow-children="horizontal" {...NAV_ENTER_FIRST} style={{ display: 'flex', gap: '10px', flexWrap: 'wrap', alignItems: 'center' }}>
            <MorphSlot mode={ctaDownload ? (metaDetail?.no_server_file ? 'nofile' : 'download') : confirmDelete ? 'delete' : 'play'}>
            {ctaDownload && metaDetail?.no_server_file ? (
              <GameActionButton variant="emphasized" focusRef={ctaRef} disabled label={t('tile.noFile')} icon={<FaBan size={15} />}
                onClick={() => {}} />
            ) : ctaDownload ? (
              <GameActionButton variant="emphasized" focusRef={ctaRef} disabled={!!busy || downloading}
                onClick={() => {
                  const target = isMultiRegion && selVersion !== game.rom_id ? selVersion : undefined;
                  void doDownload(target).then((ok) => { if (ok && isMultiRegion) void loadVersions(false); });
                }}
                okHint={downloading ? undefined : t('tile.download')}
                progress={downloading ? (dlProg?.exact ?? dlPct ?? 0) : undefined}
                spoken={downloading ? (extracting ? t('game.extracting') : t('game.downloading')) : undefined}
                label={downloading
                  ? (extracting ? `${dlProg?.message || t('game.extracting')}${dlPct != null ? ` ${padPct(dlPct)}%` : ''}`
                     // Only a live download's message: a failed one's ("Not
                     // enough space…") would flash on the button for the frames
                     // before doDownload hears the error and toasts it.
                     : `${(dlProg?.state === 'downloading' && dlProg.message) || t('game.downloading')}${dlPct != null ? ` ${padPct(smoothPct)}%` : ''}`)
                  : t('tile.download')}
                icon={downloading
                  ? <FaSync size={15} style={{ animation: 'spin 1s linear infinite' }} />
                  : <FaDownload size={15} />} />
            ) : !confirmDelete ? (
                <GameActionButton variant="emphasized" focusRef={ctaRef} disabled={!!busy || noEmulator}
                  onClick={() => doLaunch()}
                  okHint={noEmulator ? undefined : resumable ? t('tile.resume') : t('tile.play')}
                  onFocused={() => setCtaFocused(true)} onBlurred={() => setCtaFocused(false)}
                  label={busy === 'launch' ? t('game.launching') : resumable ? t('tile.resume') : t('tile.play')}
                  icon={busy === 'launch'
                    ? <FaSync size={15} style={{ animation: 'spin 1s linear infinite' }} />
                    : <FaPlay size={14} style={{ marginLeft: '2px' }} />} />
            ) : null}
            </MorphSlot>
            {/* Unpacking can't be stopped part-way, so the ✕ goes with the transfer. */}
            {ctaDownload && downloading && !extracting && (
              <GameActionButton accent={cancelArm.armed ? undefined : 'danger'}
                variant={cancelArm.armed ? 'danger' : 'surface'}
                onClick={cancelArm.press} onBlurred={cancelArm.disarm}
                okHint={cancelArm.armed ? t('game.confirmCancel') : t('game.cancelDownload')}
                icon={<FaTimes size={14} />} />
            )}
            {/* One place for both Play and Download, so switching version
                doesn't remount the picker out from under the focus. */}
            {(ctaDownload || !confirmDelete) && versionControls}
            {/* Icon only until hovered or focused, then labelled: "Add to
                Steam", or "In Steam" with a check once added. */}
            {steamShortcut.supported && !downloading && !confirmDelete && (
              <GameActionButton variant="surface" disabled={steamShortcut.busy}
                collapse expand={steamShortcut.busy}
                onClick={steamShortcut.toggle}
                okHint={steamShortcut.installed ? t('menu.removeFromSteam') : t('menu.addToSteam')}
                label={steamShortcut.busy
                  ? (steamShortcut.installed ? t('game.removing') : t('game.adding'))
                  : steamShortcut.installed ? t('game.inSteam') : t('menu.addToSteam')}
                icon={steamShortcut.busy
                  ? <FaSync size={15} style={{ animation: 'spin 1s linear infinite' }} />
                  : <span style={{ position: 'relative', display: 'inline-flex', marginRight: steamShortcut.installed ? '3px' : 0 }}>
                      <FaSteam size={17} />
                      {steamShortcut.installed && (
                        <span style={{
                          position: 'absolute', right: '-5px', bottom: '-4px', width: '12px', height: '12px',
                          borderRadius: '50%', background: V2.success, color: '#0b0b12',
                          display: 'grid', placeItems: 'center', boxShadow: '0 0 0 2px rgba(20,20,30,0.9)',
                        }}><FaCheck size={7} /></span>
                      )}
                    </span>} />
            )}
            {ctaDownload ? null : !confirmDelete ? (
              <span key="play-extras" style={{ display: 'inline-flex', alignItems: 'center', gap: '10px', animation: ctaSwitched.current ? 'ctaExtrasIn 0.3s cubic-bezier(0.22,1,0.36,1)' : undefined }}>
                {noEmulator && ctaFocused && (
                  <span style={{ fontSize: '12px', color: V2.warning, maxWidth: '260px', lineHeight: 1.35 }}>
                    {emulatorProblem(gameStandalone) || (gameStandalone
                      ? t('game.standaloneMissing', { emulator: gameStandalone.name, platform: game?.platform || t('tile.thisPlatform') })
                      : t('game.noEmulatorInstalled'))}
                  </span>
                )}
                <GameActionButton variant="surface" accent="danger" onClick={() => setConfirmDelete(true)} okHint={t('menu.delete')}
                  focusRef={deleteRef} icon={<FaTrash size={15} />} />
                <GameActionButton variant="surface" onClick={openMenu} okHint={t('tile.options')}
                  icon={<FaEllipsisH size={15} />} />
                {/* Sits beside Play rather than replacing it: a save going up
                    doesn't stop you launching again, and swapping the CTA out
                    from under a waiting thumb would. */}
                {saveActivity && (
                  <span style={{
                    display: 'inline-flex', alignItems: 'center', gap: '7px',
                    fontSize: '12px', fontWeight: 600, color: V2.fgMuted,
                  }}>
                    <FaCloudUploadAlt size={13} style={{ color: V2.brandHover }} />
                    {t('game.uploadingSave')}
                  </span>
                )}
              </span>
            ) : (
              <>
                <GameActionButton variant="danger" disabled={!!busy} onClick={doDelete} okHint={t('menu.confirmDelete')}
                  label={busy === 'delete' ? t('tile.deleting') : orphan ? t('game.deleteForGood') : t('menu.confirmDelete')}
                  icon={busy === 'delete'
                    ? <FaSync size={15} style={{ animation: 'spin 1s linear infinite' }} />
                    : <FaTrash size={15} />} />
                <GameActionButton variant="surface" onClick={cancelDelete} okHint={t('common.cancel')}
                  icon={<FaTimes size={16} />} />
                {/* Deleting a normal game is undoable — it is still on RomM. For
                    an orphan this local copy is the last one, so the confirm
                    step has to say that rather than reading as routine. */}
                {orphan && (
                  <span style={{ fontSize: '12px', color: V2.warning, maxWidth: '260px', lineHeight: 1.35 }}>
                    {t('game.orphanDeleteWarning')}
                  </span>
                )}
                {takesSaves && (
                  <span style={{ fontSize: '12px', color: V2.fg2, maxWidth: '260px', lineHeight: 1.35 }}>
                    {t('deleteGame.takesSaves')}
                  </span>
                )}
              </>
            )}
            {playRequest && ctaDownload && (
              <span style={{ fontSize: '13px', fontWeight: 600, color: V2.fg2 }}>{t('game.startsWhenDownloaded')}</span>
            )}
            {/* The download for a screen reader, in steps rather than every percent. */}
            <span role="status" style={{ position: 'absolute', width: '1px', height: '1px', overflow: 'hidden', clipPath: 'inset(50%)', whiteSpace: 'nowrap' }}>
              {busy === 'launch' ? t('game.launching')
                : !downloading ? ''
                : extracting ? t('game.extracting')
                : dlPct != null && dlPct >= 25 ? t('game.percentDownloaded', { percent: spokenPct(dlPct) })
                : playRequest ? `${t('game.downloading')} ${t('game.startsWhenDownloaded')}`
                : t('game.downloading')}
            </span>
            {/* Live transfer readout — speed · ETA, shown beside the button only
                while a download is in flight (kept off the cover tiles by design). */}
            {downloading && dlProg && (dlProg.speed > 0 || dlProg.eta > 0) && (
              <span style={{
                display: 'inline-flex', alignItems: 'center', gap: '8px', fontSize: '13px', color: V2.fg2,
                animation: 'dlValIn 0.35s ease'
              }}>
                <span style={{ opacity: 0.3 }}>·</span>
                {dlProg.speed > 0 && <span>{formatSpeed(dlProg.speed)}</span>}
                {dlProg.speed > 0 && formatEta(dlProg.eta) && <span style={{ opacity: 0.3 }}>·</span>}
                {formatEta(dlProg.eta) && <span>{t('game.timeLeft', { eta: formatEta(dlProg.eta) })}</span>}
              </span>
            )}
          </Focusable>

          {/* Tabbed panel (RomM GameDetails: RTabNav + tab content). L1/R1 page tabs. */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            {/* Hidden until the detail is in: Files / Media / Achievements are only
                known then, and tabs appearing in the middle of the strip shift the
                ones after them. The row keeps its height either way. */}
            <div style={{ flex: '1 1 auto', minWidth: 0, visibility: loading ? 'hidden' : 'visible' }}><V2TabNav tabs={tabList} active={tab} onTab={setTab} /></div>
            <Bumper label="L1" />
            <Bumper label="R1" />
          </div>
          <div ref={tabContentRef} tabIndex={-1} data-focus-hold style={{ paddingTop: '14px', outline: 'none' }}>
            {loading ? (
              <div data-tab-loading style={{ color: V2.fgMuted, fontSize: '12px' }}>{t('game.loadingDetails')}</div>
            ) : tab === 'overview' ? (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '30px' }}>
                {/* 1. Summary */}
                {detail?.summary && (
                  <div style={{ fontSize: '13.5px', color: V2.fg2, lineHeight: '1.7' }}>{detail.summary}</div>
                )}

                {/* 2. Left-labelled fact rows — Last played · Players · Age rating
                    (RomM OverviewTab __facts). */}
                {(() => {
                  const lp = detail?.last_played ? new Date(detail.last_played) : null;
                  const lpStr = lp && !isNaN(lp.getTime()) ? lp.toLocaleString(dateLocale()) : null;
                  const rows: { label: string; field: any }[] = [];
                  if (lpStr) rows.push({ label: t('tile.lastPlayed'), field: <span style={{ fontSize: '13px', color: V2.fg2 }}>{lpStr}</span> });
                  // Play time across every device (engine play_sessions). The
                  // device split only appears once a second device has played.
                  if (playTime?.played) {
                    rows.push({
                      label: t('game.timePlayed'),
                      field: (
                        <>
                          <span style={{ fontSize: '15px', fontWeight: 700, color: V2.fg }}>{fmtPlayTime(playTime.total_ms)}</span>
                          <span style={{ fontSize: '12.5px', color: V2.fgMuted }}>
                            {playTime.sessions} {playTime.sessions === 1 ? 'session' : 'sessions'}
                            {playTime.sessions > 1 && ` · avg ${fmtPlayTime(playTime.average_ms)} · longest ${fmtPlayTime(playTime.longest_ms)}`}
                          </span>
                        </>
                      ),
                    });
                    // The top three devices by name, the rest as one grey "Other
                    // devices" chip, as on the Play time page's Devices band:
                    // past three the chips wrap and the colours stop telling
                    // devices apart.
                    const devs = playTime.devices || [];
                    if (devs.length > 1) {
                      const shown = devs.slice(0, devs.length > 4 ? 3 : 4)
                        .map((d: any) => ({ ...d, color: DEVICE_COLORS[d.rank] || 'rgba(255,255,255,0.3)' }));
                      const rest = devs.slice(shown.length);
                      if (rest.length) shown.push({
                        id: 'others', name: t('game.otherDevices', { count: rest.length }), color: 'rgba(255,255,255,0.3)',
                        ms: rest.reduce((a: number, d: any) => a + d.ms, 0),
                        share: rest.reduce((a: number, d: any) => a + d.share, 0),
                      });
                      rows.push({
                        label: t('game.onDevices'),
                        field: (
                          <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
                            <div style={{ width: '200px', height: '6px', borderRadius: '3px', overflow: 'hidden', display: 'flex', background: V2.surface }}>
                              {shown.map((d: any) => <div key={d.id} style={{ width: `${d.share * 100}%`, background: d.color }} />)}
                            </div>
                            {shown.map((d: any) => (
                              <span key={d.id} style={{
                                display: 'inline-flex', alignItems: 'center', gap: '7px', padding: '4px 10px',
                                background: V2.surface, border: `1px solid ${V2.borderStrong}`, borderRadius: V2.radiusPill,
                                fontSize: '11.5px', fontWeight: 600, color: V2.fg2,
                              }}>
                                <span style={{ width: '8px', height: '8px', borderRadius: '50%', background: d.color }} />
                                {d.name}
                                <span style={{ color: V2.fgMuted, fontWeight: 500 }}>{fmtPlayTime(d.ms)}</span>
                              </span>
                            ))}
                          </div>
                        ),
                      });
                    }
                  }
                  if (detail?.player_count) rows.push({ label: t('game.playersLabel'), field: <PlayerCountBadge value={String(detail.player_count)} /> });
                  if (ageRatings.length) rows.push({ label: t('game.ageRating'), field: <AgeRatingBadges items={ageRatings} /> });
                  if (userCollections.length) rows.push({
                    label: t('home.collections'),
                    field: (
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
                        {userCollections.map((c, i) => (
                          <span key={i} style={{
                            display: 'inline-flex', alignItems: 'center', gap: '5px', padding: '4px 10px',
                            background: V2.surface, border: `1px solid ${V2.borderStrong}`, borderRadius: V2.radiusPill,
                            fontSize: '11.5px', fontWeight: 600, color: V2.fg2,
                          }}><FaBookmark size={10} color={V2.brand} />{c}</span>
                        ))}
                      </div>
                    ),
                  });
                  if (!rows.length) return null;
                  return (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                      {rows.map((r) => (
                        <div key={r.label} style={{ display: 'flex', alignItems: 'center', gap: '16px' }}>
                          <div style={{ width: '120px', flexShrink: 0, fontSize: '10.5px', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.08em', color: V2.fgFaint }}>{r.label}</div>
                          <div style={{ flex: 1, minWidth: 0, display: 'flex', alignItems: 'center', gap: '12px' }}>{r.field}</div>
                        </div>
                      ))}
                    </div>
                  );
                })()}

                {/* 3. Info grid */}
                <InfoGrid sections={infoGrid} />

                {/* 4. HLTB */}
                {detail?.hltb && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                    <SectionHeading icon={<FaClock size={12} />}>{t('hltb.title')}</SectionHeading>
                    <HLTBStrip hltb={detail.hltb} />
                  </div>
                )}

                {/* 5. Related games — one labelled section per category. */}
                {hasRelated && (
                  <>
                    <RelatedSection icon={<FaPuzzlePiece size={12} />} title={t('related.expansions')} items={related.expansions} />
                    <RelatedSection icon={<FaBoxOpen size={12} />} title={t('addons.dlc')} items={related.dlcs} />
                    <RelatedSection icon={<FaRedo size={12} />} title={t('related.remakes')} items={related.remakes} />
                    <RelatedSection icon={<FaClone size={12} />} title={t('related.remasters')} items={related.remasters} />
                  </>
                )}

                {!detail?.summary && infoGrid.length === 0 && !hasRelated && !detail?.hltb && !ageRatings.length && (
                  <div style={{ color: V2.fgMuted, fontSize: '12px' }}>{t('game.noMetadata')}</div>
                )}
              </div>
            ) : tab === 'files' ? (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '24px' }}>
                {/* Discs — bootable entries on disk (downloaded multi-disc games).
                    Each row launches that disc; the playlist row boots all discs
                    with in-game swapping. */}
                {isMultiDisc && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                    <SectionHeading icon={<FaLayerGroup size={12} />}>{t('discs.title')}</SectionHeading>
                    {discs.some((d) => d.is_m3u) && (
                      <V2SettingsRow icon={<FaLayerGroup size={14} />}
                        title={t('discs.all')} subtitle={t('discs.inGameSwap')}
                        onClick={() => doLaunch(null, t('discs.all'))}
                        right={<FaPlay size={12} style={{ color: V2.fgMuted }} />} />
                    )}
                    {pickableDiscs.map((d) => (
                      <V2SettingsRow key={d.name} icon={<FaClone size={14} />}
                        title={discDisplayLabel(d.name)} subtitle={d.name}
                        onClick={() => doLaunch(d.name, discDisplayLabel(d.name))}
                        right={<FaPlay size={12} style={{ color: V2.fgMuted }} />} />
                    ))}
                  </div>
                )}
                {/* Switch patches and DLC. Above the file list because they are
                    the actionable half: the list says what exists, this says
                    what Eden will actually apply. Renders nothing off Switch. */}
                <SwitchAddOnsSection romId={game.rom_id} />
                <Ps3AddOnsSection key={`ps3-${game.rom_id}`} romId={game.rom_id} isPs3={PS3_SLUGS.has(game.platform_slug || '')} />
                {game.platform_slug === 'switch' ? <SwitchModPackagesSection key={game.rom_id} romId={game.rom_id} /> : null}
                <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  {isMultiDisc && <SectionHeading icon={<FaBoxOpen size={12} />}>{t('tabs.files')}</SectionHeading>}
                  <FilesTab detail={detail} />
                </div>
              </div>
            ) : tab === 'media' ? (
              <MediaTab romId={game.rom_id} detail={detail} />
            ) : tab === 'save-data' ? (
              <SaveDataTab romId={game.rom_id} />
            ) : tab === 'metadata' ? (
              <MetadataTab detail={detail} onRefresh={refreshMeta} />
            ) : (
              <AchievementsTab achievements={detail?.achievements || []} />
            )}
          </div>
        </Focusable>
      </Focusable>
    </Focusable>,
    bgUri,
  );
}


// The primary button's slot. Its width follows the button inside it, so
// swapping Play for Download (picking a version that isn't here) slides the
// controls beside it instead of jumping, and the new button fades in.
function MorphSlot({ mode, children }: { mode: string; children: any }) {
  const inner = useRef<HTMLSpanElement | null>(null);
  const [w, setW] = useState<number | null>(null);
  const first = useRef(true);
  useLayoutEffect(() => {
    const el = inner.current;
    if (!el) return;
    // offsetWidth: the entry animation transforms the button, and a transformed
    // bounding box would size the slot short of it.
    const measure = () => setW(el.offsetWidth);
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [mode]);
  const animate = !first.current;
  useEffect(() => { first.current = false; }, [mode]);
  return (
    <span style={{
      display: 'inline-flex', flex: 'none', height: '44px', overflow: 'visible',
      width: w == null ? undefined : `${w}px`,
      transition: 'width 0.26s cubic-bezier(0.22,1,0.36,1)',
    }}>
      <span ref={inner} key={mode} style={{
        display: 'inline-flex', alignItems: 'center', gap: '10px', width: 'max-content',
        animation: animate ? 'ctaSwap 0.26s cubic-bezier(0.22,1,0.36,1)' : undefined,
      }}>{children}</span>
      <style>{`
        @keyframes ctaSwap { from { opacity: 0; transform: translateX(-12px); } to { opacity: 1; transform: none; } }
        @keyframes ctaExtrasIn { from { opacity: 0; transform: translateX(-12px); } to { opacity: 1; transform: none; } }
      `}</style>
    </span>
  );
}
