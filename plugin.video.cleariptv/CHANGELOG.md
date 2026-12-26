To disable changelog go to Tools/Settings/Update

Version 1.4.4 (ClearIPTV)

- Fix: Kodi could crash a few seconds after a channel was stopped. Kodi unloaded the player used for pause and rewind (FFmpeg Direct) while something still pointed to it. ClearIPTV now keeps it loaded. Also helps channels started from Kodi's own TV guide
- If Kodi still crashes within 10 seconds of stopping a channel, that channel plays without pause and rewind on that TV from then on
- A frozen or dropped channel is no longer started again after you stop it or choose something else

Version 1.4.3 (ClearIPTV)

- Search suggests channels, films and series from the first letter; recent searches are on the same screen. Also when finding a team, choosing a guide and adding channels to a group

Version 1.3.4 (ClearIPTV)

- Fix: films and episodes opened from lists that don't say what they are (M3U groups, search, All channels) were played as live TV: no pause button, no resume, and it could crash Kodi. They are now recognised from the stream address and play as normal videos

Version 1.3.3 (ClearIPTV)

- Sync subfolder is lower case (cleariptv), matching ClearStream (clearstream)

Version 1.3.2 (ClearIPTV)

- Fix: sending the setup to an SMB sync folder could fail with "could not write"; the folder is now created the same way as ClearStream, with a fallback write and clearer error messages

Version 1.3.1 (ClearIPTV)

- Sync files now go in a ClearIPTV folder inside the chosen sync folder (same as ClearStream), so both add-ons can point at one shared folder

Version 1.3.0 (ClearIPTV)

- New: hide groups by language in Settings > General: short codes at the start of a group name (NL, DE, FR) and full names anywhere in it (Germany, Latin America). Pick from what your provider uses, or type them separated by commas. Applies to live, films, series, search, On now and the Live TV channel list

Version 1.2.3 (ClearIPTV)

- Faster channel start: Kodi is told the stream type up front instead of probing for it
- Stream health no longer restarts a channel that is simply slow to start; it only reconnects once the picture has started and then freezes or drops

Version 1.2.2 (ClearIPTV)

- Fix: if pause/rewind (FFmpeg Direct) can't start a channel, ClearIPTV plays it the normal way instead and stops using pause/rewind until Kodi restarts
- Pause/rewind only used when FFmpeg Direct is installed and enabled

Version 1.2.1 (ClearIPTV)

- No more "buffering settings updated - restart Kodi" prompt: new buffer values simply apply at the next Kodi start

Version 1.2.0 (ClearIPTV)

- Pause and rewind live TV (in ClearIPTV and Kodi's Live TV section)
- 'On now': what's on across all your channels, in one fast list
- Last channel and Previous channel at the top of the menu; optional auto-play on Kodi start
- Stream health: frozen or dropped channels reconnect quietly (up to 3 tries)
- Provider accounts panel in settings: status, expiry and connections for every profile
- Shared watched status, resume points and history between devices via the sync folder
- Option to keep each device's own parental controls and hidden categories when syncing
- Account expiry warning never shows while something is playing

Version 1.1.0 (ClearIPTV)

- Faster category pages: each category is cached in its own small file
- Faster live TV lists: loads only the current part of the guide, faster channel matching
- Lists are sent to Kodi in one batch
- Stopping playback is instant; live TV no longer runs a background monitor
- Faster film info loading, no slow one-by-one refetching
- Guide (EPG) warnings never pop up while you're watching
- New: Sync between devices (set up once, share with your other Kodi boxes)

Version 1.0.0 (ClearIPTV)

- Forked from XStream Player 2.1.5 by Pesicp (MIT licence)
- New add-on ID: plugin.video.cleariptv (installs alongside the original)
- Built-in self-updater removed: updates now come from Clear Repo

Version 2.1.5

- When unloading PVR it deletes settings from PVR client
- Bug Fixes

