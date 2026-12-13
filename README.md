# Clear Repo

## One-off setup
1. Rename `repository.clear` if you like (folder name and `id` in its addon.xml must match).
2. `repository.clear/addon.xml` points at raw.githubusercontent.com/NickMier/clear-repo/main/ (NOT the github.io address - Kodi caches the github.io folder listing when you browse it as a source, which breaks repo updates).
3. Replace `repository.clear/icon.png` with a proper 256x256 (or 512x512) icon.
4. Create a public GitHub repo called `clear-repo`, push this folder to it.
5. GitHub repo > Settings > Pages > Deploy from branch `main`, folder `/ (root)`.
6. Run `python3 _repo_generator.py`, commit, push.

Install source (for the zip only): `https://nickmier.github.io/clear-repo/`.

## Installing in Kodi (you or anyone else)
1. Settings > System > Add-ons > turn on **Unknown sources**.
2. Settings > File manager > Add source > `https://nickmier.github.io/clear-repo/` > name it e.g. `clear`.
3. Add-ons > Install from zip file > `clear` > `repository.clear-1.0.x.zip (latest)`.
4. Add-ons > Install from repository > Clear Repo > pick add-ons.

## Releasing an update
1. Change the code in the add-on's folder.
2. Bump `version` in its addon.xml (e.g. 1.0.0 -> 1.0.1). No bump = no update.
3. Run `python3 _repo_generator.py`, commit, push.

Kodi checks repos on startup and roughly every 24h and installs updates automatically
(Settings > System > Add-ons > Updates). To force it: Add-ons > My add-ons > right-click
the repo > Check for updates.

## Notes
- Each add-on lives in its own folder named exactly as its id (e.g. `plugin.video.myapp`).
- When forking someone else's add-on, give it a new id (e.g. `plugin.video.myapp.nick`) so the
  original's repo doesn't overwrite it, and keep their licence/credits.
- Old zips in `zips/` are harmless; delete them occasionally to keep the repo small.
