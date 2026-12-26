# Deploy and operations

## Service

`room-iot.service` runs the web app and `sensord` on port 8080:

```
[Service]
Type=simple
User=op0
WorkingDirectory=/home/op0/dev-frontend
Environment=DEV_PORT=8080
Environment=CTL_NOSCHED=1
Environment=DEV_UPSTREAM=http://127.0.0.1:8080
ExecStart=/usr/bin/python3 /home/op0/dev-frontend/roomiot/server.py
Restart=on-failure
RestartSec=3

[Service]
RuntimeDirectory=sensor_ctx
RuntimeDirectoryMode=0755
Environment=SENSOR_CTX_DIR=/run/sensor_ctx
```

- `CTL_NOSCHED=1`: the IR scheduler stays off.
- The RAM pool lives in `/run/sensor_ctx` (a systemd RuntimeDirectory).

## Everyday commands

```
sudo systemctl restart room-iot.service      # apply code changes
systemctl status room-iot --no-pager
journalctl -u room-iot -n 30 --no-pager
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/home.html          # 200
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:8080/api/delete # 405
curl -s -o /dev/null -w '%{http_code}\n' 'http://127.0.0.1:8080/api/delete?x=1'   # 403
```

Static files are served from disk, so UI changes only need a browser reload; Python changes need the restart.

## Reboot

**Never run `sudo reboot` on this board without telling the user.** The board needs a **manual power cycle** to reboot.
After changing boot or overlay settings (`/boot/armbianEnv.txt`), ask the user to power-cycle it.
For app changes use only `sudo systemctl restart room-iot.service`.

## Checks before a release

- `python3 -m py_compile roomiot/*.py roomiot/ctl/*.py` on the board.
- The board has no node; run `node --check static/<file>.js` on a copy elsewhere.
- Pages return 200; delete API still 405 / 403.

## Git and backups

- Repository: `~/dev-frontend`. Each change set is committed as `tNNNu: ...` and tagged `tNNNu`;
  a tag `pre-tNNNu-checkpoint` marks the state before the change.
- `data/` (database, prefs, dashboards), `backup/` and logs are not in git.
- `devices.json` and `devices.json.bak` have local changes that are intentionally left uncommitted.
- Older snapshots are in `~/backup/<tag>/`. Back up only the Room IoT project (the old DHT board no longer needs backups).
- Suggested database backup (SQLite online backup, safe while the app runs):
  `sqlite3 data/sensord/history.db ".backup /path/to/history-<date>.db"`.

## Security notes

- The web app has no login; keep it on the LAN / tailnet only.
- Derived, computed and detector code runs as restricted Python, which guards against mistakes but is not a hardened sandbox.
