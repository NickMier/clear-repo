# Nick's Kodi Repo

## One-off setup
1. Rename `repository.nick` if you like (folder name and `id` in its addon.xml must match).
2. In `repository.nick/addon.xml`, replace `NickMier` with your GitHub username.
3. Replace `repository.nick/icon.png` with a proper 256x256 (or 512x512) icon.
4. Create a public GitHub repo called `clear-repo`, push this folder to it.
5. GitHub repo > Settings > Pages > Deploy from branch `main`, folder `/ (root)`.
6. Run `python3 _repo_generator.py`, commit, push.

Your repo is then at `https://NickMier.github.io/clear-repo/`.

## Installing in Kodi (you or anyone else)
1. Settings > System > Add-ons > turn on **Unknown sources**.
2. Settings > File manager > Add source > `https://NickMier.github.io/clear-repo/` > name it e.g. `nick`.
3. Add-ons > Install from zip file > `nick` > `repository.nick-1.0.0.zip`.
4. Add-ons > Install from repository > Nick's Kodi Repo > pick add-ons.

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
