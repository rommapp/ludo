// The backend surface, in one place.
//
// Every one of these is a method on ludo_app.backend.LudoBackend, reached
// through whichever transport the host provides: Decky's IPC on the Deck,
// POST /api/<method> to backend/server.py on the desktop. `callable` comes
// from @ludo/host precisely so this file does not care which.
//
// They live here rather than in index.tsx so that the feature modules that
// actually call them can import what they need without dragging the page
// tree along with it.
import { callable } from "@ludo/host";

// Call backend methods
export const getServiceStatus = callable<[], any>("get_service_status");
export const eventsSupported = callable<[], boolean>("events_supported");
export const gameRunning = callable<[], { running: boolean }>("game_running");
// Full status, but the collection list only when it changed since `rev`
// (see get_service_status). Older backends ignore the args and send it all.
export const getServiceStatusSince = callable<[boolean, string | null], any>("get_service_status");
// Connection state without the per-collection list. Falls back to the full call
// against a backend that predates the flag.
const _getServiceStatusLite = callable<[boolean], any>("get_service_status");
let _liteOk = true;
export async function getServiceStatusLite(): Promise<any> {
  if (_liteOk) { try { return await _getServiceStatusLite(true); } catch { _liteOk = false; } }
  return getServiceStatus();
}
export const timeColdFetch = callable<[], any>("time_cold_fetch");
// LUDO_DEBUG=1 in the plugin's environment. Gates developer-only Settings rows.
export const isDebugMode = callable<[], boolean>("is_debug_mode");
export const getFetchBenchmark = callable<[], any>("get_fetch_benchmark");
export const ackLibraryAnnouncement = callable<[], any>("ack_library_announcement");
export const notifyNetworkState = callable<[boolean], any>("notify_network_state");
// rom_id/has_cover are set on events about one specific game (save/state
// uploads) and absent on collection-wide ones.
/** Locale key + values the engine sends beside an English field (i18n_msg.py). */
type EngineText<F extends string> = { [K in `${F}_key`]?: string } & { [K in `${F}_vars`]?: Record<string, string | number> };
export const drainNotifications = callable<[], { events: Array<{ kind: string, title: string, body: string, timestamp: number, rom_id?: number | null, has_cover?: boolean, critical?: boolean, action?: { kind: string, platform?: string } | null } & EngineText<'title' | 'body'>> }>("drain_notifications");
export const refreshFromRomm = callable<[boolean], any>("refresh_from_romm");
export const getRegionOrder = callable<[], any>("get_region_order");
export const setRegionOrder = callable<[string[]], any>("set_region_order");
export const setPreferredLanguage = callable<[string], any>("set_preferred_language");
export const rebuildLibrary = callable<[], any>("rebuild_library");
export const regroupLibrary = callable<[], any>("regroup_library");
// Re-reads one platform and reconciles that slice. Takes a slug (what the
// platform groups are keyed by) or a numeric id.
export const resyncPlatform = callable<[string], any>("resync_platform");
export const checkLibraryStale = callable<[], any>("check_library_stale");
export const getLibraryAutoUpdate = callable<[], any>("get_library_auto_update");
export const setLibraryAutoUpdate = callable<[boolean], any>("set_library_auto_update");
// Games the RomM server stopped returning but that still have local data.
// Each can be deleted (files + saves, to trash) — never automatically.
export const getOrphanGames = callable<[], any>("get_orphan_games");
export const deleteOrphanGame = callable<[number], any>("delete_orphan_game");
export const getVirtualCollectionsVisible = callable<[], any>("get_virtual_collections_visible");
// Settings ▸ Debug (LUDO_DEBUG=1 only): screenshot mode. Hides every Nintendo
// platform, game and collection from the browsing UI so a screenshot carries no
// Nintendo copyright material, and paints the account as a generic "User" with
// the default avatar. Masking only — nothing is unsynced, renamed or deleted.
export const getScreenshotMode = callable<[], any>("get_screenshot_mode");
export const setScreenshotModeRpc = callable<[boolean], any>("set_screenshot_mode");
export const setVirtualCollectionsVisibleRpc = callable<[boolean], any>("set_virtual_collections_visible");
// Standalone emulator builds (Eden stable vs nightly). `selected` is '' for
// automatic; each build's `current` marks what automatic resolves to now.
export type EmulatorBuild = { path: string; label: string; kind: string; current: boolean };
export const listEmulatorBuilds = callable<[string], {
  success: boolean; key?: string; name?: string; builds: EmulatorBuild[];
  selected: string; shares_state?: boolean;
}>("list_emulator_builds");
// Eden or Ryujinx for Switch games. Copies the saves over to the one picked.
export const setSwitchEmulator = callable<[string], {
  success: boolean; status: string; copied?: number }>("set_switch_emulator");
export const setEmulatorBuild = callable<[string, string], any>("set_emulator_build");
export const getSyncIndicator = callable<[], any>("get_sync_indicator");
// Notification switches: the master mute and the connect/disconnect pair.
// The setter takes both, nulls meaning "leave that one alone".
export const getNotificationPrefs = callable<[], any>("get_notification_prefs");
export const setNotificationPrefsRpc =
  callable<[boolean | null, boolean | null], any>("set_notification_prefs");
export const setSyncIndicatorRpc = callable<[boolean], any>("set_sync_indicator");
// `rom_id` is present only on entries that name a single rom (downloads), and
// only on entries written since it was added — older persisted logs lack it.
export const getRecentActivity = callable<[number], { events: Array<{ kind: string, title: string, detail: string, timestamp: number, rom_id?: number } & EngineText<'title' | 'detail'>> }>("get_recent_activity");
export const clearRecentActivity = callable<[], any>("clear_recent_activity");
export const getLoggingEnabled = callable<[], boolean>("get_logging_enabled");
export const updateLoggingEnabled = callable<[boolean], boolean>("set_logging_enabled");
export const getRetrodeckButtonEnabled = callable<[], boolean>("get_retrodeck_button_enabled");
export const setRetrodeckButtonEnabled = callable<[boolean], boolean>("set_retrodeck_button_enabled");
export const getRetrodeckLogo = callable<[], any>("get_retrodeck_logo");
export const getSteamTileStatus = callable<[], any>("get_steam_tile_status");
export const setSteamTile = callable<[boolean, string, string, string], any>("set_steam_tile");
// Per-game Steam shortcuts (#105). Desktop writes shortcuts.vdf through
// setGameSteamShortcut; the Deck plugin creates live shortcuts itself and
// reports them with recordGameSteamShortcut.
export const getGameSteamShortcut = callable<[number], any>("get_game_steam_shortcut");
export const setGameSteamShortcut = callable<[number, boolean, string, string, string], any>("set_game_steam_shortcut");
export const getGameSteamArt = callable<[number], any>("get_game_steam_art");
export const recordGameSteamShortcut = callable<[number, (number | null)], any>("record_game_steam_shortcut");
export const getPendingSteamShortcutRemovals = callable<[], any>("get_pending_steam_shortcut_removals");
export const getCoreMappings = callable<[], any>("get_core_mappings");
export const setCoreOverride = callable<[string, string], any>("set_core_override");
export const downloadCore = callable<[string], any>("download_core");
export const getEmulatorStatus = callable<[boolean?], any>("get_emulator_status");
export const repairEmulatorPaths = callable<[string[]?], any>("repair_emulator_paths");
export const installEmulator = callable<[], any>("install_emulator");
export const emulatorInstallState = callable<[], any>("emulator_install_state");
// Newer builds of the emulators and cores installed here, and the run that
// installs them. `group` says which kind an update is.
export type EmulatorUpdate = {
  id: string; group: string; name: string; current: string; latest: string; size: number;
  open_after?: boolean;
  // Installed for the whole system, which this Ludo may not touch.
  desktop_only?: boolean;
  // The version the user went back from: theirs to pick, no longer suggested.
  held?: boolean;
};
/** What can go back: `latest` is the older version, `size` the room it takes. */
export type PreviousVersion = EmulatorUpdate & { crashed?: boolean };
export type EmulatorUpdatesState = {
  success: boolean; items: EmulatorUpdate[]; previous?: PreviousVersion[]; checked_at: number; stale: boolean;
  failed_groups: string[]; auto_check: boolean;
  run: {
    active: boolean; id: string; name: string; percent: number | null;
    bytes_done: number; bytes_total: number; position: number; count: number;
    failed: { id: string; group: string; name: string; why: string; message: string; message_key?: string }[];
    // On hold until the game that is open closes.
    waiting: boolean;
    // Going back to an older version rather than updating.
    back?: boolean;
  };
};
export const emulatorUpdates = callable<[boolean], EmulatorUpdatesState>("emulator_updates");
export const updateEmulators = callable<[string[]], { success: boolean; reason?: string }>("update_emulators");
export const rollbackEmulator = callable<[string], { success: boolean; reason?: string }>("rollback_emulator");
export const forgetPreviousVersion = callable<[string], { success: boolean }>("forget_previous_version");
export const setEmulatorUpdateCheck = callable<[boolean], any>("set_emulator_update_check");
// Folder-only setter — save_config is the wizard's, and rewrites credentials.
export const setLibraryPaths = callable<[string?, string?, string?, string?], any>("set_library_paths");
export const getDownloadableCores = callable<[boolean], any>("get_downloadable_cores");
export const getConfig = callable<[], any>("get_config");
export const logout = callable<[boolean], any>("logout");
export const getAccountUsername = callable<[], any>("get_account_username");
export const getAvatar = callable<[], any>("get_avatar");
export const getProfiles = callable<[], any>("get_profiles");
export const switchProfile = callable<[string], any>("switch_profile");
export const createProfile = callable<[string], any>("create_profile");
export const discardProfile = callable<[], any>("discard_profile");
export const renameProfile = callable<[string, string], any>("rename_profile");
export const removeProfile = callable<[string, boolean?], any>("remove_profile");
export const linkProfileSteam = callable<[string, string], any>("link_profile_steam");
export const unlinkProfileSteam = callable<[string], any>("unlink_profile_steam");
export const getPluginStats = callable<[], any>("get_plugin_stats");
// Play time (engine play_sessions + play_stats).
export const getPlayTime = callable<[], any>("get_play_time");
export const getGamePlayTime = callable<[number], any>("get_game_play_time");
export const getMostPlayed = callable<[number], { success: boolean; games: Array<{ rom_id: number; ms: number; game?: any }> }>("get_most_played");
export const playTimeUpload = callable<[], any>("play_time_upload");
export const playTimeRefresh = callable<[], any>("play_time_refresh");
export const playTimeDeleteGame = callable<[number], any>("play_time_delete_game");
export const saveConfig = callable<[string, string, string, string, string, string, string], any>("save_config");
export const testRommConnection = callable<[string, string, string], any>("test_connection");
export const pairDevice = callable<[string, string], any>("pair_device");
// QR pairing (RomM's device-auth flow). start returns the code + QR matrix,
// poll is driven from the frontend so backing out of the step stops it.
export const startQrPairing = callable<[string], any>("start_qr_pairing");
export const pollQrPairing = callable<[], any>("poll_qr_pairing");
export const cancelQrPairing = callable<[], any>("cancel_qr_pairing");
// Releases the library fetch that pairing deferred, so the walk starts against
// the platform switches the wizard just collected rather than ahead of them.
export const finishOnboarding = callable<[], any>("finish_onboarding");
export const setDeviceNameRpc = callable<[string], any>("set_device_name");
export const getSaveHistory = callable<[number], any>("get_save_history");
export const getPendingUploads = callable<[], any>("get_pending_uploads");
export const getSaveScreenshot = callable<[number, number, string], any>("get_save_screenshot");
export const restoreSaveVersion = callable<[number, number, string, boolean], any>("restore_save_version");
export const getSaveConflicts = callable<[], any>("get_save_conflicts");
export const answerPs3Link = callable<[boolean, Record<string, string>], any>("answer_ps3_link");
export const resolveSaveConflict = callable<[string, string, boolean?], any>("resolve_save_conflict");
// Game Browser
export const getLibraryGroups = callable<[string], any>("get_library_groups");
export const getLibraryGames = callable<[string, string], any>("get_library_games");
export const getGameCover = callable<[number, boolean], any>("get_game_cover");
export const getImage = callable<[string], any>("get_image");
export const clearCoverCache = callable<[], any>("clear_cover_cache");
export const searchGames = callable<[string], any>("search_games");
export const getGameDetail = callable<[number], any>("get_game_detail");
export const refreshGameMetadata = callable<[number], any>("refresh_game_metadata");
export const getRomDocument = callable<[number, number], any>("get_rom_document");
export const getRaEarned = callable<[number], any>("get_ra_earned");
export const downloadGame = callable<[number], any>("download_game");
export const getSwitchAddOns = callable<[number], any>("switch_add_ons");
export const getSwitchModPackages = callable<[number], any>("switch_mod_packages");
export const installSwitchModPackage = callable<[number, number], any>("install_switch_mod_package");
export const removeSwitchModPackage = callable<[number, string, boolean?], any>("remove_switch_mod_package");
export const recoverSwitchModPackages = callable<[], any>("recover_switch_mod_packages");
export const setSwitchAddOnEnabled = callable<[number, string, boolean, string?], any>("set_switch_add_on_enabled");
export const setSwitchUpdate = callable<[number, number | string | null], any>("set_switch_update");
export const setSwitchDlc = callable<[number, string[]], any>("set_switch_dlc");
export const getPs3AddOns = callable<[number], any>("ps3_add_ons");
export const setPs3AddOns = callable<[number, string, string[], boolean?], any>("set_ps3_add_ons");
export const getPs3AddOnsProgress = callable<[number], any>("ps3_add_ons_progress");
export const closeEden = callable<[], any>("close_eden");
export const fetchSwitchAddOn = callable<[number, number, number | null, string], any>("fetch_switch_add_on");
export const getSwitchFetchProgress = callable<[number], any>("switch_fetch_progress");
export const getSwitchAddonMode = callable<[], any>("get_switch_addon_mode");
export const setSwitchAddonMode = callable<[string], any>("set_switch_addon_mode");
export const toggleCollectionSync = callable<[string, boolean], any>("toggle_collection_sync");
export const deleteCollectionRoms = callable<[string, string], any>("delete_collection_roms");
export const getDownloadProgress = callable<[number], any>("get_download_progress");
export const getDownloads = callable<[], Record<string, any>>("get_downloads");
export const cancelDownloadRpc = callable<[number], any>("cancel_download");
export const deleteGame = callable<[number], any>("delete_game");
export const launchGame = callable<[number, (string | null)?, (number | null)?, (boolean)?], any>("launch_game");
// Steam Deck session-host launch: resolves argv + writes a launch-spec; the tile
// is then RunGame'd so the emulator is a child of a Steam-tracked game (overlay).
export const prepareSteamLaunch = callable<[number, (string | null)?, (number | null)?, (boolean)?], any>("prepare_steam_launch");
// Continue playing: resume from the newest save state (opt-in) and the state's
// own screenshot, used as that row's art.
export const getResumeStateEnabled = callable<[], boolean>("get_resume_state_enabled");
export const setResumeStateEnabled = callable<[boolean], boolean>("set_resume_state_enabled");
export const getSaveStateOnQuit = callable<[], boolean>("get_save_state_on_quit");
export const setSaveStateOnQuit = callable<[boolean], boolean>("set_save_state_on_quit");
export const getStateThumbnails = callable<[number[], (boolean)?], any>("get_state_thumbnails");
// BIOS inventory: what RomM holds per platform vs. what's in RetroArch's system
// dir. Distinct from get_bios_status, which reports background download progress.
export const getBiosInventory = callable<[(boolean)?], any>("get_bios_inventory");
export const downloadBios = callable<[string, (string)?], any>("download_bios");
// Switch firmware is an Eden-tree install, not a BIOS-directory drop, so it has
// its own call rather than riding download_bios. See install_switch_firmware.
export const installSwitchFirmware = callable<[], any>("install_switch_firmware");
// Asked before the download, so the prompt can name the size. Firmware is the
// one transfer here big enough that starting it unasked would be rude.
export const switchFirmwareStatus = callable<[], any>("switch_firmware_status");
// Asked before downloading a ROM: is this a Switch game whose firmware or keys
// need attention? {needed:false} for everything else, and no transfer either way.
export const switchPrereqForRom = callable<[number], any>("switch_prereq_for_rom");
// The install runs detached (a ~340 MB transfer cannot occupy Decky's single
// RPC socket), so its progress is polled rather than awaited.
export const getSwitchFirmwareProgress = callable<[], any>("get_switch_firmware_progress");
// Per-platform sync switches. get_ returns every platform with its rom_count and
// whether it's on; set_ takes the whole disabled set, so it's idempotent.
export const getPlatformSync = callable<[], any>("get_platform_sync");
export const setPlatformSync = callable<[string[]], any>("set_platform_sync");
export const enablePlatform = callable<[string], any>("enable_platform");
export const getLocalDiscs = callable<[number], any>("get_local_discs");
export const getLocalSiblings = callable<[number], any>("get_local_siblings");
export const getDefaultVersion = callable<[number], any>("get_default_version");
export const setDefaultVersion = callable<[number, boolean], any>("set_default_version");
export const getHomeData = callable<[], any>("get_home_data");
export const getSyncEpoch = callable<[], any>("get_sync_epoch");
export const getRommLogo = callable<[], any>("get_romm_logo");
// Auto-update
export const getPluginVersion = callable<[], string>("get_plugin_version");
export const getUpdateChannel = callable<[], string>("get_update_channel");
export const setUpdateChannel = callable<[string], string>("set_update_channel");
export const checkForUpdate = callable<[string], any>("check_for_update");
export const downloadUpdate = callable<[string, string?], any>("download_update");
// Desktop-only: swaps the running AppImage. No-ops on Decky, which
// updates through the loader instead.
export const applyAppImageUpdate = callable<[string], any>("apply_appimage_update");
export const getCheckOnStartup = callable<[], boolean>("get_check_on_startup");
export const setCheckOnStartup = callable<[boolean], boolean>("set_check_on_startup");
export const getMonthlyRecap = callable<[string], any>("get_monthly_recap");
export const playTimeSyncIfDue = callable<[number], any>("play_time_sync_if_due");
export const getRecapDue = callable<[], any>("get_recap_due");
export const dismissRecap = callable<[month: string], any>("dismiss_recap");
export const setMostPlayedHome = callable<[boolean], any>("set_most_played_home");
export const setRecapAuto = callable<[boolean], any>("set_recap_auto");
